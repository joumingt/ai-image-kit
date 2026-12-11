# /// script
# requires-python = ">=3.10"
# dependencies = ["websocket-client"]
# ///
"""叫 Muse 畫圖（透過開源的 muse-cli，非 Muse 官方）。

用法：
  uv run tools/muse.py draw "一隻橘貓趴在窗邊曬太陽，溫暖寫實，橫式 16:9"
  uv run tools/muse.py status          確認登入成功
  uv run tools/muse.py <muse-cli 的其他指令…>

登入狀態從專用的 Chrome 身分讀（tools/chrome_login.py）。muse-cli 一定要從檔案讀 cookie，
所以每次開一個暫存資料夾給它用，跑完整個刪掉：cookie 不會留在硬碟上。
畫好的圖存在 img/。
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from chrome_login import LoginError, read_cookies

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "img"


def find_muse_cli() -> str:
    found = shutil.which("muse-cli") or str(Path.home() / ".local" / "bin" / "muse-cli.exe")
    if not Path(found).exists():
        sys.exit("找不到 muse-cli：請跟 AI 說「幫我設定」（或執行 tools/kit.ps1 setup）")
    return found


def run_muse(args: list[str]) -> int:
    muse = find_muse_cli()
    try:
        cookies = read_cookies("https://muse.ai/", lambda d: d in ("muse.ai", ".muse.ai"))
    except LoginError as e:
        sys.exit(f"Muse 讀不到登入狀態：{e}")
    if "hatch_sess" not in cookies:
        sys.exit("Muse 還沒登入（或登入過期了）：請跟 AI 說「幫我重新登入」（或執行 tools/kit.ps1 login），在新的 Chrome 視窗裡登入 muse.ai，登入好關掉視窗")
    home = tempfile.mkdtemp(prefix="muse-")
    try:
        config = Path(home) / ".config" / "muse-cli"
        config.mkdir(parents=True)
        (config / "cookies.txt").write_text("; ".join(f"{k}={v}" for k, v in cookies.items()) + "\n", encoding="utf-8")
        env = {
            **os.environ,
            "USERPROFILE": home,
            "HOME": home,
            # 裝置代號每台電腦固定一個，Muse 那邊才不會每次都多一台新裝置
            "MUSE_NODE_ID": hashlib.sha256(f"ai-image-kit:{os.environ.get('COMPUTERNAME', 'pc')}".encode()).hexdigest()[:16],
            "MUSE_NO_UPDATE_CHECK": "1",
            "PYTHONIOENCODING": "utf-8",
        }
        return subprocess.run([muse, *args], env=env).returncode
    finally:
        shutil.rmtree(home, ignore_errors=True)


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "draw":
        if len(args) < 2:
            sys.exit('要說畫什麼：uv run tools/muse.py draw "描述"')
        IMG.mkdir(exist_ok=True)
        before = set(IMG.iterdir())
        code = run_muse(["send", f"請生成一張圖片：{' '.join(args[1:])}", "--wait", "300", "--download", str(IMG)])
        new = sorted(set(IMG.iterdir()) - before)
        if new:
            print("\n畫好了：")
            for path in new:
                print(f"  {path}")
        else:
            print("\n沒有收到圖。Muse 可能回了文字（看上面的 reply），或額度用完了：可以改用 Gemini：uv run tools/gemini.py draw ...")
            code = code or 1
        return code
    return run_muse(args)


if __name__ == "__main__":
    sys.exit(main())
