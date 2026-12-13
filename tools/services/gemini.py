"""Gemini（透過開源的 gemini-webapi，非 Google 官方；用網頁版的額度，不用 API 金鑰）。

登入狀態要帶整組 google.com 的 cookie（只帶 __Secure-1PSID 兩個會被當成沒登入）。
gemini-webapi 的 cookie 快取放暫存資料夾，程式結束時刪掉（use_temp_cookie_cache）。
gemini-webapi 只在真的要用 Gemini 時才載入：只用 Muse 的指令不需要它。
"""
import asyncio
import atexit
import datetime
import os
import shutil
import tempfile
import time
from pathlib import Path

from accounts import login_hint, looks_like_limit, save_usage
from chrome_login import LoginError, download_with_chrome, fetch_with_chrome, read_cookies

from .base import Check, NotLoggedIn, NotReady, Result, Service

EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
TIER = {"FREE": "免費", "PRO": "Pro", "ULTRA": "Ultra", "PLUS": "Plus"}


def _timestamp(iso: str | None) -> int | None:
    try:
        return int(datetime.datetime.fromisoformat(iso).timestamp()) if iso else None
    except ValueError:
        return None


def usage_of(client) -> dict | None:
    """gemini-webapi 在 client.init() 時就抓好了用量（usage_info）：方案、5 小時和每週各用了幾 %、什麼時候重置。
    這是 Gemini 的整體用量（聊天也算），不是單算畫圖的張數。"""
    info = getattr(client, "usage_info", None) or {}
    tier = (info.get("tier") or {}).get("label")
    windows = []
    for key, label in (("current_5h", "5 小時"), ("weekly", "每週")):
        w = info.get(key) or {}
        if isinstance(w.get("usage_percentage"), (int, float)):
            windows.append({"label": label, "used": int(w["usage_percentage"]), "resets_at": _timestamp(w.get("reset_at"))})
    if not windows and not tier:
        return None
    return {"plan": TIER.get(tier, tier or ""), "windows": windows}


def remember_usage(client, account: int) -> None:
    """順便記下用量（檢查登入、畫圖時都已經連上了，不用另外花時間）；記不下來也不影響畫圖"""
    try:
        u = usage_of(client)
        if u:
            save_usage("gemini", account, u)
    except Exception:  # noqa: BLE001
        pass


def use_temp_cookie_cache() -> None:
    """gemini-webapi 會把更新過的 cookie 存到 GEMINI_COOKIE_PATH：指到暫存資料夾，程式結束時整個刪掉"""
    if os.environ.get("GEMINI_COOKIE_PATH"):
        return
    cache = tempfile.mkdtemp(prefix="gemini-")
    os.environ["GEMINI_COOKIE_PATH"] = cache
    atexit.register(shutil.rmtree, cache, ignore_errors=True)


async def open_client(account: int):
    """回傳已經連上的 client；不能用時丟 NotReady（訊息給使用者看）"""
    use_temp_cookie_cache()
    try:
        cookies = read_cookies("https://gemini.google.com/app", lambda d: d.endswith("google.com"), account)
    except LoginError as e:
        raise NotReady(str(e))
    if "__Secure-1PSID" not in cookies:
        raise NotLoggedIn(f"還沒登入（或登入過期了）：{login_hint(account)}")

    from gemini_webapi import GeminiClient, set_log_level
    from gemini_webapi.exceptions import AuthError

    set_log_level("WARNING")  # 不印一大串英文的技術訊息，新手看了會以為出錯
    client = GeminiClient(cookies["__Secure-1PSID"], cookies.get("__Secure-1PSIDTS") or None)
    client.cookies = cookies
    try:
        await client.init(timeout=120, auto_close=False, auto_refresh=False)
    except AuthError:
        raise NotLoggedIn(f"登入過期了：{login_hint(account)}")
    return client


async def save_image(image, account: int, out_dir: Path) -> Path:
    """存圖：先照 gemini-webapi 的做法下載；被 Google 拒絕（403）就改用這個帳號的專用 Chrome 去拿（先要大圖）"""
    stem = f"gemini-{time.strftime('%Y%m%d-%H%M%S')}"
    url = image.url
    try:
        return Path(await image.save(path=str(out_dir), filename=stem + ".png", full_size=True))
    except Exception:  # noqa: BLE001  2026-12 起直接下載會被拒，改走下面
        pass
    for candidate in (url if "=s" in url.rsplit("/", 1)[-1] else url + "=s2048-rj", url):
        status, mime, data = await asyncio.to_thread(fetch_with_chrome, candidate, account, "https://gemini.google.com/")
        if status == 200 and mime.startswith("image/") and data:
            path = out_dir / (stem + EXT.get(mime, ".png"))
            path.write_bytes(data)
            return path
    raise RuntimeError("圖畫好了，但下載不下來")


async def save_video(video, account: int, out_dir: Path) -> Path:
    """存影片：直接下載會被 Google 拒絕（403），所以一律用這個帳號的專用 Chrome 去拿。
    還在產生時 Google 回 206，等 10 秒再試，最多等 5 分鐘。"""
    dest = out_dir / f"gemini-{time.strftime('%Y%m%d-%H%M%S')}.mp4"
    deadline = time.time() + 300
    while True:
        status, mime, size = await asyncio.to_thread(download_with_chrome, video.url, account, dest,
                                                     "https://gemini.google.com/")
        if status == 200 and size and mime.startswith("video/"):
            return dest
        dest.unlink(missing_ok=True)
        if status != 206 or time.time() > deadline:
            raise RuntimeError(f"影片做好了，但下載不下來（{status or '連不上'}）")
        await asyncio.sleep(10)


