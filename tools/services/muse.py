"""Muse（透過開源的 muse-cli，非 Muse 官方）。

muse-cli 一定要從檔案讀 cookie，所以每次開一個暫存資料夾給它用，跑完整個刪掉：cookie 不會留在硬碟上。
"""
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
from pathlib import Path

from accounts import login_hint, looks_like_limit
from chrome_login import LoginError, NoLogin, probe_page, read_cookies

from .base import Check, NotLoggedIn, NotReady, Result, Service, move_into

# 剩餘額度：muse-cli 沒有這個功能。Muse 網頁「設定 → 訂閱」(/subscriptions) 會顯示「已使用 N%」，
# 資料是網頁用 Next.js server action（POST，帶 Next-Action header）拿的，回應裡有 percentUsed、resetsAt、tierId。
# action 的代號每次 Muse 改版都會變，所以不寫死：打開那一頁，認出內容裡有 percentUsed 的那筆回應。
# 等不到那筆回應時，改讀頁面上的字（「已使用 49%」「每週上限會於 12月17日重設」）。
USAGE_URL = "https://muse.ai/subscriptions"
VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v")


def _plan_name(tier: str | None, text: str) -> str:
    if (tier and "free" in tier.lower()) or "免費方案" in text or re.search(r"free plan", text, re.I):
        return "免費方案"
    if tier:
        return tier.removeprefix("hatch_").replace("_", " ").title() + " 方案"
    return ""


def _window_label(text: str) -> str:
    if re.search(r"每週|weekly", text, re.I):
        return "每週"
    if re.search(r"每月|monthly", text, re.I):
        return "每月"
    return "目前"


def _reset_from_text(text: str) -> int | None:
    """「每週上限會於 12月17日重設」→ 那天 0 點（只在讀不到回應時用）"""
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*重設", text)
    if not m:
        return None
    today = datetime.date.today()
    day = datetime.date(today.year, int(m.group(1)), int(m.group(2)))
    if day < today:
        day = day.replace(year=today.year + 1)
    return int(datetime.datetime.combine(day, datetime.time()).timestamp())


def parse_usage(body: str | None, text: str) -> dict:
    tier = re.search(r'"tierId":\s*"([^"]+)"', body or "")
    tier = tier.group(1) if tier else None
    plan, label = _plan_name(tier, text), _window_label(text)
    if body and re.search(r'"state":\s*"UNLIMITED"', body):
        return {"plan": plan, "windows": [], "unlimited": True}
    used = re.search(r'"percentUsed":\s*([0-9.]+)', body or "")
    if used:
        resets = re.search(r'"resetsAt":\s*([0-9]{9,})', body)
        return {"plan": plan, "windows": [{"label": label, "used": round(float(used.group(1))),
                                           "resets_at": int(resets.group(1)) if resets else None}]}
    used = re.search(r"已使用\s*(\d+)\s*%", text) or re.search(r"(\d+)\s*%\s*used", text, re.I)
    if used:
        return {"plan": plan, "windows": [{"label": label, "used": int(used.group(1)), "resets_at": _reset_from_text(text)}]}
    raise RuntimeError("Muse 的訂閱頁面上找不到用量")


# 自動更新試用新版時，改用 uv 暫時下載的那一版（還沒裝進去），見 use_command
_override: dict | None = None


@contextlib.contextmanager
def use_command(cmd: list[str], timeout: float):
    """這段期間 run_muse 改跑 cmd（例如 uv tool run --from muse-cli==新版 muse-cli），每次最多跑 timeout 秒"""
    global _override
    _override = {"cmd": cmd, "timeout": timeout}
    try:
        yield
    finally:
        _override = None


def find_muse_cli() -> str:
    found = shutil.which("muse-cli") or str(Path.home() / ".local" / "bin" / "muse-cli.exe")
    if not Path(found).exists():
        raise SystemExit("找不到 muse-cli：請跟 AI 說「幫我設定」（或執行 tools/kit.ps1 setup）")
    return found


def node_id(account: int) -> str:
    """裝置代號每台電腦、每個帳號固定一個，Muse 那邊才不會每次都多一台新裝置（第 1 個帳號沿用原本的算法）"""
    key = f"ai-image-kit:{os.environ.get('COMPUTERNAME', 'pc')}" + ("" if account == 1 else f":{account}")
    return hashlib.sha256(key.encode()).hexdigest()[:16]


