# /// script
# requires-python = ">=3.10"
# dependencies = ["websocket-client"]
# ///
"""叫 Muse 畫圖（透過開源的 muse-cli，非 Muse 官方）。

用法：
  uv run tools/muse.py draw "一隻橘貓趴在窗邊曬太陽，溫暖寫實，橫式 16:9"
  uv run tools/muse.py check           確認每個帳號有沒有登入
  uv run tools/muse.py [--account 2] <muse-cli 的其他指令…>   （沒寫 --account 就用第 1 個帳號）

登入狀態從專用的 Chrome 身分讀（tools/chrome_login.py）。muse-cli 一定要從檔案讀 cookie，
所以每次開一個暫存資料夾給它用，跑完整個刪掉：cookie 不會留在硬碟上。
有好幾個 Muse 帳號（kit.ps1 login 2、login 3…）時照順序試：額度用完、或沒給圖，就換下一個帳號。
畫好的圖存在 img/。
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from chrome_login import (LoginError, account_order, accounts, login_hint, looks_like_limit, mark_ok, mark_spent,
                          read_cookies)

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "img"
SERVICE = "muse"


class NotReady(Exception):
    """這個帳號不能用（沒登入、視窗還開著…）。訊息是給使用者看的。"""


def label(account: int) -> str:
    return "Muse" if len(accounts()) <= 1 else f"Muse 帳號 {account}"


def find_muse_cli() -> str:
    found = shutil.which("muse-cli") or str(Path.home() / ".local" / "bin" / "muse-cli.exe")
    if not Path(found).exists():
        sys.exit("找不到 muse-cli：請跟 AI 說「幫我設定」（或執行 tools/kit.ps1 setup）")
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


def wake(account: int) -> None:
    """叫醒這個帳號在 Muse 的主機，等它開好"""
    print(f"{label(account)}：Muse 的主機在睡，叫醒它（大約等半分鐘）…")
    run_muse(["wake"], account, capture=True, echo=False)
    time.sleep(30)


def check() -> int:
    found = accounts()
    if not found:
        print(f"Muse：沒有登入（{login_hint()}）")
        return 1
    ok = 0
    for n in found:
        try:
            code, out = run_muse(["status"], n, capture=True, echo=False)
            if code != 0 and asleep(out):
                wake(n)
                code, out = run_muse(["status"], n, capture=True, echo=False)
        except NotReady as e:
            print(f"{label(n)}：沒有登入（{e}）")
            continue
        if code == 0:
            ok += 1
            print(f"{label(n)}：登入成功")
        else:
            last = out.strip().splitlines()[-1] if out.strip() else "讀不到狀態"
            print(f"{label(n)}：沒有成功（{last}）")
    return 0 if ok else 1


def draw(prompt: str) -> int:
    IMG.mkdir(exist_ok=True)
    tried_login = False
    for n in account_order(SERVICE):
        before = set(IMG.iterdir())
        print(f"{label(n)} 畫圖中，大約要等一分鐘…")
        send = ["send", f"請生成一張圖片：{prompt}", "--wait", "300", "--download", str(IMG)]
        try:
            code, out = run_muse(send, n, capture=True)
            if not (set(IMG.iterdir()) - before) and asleep(out):
                wake(n)
                code, out = run_muse(send, n, capture=True)
        except NotReady as e:
            print(f"{label(n)}：跳過，{e}")
            continue
        tried_login = True
        new = sorted(set(IMG.iterdir()) - before)
        if new:
            mark_ok(SERVICE, n)
            print("\n畫好了：")
            for path in new:
                print(f"  {path}")
            return 0
        if looks_like_limit(out):
            mark_spent(SERVICE, n)
            print(f"{label(n)}：看起來額度用完了，換下一個帳號")
        else:
            print(f"{label(n)}：沒有收到圖，換下一個帳號試試")
    if not tried_login:
        print(f"\nMuse 沒有可以用的帳號：{login_hint()}")
    else:
        print("\n每個 Muse 帳號都沒有給圖：可能是額度都用完了，或 Muse 回了文字（看上面的回覆）。可以改用 Gemini：uv run tools/gemini.py draw ...")
    return 1


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    account = 1
    if args[0] in ("--account", "-a") and len(args) >= 2 and args[1].isdigit():
        account, args = int(args[1]), args[2:]
    if not args:
        print(__doc__)
        return 0
    if args[0] == "draw":
        if len(args) < 2:
            sys.exit('要說畫什麼：uv run tools/muse.py draw "描述"')
        return draw(" ".join(args[1:]))
    if args[0] == "check":
        return check()
    try:
        return run_muse(args, account)[0]
    except NotReady as e:
        sys.exit(f"{label(account)} 讀不到登入狀態：{e}")


if __name__ == "__main__":
    sys.exit(main())
