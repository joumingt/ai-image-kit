# /// script
# requires-python = ">=3.10"
# dependencies = ["gemini_webapi", "websocket-client"]
# ///
"""叫 Gemini 畫圖（透過開源的 gemini-webapi，非 Google 官方；用網頁版的額度，不用 API 金鑰）。

用法：
  uv run tools/gemini.py draw "一隻橘貓趴在窗邊曬太陽，溫暖寫實，橫式 16:9"
  uv run tools/gemini.py check         確認登入成功

登入狀態從專用的 Chrome 身分讀（tools/chrome_login.py），要帶整組 google.com 的 cookie
（只帶 __Secure-1PSID 兩個會被當成沒登入）。gemini-webapi 的 cookie 快取放暫存資料夾，跑完刪掉。
畫好的圖存在 img/。
"""
import asyncio
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from chrome_login import LoginError, read_cookies

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "img"


async def run(cmd: str, prompt: str) -> int:
    try:
        cookies = read_cookies("https://gemini.google.com/app", lambda d: d.endswith("google.com"))
    except LoginError as e:
        sys.exit(f"Gemini 讀不到登入狀態：{e}")
    if "__Secure-1PSID" not in cookies:
        sys.exit("Gemini 還沒登入（或登入過期了）：請跟 AI 說「幫我重新登入」（或執行 tools/kit.ps1 login），在新的 Chrome 視窗裡登入 Google，登入好關掉視窗")

    from gemini_webapi import GeminiClient, set_log_level

    set_log_level("WARNING")  # 不印一大串英文的技術訊息，新手看了會以為出錯

    client = GeminiClient(cookies["__Secure-1PSID"], cookies.get("__Secure-1PSIDTS") or None)
    client.cookies = cookies
    await client.init(timeout=120, auto_close=False, auto_refresh=False)
    try:
        if cmd == "check":
            print("Gemini 登入成功")
            return 0
        print("Gemini 畫圖中，通常要 20 到 60 秒…")
        resp = await client.generate_content(f"請生成一張圖片：{prompt}")
        if not resp.images:
            print("沒有收到圖，Gemini 回的是：\n" + (resp.text or "（空的）"))
            print("\n可能是今天的額度用完了，或描述被拒絕：可以改用 Muse：uv run tools/muse.py draw ...")
            return 1
        IMG.mkdir(exist_ok=True)
        name = f"gemini-{time.strftime('%Y%m%d-%H%M%S')}.png"
        saved = await resp.images[0].save(path=str(IMG), filename=name, full_size=True)
        print(f"\n畫好了：\n  {saved}")
        return 0
    finally:
        await client.close()


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help") or args[0] not in ("draw", "check"):
        print(__doc__)
        return 0
    if args[0] == "draw" and len(args) < 2:
        sys.exit('要說畫什麼：uv run tools/gemini.py draw "描述"')
    cache = tempfile.mkdtemp(prefix="gemini-")
    os.environ["GEMINI_COOKIE_PATH"] = cache  # gemini-webapi 的 cookie 快取：放暫存資料夾，跑完刪掉
    try:
        return asyncio.run(run(args[0], " ".join(args[1:])))
    finally:
        shutil.rmtree(cache, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