@contextlib.contextmanager
def muse_session(account: int = 1):
    """讀一次第 account 個帳號的登入狀態，這段期間用同一份跑好幾個 muse-cli 指令
    （畫圖時「傳訊息」和「讀對話紀錄」只要開一次專用 Chrome）。
    給的是 run(args, capture=False, echo=True) -> (結束代碼, 輸出)：capture 時把輸出收起來一起回傳（echo 時也照樣印出來）"""
    command, timeout = (_override["cmd"], _override["timeout"]) if _override else ([find_muse_cli()], None)
    try:
        cookies = read_cookies("https://muse.ai/", lambda d: d in ("muse.ai", ".muse.ai"), account)
    except LoginError as e:
        raise NotReady(str(e))
    if "hatch_sess" not in cookies:
        raise NotLoggedIn(f"還沒登入（或登入過期了）：{login_hint(account)}")
    home = tempfile.mkdtemp(prefix="muse-")
    try:
        config = Path(home) / ".config" / "muse-cli"
        config.mkdir(parents=True)
        (config / "cookies.txt").write_text("; ".join(f"{k}={v}" for k, v in cookies.items()) + "\n", encoding="utf-8")
        env = {
            **os.environ,
            "USERPROFILE": home,
            "HOME": home,
            "MUSE_NODE_ID": node_id(account),
            "MUSE_NO_UPDATE_CHECK": "1",
            "PYTHONIOENCODING": "utf-8",
        }

        def run(args: list[str], capture: bool = False, echo: bool = True) -> tuple[int, str]:
            if not capture:
                return subprocess.run([*command, *args], env=env, timeout=timeout).returncode, ""
            r = subprocess.run([*command, *args], env=env, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout)
            out = (r.stdout or "") + (r.stderr or "")
            if echo and out.strip():
                print(out.rstrip())
            return r.returncode, out

        yield run
    finally:
        shutil.rmtree(home, ignore_errors=True)


def run_muse(args: list[str], account: int = 1, capture: bool = False, echo: bool = True) -> tuple[int, str]:
    """用第 account 個帳號跑一個 muse-cli 指令；capture 時把輸出收起來一起回傳（echo 時也照樣印出來）"""
    with muse_session(account) as run:
        return run(args, capture, echo)


# 畫好的檔案是不是「這次」要求的（#18）。
# muse-cli 的 send --download 會把傳出去之後、對話裡出現的每個檔案都下載下來。同一個 Muse 帳號同時在別的地方用
# （網頁、手機、別的程式）時，別人要的圖也會一起下載。檔名分不出來：Muse 會自己幫圖取名，
# 這次畫的可能叫 sticker-alarm-clock.webp，別的地方畫的也可能叫 media-generation-….webp。
# 所以畫完再讀一次對話紀錄（history --raw），照對話的前後關係認出哪些檔案是回覆這次的訊息（2026-12 實測的樣子）：
# - 我們傳的那句話（內容一樣的最後一則 message.user）帶著「這一輪」的代號（metadata.root_message_execution_id），
#   Muse 這一輪的回覆（message.assistant）也帶著同一個代號，還有開始（started_at_ms）、寫完（display_text_updated_at_ms）的時間。
# - Muse 還在忙的時候又收到一句話，會把它併進正在做的那一輪一起回（那句話沒有自己的代號，回覆說「先補上剛才的…」）。
# - 圖片是另外一則事件（delta.presentation），沒有帶代號；它出現在同一輪回覆開始到寫完之間。
#   所以：在哪一輪回覆的時間裡出現，就算哪一輪的；都不在的話，算它前面最近一則使用者訊息那一輪的。
# - 一輪只回我們這句話：這一輪的圖都是我們的。一輪回了好幾句話：用圖的說明文字（Muse 寫的，像「白色盤子上一顆紅蘋果」）
#   跟每句話比，最像我們這句的才算（比的是兩個字一組，大家都有的字不算）。分不出來就不算，寧可換下一個帳號再畫。
# 讀不到、認不出我們傳的那句話時，照舊把下載到的全部當成結果（寧可多一張，不要把畫好的圖丟掉）。
# kit 自己的指令不會同時送到同一個帳號（runner.py 的帳號鎖），會遇到這些多半是使用者同時在網頁或手機上用 Muse。
_SANDBOX = re.compile(r"sandbox://[^\s)\]\"'>]+")
_SLACK_MS = 1500  # 回覆的時間前後各多算一點


