"""Muse（透過開源的 muse-cli，非 Muse 官方）。

muse-cli 一定要從檔案讀 cookie，所以每次開一個暫存資料夾給它用，跑完整個刪掉：cookie 不會留在硬碟上。
"""
import hashlib
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from accounts import login_hint, looks_like_limit
from chrome_login import LoginError, read_cookies

from .base import Check, NotReady, Result, Service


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
    muse = find_muse_cli()
    try:
        cookies = read_cookies("https://muse.ai/", lambda d: d in ("muse.ai", ".muse.ai"), account)
    except LoginError as e:
        raise NotReady(str(e))
    if "hatch_sess" not in cookies:
        raise NotReady(f"還沒登入（或登入過期了）：{login_hint(account)}")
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
            return subprocess.run([muse, *args], env=env).returncode, ""
        r = subprocess.run([muse, *args], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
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

    def draw(self, account: int, prompt: str, out_dir: Path, say) -> Result:
        say(f"{self.label(account)} 畫圖中，{self.draw_wait}…")
        before = set(out_dir.iterdir())
        send = ["send", f"請生成一張圖片：{prompt}", "--wait", "300", "--download", str(out_dir)]
        code, out = run_muse(send, account, capture=True)
        if not (set(out_dir.iterdir()) - before) and asleep(out):
            self.wake(account, say)
            code, out = run_muse(send, account, capture=True)
        new = sorted(set(out_dir.iterdir()) - before)
        if new:
            return Result("ok", new)
        if looks_like_limit(out):
            return Result("limit", message=f"{self.label(account)}：看起來額度用完了，換下一個帳號")
        return Result("fail", message=f"{self.label(account)}：沒有收到圖，換下一個帳號試試")

    def all_failed_text(self) -> str:
        return ("每個 Muse 帳號都沒有給圖：可能是額度都用完了，或 Muse 回了文字（看上面的回覆）。"
                "可以改用 Gemini：uv run tools/gemini.py draw ...")

    def passthrough(self, args: list[str], account: int) -> int:
        """muse-cli 的其他指令，直接把輸出交給使用者"""
        try:
            return run_muse(args, account)[0]
        except NotReady as e:
            raise SystemExit(f"{self.label(account)} 讀不到登入狀態：{e}")
