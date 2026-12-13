"""把 mockup.html 的每一張畫面截成 1100x720 的 PNG（做視窗的人對照用，也可以拿來檢查設計稿有沒有跑版）。

    python design/screens.py [輸出資料夾]     （預設 design/screens/，不放進 git）

用一個暫時的 Chrome 身分在背景開，不會碰到平常的 Chrome。只用 Python 標準函式庫。
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHROME = [Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
          Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
          Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"]


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "screens"
    out.mkdir(parents=True, exist_ok=True)
    chrome = next((str(c) for c in CHROME if c.is_file()), None)
    if not chrome:
        sys.exit("找不到 Chrome")
    page = HERE / "mockup.html"
    ids = re.findall(r'<section class="frame" id="([\w-]+)"', page.read_text(encoding="utf-8"))
    profile = tempfile.mkdtemp(prefix="mockup-shot-")
    try:
        for i, sid in enumerate(ids, 1):
            png = out / f"{i:02d}-{sid}.png"
            subprocess.run([chrome, "--headless=new", f"--user-data-dir={profile}", "--hide-scrollbars",
                            "--window-size=1100,720", "--force-device-scale-factor=1", f"--screenshot={png}",
                            page.as_uri() + f"?only={sid}"], check=False, capture_output=True, timeout=60)
            print(png if png.exists() else f"沒截到：{sid}")
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