def _norm(path: str) -> str:
    """同一個檔案可能寫成 sandbox://workspace/… 或 https://…/media/raw/workspace/…：都變成 workspace/…"""
    p = urllib.parse.unquote(path.split("?", 1)[0])
    return re.sub(r"^sandbox://|^.*?/media/raw/", "", p)


def _payload(ev: dict) -> dict:
    p = ev.get("payload")
    return p if isinstance(p, dict) else {}


def _seq(ev: dict) -> int:
    return ev.get("seq") or _payload(ev).get("seq") or 0


def _when(ev: dict) -> int | None:
    return ev.get("occurred_at_ms") or _payload(ev).get("occurred_at_ms")


def _turn(ev: dict) -> str | None:
    md = _payload(ev).get("metadata")
    return md.get("root_message_execution_id") if isinstance(md, dict) else None


def _said(ev: dict) -> str:
    p = _payload(ev)
    return (p.get("content") or p.get("display_text") or ev.get("display_text") or "").strip()


def _event_files(ev: dict) -> set[str]:
    """一則事件帶的檔案（跟 muse-cli 下載時找的地方一樣），_norm 過的路徑"""
    p = _payload(ev)
    found = set()

    def add(item):
        if isinstance(item, str):
            item = {"path": item}
        if not isinstance(item, dict) or item.get("missing"):
            return
        path = item.get("path") or (item.get("variants") or {}).get("original")
        if isinstance(path, str) and (path.startswith("sandbox://") or "/media/raw/" in path):
            found.add(_norm(path))

    data = p.get("data") if isinstance(p.get("data"), dict) else {}
    for val in data.values():
        if isinstance(val, list):
            for item in val:
                add(item)
        elif isinstance(val, dict):
            add(val)
    for src in (ev.get("resources"), p.get("resources")):
        for item in src or []:
            add(item)
    for text in (p.get("fallback_text"), data.get("fallback_text"), p.get("display_text"), p.get("content")):
        if isinstance(text, str):
            for m in _SANDBOX.findall(text):
                add(m)
    return found


def _captions(ev: dict) -> str:
    """圖的說明文字（Muse 寫的）"""
    p = _payload(ev)
    data = p.get("data") if isinstance(p.get("data"), dict) else {}
    texts = [p.get("display_text") or ev.get("display_text") or ""]
    for val in data.values():
        for item in val if isinstance(val, list) else [val]:
            if isinstance(item, dict) and isinstance(item.get("label"), str):
                texts.append(item["label"])
    return " ".join(t for t in texts if isinstance(t, str))


def _pairs(text: str) -> set[str]:
    """兩個字一組（不算空白、標點）：「紅蘋果」→ {紅蘋, 蘋果}"""
    s = re.sub(r"[\W_]+", "", text.lower())
    return {s[i:i + 2] for i in range(len(s) - 1)}


def own_files(events: list, sent: str) -> set[str] | None:
    """對話紀錄（history --raw 的 chat_events）裡，回覆 sent 這句話的檔案（_norm 過的路徑）。
    找不到我們傳的那句話就回傳 None（認不出來）。規則見上面的說明。"""
    evs = sorted((e for e in events if isinstance(e, dict)), key=_seq)
    users = [e for e in evs if e.get("event_name") == "message.user"]
    mine = [u for u in users if _said(u) == sent.strip()]
    if not mine:
        return None
    me = mine[-1]
    replies = [e for e in evs if e.get("event_name") == "message.assistant" and _turn(e)]

    def answered_in(u: dict) -> str | None:
        """這句話是哪一輪回的：自己的代號；沒有的話（併進正在做的那一輪）是它後面第一則回覆的那一輪"""
        return _turn(u) or next((_turn(r) for r in replies if _seq(r) > _seq(u)), None)

    windows = []  # (開始, 寫完, 哪一輪)
    for r in replies:
        p = _payload(r)
        start = (p.get("metadata") or {}).get("started_at_ms") or _when(r)
        end = p.get("display_text_updated_at_ms") or r.get("display_text_updated_at_ms") or start
        if start:
            windows.append((start - _SLACK_MS, max(end or start, start) + _SLACK_MS, _turn(r)))

    def turn_of(e: dict) -> str | None:
        """這則事件（圖）是哪一輪的"""
        if _turn(e):
            return _turn(e)
        t = _when(e)
        inside = [w for w in windows if t and w[0] <= t <= w[1]]
        if inside:
            return max(inside, key=lambda w: w[0])[2]
        before = [u for u in users if _seq(u) < _seq(e)]
        return answered_in(before[-1]) if before else None

    my_turn = answered_in(me)
    if my_turn is None:  # 紀錄的格式變了、沒有代號：算它前面最近一則使用者訊息的
        files = set()
        for e in evs:
            before = [u for u in users if _seq(u) < _seq(e)]
            if _seq(e) > _seq(me) and before and before[-1] is me:
                files |= _event_files(e)
        return files
    together = [u for u in users if u is not me and answered_in(u) == my_turn]  # 跟我們併在同一輪回的話
    shared = set.intersection(*(_pairs(_said(u)) for u in [me, *together])) if together else set()
    files = set()
    for e in evs:
        if _seq(e) <= _seq(me):
            continue
        got = _event_files(e)
        if not got or turn_of(e) != my_turn:
            continue
        if together:
            caption = _pairs(_captions(e))
            score = {id(u): len(caption & (_pairs(_said(u)) - shared)) for u in [me, *together]}
            if score[id(me)] <= max(score[id(u)] for u in together):
                continue
        files |= got
    return files


