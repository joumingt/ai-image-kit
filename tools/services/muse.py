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
import threading
import time
import urllib.parse
from pathlib import Path

import transcript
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

# 附檔案（錄音、參考圖）的訊息：muse-cli 的 send 只能傳文字，改用 muse_upload.py（在 muse-cli 的 Python 環境裡跑）
UPLOADER = Path(__file__).resolve().parent.parent / "muse_upload.py"


@contextlib.contextmanager
def use_command(cmd: list[str], timeout: float, uploader: list[str] | None = None):
    """這段期間 run_muse 改跑 cmd（例如 uv tool run --from muse-cli==新版 muse-cli），每次最多跑 timeout 秒。
    uploader：附檔案時改跑的指令（到 muse_upload.py 為止，例如那一版的 python muse_upload.py）"""
    global _override
    _override = {"cmd": cmd, "timeout": timeout, "uploader": uploader}
    try:
        yield
    finally:
        _override = None


def find_muse_cli() -> str:
    found = shutil.which("muse-cli") or str(Path.home() / ".local" / "bin" / "muse-cli.exe")
    if not Path(found).exists():
        raise SystemExit("找不到 muse-cli：請跟 AI 說「幫我設定」（或執行 tools/kit.ps1 setup）")
    return found


def muse_python() -> str:
    """muse-cli 裝在哪個 Python 環境（uv tool install 的那個）：muse_upload.py 要用那裡的 muse-cli"""
    dirs = [os.environ.get("UV_TOOL_DIR"), Path(os.environ.get("APPDATA") or Path.home()) / "uv" / "tools"]
    for d in dirs:
        for py in (("Scripts", "python.exe"), ("bin", "python")):
            if d and Path(d, "muse-cli", *py).is_file():
                return str(Path(d, "muse-cli", *py))
    from updater import find_uv  # 裝在別的地方：問 uv
    uv = find_uv()
    if uv:
        try:
            r = subprocess.run([uv, "tool", "dir"], capture_output=True, text=True, timeout=60)
            for py in (("Scripts", "python.exe"), ("bin", "python")):
                if Path(r.stdout.strip(), "muse-cli", *py).is_file():
                    return str(Path(r.stdout.strip(), "muse-cli", *py))
        except (OSError, subprocess.SubprocessError):
            pass
    raise SystemExit("找不到 muse-cli：請跟 AI 說「幫我設定」（或執行 tools/kit.ps1 setup）")


def uploader_command() -> list[str]:
    """跑 muse_upload.py 的指令。-I：不讓 tools 資料夾裡的檔案蓋掉 muse-cli 要用的套件；-X utf8：中文不亂碼"""
    if _override and _override.get("uploader"):
        return _override["uploader"]
    return [muse_python(), "-I", "-X", "utf8", str(UPLOADER)]


def _stream(cmd: list[str], env: dict, timeout: float | None, on_line) -> tuple[int, str]:
    """跑 cmd，輸出一行一行交給 on_line（上傳、等回覆的進度），最後回傳 (結束代碼, 全部的輸出)"""
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         text=True, encoding="utf-8", errors="replace")
    killed = threading.Event()

    def kill():
        killed.set()
        p.kill()

    timer = threading.Timer(timeout, kill) if timeout else None
    if timer:
        timer.start()
    lines = []
    try:
        for line in p.stdout:
            lines.append(line)
            on_line(line.rstrip("\n"))
        code = p.wait()
    finally:
        if timer:
            timer.cancel()
        if p.poll() is None:
            p.kill()
            p.wait()
        p.stdout.close()
    if killed.is_set():
        raise subprocess.TimeoutExpired(cmd, timeout)
    return code, "".join(lines)


def node_id(account: int) -> str:
    """裝置代號每台電腦、每個帳號固定一個，Muse 那邊才不會每次都多一台新裝置（第 1 個帳號沿用原本的算法）"""
    key = f"ai-image-kit:{os.environ.get('COMPUTERNAME', 'pc')}" + ("" if account == 1 else f":{account}")
    return hashlib.sha256(key.encode()).hexdigest()[:16]


@contextlib.contextmanager
def muse_session(account: int = 1):
    """讀一次第 account 個帳號的登入狀態，這段期間用同一份跑好幾個 muse-cli 指令
    （畫圖時「傳訊息」和「讀對話紀錄」只要開一次專用 Chrome）。
    給的是 run(args, capture=False, echo=True) -> (結束代碼, 輸出)：capture 時把輸出收起來一起回傳（echo 時也照樣印出來）。
    upload=True 時改跑 muse_upload.py（附檔案）；on_line 給的話，輸出一行一行交給它（一定會收起來回傳）"""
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

        def run(args: list[str], capture: bool = False, echo: bool = True, upload: bool = False,
                on_line=None) -> tuple[int, str]:
            cmd = [*(uploader_command() if upload else command), *args]
            if on_line is not None:
                return _stream(cmd, env, timeout, on_line)
            if not capture:
                return subprocess.run(cmd, env=env, timeout=timeout).returncode, ""
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8",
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


