# /// script
# requires-python = ">=3.10"
# dependencies = ["gemini_webapi", "websocket-client"]
# ///
"""叫 Gemini 畫圖（透過開源的 gemini-webapi，非 Google 官方；用網頁版的額度，不用 API 金鑰）。

用法：
  uv run tools/gemini.py draw "一隻橘貓趴在窗邊曬太陽，溫暖寫實，橫式 16:9"
  uv run tools/gemini.py check         確認每個帳號有沒有登入

登入狀態從專用的 Chrome 身分讀（tools/chrome_login.py），要帶整組 google.com 的 cookie
（只帶 __Secure-1PSID 兩個會被當成沒登入）。gemini-webapi 的 cookie 快取放暫存資料夾，跑完刪掉。
有好幾個 Google 帳號（kit.ps1 login 2、login 3…）時照順序試：今天額度用完、或沒給圖，就換下一個帳號。
畫好的圖存在 img/。
"""
import asyncio
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from chrome_login import (LoginError, account_order, accounts, fetch_with_chrome, login_hint, looks_like_limit, mark_ok,
                          mark_spent, read_cookies)

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "img"
SERVICE = "gemini"


def label(account: int) -> str:
    return "Gemini" if len(accounts()) <= 1 else f"Gemini 帳號 {account}"


async def open_client(account: int):
    """回傳 (client, None)，或 (None, 讀不到的原因)"""
    try:
        cookies = read_cookies("https://gemini.google.com/app", lambda d: d.endswith("google.com"), account)
    except LoginError as e:
        return None, str(e)
    if "__Secure-1PSID" not in cookies:
        return None, f"還沒登入（或登入過期了）：{login_hint(account)}"

    from gemini_webapi import GeminiClient, set_log_level
    from gemini_webapi.exceptions import AuthError

    set_log_level("WARNING")  # 不印一大串英文的技術訊息，新手看了會以為出錯
    client = GeminiClient(cookies["__Secure-1PSID"], cookies.get("__Secure-1PSIDTS") or None)
    client.cookies = cookies
    try:
        await client.init(timeout=120, auto_close=False, auto_refresh=False)
    except AuthError:
        return None, f"登入過期了：{login_hint(account)}"
    return client, None


EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}


async def save_image(image, account: int) -> str:
    """存圖：先照 gemini-webapi 的做法下載；被 Google 拒絕（403）就改用這個帳號的專用 Chrome 去拿（先要大圖）"""
    stem = f"gemini-{time.strftime('%Y%m%d-%H%M%S')}"
    url = image.url
    try:
        return await image.save(path=str(IMG), filename=stem + ".png", full_size=True)
    except Exception:  # noqa: BLE001  2026-12 起直接下載會被拒，改走下面
        pass
    for candidate in (url if "=s" in url.rsplit("/", 1)[-1] else url + "=s2048-rj", url):
        status, mime, data = await asyncio.to_thread(fetch_with_chrome, candidate, account, "https://gemini.google.com/")
        if status == 200 and mime.startswith("image/") and data:
            path = IMG / (stem + EXT.get(mime, ".png"))
            path.write_bytes(data)
            return str(path)
    raise RuntimeError("圖畫好了，但下載不下來")


async def check() -> int:
    found = accounts()
    if not found:
        print(f"Gemini：沒有登入（{login_hint()}）")
        return 1
    ok = 0
    for n in found:
        client, why = await open_client(n)
        if client:
            await client.close()
            ok += 1
            print(f"{label(n)}：登入成功")
        else:
            print(f"{label(n)}：沒有登入（{why}）")
    return 0 if ok else 1


async def draw(prompt: str) -> int:
    from gemini_webapi.exceptions import TemporarilyBlockedError, UsageLimitExceededError

    tried_login = False
    for n in account_order(SERVICE):
        client, why = await open_client(n)
        if not client:
            print(f"{label(n)}：跳過，{why}")
            continue
        tried_login = True
        try:
            print(f"{label(n)} 畫圖中，通常要 20 到 60 秒…")
            try:
                resp = await client.generate_content(f"請生成一張圖片：{prompt}")
            except UsageLimitExceededError:
                mark_spent(SERVICE, n)
                print(f"{label(n)}：今天的額度用完了，換下一個帳號")
                continue
            except TemporarilyBlockedError:
                print(f"{label(n)}：Google 暫時擋住太多次的請求，換下一個帳號")
                continue
            except Exception as e:  # noqa: BLE001  網路或 Gemini 那邊的錯：換下一個帳號試
                print(f"{label(n)}：出錯了（{type(e).__name__}），換下一個帳號")
                continue
            if not resp.images:
                text = resp.text or "（空的）"
                print(f"{label(n)} 沒有給圖，回的是：\n{text}")
                if looks_like_limit(text):
                    mark_spent(SERVICE, n)
                    print("看起來是額度用完了，換下一個帳號")
                else:
                    print("可能是描述被拒絕，先換下一個帳號試試")
                continue
            IMG.mkdir(exist_ok=True)
            try:
                saved = await save_image(resp.images[0], n)
            except Exception as e:  # noqa: BLE001
                print(f"{label(n)}：{e}，換下一個帳號")
                continue
            mark_ok(SERVICE, n)
            print(f"\n畫好了：\n  {saved}")
            return 0
        finally:
            await client.close()
    if not tried_login:
        print(f"\nGemini 沒有可以用的帳號：{login_hint()}")
    else:
        print("\n每個 Gemini 帳號都沒有畫出來：可能是今天的額度都用完了，或描述被拒絕（真人、品牌）。改描述、或改用 Muse：uv run tools/muse.py draw ...")
    return 1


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
        if args[0] == "check":
            return asyncio.run(check())
        return asyncio.run(draw(" ".join(args[1:])))
    finally:
        shutil.rmtree(cache, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
