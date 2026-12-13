# /// script
# requires-python = ">=3.10"
# dependencies = ["websocket-client"]
# ///
"""「AI 畫圖」視窗：桌面上的「AI 畫圖」圖示、或 kit.ps1 app 打開的視窗。

怎麼做的：
- 這支是一個只綁 127.0.0.1 的小網頁服務（別台電腦連不到、不會跳防火牆視窗、不用管理員權限），畫面在 tools/ui/。
- 用 Chrome 的 App 模式打開（沒有網址列，看起來像一般的視窗），用它自己的 Chrome 身分
  （%USERPROFILE%\\.ai-image-kit\\app-chrome）：不碰帳號的專用身分（那些留給背景讀登入狀態），也不碰平常的 Chrome。
- 讀剩多少、檢查登入都是跑 kit.py status --json --account N：跟 AI 下的指令同一套程式，也照自動更新試過的版本跑。
  同一個帳號的專用 Chrome 一次只做一件事（chrome_login.py 的鎖），視窗開著時 AI 照樣可以 kit draw，會自己排隊。
- 只會開一個：已經開著時再點圖示，把原本的視窗帶到前面。視窗關掉，這支也跟著結束。
- 別的網頁不能叫這個服務做事：只認 127.0.0.1 這個主機名稱、要有打開視窗時給的通行碼（cookie），
  要做事的請求還要是從這個視窗自己發出來的。
- 畫面照 docs/設計稿/（看 設計稿.html）做；畫面有改，先改設計稿（docs/設計稿/README.md），樣式規範在 docs/art-style.md。

  uv run tools/app.py                       打開視窗（kit.ps1 app、桌面圖示都是這個）
  uv run tools/app.py --no-window [--port N] 只開服務、印出網址，不開視窗（開發、測試用）
  uv run tools/app.py --check               只確認跑得起來（kit.ps1 setup 用，順便把要用的套件先下載好）
"""
import ctypes
import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import status  # noqa: E402
import updater  # noqa: E402
from accounts import (MAX_ACCOUNTS, accounts, disabled, display, enabled_accounts, in_use,  # noqa: E402
                      last_login, load_state, name_of, next_free, remove_account, set_disabled, set_name,
                      spent_until)
from chrome_login import LoginError, chrome_policy_block, find_chrome, open_window  # noqa: E402
from locks import file_lock  # noqa: E402
from services import SERVICES  # noqa: E402

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
UI = TOOLS / "ui"
HOME = updater.DATA                      # %USERPROFILE%\.ai-image-kit（測試時用 AI_KIT_HOME 換掉）
APP_PROFILE = HOME / "app-chrome"        # 視窗自己的 Chrome 身分
APP_INFO = HOME / "app.json"             # 開著的那一個：port、通行碼（第二次點圖示時用）
APP_LOCK = HOME / "app.lock"             # 拿得到這個鎖＝現在沒有別的視窗程式在跑
TITLE = "AI 畫圖"                        # 網頁標題＝視窗標題（找已經開著的視窗用）
PORT = 47820                             # 先試這個 port（被占用就隨便挑一個空的）
REFRESH_AFTER = 10 * 60                  # 打開視窗時，超過 10 分鐘沒讀的帳號重新讀一次
REFRESH_EVERY = 30 * 60                  # 視窗一直開著：每 30 分鐘再看一次
IDLE_EXIT = 180                          # 3 分鐘沒有收到畫面的消息（視窗不在了）就結束
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".webp": "image/webp", ".png": "image/png", ".ico": "image/x-icon", ".svg": "image/svg+xml"}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


# ---------- 跑 kit 指令 ----------