async def wait_videos(client, resp, seconds: int = 240) -> list:
    """回覆先到、影片還在做的時候（回覆說「影片準備好了」但還沒有影片）：重讀那段對話，等影片出現"""
    cid = (getattr(resp, "metadata", None) or [None])[0]
    deadline = time.time() + seconds
    while cid and time.time() < deadline:
        await asyncio.sleep(10)
        try:
            history = await client.read_chat(cid)
        except Exception:  # noqa: BLE001
            continue
        turn = history.turns[0] if history and history.turns else None
        if turn and turn.role == "model" and turn.model_output and turn.model_output.videos:
            return turn.model_output.videos
    return []


class Gemini(Service):
    key = "gemini"
    name = "Gemini"
    login_url = "https://gemini.google.com/app"
    draw_wait = "通常要 20 到 60 秒"
    video_wait = "大約要等 1 到 3 分鐘"
    video_quota_hidden = True  # 影片另外算次數（一天幾支看方案），用量頁看不到
    login_step_first = "在 Gemini 分頁登入 Google（只用 Muse 可以跳過）；跳出「要登入 Chrome 嗎」「開啟同步」，按「不用了」"
    login_step_more = "在 Gemini 分頁登入「另一個」Google 帳號（沒有就跳過）；跳出「要登入 Chrome 嗎」「開啟同步」，按「不用了」"

    def check(self, account: int, say=print) -> Check:
        async def run():
            client = await open_client(account)
            remember_usage(client, account)
            await client.close()

        try:
            asyncio.run(run())
        except NotReady as e:
            return Check("no_login", str(e))
        return Check("ok")

    def draw(self, account: int, prompt: str, out_dir: Path, say) -> Result:
        return asyncio.run(self._draw(account, prompt, out_dir, say))

    async def _draw(self, account: int, prompt: str, out_dir: Path, say) -> Result:
        from gemini_webapi.exceptions import TemporarilyBlockedError, UsageLimitExceededError

        label = self.label(account)
        client = await open_client(account)
        remember_usage(client, account)
        try:
            say(f"{label} 畫圖中，{self.draw_wait}…")
            try:
                resp = await client.generate_content(f"請生成一張圖片：{prompt}")
            except UsageLimitExceededError:
                return Result("limit", message=f"{label}：今天的額度用完了，換下一個帳號")
            except TemporarilyBlockedError:
                return Result("fail", message=f"{label}：Google 暫時擋住太多次的請求，換下一個帳號")
            except Exception as e:  # noqa: BLE001  網路或 Gemini 那邊的錯：換下一個帳號試
                return Result("fail", message=f"{label}：出錯了（{type(e).__name__}），換下一個帳號")
            if not resp.images:
                text = resp.text or "（空的）"
                say(f"{label} 沒有給圖，回的是：\n{text}")
                if looks_like_limit(text):
                    return Result("limit", message="看起來是額度用完了，換下一個帳號")
                return Result("fail", message="可能是描述被拒絕，先換下一個帳號試試")
            try:
                saved = await save_image(resp.images[0], account, out_dir)
            except Exception as e:  # noqa: BLE001
                return Result("fail", message=f"{label}：{e}，換下一個帳號")
            return Result("ok", [saved])
        finally:
            await client.close()

    def video(self, account: int, prompt: str, out_dir: Path, say) -> Result:
        return asyncio.run(self._video(account, prompt, out_dir, say))

    async def _video(self, account: int, prompt: str, out_dir: Path, say) -> Result:
        """Gemini 的影片（Veo）。2026-12 實測：Pro 方案做得出來（10 秒、1280x720 的 mp4）；
        Google 說 Pro 一天 3 支、Ultra 5 支，免費方案很少或沒有（會回一段文字拒絕）。影片的次數不在 usage_info 裡。"""
        from gemini_webapi import set_log_level
        from gemini_webapi.exceptions import TemporarilyBlockedError, UsageLimitExceededError

        label = self.label(account)
        client = await open_client(account)
        set_log_level("ERROR")  # 影片做比較久，gemini-webapi 會一直印英文的「還在產生」警告（要在 open_client 之後設）
        remember_usage(client, account)
        try:
            say(f"{label} 做影片中，{self.video_wait}…")
            try:
                resp = await client.generate_content(f"請生成一段影片：{prompt}")
            except UsageLimitExceededError:
                return Result("limit", message=f"{label}：今天的影片額度用完了，換下一個帳號")
            except TemporarilyBlockedError:
                return Result("fail", message=f"{label}：Google 暫時擋住太多次的請求，換下一個帳號")
            except Exception as e:  # noqa: BLE001
                return Result("fail", message=f"{label}：出錯了（{type(e).__name__}），換下一個帳號")
            videos = resp.videos or await wait_videos(client, resp)
            if not videos:
                text = resp.text or "（空的）"
                say(f"{label} 沒有給影片，回的是：\n{text}")
                if looks_like_limit(text):
                    return Result("limit", message="看起來是影片額度用完了（或這個帳號的方案不能做影片），換下一個帳號")
                return Result("fail", message="可能是描述被拒絕，先換下一個帳號試試")
            try:
                saved = await save_video(videos[0], account, out_dir)
            except Exception as e:  # noqa: BLE001
                return Result("fail", message=f"{label}：{e}，換下一個帳號")
            return Result("ok", [saved])
        finally:
            await client.close()

    def usage(self, account: int) -> dict:
        async def run():
            client = await open_client(account)
            try:
                return usage_of(client)
            finally:
                await client.close()

        u = asyncio.run(run())
        if u is None:
            raise RuntimeError("Gemini 沒有回傳用量")
        return u

    def all_failed_text(self) -> str:
        return ("每個 Gemini 帳號都沒有畫出來：可能是今天的額度都用完了，或描述被拒絕（真人、品牌）。"
                "改描述、或改用 Muse：uv run tools/muse.py draw ...")