def _json_in(out: str, want) -> object | None:
    """muse-cli 的輸出裡第一個 want(物件) 為真的 JSON（前後可能有別的字，例如下載進度）"""
    dec = json.JSONDecoder()
    for m in re.finditer(r"[\[{]", out or ""):
        try:
            obj, _ = dec.raw_decode(out, m.start())
        except ValueError:
            continue
        if want(obj):
            return obj
    return None


def _fetched(out: str, folder: Path) -> list[tuple[str | None, Path]]:
    """send --download 這次下載到 folder 的檔案：[(Muse 那邊的路徑, 本機檔案)]。
    讀不懂 muse-cli 的輸出時，改成 folder 裡全部的檔案（路徑不知道：None）。"""
    sent = _json_in(out, lambda o: isinstance(o, dict) and "sent" in o)
    if sent is None:
        return [(None, f) for f in sorted(folder.iterdir()) if f.is_file()]
    got, seen = [], set()
    for row in sent.get("downloads") or []:
        if not isinstance(row, dict) or row.get("error") or not row.get("file"):
            continue
        f = Path(row["file"])
        if f.is_file() and f not in seen:
            seen.add(f)
            got.append((row.get("path"), f))
    return got


def asleep(out: str) -> bool:
    """Muse 那邊的主機在睡（新帳號或很久沒用）：連不上 gateway"""
    low = (out or "").lower()
    return "gateway" in low and ("websocket" in low or "status=-1" in low or "curl error" in low)