def run_kit(args: list[str], timeout: float) -> tuple[int, str, str]:
    """用跟 AI 一樣的方式跑 kit.py（照 pins.txt 的版本），不跳黑色視窗。回傳 (結束代碼, 輸出, 錯誤輸出)"""
    uv = updater.find_uv()
    if not uv:
        return -1, "", "找不到 uv：請跟 AI 說「幫我設定」"
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}  # 這支自己的環境，不要傳給 kit.py
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    try:
        r = subprocess.run([uv, "run", "-q", *updater.pin_args(), str(updater.KIT), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env, stdin=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, cwd=str(ROOT))
        return r.returncode, r.stdout or "", r.stderr or ""
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, "", f"{type(e).__name__}: {e}"


def run_doctor() -> list[dict] | None:
    """kit doctor --json：每個「會讓懶人包不能用」的問題 {"problem", "fix"}；跑不起來回 None"""
    ps = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        r = subprocess.run([str(ps), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(TOOLS / "kit.ps1"), "doctor", "--json"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, cwd=str(ROOT))
        start = r.stdout.find("{")
        return json.loads(r.stdout[start:])["problems"] if start >= 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError):
        return None


# ---------- 給畫面的白話 ----------

def ago_text(ts: float, now: float) -> str:
    sec = max(0, now - ts)
    if sec < 60:
        return "剛剛更新"
    if sec < 3600:
        return f"{int(sec // 60)} 分鐘前更新"
    if sec < 86400:
        return f"{int(sec // 3600)} 小時前更新"
    return f"{int(sec // 86400)} 天前更新"


def _reset_words(when: str) -> str:
    """「今天 21:08 恢復」「12/17（四）恢復」（數字後面空一格）"""
    return (f"{when} 恢復" if when[-1:].isdigit() else f"{when}恢復") if when else ""


def describe(info: dict, primary: bool, spent_at: float, now: float) -> dict:
    """一個服務在卡片上的樣子：word（白話）、tone（g 綠／y 黃／r 紅／n 灰）、bar（條的長度 %，None＝不畫）、
    foot（下面的小字）、plan、when（什麼時候恢復）、relogin（要不要給「登入」按鈕）、spent（用完了）。
    剩多少的字和 kit status 一樣（status.remaining_words）。"""
    st = info.get("status")
    out = {"word": "", "tone": "n", "bar": None, "foot": "", "plan": "", "when": "", "relogin": False, "spent": False}
    if st == "ok":
        out["plan"] = (info.get("plan") or "").removesuffix("方案").strip()
        if info.get("unlimited"):
            return {**out, "word": "沒有上限", "tone": "g", "bar": 100}
        wins = [w for w in info.get("windows") or [] if w.get("remaining") is not None]
        if not wins:
            return {**out, "word": "暫時看不到", "foot": "網站可能改版了，畫圖照常"}
        low = min(wins, key=lambda w: w["remaining"])
        left, when = low["remaining"], low.get("resets_text") or ""
        if spent_at > now and left > 0:  # 畫圖時發現用完了（例如 Gemini 每天能畫幾張，用量上看不到）
            when = status.when_text(spent_at, now)
            left = 0
        if left <= 0:
            return {**out, "word": "用完了", "tone": "r", "bar": 0, "when": when, "spent": True,
                    "foot": _reset_words(when) or "恢復時間看不到"}
        if len(wins) == 1:
            label = low.get("label") or ""
            foot = f"{label}恢復 · {when}" if when and label in ("每週", "每月") else _reset_words(when)
        else:
            foot = "、".join(f"{w['label']} {w['remaining']}%" for w in wins) + (f" · {when}" if when else "")
        tone = "g" if left >= 40 else "y" if left >= 15 else "r"
        return {**out, "word": status.remaining_words(left), "tone": tone, "bar": left, "foot": foot, "when": when}
    if st == "no_login":
        if primary:
            return {**out, "word": "沒有登入", "tone": "r", "relogin": True}
        return {**out, "word": "沒有登入", "foot": f"只用 {SERVICES[0].name} 可以不管", "relogin": True}
    if st == "not_ready":
        return {**out, "word": "現在讀不到", "foot": info.get("detail") or ""}
    if st == "unsupported":
        return {**out, "word": "看不到剩多少"}
    if st == "unknown":
        return {**out, "word": "還沒查過", "foot": "等一下會自動讀"}
    return {**out, "word": "暫時看不到", "foot": "網站可能改版了，畫圖照常"}


class Flow:
    """新增帳號／重新登入：打開那個帳號的登入視窗 → 等使用者關掉 → 檢查登入、讀剩多少"""

    def __init__(self, account: int, new: bool):
        self.account, self.new = account, new
        self.phase = "waiting"   # waiting → checking → ok／fail；error＝登入視窗開不起來
        self.started = self.opened = time.time()
        self.proc: subprocess.Popen | None = None
        self.results: dict = {}
        self.message = ""
        self.gen = 0             # 每按一次「再試一次」加一：舊的等待就不算了


class App:
    def __init__(self, port: int, token: str):
        self.port, self.token = port, token
        self.lock = threading.RLock()
        self.live: dict[tuple[int, str], tuple[dict, float]] = {}  # 這次打開後讀到的結果（沒登入、讀不到這些不會存檔）
        self.queue: list[int] = []
        self.busy: set[int] = set()
        self.worker: threading.Thread | None = None
        self.flow: Flow | None = None
        self.blocked: list[dict] | None = None   # kit doctor 找到的問題（有的話整個畫面顯示「被鎖住了」）
        self.pc_checking = False
        self.notices: list[str] = []
        self.last_seen = time.time()
        self.bye_at = 0.0
        self.chrome: subprocess.Popen | None = None
        self.server: ThreadingHTTPServer | None = None

    # ----- 讀剩多少 -----

    def freshness(self, n: int, state: dict) -> float:
        """這個帳號最舊的那個服務是什麼時候讀的（剩多少、或登入檢查）"""
        times = []
        for svc in SERVICES:
            usage = state.get("usage", {}).get(svc.key, {}).get(str(n)) or {}
            login = last_login(svc.key, n, state) or {}
            times.append(max(usage.get("checked_at", 0), login.get("at", 0), self.live.get((n, svc.key), ({}, 0))[1]))
        return min(times) if times else 0

    def refresh(self, which: list[int] | None = None, force: bool = False) -> None:
        state, now = load_state(), time.time()
        targets = which or enabled_accounts(state)
        if not force:
            targets = [n for n in targets if now - self.freshness(n, state) > REFRESH_AFTER]
        with self.lock:
            self.queue += [n for n in targets if n not in self.queue and n not in self.busy]
            if self.queue and not (self.worker and self.worker.is_alive()):
                self.worker = threading.Thread(target=self._work, daemon=True)
                self.worker.start()

    def _work(self) -> None:
        while True:
            with self.lock:
                if not self.queue:
                    return
                n = self.queue.pop(0)
                self.busy.add(n)
            try:
                self.read_account(n)
            finally:
                with self.lock:
                    self.busy.discard(n)

    def read_account(self, n: int) -> dict:
        """跑 kit status --json --account n，記下每個服務的結果並回傳 {服務: 結果}"""
        code, out, err = run_kit(["status", "--json", "--account", str(n)], timeout=300)
        for line in err.splitlines():
            if line.startswith("（自動更新："):
                with self.lock:
                    self.notices.append(line.strip("（）").removeprefix("自動更新："))
        try:
            row = next(r for r in json.loads(out)["accounts"] if r["account"] == n)
            results = row["services"]
        except (ValueError, KeyError, TypeError, StopIteration):
            detail = (err.strip().splitlines() or out.strip().splitlines() or ["讀不到"])[-1]
            results = {svc.key: {"status": "error", "detail": detail} for svc in SERVICES}
        now = time.time()
        with self.lock:
            for key, info in results.items():
                self.live[(n, key)] = (info, now)
        return results

    # ----- 畫面要的資料 -----

    def info_for(self, n: int, svc, state: dict) -> dict:
        """記下的剩多少，或這次讀到的結果（比較新的那個）"""
        cached = status.read_one(svc, n, fresh=False)
        login = last_login(svc.key, n, state)
        if login and not login["ok"] and login["at"] >= cached.get("checked_at", 0):
            cached = {"status": "no_login"}
        live, live_at = self.live.get((n, svc.key), (None, 0))
        if live and live_at >= max(cached.get("checked_at", 0), (login or {}).get("at", 0)):
            return live
        return cached

    def snapshot(self) -> dict:
        state, now = load_state(), time.time()
        found, off = accounts(), disabled(state)
        rows = []
        for n in found:
            title = display(n, state) if (len(found) > 1 or name_of(n, state)) else "我的帳號"
            name = name_of(n, state)
            row = {"account": n, "title": name if len(found) == 1 and name else title, "name": name,
                   "disabled": n in off, "busy": n in self.busy, "services": []}
            if n not in off:
                for i, svc in enumerate(SERVICES):
                    info = self.info_for(n, svc, state)
                    row["services"].append({"key": svc.key, "name": svc.name, "status": info.get("status"),
                                            **describe(info, i == 0, spent_until(svc.key, n, state), now)})
            rows.append(row)
        fresh = [self.freshness(n, state) for n in found if n not in off]
        fresh = [t for t in fresh if t]
        with self.lock:
            flow = self.flow_view(state) if self.flow else None
            refreshing = bool(self.queue or self.busy)
            notices = list(self.notices)
        return {"title": TITLE, "version": _version(), "accounts": rows, "max": MAX_ACCOUNTS,
                "can_add": next_free() is not None, "refreshing": refreshing,
                "updated": ago_text(min(fresh), now) if fresh else "", "flow": flow,
                "blocked": self.blocked, "pc_checking": self.pc_checking, "notices": notices,
                "primary": SERVICES[0].name}

    def flow_view(self, state: dict) -> dict:
        f = self.flow
        lines = []
        for i, svc in enumerate(SERVICES):
            info = f.results.get(svc.key)
            if not info:
                continue
            d = describe(info, i == 0, 0, time.time())
            if info.get("status") == "ok":
                extra = "，".join(p for p in (info.get("plan"), d["word"] if d["bar"] is not None else "") if p)
                text = f"{svc.name}：" + (extra or "登入成功") + (f"（{_reset_words(d['when'])}）" if d["when"] else "")
            elif info.get("status") == "no_login":
                text = f"{svc.name}：沒有登入" + ("" if i == 0 else f"（只用 {SERVICES[0].name} 可以不管）")
            else:
                text = f"{svc.name}：現在讀不到（{info.get('detail') or '可能是網路不通'}）"
            lines.append({"ok": info.get("status") == "ok", "text": text})
        return {"account": f.account, "new": f.new, "phase": f.phase, "title": display(f.account, state),
                "name": name_of(f.account, state), "elapsed": int(time.time() - f.started),
                "message": f.message, "lines": lines}

    # ----- 新增帳號／重新登入 -----

    def start_login(self, n: int | None) -> dict:
        new = n is None
        if new:
            n = next_free()
            if n is None:
                return {"ok": False, "error": f"已經有 {MAX_ACCOUNTS} 個帳號了，最多 {MAX_ACCOUNTS} 個：要加新的，先移除一個"}
        elif n not in accounts():
            return {"ok": False, "error": "沒有這個帳號"}
        flow = Flow(n, new)
        with self.lock:
            self.flow = flow
        self._open_login(flow)
        return {"ok": True, "account": n}

    def _open_login(self, flow: Flow) -> None:
        blocked = chrome_policy_block()
        try:
            if blocked:
                raise LoginError(blocked)
            flow.proc = open_window(flow.account, [s.login_url for s in SERVICES])
        except LoginError as e:
            flow.phase, flow.message = "error", str(e)
            self.check_pc()
            return
        flow.opened = time.time()
        threading.Thread(target=self._watch, args=(flow, flow.gen), daemon=True).start()

    def _current(self, flow: Flow, gen: int) -> bool:
        return self.flow is flow and flow.gen == gen

    def _watch(self, flow: Flow, gen: int) -> None:
        """等登入視窗關掉（開出來的 Chrome 結束、而且那個身分的 lockfile 放掉了），再檢查登入"""
        seen = False
        while self._current(flow, gen):
            running = (flow.proc is not None and flow.proc.poll() is None) or in_use(flow.account)
            if running:
                seen = True
            elif seen or time.time() - flow.opened > 15:  # 開過又關了（15 秒都沒看到視窗也當作關了）
                break
            time.sleep(1)
        if not self._current(flow, gen):
            return
        flow.phase = "checking"
        results = self.read_account(flow.account)
        if not self._current(flow, gen):
            return
        flow.results = results
        statuses = [info.get("status") for info in results.values()]
        if "ok" in statuses:
            flow.phase = "ok"
            return
        flow.phase = "fail"
        if "not_ready" in statuses:
            flow.message = next(i.get("detail") for i in results.values() if i.get("status") == "not_ready")
        elif all(s == "no_login" for s in statuses):
            flow.message = "視窗關掉了，但讀不到登入。可能還沒登入完就關掉了，再試一次就好。"
        else:
            flow.message = "讀不到登入狀態（可能是網路不通），再試一次看看。"

    def login_action(self, action: str, body: dict) -> dict:
        with self.lock:
            flow = self.flow
        if flow is None:
            return {"ok": True}
        if action == "reopen":  # 視窗不見了：再開一次（已經開著的話，Chrome 會把它帶到前面）
            try:
                flow.proc = open_window(flow.account, [s.login_url for s in SERVICES])
            except LoginError as e:
                return {"ok": False, "error": str(e)}
            return {"ok": True}
        if action == "retry":
            flow.gen += 1
            flow.phase, flow.results, flow.message, flow.started = "waiting", {}, "", time.time()
            self._open_login(flow)
            return {"ok": True}
        if action == "finish":
            name = str(body.get("name") or "").strip()[:20]
            if flow.new or name != name_of(flow.account):
                set_name(flow.account, name)
        elif action == "discard":  # 「先不要了」：新增的帳號一個都沒登入，就把空的身分移掉，免得多一個空帳號
            if flow.new and flow.results and all(i.get("status") == "no_login" for i in flow.results.values()):
                problem = remove_account(flow.account)
                if problem == "open":
                    return {"ok": False, "error": "那個登入視窗還開著：請先把它關掉，再按一次「先不要了」"}
                self.forget_live(flow.account)
        elif action != "cancel":
            return {"ok": False, "error": "不認得的動作"}
        with self.lock:
            if self.flow is flow:
                self.flow = None
        return {"ok": True}

    def forget_live(self, n: int) -> None:
        with self.lock:
            for key in [k for k in self.live if k[0] == n]:
                del self.live[key]

    # ----- 這台電腦能不能用 -----

    def check_pc(self) -> None:
        with self.lock:
            if self.pc_checking:
                return
            self.pc_checking = True

        def run():
            try:
                problems = run_doctor()
                with self.lock:
                    self.blocked = problems or None
            finally:
                self.pc_checking = False
        threading.Thread(target=run, daemon=True).start()

    # ----- 視窗關掉就結束 -----

    def lifecycle(self) -> None:
        started, last_refresh, window = time.time(), time.time(), False
        while True:
            time.sleep(2)
            now = time.time()
            quiet = now - self.last_seen
            if self.chrome is not None and self.chrome.poll() is None and now - started > 8:
                window = True  # 我們開的 Chrome 一直開著＝視窗就是它（同一個身分已經開著時，Chrome 會交給那個、自己馬上結束）
            if self.bye_at and self.bye_at >= self.last_seen and now - self.bye_at > 5:
                break  # 畫面說它關了，而且之後沒有再出現（重新整理的話幾秒內就會回來）
            if window and self.chrome.poll() is not None and quiet > 5:
                break  # 那個 Chrome 視窗關了
            if quiet > IDLE_EXIT:  # 縮到工作列時 Chrome 會讓畫面一分鐘才問一次，所以要等久一點
                break
            if now - last_refresh > REFRESH_EVERY:
                last_refresh = now
                self.refresh()
        if self.server:
            self.server.shutdown()

    # ----- 動作 -----

    def handle(self, path: str, body: dict) -> dict:
        parts = path.strip("/").split("/")  # api/accounts/2/name
        if path == "/api/refresh":
            n = body.get("account")
            self.refresh([int(n)] if isinstance(n, int) else None, force=True)
            return {"ok": True}
        if path == "/api/accounts/add":
            return self.start_login(None)
        if path == "/api/check-pc":
            self.check_pc()
            return {"ok": True}
        if path == "/api/notices/clear":
            with self.lock:
                self.notices.clear()
            return {"ok": True}
        if len(parts) == 3 and parts[:2] == ["api", "login"]:
            return self.login_action(parts[2], body)
        if len(parts) == 4 and parts[:2] == ["api", "accounts"] and parts[2].isdigit():
            n, action = int(parts[2]), parts[3]
            if n not in accounts():
                return {"ok": False, "error": "沒有這個帳號（可能已經移除了）"}
            if action == "login":
                return self.start_login(n)
            if action == "name":
                set_name(n, str(body.get("name") or "").strip()[:20])
                return {"ok": True}
            if action in ("disable", "enable"):
                set_disabled(n, action == "disable")
                if action == "enable":
                    self.refresh([n])
                return {"ok": True}
            if action == "remove":
                problem = remove_account(n)
                if problem:
                    return {"ok": False, "code": problem}
                self.forget_live(n)
                return {"ok": True}
        return {"ok": False, "error": "不認得的動作"}


def _version() -> str:
    try:
        return (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


# ---------- 網頁服務 ----------

def make_handler(app: App):
    host = f"127.0.0.1:{app.port}"
    origin = f"http://{host}"

    class Handler(BaseHTTPRequestHandler):
        server_version = "AIKit"
        sys_version = ""
        timeout = 30  # 開了連線卻一直不送請求（Chrome 備用的連線）：30 秒就放掉

        def log_message(self, *args):  # 不印每個請求
            pass

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if ctype.startswith("text/html"):
                self.send_header("Content-Security-Policy", CSP)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data: dict, code: int = 200) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _deny(self) -> None:
            page = ("<!DOCTYPE html><meta charset='utf-8'><title>AI 畫圖</title>"
                    "<p style='font:18px sans-serif;margin:40px'>這個視窗已經沒有在用了：請把它關掉，"
                    "再從桌面上的「AI 畫圖」圖示打開。</p>")
            self._send(403, page.encode("utf-8"), "text/html; charset=utf-8")

        def _allowed(self) -> bool:
            """只認 127.0.0.1（擋掉把別的網址指到這台電腦的手法），而且要有打開視窗時給的通行碼"""
            if self.headers.get("Host") != host:
                return False
            jar = SimpleCookie()
            try:
                jar.load(self.headers.get("Cookie") or "")
            except Exception:  # noqa: BLE001
                return False
            got = jar.get("kit")
            return bool(got) and hmac.compare_digest(got.value, app.token)

        def do_GET(self):  # noqa: N802
            url = urlsplit(self.path)
            if url.path == "/" and "t" in parse_qs(url.query):  # 第一次打開：換成 cookie，網址就不用帶著通行碼
                if self.headers.get("Host") == host and hmac.compare_digest(parse_qs(url.query)["t"][0], app.token):
                    self._send(302, b"", "text/plain", {"Location": "/",
                                                       "Set-Cookie": f"kit={app.token}; Path=/; HttpOnly; SameSite=Strict"})
                else:
                    self._deny()
                return
            if not self._allowed():
                self._deny()
                return
            app.last_seen = time.time()
            if url.path == "/api/state":
                self._json(app.snapshot())
                return
            name = "index.html" if url.path == "/" else "icon.ico" if url.path == "/favicon.ico" else (
                url.path.removeprefix("/ui/") if url.path.startswith("/ui/") else "")
            file = (UI / name).resolve() if name else None
            if not file or file.parent != UI.resolve() or not file.is_file() or file.suffix not in TYPES:
                self._send(404, b"not found", "text/plain")
                return
            self._send(200, file.read_bytes(), TYPES[file.suffix])

        do_HEAD = do_GET

        def do_POST(self):  # noqa: N802
            # 要做事的請求：通行碼之外，還要是這個視窗自己發的（Origin），別的網頁發不出這種請求
            if not self._allowed() or self.headers.get("Origin") != origin:
                self._deny()
                return
            app.last_seen = time.time()
            if self.path == "/api/bye":  # 畫面關掉了（sendBeacon）
                app.bye_at = time.time()
                self._json({"ok": True})
                return
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                self._json({"ok": False, "error": "格式不對"}, 400)
                return
            try:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or b"{}") if 0 <= size <= 65536 else None
            except ValueError:
                body = None
            if not isinstance(body, dict):
                self._json({"ok": False, "error": "格式不對"}, 400)
                return
            try:
                self._json(app.handle(urlsplit(self.path).path, body))
            except Exception as e:  # noqa: BLE001  畫面上說出錯了就好，服務不要停
                self._json({"ok": False, "error": f"出錯了（{type(e).__name__}: {e}）"})

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False       # 結束時不等每個連線：Chrome 會先開好幾個空的連線備用，等下去就關不掉
    allow_reuse_address = False  # Windows 的 SO_REUSEADDR 會讓兩個程式搶同一個 port