_ATTACHED = re.compile(r"^\[[^\[\]]*\]$")


def _said(ev: dict) -> str:
    """使用者說的話。附了檔案的話，Muse 會在後面加上「[Voice note]」「[file:audio/mp4 workspace/…]」這種行：拿掉"""
    p = _payload(ev)
    lines = (p.get("content") or p.get("display_text") or ev.get("display_text") or "").strip().splitlines()
    while lines and _ATTACHED.match(lines[-1].strip()):
        lines.pop()
    return "\n".join(lines).strip()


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
    # 附了錄音的話，Muse 會把聽到的內容接在我們那句話後面（2026-12 實測）：開頭一樣、接著換行也算
    mine = [u for u in users if _said(u) == sent.strip() or _said(u).startswith(sent.strip() + "\n")]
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


# 逐字稿（#23）。2026-12 實測：Muse 的 AI 不是直接聽錄音：附上的錄音被當成「語音訊息」，先在帳號的主機上用很小的
# 辨識模型（faster-whisper-tiny）轉成文字，接在訊息後面才交給 AI。20 秒的錄音 9 秒就回；10 分鐘、3 小時的辨識逾時
# （metadata.transcription_status＝"timeout"），訊息裡只剩「[Voice note]」，AI 一直沒有回（等了 40 分鐘）。
# 所以 Muse 只適合很短的錄音，kit transcribe 先用 Gemini（真的聽錄音，3 小時的第一段 97 秒）。
TRANSCRIBE_WAIT = 1800       # 送出後最多等幾秒（等到它講完就不等了）
TRANSCRIBE_SETTLE = 30       # 回覆以後對話安靜多久算講完（逐字稿可能分好幾則）
TRANSCRIBE_WAIT_TEXT = "Muse 只能轉幾分鐘內的短錄音，大約要等一兩分鐘"
TEXT_EXT = (".txt", ".md", ".markdown", ".srt", ".vtt")
SPEECH_FAILED = ("timeout", "failed", "error", "unavailable")  # 跟 muse_upload.py 一樣：Muse 的語音辨識沒轉出來