class Muse(Service):
    key = "muse"
    name = "Muse"
    login_url = "https://muse.ai/"
    draw_wait = "大約要等一分鐘"
    video_wait = "大約要等 1 到 2 分鐘"
    login_step_first = "在 Muse 分頁登入 muse.ai"
    login_step_more = "在 Muse 分頁登入「另一個」Muse 帳號（沒有第 {n} 個 Muse 帳號就跳過）"

    def wake(self, account: int, say, run=None) -> None:
        """叫醒這個帳號在 Muse 的主機，等它開好（run：已經讀好登入狀態的 muse_session）"""
        say(f"{self.label(account)}：Muse 的主機在睡，叫醒它（大約等半分鐘）…")
        if run:
            run(["wake"], capture=True, echo=False)
        else:
            run_muse(["wake"], account, capture=True, echo=False)
        time.sleep(30)

    def check(self, account: int, say=print) -> Check:
        try:
            code, out = run_muse(["status"], account, capture=True, echo=False)
            if code != 0 and asleep(out):
                self.wake(account, say)
                code, out = run_muse(["status"], account, capture=True, echo=False)
        except NotReady as e:
            return Check("no_login", str(e))
        if code == 0:
            return Check("ok")
        return Check("fail", out.strip().splitlines()[-1] if out.strip() else "讀不到狀態")

    def _ask(self, account: int, text: str, out_dir: Path, wait: int, say) -> tuple[list[Path], str]:
        """傳一句話給 Muse、等它回覆，把它這次做出來的檔案存進 out_dir。回傳 (新檔案, muse-cli 的輸出)。
        先下載到 out_dir 裡的暫存資料夾（.muse-…），認出哪些是回覆這句話的（own_files），只把那些搬進 out_dir；
        別的（同一個帳號在別的地方要的圖）跟暫存資料夾一起刪掉，不會出現在 img（#18）。"""
        tmp = Path(tempfile.mkdtemp(prefix=".muse-", dir=out_dir))
        try:
            with muse_session(account) as run:
                send = ["send", text, "--wait", str(wait), "--download", str(tmp)]
                _, out = run(send, capture=True, echo=not self.quiet)
                got = _fetched(out, tmp)
                if not got and asleep(out):
                    self.wake(account, say, run)
                    _, out = run(send, capture=True, echo=not self.quiet)
                    got = _fetched(out, tmp)
                if got:
                    got = self._only_this_turn(run, text, got)
            return move_into(sorted(f for _, f in got), out_dir), out
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @staticmethod
    def _only_this_turn(run, text: str, got: list[tuple[str | None, Path]]) -> list[tuple[str | None, Path]]:
        """只留回覆 text 這一輪的檔案；讀不到對話紀錄、認不出來時全部留著"""
        try:
            _, hist = run(["history", "--raw", "--limit", "50"], capture=True, echo=False)
        except (subprocess.SubprocessError, OSError):
            return got
        d = _json_in(hist, lambda o: isinstance(o, dict) and "chat_events" in o)
        mine = own_files(d["chat_events"], text) if d and isinstance(d["chat_events"], list) else None
        if mine is None:
            return got
        return [(path, f) for path, f in got if path is None or _norm(path) in mine]

    def draw(self, account: int, prompt: str, out_dir: Path, say) -> Result:
        say(f"{self.label(account)} 畫圖中，{self.draw_wait}…")
        new, out = self._ask(account, f"請生成一張圖片：{prompt}", out_dir, 300, say)
        if new:
            return Result("ok", new)
        if looks_like_limit(out):
            return Result("limit", message=f"{self.label(account)}：看起來額度用完了，換下一個帳號")
        return Result("fail", message=f"{self.label(account)}：沒有收到圖，換下一個帳號試試")

    def video(self, account: int, prompt: str, out_dir: Path, say) -> Result:
        """Muse 的影片：2026-12 實測，免費方案也做得出來（10 秒、1280x720 的 mp4，大約 70 秒），
        一支大約用掉每週額度的 2%，跟畫圖算在同一個每週額度裡。要寫「不是圖片」，不然它可能畫一張圖。"""
        say(f"{self.label(account)} 做影片中，{self.video_wait}…")
        new, out = self._ask(account, f"請生成一段短影片（不是圖片）：{prompt}", out_dir, 600, say)
        videos = [p for p in new if p.suffix.lower() in VIDEO_EXT]
        if videos:
            return Result("ok", videos)
        if new:  # 給的是圖片：留在 img 裡，但不算成功
            return Result("fail", message=f"{self.label(account)}：給的是圖片不是影片（圖片留在 img 裡），換下一個帳號試試")
        if looks_like_limit(out):
            return Result("limit", message=f"{self.label(account)}：看起來額度用完了，換下一個帳號")
        return Result("fail", message=f"{self.label(account)}：沒有收到影片，換下一個帳號試試")

    def usage(self, account: int) -> dict:
        try:
            body, text = probe_page(USAGE_URL, account, lambda b: '"percentUsed"' in b,
                                    need_cookie=("https://muse.ai/", "hatch_sess"))
        except NoLogin:
            raise NotLoggedIn(f"還沒登入（或登入過期了）：{login_hint(account)}")
        except LoginError as e:
            raise NotReady(str(e))
        return parse_usage(body, text)

    def all_failed_text(self) -> str:
        return ("每個 Muse 帳號都沒有給圖：可能是額度都用完了，或 Muse 回了文字（看上面的回覆）。"
                "可以改用 Gemini：uv run tools/gemini.py draw ...")

    def passthrough(self, args: list[str], account: int) -> int:
        """muse-cli 的其他指令，直接把輸出交給使用者"""
        try:
            return run_muse(args, account)[0]
        except NotReady as e:
            raise SystemExit(f"{self.label(account)} 讀不到登入狀態：{e}")