def make_server(port: int | None) -> tuple[ThreadingHTTPServer, App]:
    token = secrets.token_urlsafe(24)
    for p in ([port] if port else [PORT, 0]):
        try:
            server = _Server(("127.0.0.1", p), BaseHTTPRequestHandler)
        except OSError:
            continue
        app = App(server.server_address[1], token)
        server.RequestHandlerClass = make_handler(app)
        app.server = server
        return server, app
    raise OSError("開不了服務")


# ---------- 視窗 ----------

def _work_area() -> tuple[int, int, int, int] | None:
    """螢幕扣掉工作列的範圍 (左, 上, 寬, 高)"""
    try:
        from ctypes import wintypes
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
            return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
    except Exception:  # noqa: BLE001
        pass
    return None


def open_app_window(url: str) -> subprocess.Popen | None:
    """用視窗自己的 Chrome 身分、App 模式打開。沒有 Chrome 就用預設瀏覽器打開（畫面會說要先裝 Chrome）"""
    try:
        chrome = find_chrome()
    except LoginError:
        webbrowser.open(url)
        return None
    size = ["--window-size=1100,760"]
    area = _work_area()
    if area:
        left, top, width, height = area
        w, h = min(1100, width), min(760, height)
        size = [f"--window-size={w},{h}", f"--window-position={left + (width - w) // 2},{top + (height - h) // 2}"]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return subprocess.Popen(
        [chrome, f"--user-data-dir={APP_PROFILE}", f"--app={url}", *size, "--no-first-run", "--no-default-browser-check",
         "--hide-crash-restore-bubble", "--disable-features=Translate"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)


def find_app_window() -> int | None:
    """找已經開著的「AI 畫圖」視窗（Chrome App 模式的視窗標題就是網頁標題）"""
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
    except (AttributeError, ImportError):
        return None
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            title, cls = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(hwnd, title, 256)
            user32.GetClassNameW(hwnd, cls, 64)
            if title.value == TITLE and cls.value.startswith("Chrome_WidgetWin"):
                found.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found[0] if found else None


def bring_to_front(hwnd: int) -> bool:
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE：縮到工作列的話先還原
    if user32.SetForegroundWindow(hwnd):
        return True
    # Windows 只讓「使用者剛操作的程式」把別的視窗拉到前面：先送一個放開的 Alt 鍵就可以（常見的做法）
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    return bool(user32.SetForegroundWindow(hwnd))


def show_running(no_window: bool) -> int:
    """已經有一個在跑：把它的視窗帶到前面（找不到視窗就再開一個連到它）"""
    info = {}
    for _ in range(25):  # 剛開的那個可能還沒寫好 app.json
        try:
            info = json.loads(APP_INFO.read_text(encoding="utf-8"))
            break
        except (OSError, ValueError):
            time.sleep(0.2)
    url = f"http://127.0.0.1:{info.get('port')}/?t={info.get('token')}" if info else ""
    if no_window:
        print(url or "已經有一個在跑")
        return 0
    hwnd = find_app_window()
    if hwnd:
        bring_to_front(hwnd)
    elif url:
        open_app_window(url)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "-h" in args or "--help" in args:
        print(__doc__)
        return 0
    if "--check" in args:
        print("ok")
        return 0
    no_window = "--no-window" in args
    port = int(args[args.index("--port") + 1]) if "--port" in args else None
    HOME.mkdir(parents=True, exist_ok=True)
    with file_lock(APP_LOCK, wait=0) as mine:
        if not mine:
            return show_running(no_window)
        server, app = make_server(port)
        url = f"http://127.0.0.1:{app.port}/?t={app.token}"
        APP_INFO.write_text(json.dumps({"port": app.port, "pid": os.getpid(), "token": app.token}), encoding="utf-8")
        try:
            if no_window:
                print(url, flush=True)
            else:
                app.chrome = open_app_window(url)
            try:
                find_chrome()
                if chrome_policy_block():
                    app.check_pc()
            except LoginError:
                app.check_pc()
            app.refresh()
            threading.Thread(target=app.lifecycle, daemon=True).start()
            server.serve_forever()
        finally:
            server.server_close()
            try:
                if json.loads(APP_INFO.read_text(encoding="utf-8")).get("pid") == os.getpid():
                    APP_INFO.unlink()
            except (OSError, ValueError):
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