def reply_text(res: dict | None, folder: Path) -> str:
    """muse_upload.py send 的結果裡的逐字稿：每一則回覆的內容接起來；Muse 把逐字稿寫成檔案的話，讀那個檔案"""
    if not res:
        return ""
    for row in res.get("downloads") or []:
        if not isinstance(row, dict) or row.get("error") or not row.get("file"):
            continue
        f = Path(row["file"])
        if f.suffix.lower() in TEXT_EXT and f.is_file() and folder.resolve() in f.resolve().parents:
            return f.read_text(encoding="utf-8", errors="replace").strip()
    texts = [r.get("text") or "" for r in res.get("replies") or [] if isinstance(r, dict)]
    return "\n\n".join(t.strip() for t in texts if t.strip())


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

    def _send_files(self, run, text: str, files: list[Path], wait: int, settle: int, say,
                    download: Path | None = None, upload: bool = False) -> tuple[dict | None, str]:
        """附上 files 傳一句話（muse_upload.py send），等 Muse 講完。回傳 (send 印出來的 JSON（讀不懂是 None）, 全部的輸出)。
        upload：小的檔案也先上傳（用完可以從 Muse 主機刪掉）"""
        args = ["send"]
        for f in files:
            args += ["--file", str(f)]
        if upload:
            args.append("--upload")
        args += ["--wait", str(wait), "--settle", str(settle)]
        if download:
            args += ["--download", str(download)]

        def show(line: str):
            if line.startswith("進度："):
                say(f"  {line.removeprefix('進度：')}")
            elif not self.quiet and line.strip() and not line.lstrip().startswith(("{", "}", '"', "[", "]")):
                print(line)

        _, out = run([*args, "--", text], upload=True, on_line=show)
        return _json_in(out, lambda o: isinstance(o, dict) and "sent" in o), out

    def _ask(self, account: int, text: str, out_dir: Path, wait: int, say,
             files: list[Path] | None = None) -> tuple[list[Path], str]:
        """傳一句話給 Muse、等它回覆，把它這次做出來的檔案存進 out_dir。回傳 (新檔案, muse-cli 的輸出)。
        files：一起附上的檔案（參考圖，#24）。
        先下載到 out_dir 裡的暫存資料夾（.muse-…），認出哪些是回覆這句話的（own_files），只把那些搬進 out_dir；
        別的（同一個帳號在別的地方要的圖）跟暫存資料夾一起刪掉，不會出現在 img（#18）。"""
        tmp = Path(tempfile.mkdtemp(prefix=".muse-", dir=out_dir))
        try:
            with muse_session(account) as run:
                def send() -> str:
                    if files:
                        return self._send_files(run, text, files, wait, 15, say, tmp)[1]
                    return run(["send", text, "--wait", str(wait), "--download", str(tmp)],
                               capture=True, echo=not self.quiet)[1]

                out = send()
                got = _fetched(out, tmp)
                if not got and asleep(out):
                    self.wake(account, say, run)
                    out = send()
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

    def draw(self, account: int, prompt: str, out_dir: Path, say, images: list[Path] | None = None) -> Result:
        say(f"{self.label(account)} 畫圖中，{self.draw_wait}…")
        ask = f"請參考附上的圖片，生成一張圖片：{prompt}" if images else f"請生成一張圖片：{prompt}"
        new, out = self._ask(account, ask, out_dir, 300, say, images)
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

    transcribe_wait = TRANSCRIBE_WAIT_TEXT
    transcribe_rank = 2  # 只能轉很短的錄音：Gemini 都不行才用

    def transcribe(self, account: int, audio: Path, note: str, out_dir: Path, say) -> Result:
        """Muse 的逐字稿（#23）：錄音上傳到這個帳號的 Muse 主機（workspace/user/files），訊息附上它請 Muse 轉。
        沒寫完（沒看到 transcript.END）就請它接著寫；寫完把上傳的錄音從主機刪掉（不佔 Muse 的空間）。"""
        label = self.label(account)
        say(f"{label} 轉逐字稿中（{audio.stat().st_size / 1e6:.0f} MB），{self.transcribe_wait}…")
        parts: list[str] = []
        uploaded: list[str] = []
        tmp = Path(tempfile.mkdtemp(prefix=".muse-", dir=out_dir))
        try:
            with muse_session(account) as run:
                try:
                    def first() -> tuple[dict | None, str]:  # 錄音一律先上傳：知道路徑，轉完才刪得掉
                        return self._send_files(run, transcript.first_prompt(note), [audio], TRANSCRIBE_WAIT,
                                                TRANSCRIBE_SETTLE, say, tmp, upload=True)

                    res, out = first()
                    if (res is None or not res.get("sent")) and asleep(out):
                        self.wake(account, say, run)
                        res, out = first()
                    if res is None or not res.get("sent"):
                        if looks_like_limit(out):
                            return Result("limit", message=f"{label}：看起來額度用完了，換下一個帳號")
                        last = out.strip().splitlines()[-1] if out.strip() else "沒有回應"
                        return Result("fail", message=f"{label}：錄音傳不上去（{last[:200]}），換下一個帳號試試")
                    uploaded = res.get("uploaded") or []
                    text = reply_text(res, tmp)
                    if not text and res.get("speech") in SPEECH_FAILED:
                        return Result("fail", final=True, message=(
                            f"{label}：Muse 聽不了這麼長的錄音（它先用很小的語音辨識轉文字，錄音一長就逾時；"
                            "大約只能轉幾分鐘的錄音），不用再試別的 Muse 帳號"))
                    if not text:
                        if looks_like_limit(out):
                            return Result("limit", message=f"{label}：看起來額度用完了，換下一個帳號")
                        why = "等太久沒有回覆" if not res.get("replies") else "回覆裡沒有逐字稿"
                        return Result("fail", message=f"{label}：{why}，換下一個帳號試試")
                    if len(text) < 300 and looks_like_limit(text):
                        return Result("limit", message=f"{label}：看起來額度用完了，換下一個帳號")
                    if transcript.not_a_transcript(text):
                        return Result("fail", message=f"{label}：回的不是逐字稿（{text[:80]}），換下一個帳號試試")
                    parts.append(text)
                    done = transcript.finished(text)
                    while not done and len(parts) < transcript.MAX_ROUNDS:
                        say(f"{label}：還沒寫完，請它接著寫（第 {len(parts) + 1} 段）…")
                        res, _ = self._send_files(run, transcript.more_prompt(parts[-1]), [], TRANSCRIBE_WAIT,
                                                  TRANSCRIBE_SETTLE, say, tmp)
                        text = reply_text(res, tmp) if res else ""
                        if transcript.nothing_more(text):  # 「已經寫完了」
                            done = bool(text)
                            break
                        parts.append(text)
                        done = transcript.finished(text)
                finally:
                    if uploaded:
                        run(["remove", *uploaded], capture=True, echo=False, upload=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        path = transcript.save(audio, transcript.join(parts), out_dir)
        return Result("ok", [path], "" if done else transcript.incomplete_note(label, len(parts)))

    def all_failed_transcript_text(self) -> str:
        return ("每個 Muse 帳號都沒有轉出逐字稿：Muse 只能轉幾分鐘內的短錄音；也可能是額度用完了。"
                "長的錄音用 Gemini：kit transcribe --via gemini …")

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
