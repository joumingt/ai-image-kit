# /// script
# requires-python = ">=3.10"
# dependencies = ["websocket-client"]
# ///
"""「AI 畫圖」視窗：桌面上的「AI 畫圖」圖示、或 kit.ps1 app 打開的視窗。

怎麼做的：
- 這支是一個只綁 127.0.0.1 的小網頁服務（別台電腦連不到、不會跳防火牆視窗、不用管理員權限），畫面在 tools/ui/。
- 用 Chrome 的 App 模式打開（沒有網址列，看起來像一般的視窗），用它自己的 Chrome 身分
  （%USERPROFILE%\\.ai-image-kit\\app-chrome）：不碰帳號的專用身分（那些留給背景讀登入狀態），也不碰平常的 Chrome。
- 讀剩多少、檢查登入都是跑 kit.py status --json --account N；畫圖、做影片是跑 kit.py draw|video --via 服務 "描述"，
  逐字稿是跑 kit.py transcribe [--via 服務] "錄音檔" "另外的要求"（錄音用 Windows 自己的選檔案視窗選，逐字稿才能存在錄音旁邊）
  （AI_KIT_EVENTS=1：進度一行一個 JSON）。跟 AI 下的指令同一套程式（挑帳號、換帳號、記用完都一樣），也照自動更新試過的版本跑。
  同一個服務的同一個帳號一次只做一件事（runner.py 的帳號鎖），視窗開著時 AI 照樣可以 kit draw，會自己排隊。
- 「自動」：先用第一個服務（跟 kit draw 一樣），每個帳號都沒做出來就換下一個有登入的服務（AGENTS.md 叫 AI 做的事）。
- 視窗裡畫圖和做影片排隊、一次做一件；逐字稿另外排（轉一個長的會議要十分鐘，不要卡住畫圖；
  同一個帳號一次只做一件事由 runner 的帳號鎖管）。做到一半關掉視窗，這支會等它做完才結束（檔案照樣存好）。
- 只會開一個：已經開著時再點圖示，把原本的視窗帶到前面。視窗關掉，這支也跟著結束。
- 別的網頁不能叫這個服務做事：只認 127.0.0.1 這個主機名稱、要有打開視窗時給的通行碼（cookie），
  要做事的請求還要是從這個視窗自己發出來的。
- 畫面照 docs/設計稿/（看 設計稿.html）做；畫面有改，先改設計稿（docs/設計稿/README.md），樣式規範在 docs/art-style.md。

  uv run tools/app.py                       打開視窗（kit.ps1 app、桌面圖示都是這個）
  uv run tools/app.py --no-window [--port N] 只開服務、印出網址，不開視窗（開發、測試用）
  uv run tools/app.py --check               只確認跑得起來（kit.ps1 setup 用，順便把要用的套件先下載好）
"""
import base64
import binascii
import ctypes
import hmac
import html
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import i18n  # noqa: E402
import status  # noqa: E402
import transcript  # noqa: E402
import updater  # noqa: E402
from accounts import (MAX_ACCOUNTS, account_groups, accounts, disabled, enabled_accounts, in_use,  # noqa: E402
                      known_no_login, last_login, load_state, name_of, next_free, remaining, remove_account,
                      set_disabled, set_name, spent_until)
from chrome_login import LoginError, chrome_policy_block, find_chrome, open_window  # noqa: E402
from kitrun import NO_WINDOW, run_kit, stop_tree, stream_kit  # noqa: E402
from locks import file_lock  # noqa: E402
from prompting import MAX_PROMPT, SHAPES, shape_prompt  # noqa: E402
from i18n import t as T, when_mark  # noqa: E402
from services import SERVICES, get  # noqa: E402

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
UI = TOOLS / "ui"
IMG = ROOT / "img"                       # 畫好的圖、影片（runner.IMG）
HOME = updater.DATA                      # %USERPROFILE%\.ai-image-kit（測試時用 AI_KIT_HOME 換掉）
APP_PROFILE = HOME / "app-chrome"        # 視窗自己的 Chrome 身分
APP_INFO = HOME / "app.json"             # 開著的那一個：port、通行碼（第二次點圖示時用）
APP_LOCK = HOME / "app.lock"             # 拿得到這個鎖＝現在沒有別的視窗程式在跑
PORT = 47820                             # 先試這個 port（被占用就隨便挑一個空的）
REFRESH_AFTER = 10 * 60                  # 打開視窗時，超過 10 分鐘沒讀的帳號重新讀一次
REFRESH_EVERY = 30 * 60                  # 視窗一直開著：每 30 分鐘再看一次
IDLE_EXIT = 180                          # 3 分鐘沒有收到畫面的消息（視窗不在了）就結束
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".webp": "image/webp", ".png": "image/png", ".ico": "image/x-icon", ".svg": "image/svg+xml",
         ".json": "application/json; charset=utf-8"}
CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self'; style-src 'self'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
MEDIA = {".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
         ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime"}
VIDEO = {".mp4", ".m4v", ".webm", ".mov"}
WORKS = 8                                # 「最近的作品」最多幾個
JOB_KINDS = ("draw", "video", "transcribe")  # 畫面上的字在 tools/ui/i18n 的 job.<kind>.*
TRANSCRIPTS = 8          # 「最近的逐字稿」最多幾個
PREVIEW = 200_000        # 轉好的逐字稿畫面上最多放幾個字（複製、打開都是整份）
MAX_COUNT = 4  # 視窗裡一次最多畫幾張（kit draw --count 最多 10，視窗只給 1～4）


# ---------- 跑 kit 指令 ----------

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

def display(account: int, state: dict | None = None) -> str:
    """「帳號 2（公司的）」（照視窗的語言；kit 印的是 accounts.display）"""
    name = name_of(account, state)
    return T("acct.n_named", n=account, name=name) if name else T("acct.n", n=account)


def joined(items) -> str:
    return T("common.sep").join(items)


def length_words(sec: float) -> str:
    """「3 小時 11 分」「25 分鐘」（跟 transcript.length_text 一樣，照視窗的語言）"""
    m = max(1, int(round(sec / 60)))
    return T("tr.len_hm", h=m // 60, m=m % 60) if m >= 60 else T("tr.len_m", m=m)


def took(job) -> int:
    """做了幾秒（畫面照語言寫成「用了 1 分 12 秒」）"""
    return int(max(0, job.ended - job.started)) if job.ended and job.started else 0


def work_file(name) -> Path | None:
    """img 裡的這個圖或影片（只認 img 資料夾裡、副檔名是圖或影片的檔案）"""
    if not isinstance(name, str) or not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    try:
        path = (IMG / name).resolve()
        ok = path.parent == IMG.resolve() and path.suffix.lower() in MEDIA and path.is_file()
    except OSError:
        return None
    return path if ok else None


def work_view(path: Path, mtime: float, now: float) -> dict:
    label, full = when_mark(mtime, "d"), when_mark(mtime, "f")  # 今天 14:20／昨天／12/11（畫面照語言寫）
    ext = path.suffix.lower()
    png = path.with_suffix(".png")
    return {"name": path.name, "url": f"/img/{quote(path.name)}?v={int(mtime)}", "video": ext in VIDEO,
            "label": label, "when": full, "webp": ext == ".webp", "png": png.name if ext == ".webp" and png.exists() else ""}


def recent_works(now: float) -> dict:
    """img 裡最新的作品：all＝圖和影片，video＝只有影片（各最多 WORKS 個）"""
    found = []
    try:
        with os.scandir(IMG) as it:
            for e in it:
                if Path(e.name).suffix.lower() in MEDIA and not e.name.startswith(".") and e.is_file():
                    found.append((e.stat().st_mtime, e.name))
    except OSError:
        return {"all": [], "video": []}
    names = {name.lower() for _, name in found}
    found = [(mtime, name) for mtime, name in found  # 從 .webp 轉出來的 .png 是同一張圖：不要出現兩次
             if not (name.lower().endswith(".png") and name.lower()[:-4] + ".webp" in names)]
    found.sort(reverse=True)
    items = [work_view(IMG / name, mtime, now) for mtime, name in found[:200]]
    return {"all": items[:WORKS], "video": [w for w in items if w["video"]][:WORKS]}


def recent_transcripts() -> list[dict]:
    """「最近的逐字稿」：kit 記下的（transcript.remember），檔案還在的最新幾個"""
    out = []
    for item in transcript.load_history():
        path = Path(item["path"])
        try:
            if not path.is_file():
                continue
        except OSError:
            continue
        out.append({"path": str(path), "name": path.name, "folder": str(path.parent), "at": item.get("at") or 0,
                    "chars": item.get("chars") or 0, "parts": item.get("parts") or 0,
                    "missing": len(item.get("missing") or []), "pending": item.get("pending") or 0})
        if len(out) >= TRANSCRIPTS:
            break
    return out


def _reset_words(when: str) -> str:
    """「今天 21:08 恢復」「12/17（四）恢復」（when 是 when_mark 的記號）"""
    return T("svc.reset", when=when) if when else ""


def left_words(left: int) -> str:
    """剩多少的白話（跟 kit status 的 status.remaining_words 一樣的分法）"""
    key = "none" if left <= 0 else "little" if left < 15 else "some" if left < 40 else "half" if left < 70 else "lots"
    return T(f"left.{key}")


WINDOW_KEYS = {"每週": "win.week", "每月": "win.month", "5 小時": "win.5h"}  # 服務給的時段名稱（status 的 label）


def window_label(label: str) -> str:
    return T(WINDOW_KEYS[label]) if label in WINDOW_KEYS else label


def describe(info: dict, primary: bool, spent_at: float, now: float) -> dict:
    """一個服務在卡片上的樣子：word（白話）、tone（g 綠／y 黃／r 紅／n 灰）、bar（條的長度 %，None＝不畫）、
    foot（下面的小字）、plan、when（什麼時候恢復）、relogin（要不要給「登入」按鈕）、spent（用完了）。
    剩多少的字和 kit status 一樣（status.remaining_words）。"""
    st = info.get("status")
    out = {"word": "", "tone": "n", "bar": None, "foot": "", "plan": "", "when": "", "relogin": False, "spent": False}
    if st == "ok":
        plan = (info.get("plan") or "").removesuffix("方案").strip()
        out["plan"] = T("plan.free") if plan == "免費" else plan
        if info.get("unlimited"):
            return {**out, "word": T("svc.unlimited"), "tone": "g", "bar": 100}
        wins = [w for w in info.get("windows") or [] if w.get("remaining") is not None]
        if not wins:
            return {**out, "word": T("svc.unknown"), "foot": T("svc.unknown_foot")}
        low = min(wins, key=lambda w: w["remaining"])
        left, when = low["remaining"], when_mark(low.get("resets_at"))
        if spent_at > now and left > 0:  # 畫圖時發現用完了（例如 Gemini 每天能畫幾張，用量上看不到）
            when = when_mark(spent_at)
            left = 0
        if left <= 0:
            return {**out, "word": T("left.none"), "tone": "r", "bar": 0, "when": when, "spent": True,
                    "foot": _reset_words(when) or T("svc.reset_unknown")}
        if len(wins) == 1:
            label = low.get("label") or ""
            foot = (T("svc.window_reset", label=window_label(label), when=when) if when and label in ("每週", "每月")
                    else _reset_words(when))
        else:
            foot = joined(f"{window_label(w['label'])} {w['remaining']}%" for w in wins) + (f" · {when}" if when else "")
        tone = "g" if left >= 40 else "y" if left >= 15 else "r"
        return {**out, "word": left_words(left), "tone": tone, "bar": left, "foot": foot, "when": when}
    if st == "no_login":
        if primary:
            return {**out, "word": T("svc.no_login"), "tone": "r", "relogin": True}
        return {**out, "word": T("svc.no_login"), "foot": T("svc.no_login_foot", name=SERVICES[0].name), "relogin": True}
    if st == "not_ready":  # 說明是 kit 印的中文：其他語言不放
        return {**out, "word": T("svc.not_ready"), "foot": (info.get("detail") or "") if i18n.raw_ok() else ""}
    if st == "unsupported":
        return {**out, "word": T("svc.unsupported")}
    if st == "unknown":
        return {**out, "word": T("svc.unchecked"), "foot": T("svc.unchecked_foot")}
    return {**out, "word": T("svc.unknown"), "foot": T("svc.unknown_foot")}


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


class Job:
    """視窗裡的一次畫圖／做影片：跑 kit.py draw|video，挑帳號、換帳號、記用完都跟 AI 下的指令一樣"""

    def __init__(self, kind: str, prompt: str, shape: str, service: str, count: int = 1, carried: list[str] | None = None,
                 winners: list[tuple[str, int]] | None = None):
        self.kind, self.prompt, self.shape, self.service = kind, prompt, shape, service
        self.sent = shape_prompt(prompt, shape)
        self.count = count                  # 這次要畫幾張（kit draw --count）
        self.carried = list(carried or [])  # 「補畫」時之前已經畫好的（一起顯示、一起算張數）
        self.total = len(self.carried) + count
        # 一次畫好幾張（total > 1）：每一張的樣子 {state: wait／now／ok／failed, account, since, file, why}
        self.pieces: list[dict] = [{"state": "ok", "file": f} for f in self.carried] + [{"state": "wait"} for _ in range(count)]
        self.run_map: list[int] = []        # 這一輪 kit 的第 k 張是 pieces 的第幾個
        self.hands = 1                      # 這一輪幾個帳號同時畫
        self.active: set[int] = set()       # 正在畫的帳號
        self.winners: list[tuple[str, int]] = list(winners or [])  # 畫好的是哪個服務、哪個帳號（補畫時連之前的）
        self.phase = "queued"     # queued（排隊）→ running → done／failed
        self.created, self.started, self.ended = time.time(), 0.0, 0.0
        self.lines: list[str] = []          # runner 的 say（畫面上的 log）
        self.account: int | None = None     # 正在用的帳號
        self.via = ""                       # 正在用的服務
        self.used: set[int] = set()         # 用過的帳號（做完重新讀它們的剩多少）
        self.tried: list[str] = []          # 試過的服務
        self.winner: tuple[str, int] | None = None
        self.files: list[str] = list(self.carried)  # 做好的檔案（img 裡的檔名）
        self.final = ""                     # 最後怎麼了：failed／none／disabled／unsupported／crash
        self.tail: deque[str] = deque(maxlen=80)  # 程式的其他輸出（「詳細訊息」）
        self.quiet = False                  # runner 最後那句給指令列看的話不顯示
        # 逐字稿（#25）：prompt 是另外的要求
        self.audio: Path | None = None      # 錄音
        self.duration: float | None = None  # 錄音有幾秒（讀到的話）
        self.stage = ""                     # split：先看錄音多長、要不要切
        self.parts: list[dict] = []         # 長錄音的每一段 {start, length, state: wait／now／ok／failed, account, via, since, took}
        self.transcript: Path | None = None  # 逐字稿（長錄音轉好第一段就有）
        self.chars = 0                      # 逐字稿幾個字（做完時讀一次）
        self.incomplete = False             # 寫了很多次還沒寫到錄音結束
        self.code: int | None = None        # kit 的結束代碼（0 都好了、2 少了幾段、1 沒有）
        self.stopped = False                # 使用者按了停止
        self.proc: subprocess.Popen | None = None

    @property
    def made(self) -> int:
        """畫好幾張了（算張數，不算檔案：Muse 有時一張會多給別的檔案）"""
        return sum(p["state"] == "ok" for p in self.pieces)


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
        self.jobs: dict[str, Job | None] = {"draw": None, "video": None, "transcribe": None}
        self.job_lock = threading.Lock()         # 畫圖、做影片一次只做一件事（同一個帳號同時送兩件給 Muse 會互相干擾）
        self.tr_lock = threading.Lock()          # 逐字稿另外排（帳號的鎖由 runner 管）
        self.audio: dict | None = None           # 逐字稿分頁選好的錄音 {path, size, duration, probing}
        self.audio_error = ""                    # 選的不是錄音、太大…
        self.picking = False                     # 選檔案的視窗開著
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
        if known_no_login(svc.key, n, state):  # 跟挑帳號用同一個判斷
            cached = {"status": "no_login"}
        live, live_at = self.live.get((n, svc.key), (None, 0))
        if live and live_at >= max(cached.get("checked_at", 0), (login or {}).get("at", 0)):
            return live
        return cached

    def snapshot(self) -> dict:
        state, now = load_state(), time.time()
        found, off = accounts(), disabled(state)
        rows = []
        with self.lock:
            jobs = dict(self.jobs)
        working = {}
        for j in jobs.values():
            if j and j.phase == "running":
                for n in j.active or ({j.account} if j.account else set()):
                    working[n] = T(f"job.{j.kind}.doing")
        for n in found:
            title = display(n, state) if (len(found) > 1 or name_of(n, state)) else T("acct.only")
            name = name_of(n, state)
            row = {"account": n, "title": name if len(found) == 1 and name else title, "name": name,
                   "disabled": n in off, "busy": n in self.busy, "working": working.get(n, ""), "services": []}
            if n not in off:
                for i, svc in enumerate(SERVICES):
                    info = self.info_for(n, svc, state)
                    entry = {"key": svc.key, "name": svc.name, "status": info.get("status"),
                             **describe(info, i == 0, spent_until(svc.key, n, state), now)}
                    if svc.makes_video:
                        entry["video"] = self.video_view(svc, n, info, entry, i == 0, state, now)
                    row["services"].append(entry)
            rows.append(row)
        fresh = [self.freshness(n, state) for n in found if n not in off]
        fresh = [t for t in fresh if t]
        with self.lock:
            flow = self.flow_view(state) if self.flow else None
            refreshing = bool(self.queue or self.busy)
            notices = list(self.notices)
        return {"title": T("app.title"), "lang": i18n.current(), "lang_setting": i18n.setting(), "langs": i18n.LANGS,
                "version": _version(), "accounts": rows, "max": MAX_ACCOUNTS,
                "can_add": next_free() is not None, "refreshing": refreshing,
                "updated": when_mark(min(fresh), "a") if fresh else "", "flow": flow,
                "blocked": self.blocked, "pc_checking": self.pc_checking, "notices": notices,
                "primary": SERVICES[0].name, "now": now,
                "makers": {kind: [{"key": svc.key, "name": svc.name, "long": bool(svc.transcribe_long)} for svc in self.makers(kind)]
                           for kind in JOB_KINDS},
                "usable": {svc.key: self.may_use(svc, state) for svc in SERVICES},
                "hands": {svc.key: len(account_groups(svc.key)[0]) for svc in SERVICES},  # 能同時畫的帳號有幾個
                "max_count": MAX_COUNT,
                "outlook": self.outlook(state, now),
                "jobs": {kind: self.job_view(j, state) if j else None for kind, j in jobs.items()},
                "works": recent_works(now),
                "audio": self.audio_view(), "audio_error": self.audio_error, "picking": self.picking,
                "transcripts": recent_transcripts(), "split_over": transcript.SPLIT_OVER}

    def video_view(self, svc, n: int, info: dict, entry: dict, primary: bool, state: dict, now: float) -> dict:
        """「做影片」分頁的帳號卡片：影片用完的紀錄另外記（服務:video）"""
        until = spent_until(f"{svc.key}:video", n, state)
        if not svc.video_quota_hidden:  # 影片跟畫圖用同一個額度（Muse）：影片用完也是同一條
            return describe(info, primary, max(until, spent_until(svc.key, n, state)), now)
        out = {k: v for k, v in entry.items() if k not in ("key", "name", "status", "video")}
        if info.get("status") != "ok":
            return out
        if until > now:
            return {**out, "foot": T("video.spent", reset=_reset_words(when_mark(until))), "spent": True}
        return {**out, "foot": T("video.unknown"), "spent": False}

    # ----- 畫圖、做影片 -----

    @staticmethod
    def makers(kind: str) -> list:
        if kind == "transcribe":  # 照 kit transcribe 試的順序（Gemini 先）
            return sorted((svc for svc in SERVICES if svc.makes_transcript), key=lambda svc: svc.transcribe_rank)
        return [svc for svc in SERVICES if kind == "draw" or svc.makes_video]

    def may_use(self, svc, state: dict | None = None) -> bool:
        """有沒有帳號可能用得了這個服務（有一個沒停用、而且不是確定沒登入的帳號）"""
        state = load_state() if state is None else state
        return any(self.info_for(n, svc, state).get("status") != "no_login" for n in enabled_accounts(state))

    def outlook(self, state: dict, now: float) -> dict:
        """每件事（畫圖、影片）每個服務：是不是「每個帳號都用完了」，最早什麼時候恢復。
        判斷跟 runner 挑帳號一樣（accounts.account_order）：記下的用量是 0，或有用完的紀錄還沒到恢復時間。"""
        out: dict = {}
        found, enabled = accounts(), enabled_accounts(state)
        for kind in JOB_KINDS:
            per = {}
            for svc in self.makers(kind):
                spent_key = f"{svc.key}:video" if kind == "video" else svc.key  # 逐字稿跟畫圖同一份額度
                usage_all = state.get("usage", {}).get(svc.key, {})
                free, resets, spent_any = False, [], False
                for n in enabled:
                    if self.info_for(n, svc, state).get("status") == "no_login":
                        continue
                    usage = usage_all.get(str(n))
                    until = spent_until(spent_key, n, state)
                    if not (until > now or remaining(usage, now) == 0):
                        free = True
                        break
                    spent_any = True
                    times = [until] if until > now else []
                    times += [w["resets_at"] for w in (usage or {}).get("windows", [])
                              if (w.get("resets_at") or 0) > now and (w.get("used") or 0) >= 100]
                    if times:
                        resets.append((max(times), n))
                if spent_any and not free:
                    ts, n = min(resets) if resets else (0, None)
                    per[svc.key] = {"ts": ts, "when": when_mark(ts),
                                    "who": display(n, state) if n and len(found) > 1 else ""}
            out[kind] = per
        return out

    def job_view(self, job: Job, state: dict) -> dict:
        if job.kind == "transcribe":
            return self.transcribe_view(job, state)
        names = {svc.key: svc.name for svc in SERVICES}
        multi = len(accounts()) > 1
        view = {"kind": job.kind, "prompt": job.prompt, "shape": job.shape, "service": job.service, "phase": job.phase,
                "started": job.started or job.created, "lines": list(job.lines), "files": [], "took": "", "winner": "",
                "total": job.total, "count": job.count, "hands": job.hands, "made": job.made}
        if job.phase == "queued":
            other = next((j for j in self.jobs.values()  # 畫圖、做影片一起排隊（逐字稿另外排）
                          if j and j is not job and j.kind != "transcribe" and j.phase == "running"), None)
            view["behind"] = other.kind if other else ""  # 畫面寫成「排隊中：等畫圖做完就開始」
        view["took"] = took(job)
        view["winner"] = self.winner_text(job, state, names, multi)
        now = time.time()
        if job.total > 1:
            pieces = []
            for i, p in enumerate(job.pieces):
                item = {"index": i + 1, "state": p["state"], "since": p.get("since", 0), "why": p.get("why", ""),
                        "who": display(p["account"], state) if p.get("account") and multi else "", "file": None}
                path = IMG / p["file"] if p.get("file") else None
                if path and path.exists():
                    item["file"] = work_view(path, path.stat().st_mtime, now)
                pieces.append(item)
            view["pieces"] = pieces
            view["missing"] = [{"index": p["index"], "why": p["why"]} for p in pieces if p["state"] == "failed"]
        for name in job.files:
            path = IMG / name
            try:
                view["files"].append(work_view(path, path.stat().st_mtime, now))
            except OSError:
                pass
        if job.phase == "failed":
            title, text = self.fail_words(job)
            alt = next((svc for svc in self.makers(job.kind) if svc.key not in job.tried and self.may_use(svc, state)), None)
            view.update(title=title, text=text, detail="\n".join(job.tail),
                        alt={"key": alt.key, "name": alt.name} if alt and job.final in ("failed", "none") else None)
        return view

    @staticmethod
    def winner_text(job, state: dict, names: dict, multi: bool) -> str:
        """「帳號 1（公司的）、帳號 2 的 Muse」"""
        parts = []
        for via in dict.fromkeys(v for v, _ in job.winners):
            who = joined(display(n, state) for n in sorted({n for v, n in job.winners if v == via}))
            parts.append(T("job.winner", who=who, via=names.get(via, via)) if multi else names.get(via, via))
        return joined(parts)

    @staticmethod
    def fail_words(job) -> tuple[str, str]:
        """沒做出來的標題、說明"""
        if job.final == "none":
            return T("job.none"), T("job.none_text")
        if job.final == "disabled":
            return T("job.disabled"), T("job.disabled_text")
        if job.final not in ("failed", "unsupported"):
            last = next((t for t in reversed(job.tail) if t.strip()), "") or T("job.crash_none")
            return T("job.crash"), T("job.crash_text", last=last[:200])
        return T(f"job.{job.kind}.fail"), T(f"job.{job.kind}.fail_text")

    def start_job(self, kind: str, body: dict) -> dict:
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return {"ok": False, "error": T(f"{kind}.need")}
        if len(prompt) > MAX_PROMPT:
            return {"ok": False, "error": T("err.too_long", n=MAX_PROMPT)}
        shape = str(body.get("shape") or "16:9")
        if shape not in SHAPES or (kind == "video" and shape == "1:1"):
            shape = "16:9"
        service = str(body.get("service") or "auto")
        if service != "auto" and service not in [svc.key for svc in self.makers(kind)]:
            return {"ok": False, "error": T("err.bad_service")}
        try:
            count = min(max(int(body.get("count") or 1), 1), MAX_COUNT) if kind == "draw" else 1
        except (TypeError, ValueError):
            count = 1
        with self.lock:
            current = self.jobs.get(kind)
            if current and current.phase in ("queued", "running"):
                return {"ok": False, "error": T("err.busy")}
            # 「補畫 N 張」：之前畫好的留著，跟補畫好的一起顯示
            add = bool(body.get("add") and current and current.prompt == prompt)
            job = self.jobs[kind] = Job(kind, prompt, shape, service, count, current.files if add else [],
                                        current.winners if add else [])
        threading.Thread(target=self._run_job, args=(job,), daemon=True).start()
        return {"ok": True}

    def _run_job(self, job: Job) -> None:
        with self.job_lock:
            job.phase, job.started = "running", time.time()
            try:
                order = [get(job.service)] if job.service != "auto" else self.makers(job.kind)
                for i, svc in enumerate(order):
                    need = job.total - job.made
                    if need <= 0:
                        break
                    if i:
                        if job.final == "disabled" or not self.may_use(svc):
                            break
                        which = "switch_some" if job.made > len(job.carried) else "switch_none"  # 有畫好幾張：剩下的改用下一個服務
                        job.lines.append(T(f"job.{which}.{job.kind}", prev=order[i - 1].name, n=need, next=svc.name))
                    self._run_kit_job(job, svc.key, need)
            except Exception as e:  # noqa: BLE001  畫面上說出錯了就好
                job.final = "crash"
                job.tail.append(f"{type(e).__name__}: {e}")
            finally:
                job.account = None
                job.active.clear()
                for p in job.pieces:  # 沒畫好的（包括還在等的）都算沒畫出來
                    if p["state"] != "ok":
                        p["state"] = "failed"
                job.ended = time.time()
                job.phase = "done" if job.files else "failed"
        if job.used:  # 用過的帳號剩多少變了：重新讀一次
            self.refresh(sorted(job.used), force=True)

    def _run_kit_job(self, job: Job, via: str, need: int = 1) -> None:
        """用這個服務跑一次 kit.py draw|video（need 張：kit draw --count），邊跑邊收進度"""
        job.tried.append(via)
        job.final, job.quiet = "", False
        job.run_map = [i for i, p in enumerate(job.pieces) if p["state"] != "ok"][:need]
        for i in job.run_map:
            job.pieces[i] = {"state": "wait"}
        job.hands = max(1, min(need, len(account_groups(via, via if job.kind == "draw" else f"{via}:video")[0])))
        done = False

        def on_event(event: dict) -> None:
            nonlocal done
            with self.lock:
                self._event(job, event)
            done = done or "done" in event

        count = ["--count", str(need)] if need > 1 else []
        code = stream_kit([job.kind, "--via", via, *count, job.sent], on_event, job.tail.append)
        if (code is None or not done) and not job.final:
            job.final = "crash"

    def _say(self, job: Job, said, skip=("畫好了：", "影片做好了：")) -> None:
        """kit 印的進度（中文）：繁體中文直接放進進度；其他語言放進「詳細訊息」，進度用 step 事件組成那個語言的句子"""
        raw = i18n.raw_ok()
        for part in str(said).split("\n"):
            text = part.strip()
            if not text or text in skip or (Path(text).is_absolute() and Path(text).exists()):
                continue
            (job.lines if raw else job.tail).append(text[:300])
        del job.lines[:-60]

    @staticmethod
    def _log_step(job: Job, kind: str, n, via: str, item=None, why: str = "") -> None:
        """其他語言的進度：「帳號 1 · Muse：畫圖中…」這類句子（繁體中文用 kit 印的字，不用這個）"""
        if i18n.raw_ok():
            return
        state = load_state()
        who = display(n, state) if isinstance(n, int) else ""
        name = next((svc.name for svc in SERVICES if svc.key == via), via)
        no = T("batch.no", i=item) if isinstance(item, int) and job.kind != "transcribe" and job.total > 1 else ""
        if kind == "start":
            doing = T(f"job.{job.kind}.doing")
            job.lines.append(T("log.item_start", no=no, who=who, via=name, doing=doing) if no
                             else T("log.start", who=who, via=name, doing=doing))
        elif kind == "ok":
            job.lines.append(T("log.item_ok", no=no, who=who, via=name) if no else T("log.ok", who=who, via=name))
        elif kind in ("fail", "limit", "skip") and who:
            job.lines.append(T(f"log.{kind}", who=who, via=name))
        elif kind == "gave_up" and no:
            job.lines.append(T("log.gave_up", no=no))
        elif kind == "failed":
            job.lines.append(T("log.failed", via=name))
        del job.lines[:-60]

    def _event(self, job: Job, event: dict) -> None:
        if "say" in event:
            if not job.quiet:
                self._say(job, event["say"])
        elif "step" in event:
            kind, n, via = event.get("step"), event.get("account"), str(event.get("via") or "")
            self._log_step(job, kind, n, via, event.get("item"))
            piece = self._piece(job, event.get("item"))
            if kind == "start" and isinstance(n, int):
                job.account, job.via = n, via
                job.used.add(n)
                job.active.add(n)
                if piece is not None:
                    piece.update(state="now", account=n, since=time.time())
            elif kind in ("skip", "limit", "fail") and isinstance(n, int):
                job.active.discard(n)
                if kind == "skip" and not any(w == n for _, w in job.winners):  # 沒登入、視窗開著…：沒用到額度，做完不用重讀它
                    job.used.discard(n)
                if job.account == n:
                    job.account = None
                if piece is not None:
                    piece.update(state="wait", account=None)
            elif kind == "ok" and isinstance(n, int):
                job.winner = (via, n)
                job.winners.append((via, n))
                job.active.discard(n)
                names = self._add_files(job, event.get("files") or [])
                if piece is not None:
                    piece.update(state="ok", account=n, file=names[0] if names else piece.get("file"))
            elif kind == "gave_up":
                if piece is not None:
                    piece.update(state="failed", account=None, why=str(event.get("why") or ""))
            elif kind in ("failed", "none", "disabled", "unsupported"):
                job.final, job.quiet, job.account = kind, True, None
                job.active.clear()
        elif "notice" in event:
            self.notices.append(str(event["notice"]))
        elif "done" in event:
            names = self._add_files(job, event.get("files") or [])
            # 一張一張畫（沒有 item）時，檔案最後才給：排進這一輪畫好、還沒有檔案的那幾張
            empty = [job.pieces[i] for i in job.run_map if job.pieces[i]["state"] == "ok" and not job.pieces[i].get("file")]
            for piece, name in zip(empty, names):
                piece["file"] = name

    @staticmethod
    def _piece(job: Job, item) -> dict | None:
        """這一輪 kit 的第 item 張（一張一張畫時沒有 item：就是這一輪唯一的那張）"""
        if not job.run_map:
            return None
        k = (item if isinstance(item, int) else 1) - 1
        return job.pieces[job.run_map[k]] if 0 <= k < len(job.run_map) else None

    @staticmethod
    def _add_files(job: Job, files: list) -> list[str]:
        """把 kit 給的檔案（完整路徑）記進 job.files，回傳新加的檔名"""
        added = []
        for item in files:
            path = work_file(Path(str(item)).name)
            if path and path.name not in job.files:
                job.files.append(path.name)
                added.append(path.name)
        return added

    def clear_job(self, kind: str) -> dict:
        with self.lock:
            job = self.jobs.get(kind)
            if job and job.phase in ("queued", "running"):
                return {"ok": False, "error": T("err.still")}
            self.jobs[kind] = None
        return {"ok": True}

    # ----- 逐字稿（#25） -----

    def audio_view(self) -> dict | None:
        a = self.audio
        if not a:
            return None
        path = Path(a["path"])
        return {"path": str(path), "name": path.name, "folder": str(path.parent), "size": a["size"],
                "duration": a.get("duration"), "probing": a.get("probing", False)}

    def pick_audio(self) -> dict:
        """「選錄音檔…」：開 Windows 自己的選檔案視窗（在背景開，畫面照常問狀態；已經開著就帶到前面）"""
        with self.lock:
            if self.picking:
                front_own_dialog(wait=2)
                return {"ok": True}
            self.picking = True
        start = Path(self.audio["path"]).parent if self.audio else None

        def run():
            try:
                chosen = open_file_dialog(T("dialog.audio"), start)
            finally:
                self.picking = False
            if chosen:
                self.set_audio(Path(chosen))
        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    def set_audio(self, path: Path) -> None:
        """選好錄音：檢查是不是錄音、大小（跟 kit transcribe 一樣），再在背景讀長度"""
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        if path.suffix.lower() not in transcript.AUDIO:
            self.audio_error = T("err.not_audio", name=path.name, kinds=joined(transcript.AUDIO))
            return
        if size <= 0:
            self.audio_error = T("err.empty_audio", name=path.name)
            return
        if size > transcript.MAX_SIZE:
            self.audio_error = T("err.too_big", name=path.name, mb=f"{size / 1e6:.0f}", max=transcript.MAX_SIZE // 1024 // 1024)
            return
        info = {"path": str(path), "size": size, "duration": None, "probing": True}
        with self.lock:
            self.audio, self.audio_error = info, ""

        def probe():
            info["duration"] = transcript.probe_duration(path)
            info["probing"] = False
        threading.Thread(target=probe, daemon=True).start()

    def start_transcribe(self, body: dict) -> dict:
        note = " ".join(str(body.get("note") or "").split())
        if len(note) > MAX_PROMPT:
            return {"ok": False, "error": T("err.note_too_long", n=MAX_PROMPT)}
        service = str(body.get("service") or "auto")
        if service != "auto" and service not in [svc.key for svc in self.makers("transcribe")]:
            return {"ok": False, "error": T("err.bad_service")}
        with self.lock:
            current = self.jobs.get("transcribe")
            if current and current.phase in ("queued", "running"):
                return {"ok": False, "error": T("err.busy_tr")}
            if body.get("again") and current and current.audio:  # 再試一次、再轉一次整個錄音、改用另一個服務
                audio, duration, note = current.audio, current.duration, current.prompt
            elif self.audio:
                audio, duration = Path(self.audio["path"]), self.audio.get("duration")
            else:
                return {"ok": False, "error": T("tr.need")}
            if not audio.is_file():
                return {"ok": False, "error": T("err.audio_gone", path=audio)}
            job = Job("transcribe", note, "", service)
            job.sent, job.audio, job.duration = note, audio, duration
            self.jobs["transcribe"] = job
            self.audio = None  # 選好的錄音拿去轉了：轉完回到首頁時是空的
        threading.Thread(target=self._run_transcribe, args=(job,), daemon=True).start()
        return {"ok": True}

    def _run_transcribe(self, job: Job) -> None:
        with self.tr_lock:
            job.phase, job.started = "running", time.time()
            try:
                via = ["--via", job.service] if job.service != "auto" else []  # 自動：換服務、切錄音交給 kit
                done = False

                def on_event(event: dict) -> None:
                    nonlocal done
                    with self.lock:
                        self._tr_event(job, event)
                    done = done or "done" in event

                def on_start(proc) -> None:
                    job.proc = proc
                    if job.stopped:  # 還沒開始就按了停止
                        stop_tree(proc)

                code = stream_kit(["transcribe", *via, str(job.audio), *([job.sent] if job.sent else [])],
                                  on_event, job.tail.append, on_start)
                if (code is None or not done) and not job.final and not job.stopped:
                    job.final = "crash"
            except Exception as e:  # noqa: BLE001  畫面上說出錯了就好
                job.final = "crash"
                job.tail.append(f"{type(e).__name__}: {e}")
            finally:
                job.proc, job.account = None, None
                job.active.clear()
                for part in job.parts:
                    if part["state"] != "ok":
                        part["state"] = "failed" if not job.stopped else "wait"
                job.ended = time.time()
                if job.transcript and not job.transcript.is_file():
                    job.transcript = None
                if job.transcript:
                    try:
                        job.chars = len(job.transcript.read_text(encoding="utf-8-sig", errors="replace"))
                    except OSError:
                        pass
                job.phase = "done" if job.transcript else "stopped" if job.stopped else "failed"
        if job.used:
            self.refresh(sorted(job.used), force=True)

    def _tr_event(self, job: Job, event: dict) -> None:
        """kit transcribe 的進度（格式見 kit.py 最上面的說明）"""
        if "say" in event:
            self._say(job, event["say"], skip=("逐字稿好了：",))
        elif "stage" in event:
            job.stage = str(event["stage"])
        elif "parts" in event:
            job.stage = ""
            job.parts = [{"start": float(p.get("start") or 0), "length": float(p.get("length") or 0), "state": "wait"}
                         for p in event["parts"] if isinstance(p, dict)]
            if event.get("duration"):
                job.duration = float(event["duration"])
            if not i18n.raw_ok() and job.parts:
                end = job.parts[-1]["start"] + job.parts[-1]["length"]
                job.lines.append(T("log.parts", len=length_words(job.duration or end), n=len(job.parts)))
        elif "part_done" in event:
            k = event.get("part_done")
            if isinstance(k, int) and 0 < k <= len(job.parts):
                part = job.parts[k - 1]
                part["state"] = "ok" if event.get("ok") else "failed"
                if part.get("since"):
                    part["took"] = time.time() - part["since"]
        elif "saved" in event:
            job.transcript = Path(str(event["saved"]))
        elif "step" in event:
            kind, n, via = event.get("step"), event.get("account"), str(event.get("via") or "")
            item = event.get("item")
            part = job.parts[item - 1] if isinstance(item, int) and 0 < item <= len(job.parts) else None
            if part is not None and kind == "start" and not part.get("since") and not i18n.raw_ok():
                job.lines.append(T("log.part", i=item, total=len(job.parts), start=transcript.hms(part["start"]),
                                   end=transcript.hms(part["start"] + part["length"])))
            self._log_step(job, kind, n, via)
            if kind == "start" and isinstance(n, int):
                job.stage, job.final = "", ""
                job.account, job.via = n, via
                job.used.add(n)
                job.active = {n}
                if via not in job.tried:
                    job.tried.append(via)
                if part is not None:
                    part.update(state="now", account=n, via=via, since=part.get("since") or time.time())
            elif kind in ("skip", "limit", "fail") and isinstance(n, int):
                job.active.discard(n)
                if kind == "skip":
                    job.used.discard(n)
                job.account = None
                if part is not None:
                    part.update(state="now", account=None)  # 換下一個帳號接著轉這一段
            elif kind == "ok" and isinstance(n, int):
                job.winner = (via, n)
                job.winners.append((via, n))
                job.active.discard(n)
                job.account = None
                if event.get("incomplete"):
                    job.incomplete = True
            elif kind in ("failed", "none", "disabled", "unsupported"):
                job.final, job.account = kind, None
                job.active.clear()
        elif "notice" in event:
            self.notices.append(str(event["notice"]))
        elif "done" in event:
            job.code = event.get("done") if isinstance(event.get("done"), int) else None
            files = [Path(str(f)) for f in event.get("files") or []]
            txt = next((f for f in files if f.suffix.lower() == ".txt"), None)
            if txt:
                job.transcript = txt
            elif job.code == 1 and not job.final:
                job.final = "failed"

    def stop_transcribe(self) -> dict:
        with self.lock:
            job = self.jobs.get("transcribe")
            if not job or job.phase not in ("queued", "running"):
                return {"ok": True}
            job.stopped = True
            proc = job.proc
        if proc:
            stop_tree(proc)
        return {"ok": True}

    def transcribe_view(self, job: Job, state: dict) -> dict:
        names = {svc.key: svc.name for svc in SERVICES}
        multi = len(accounts()) > 1
        who = lambda n: display(n, state) if n and multi else ""  # noqa: E731
        parts = [{"index": i + 1, "start": p["start"], "end": p["start"] + p["length"], "state": p["state"],
                  "since": p.get("since", 0), "took": p.get("took", 0), "who": who(p.get("account")),
                  "via": names.get(p.get("via", ""), "")} for i, p in enumerate(job.parts)]
        view = {"kind": "transcribe", "prompt": job.prompt, "service": job.service, "phase": job.phase, "stage": job.stage,
                "started": job.started or job.created, "lines": list(job.lines), "took": "", "winner": "",
                "audio": {"name": job.audio.name, "folder": str(job.audio.parent), "path": str(job.audio)} if job.audio else None,
                "duration": job.duration, "parts": parts, "total": len(parts), "made": sum(p["state"] == "ok" for p in parts),
                "missing": [p for p in parts if p["state"] == "failed"], "incomplete": job.incomplete, "stopped": job.stopped,
                "now": {"who": who(job.account), "via": names.get(job.via, "")} if job.account else None,
                "gemini": any(v == "gemini" for v, _ in job.winners), "transcript": None}
        view["took"] = took(job)
        view["winner"] = self.winner_text(job, state, names, multi)
        if job.transcript:
            view["transcript"] = {"path": str(job.transcript), "name": job.transcript.name,
                                  "folder": str(job.transcript.parent), "chars": job.chars,
                                  "next_to_audio": bool(job.audio and job.transcript.parent == job.audio.parent)}
        if job.phase == "failed":
            title, text = self.fail_words(job)
            short = bool(job.duration) and job.duration <= transcript.SPLIT_OVER
            alt = next((svc for svc in self.makers("transcribe") if svc.key not in job.tried and self.may_use(svc, state)
                        and (svc.transcribe_long or short)), None) if job.service != "auto" else None
            view.update(title=title, text=text, detail="\n".join(job.tail),
                        alt={"key": alt.key, "name": alt.name} if alt and job.final in ("failed", "none") else None)
        return view

    def transcript_file(self, raw) -> Path | None:
        """畫面要打開、預覽的逐字稿：只認「最近的逐字稿」和這次轉好的那份（.txt）"""
        if not isinstance(raw, str) or not raw:
            return None
        allowed = {i["path"].lower() for i in transcript.load_history()}
        job = self.jobs.get("transcribe")
        if job and job.transcript:
            allowed.add(str(job.transcript).lower())
        path = Path(raw)
        if str(path).lower() not in allowed or path.suffix.lower() != ".txt" or not path.is_file():
            return None
        return path

    def transcript_action(self, action: str, body: dict) -> dict:
        path = self.transcript_file(body.get("path"))
        if not path:
            return {"ok": False, "error": T("err.no_transcript")}
        if action == "read":
            try:
                text = path.read_text(encoding="utf-8-sig", errors="replace")
            except OSError as e:
                return {"ok": False, "error": T("err.read_transcript", why=e.strerror or e)}
            full = bool(body.get("full"))
            return {"ok": True, "text": text if full else text[:PREVIEW], "chars": len(text),
                    "truncated": not full and len(text) > PREVIEW}
        if action == "open":
            before = top_windows()
            os.startfile(str(path))  # 只會是 .txt（transcript_file 檢查過）：用記事本這類預設的程式打開
            front_new_window(before, None)
            return {"ok": True}
        if action == "reveal":
            before = top_windows()
            subprocess.Popen(f'explorer /select,"{path}"')
            front_new_window(before, path.parent)
            return {"ok": True}
        return {"ok": False, "error": T("err.bad_action")}

    # ----- 作品 -----

    def work_action(self, action: str, body: dict) -> dict:
        if action == "folder":
            IMG.mkdir(exist_ok=True)
            before = top_windows()
            os.startfile(str(IMG))  # 打開 img 資料夾
            front_new_window(before, IMG)
            return {"ok": True}
        path = work_file(body.get("name"))
        if not path:
            return {"ok": False, "error": T("err.no_file")}
        if action == "open":
            before = top_windows()
            os.startfile(str(path))  # 只會是 img 裡的圖或影片（work_file 檢查過副檔名）
            front_new_window(before, None)
            return {"ok": True}
        if action == "reveal":
            before = top_windows()
            subprocess.Popen(f'explorer /select,"{path}"')  # 打開 img 並選好這個檔案
            front_new_window(before, IMG)
            return {"ok": True}
        if action == "png":
            return self.save_png(path, body.get("data"))
        return {"ok": False, "error": T("err.bad_action")}

    @staticmethod
    def save_png(path: Path, data) -> dict:
        """畫面把 .webp 畫到 canvas 轉成 PNG 送過來：存成同名的 .png（已經有同名的檔案就不蓋掉）"""
        if path.suffix.lower() != ".webp":
            return {"ok": False, "error": T("err.webp_only")}
        try:
            raw = base64.b64decode(str(data or ""), validate=True)
        except (ValueError, binascii.Error):
            raw = b""
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            return {"ok": False, "error": T("err.png_fail")}
        dest = path.with_suffix(".png")
        if not dest.exists():
            tmp = dest.with_name(dest.name + ".tmp")
            tmp.write_bytes(raw)
            os.replace(tmp, dest)
        return {"ok": True, "png": dest.name}

    def flow_view(self, state: dict) -> dict:
        f = self.flow
        lines = []
        for i, svc in enumerate(SERVICES):
            info = f.results.get(svc.key)
            if not info:
                continue
            d = describe(info, i == 0, 0, time.time())
            if info.get("status") == "ok":
                extra = T("common.sep").join(p for p in (d["plan"], d["word"] if d["bar"] is not None else "") if p)
                said = extra or T("flow.signed_in")
                text = (T("flow.line_reset", name=svc.name, text=said, reset=_reset_words(d["when"])) if d["when"]
                        else T("flow.line", name=svc.name, text=said))
            elif info.get("status") == "no_login":
                said = T("flow.no_login") if i == 0 else T("flow.no_login_ok", first=SERVICES[0].name)
                text = T("flow.line", name=svc.name, text=said)
            else:
                why = info.get("detail") if i18n.raw_ok() else ""
                text = T("flow.line", name=svc.name, text=T("flow.cant_read", why=why) if why else T("flow.cant_read_net"))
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
                return {"ok": False, "error": T("err.max_accounts", n=MAX_ACCOUNTS)}
        elif n not in accounts():
            return {"ok": False, "error": T("err.no_account")}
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
            detail = next(i.get("detail") for i in results.values() if i.get("status") == "not_ready")
            flow.message = detail if i18n.raw_ok() and detail else T("flow.msg_open")
        elif all(s == "no_login" for s in statuses):
            flow.message = T("flow.msg_closed")
        else:
            flow.message = T("flow.msg_net")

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
                    return {"ok": False, "error": T("err.login_open")}
                self.forget_live(flow.account)
        elif action != "cancel":
            return {"ok": False, "error": T("err.bad_action")}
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
            with self.lock:
                working = any(j and j.phase in ("queued", "running") for j in self.jobs.values())
            if working:  # 畫到一半視窗關了：等它做完（檔案照樣存進 img），再結束
                continue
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
        if path == "/api/lang":  # 換語言（記在 settings.json）
            value = str(body.get("lang") or "")
            if value != "auto" and value not in i18n.CODES:
                return {"ok": False, "error": T("err.bad_lang")}
            return {"ok": True, "lang": i18n.choose(value)}
        if path == "/api/notices/clear":
            with self.lock:
                self.notices.clear()
            return {"ok": True}
        if len(parts) == 3 and parts[:2] == ["api", "login"]:
            return self.login_action(parts[2], body)
        if path == "/api/transcribe/pick":
            return self.pick_audio()
        if path == "/api/transcribe/dismiss":
            self.audio_error = ""
            return {"ok": True}
        if len(parts) == 3 and parts[:2] == ["api", "transcripts"]:
            return self.transcript_action(parts[2], body)
        if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[2] in JOB_KINDS:
            if parts[2] == "transcribe" and parts[3] == "start":
                return self.start_transcribe(body)
            if parts[2] == "transcribe" and parts[3] == "stop":
                return self.stop_transcribe()
            if parts[3] == "start":
                return self.start_job(parts[2], body)
            if parts[3] == "clear":
                return self.clear_job(parts[2])
        if len(parts) == 3 and parts[:2] == ["api", "works"]:
            return self.work_action(parts[2], body)
        if len(parts) == 4 and parts[:2] == ["api", "accounts"] and parts[2].isdigit():
            n, action = int(parts[2]), parts[3]
            if n not in accounts():
                return {"ok": False, "error": T("err.no_account")}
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
        return {"ok": False, "error": T("err.bad_action")}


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
            if "Cache-Control" not in (extra or {}):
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
            page = (f"<!DOCTYPE html><meta charset='utf-8'><title>{html.escape(T('app.title'))}</title>"
                    f"<p style='font:18px sans-serif;margin:40px'>{html.escape(T('app.gone_title'))}："
                    f"{html.escape(T('app.gone_text', icon=i18n.TITLES[0]))}</p>")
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
            if url.path.startswith("/img/"):
                self._media(unquote(url.path.removeprefix("/img/")))
                return
            m = re.fullmatch(r"/ui/i18n/([A-Za-z-]+)\.json", url.path)
            if m:  # 語言檔：只給 LANGS 裡有的
                file = i18n.DIR / f"{m[1]}.json"
                if m[1] in i18n.CODES and file.is_file():
                    self._send(200, file.read_bytes(), TYPES[".json"], {"Cache-Control": "no-cache"})
                else:
                    self._send(404, b"not found", "text/plain")
                return
            name = "index.html" if url.path == "/" else "icon.ico" if url.path == "/favicon.ico" else (
                url.path.removeprefix("/ui/") if url.path.startswith("/ui/") else "")
            file = (UI / name).resolve() if name else None
            if not file or file.parent != UI.resolve() or not file.is_file() or file.suffix not in TYPES:
                self._send(404, b"not found", "text/plain")
                return
            body = file.read_bytes()
            if file.name == "index.html":  # 第一眼就是使用者的語言（app.js 讀到語言檔之前）
                words = {"lang": i18n.current(), "title": T("app.title"), "opening": T("app.opening"), "tabs": T("app.tabs")}
                text = body.decode("utf-8")
                for key, value in words.items():
                    text = text.replace("{{" + key + "}}", html.escape(value))
                body = text.encode("utf-8")
            self._send(200, body, TYPES[file.suffix])

        do_HEAD = do_GET

        def _media(self, name: str) -> None:
            """img 裡的圖、影片。網址帶著修改時間（?v=），可以放心快取；影片要支援 Range，才能拉進度條"""
            path = work_file(name)
            if not path:
                self._send(404, b"not found", "text/plain")
                return
            size = path.stat().st_size
            start, end, code = 0, size - 1, 200
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
            if m and (m[1] or m[2]):
                if m[1]:
                    start, end = int(m[1]), min(int(m[2]) if m[2] else size - 1, size - 1)
                else:
                    start = max(0, size - int(m[2]))
                if start > end:
                    self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
                    return
                code = 206
            self.send_response(code)
            self.send_header("Content-Type", MEDIA[path.suffix.lower()])
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Cache-Control", "private, max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                with path.open("rb") as f:
                    f.seek(start)
                    left = end - start + 1
                    while left > 0:
                        chunk = f.read(min(left, 256 * 1024))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except OSError:
                pass  # 畫面不要了（例如影片只先讀開頭）

        def do_POST(self):  # noqa: N802
            # 要做事的請求：通行碼之外，還要是這個視窗自己發的（Origin），別的網頁發不出這種請求
            if not self._allowed() or self.headers.get("Origin") != origin:
                try:  # 先把送來的內容讀掉（最多 1 MB）再回：沒讀完就關掉連線，Windows 會直接斷線，對方看不到 403
                    size = int(self.headers.get("Content-Length") or 0)
                    if 0 < size <= 1 << 20:
                        self.rfile.read(size)
                except (ValueError, OSError):
                    pass
                self.close_connection = True
                self._deny()
                return
            app.last_seen = time.time()
            if self.path == "/api/bye":  # 畫面關掉了（sendBeacon）
                app.bye_at = time.time()
                self._json({"ok": True})
                return
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                self._json({"ok": False, "error": T("err.format")}, 400)
                return
            limit = 64 * 1024 * 1024 if self.path == "/api/works/png" else 65536  # 轉好的 PNG 比較大
            try:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or b"{}") if 0 <= size <= limit else None
            except ValueError:
                body = None
            if not isinstance(body, dict):
                self._json({"ok": False, "error": T("err.format")}, 400)
                return
            try:
                self._json(app.handle(urlsplit(self.path).path, body))
            except Exception as e:  # noqa: BLE001  畫面上說出錯了就好，服務不要停
                self._json({"ok": False, "error": T("err.crash", e=f"{type(e).__name__}: {e}")})

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False       # 結束時不等每個連線：Chrome 會先開好幾個空的連線備用，等下去就關不掉
    allow_reuse_address = False  # Windows 的 SO_REUSEADDR 會讓兩個程式搶同一個 port

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # 畫面自己斷線（關掉、換頁）不用記
            super().handle_error(request, client_address)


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
            if title.value in i18n.TITLES and cls.value.startswith("Chrome_WidgetWin"):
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


def top_windows() -> dict[int, tuple[str, str]]:
    """看得到的最上層視窗：{hwnd: (類別, 標題)}（不算沒有標題的、工具列那種小視窗、附屬在別的視窗下的）"""
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
    except (AttributeError, ImportError):
        return {}
    found: dict[int, tuple[str, str]] = {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4) and not user32.GetWindowLongW(hwnd, -20) & 0x80:
            title, cls = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(hwnd, title, 256)
            user32.GetClassNameW(hwnd, cls, 64)
            if title.value and title.value not in i18n.TITLES:
                found[hwnd] = (cls.value, title.value)
        return True

    user32.EnumWindows(each, 0)
    return found


def front_new_window(before: dict[int, tuple[str, str]], folder: Path | None, wait: float = 8) -> None:
    """按「打開資料夾」「打開」之後，檔案總管、看圖程式的視窗會開在「AI 畫圖」後面（Windows 只讓使用者正在用的程式
    把視窗放到最前面），使用者以為沒反應。在背景等那個新視窗出來（最多 wait 秒），把它帶到前面。
    folder：打開的是資料夾時，先找檔案總管的視窗；檔案總管沿用已經開著的那個 img 視窗時，就把那個帶到前面。"""
    if not before and not folder:
        return

    def run():
        deadline = time.time() + wait
        now: dict[int, tuple[str, str]] = {}
        while time.time() < deadline:
            now = top_windows()
            new = [h for h in now if h not in before]
            if folder:
                new = [h for h in new if now[h][0] == "CabinetWClass"] or new
            if new:
                bring_to_front(new[-1])
                return
            time.sleep(0.15)
        if folder:
            same = [h for h, (cls, title) in now.items() if cls == "CabinetWClass" and title in (folder.name, str(folder))]
            if same:
                bring_to_front(same[0])

    threading.Thread(target=run, daemon=True).start()


def open_file_dialog(title: str, start: Path | None = None) -> str | None:
    """Windows 自己的「開啟舊檔」視窗（GetOpenFileNameW），只列錄音檔。回傳選的完整路徑；按取消回 None。
    在背景的執行緒呼叫：它會等使用者選完才回來。開出來的視窗會在「AI 畫圖」後面，所以另外找到它、帶到前面。"""
    try:
        from ctypes import wintypes
        comdlg = ctypes.windll.comdlg32
    except (AttributeError, ImportError, OSError):
        return None

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND), ("hInstance", wintypes.HINSTANCE),
                    ("lpstrFilter", wintypes.LPCWSTR), ("lpstrCustomFilter", wintypes.LPWSTR),
                    ("nMaxCustFilter", wintypes.DWORD), ("nFilterIndex", wintypes.DWORD), ("lpstrFile", wintypes.LPWSTR),
                    ("nMaxFile", wintypes.DWORD), ("lpstrFileTitle", wintypes.LPWSTR), ("nMaxFileTitle", wintypes.DWORD),
                    ("lpstrInitialDir", wintypes.LPCWSTR), ("lpstrTitle", wintypes.LPCWSTR), ("Flags", wintypes.DWORD),
                    ("nFileOffset", wintypes.WORD), ("nFileExtension", wintypes.WORD), ("lpstrDefExt", wintypes.LPCWSTR),
                    ("lCustData", wintypes.LPARAM), ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", wintypes.LPCWSTR),
                    ("pvReserved", ctypes.c_void_p), ("dwReserved", wintypes.DWORD), ("FlagsEx", wintypes.DWORD)]

    kinds = ";".join(f"*{ext}" for ext in transcript.AUDIO)
    filters = ctypes.create_unicode_buffer(f"{T('dialog.audio_files', kinds=kinds.replace(';', T('common.sep')))}\0{kinds}\0"
                                           f"{T('dialog.all_files')}\0*.*\0\0")
    buf = ctypes.create_unicode_buffer(4096)
    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.lpstrFilter = ctypes.cast(filters, wintypes.LPCWSTR)
    ofn.nFilterIndex = 1
    ofn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
    ofn.nMaxFile = len(buf)
    ofn.lpstrTitle = title
    if start and start.is_dir():
        ofn.lpstrInitialDir = str(start)
    # OFN_EXPLORER、FILEMUSTEXIST、PATHMUSTEXIST、HIDEREADONLY、NOCHANGEDIR（不要改到這支程式的目前資料夾）
    ofn.Flags = 0x80000 | 0x1000 | 0x800 | 0x4 | 0x8
    try:
        ctypes.windll.ole32.CoInitializeEx(None, 2)  # 選檔案的視窗要 COM（單一執行緒）
    except OSError:
        pass
    front_own_dialog()
    return buf.value if comdlg.GetOpenFileNameW(ctypes.byref(ofn)) and buf.value else None


def front_own_dialog(wait: float = 8) -> None:
    """在背景等這支程式自己開的對話框（選檔案的視窗）出來，把它帶到最前面"""
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
    except (AttributeError, ImportError):
        return
    me = os.getpid()

    def find() -> int | None:
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _):
            pid, cls = wintypes.DWORD(), ctypes.create_unicode_buffer(64)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            user32.GetClassNameW(hwnd, cls, 64)
            if pid.value == me and cls.value == "#32770" and user32.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True
        user32.EnumWindows(each, 0)
        return found[0] if found else None

    def run():
        deadline = time.time() + wait
        while time.time() < deadline:
            hwnd = find()
            if hwnd:
                bring_to_front(hwnd)
                return
            time.sleep(0.15)
    threading.Thread(target=run, daemon=True).start()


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
