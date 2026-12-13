"""Muse（透過開源的 muse-cli，非 Muse 官方）。

muse-cli 一定要從檔案讀 cookie，所以每次開一個暫存資料夾給它用，跑完整個刪掉：cookie 不會留在硬碟上。
"""
import contextlib
import datetime
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from accounts import login_hint, looks_like_limit
from chrome_login import LoginError, NoLogin, probe_page, read_cookies

from .base import Check, NotLoggedIn, NotReady, Result, Service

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


def run_muse(args: list[str], account: int = 1, capture: bool = False, echo: bool = True) -> tuple[int, str]:
    """用第 account 個帳號跑 muse-cli；capture 時把輸出收起來一起回傳（echo 時也照樣印出來）"""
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
        if not capture:
            return subprocess.run([*command, *args], env=env, timeout=timeout).returncode, ""
        r = subprocess.run([*command, *args], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
        out = (r.stdout or "") + (r.stderr or "")
        if echo and out.strip():
            print(out.rstrip())
        return r.returncode, out
    finally:
        shutil.rmtree(home, ignore_errors=True)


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

    def wake(self, account: int, say) -> None:
        """叫醒這個帳號在 Muse 的主機，等它開好"""
        say(f"{self.label(account)}：Muse 的主機在睡，叫醒它（大約等半分鐘）…")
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
        """傳一句話給 Muse、等它回覆，把它做出來的檔案存進 out_dir。回傳 (新檔案, muse-cli 的輸出)"""
        before = set(out_dir.iterdir())
        send = ["send", text, "--wait", str(wait), "--download", str(out_dir)]
        code, out = run_muse(send, account, capture=True, echo=not self.quiet)
        if not (set(out_dir.iterdir()) - before) and asleep(out):
            self.wake(account, say)
            code, out = run_muse(send, account, capture=True, echo=not self.quiet)
        return sorted(set(out_dir.iterdir()) - before), out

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
