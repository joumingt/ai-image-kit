"""從「專用的 Chrome 身分」讀出網站的登入狀態（cookie），只放在記憶體裡。

為什麼要這樣：Windows 的 Chrome 把登入資料加密了，別的程式不能直接讀你平常那個 Chrome。
所以另外開一個只給 AI 用的 Chrome 身分（資料夾在 %USERPROFILE%\\.ai-chrome），只在裡面登入 Muse 和 Google。
這支程式在背景開那個身分、從 Chrome 裡面讀出 cookie，讀完就關掉。你平常的 Chrome 完全不碰。

帳號（第幾個身分、狀態）在 accounts.py。
"""
import base64
import contextlib
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import websocket  # websocket-client

from accounts import profile
from locks import file_lock

CHROME_PATHS = [
    Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
]


class LoginError(Exception):
    """讀不到登入狀態。訊息就是要給使用者看的那句話。"""


def find_chrome() -> str:
    for path in CHROME_PATHS:
        if path.is_file():
            return str(path)
    raise LoginError("找不到 Chrome：請先安裝 Google Chrome")


def chrome_policy_block() -> str | None:
    """公司給 Chrome 的設定（群組原則）禁止遠端偵錯時，回傳給使用者看的說明（跟 doctor.ps1 的 Get-ChromePolicyBlock 一樣）"""
    try:
        import winreg
    except ImportError:
        return None
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Policies\Google\Chrome") as key:
                values = {}
                for name in ("RemoteDebuggingAllowed", "DeveloperToolsAvailability"):
                    try:
                        values[name] = winreg.QueryValueEx(key, name)[0]
                    except OSError:
                        pass
        except OSError:
            continue
        if values.get("RemoteDebuggingAllowed") == 0 or values.get("DeveloperToolsAvailability") == 2:
            return ("這台電腦的 Chrome 被公司設定禁止「遠端偵錯」，懶人包讀不到登入狀態："
                    "需要請 IT 開放 Chrome 的 RemoteDebuggingAllowed 設定（詳細：kit doctor）")
    return None


@contextlib.contextmanager
def _debug_chrome(account: int, url: str):
    """在背景開第 account 個帳號的專用 Chrome（看不到視窗），回傳 DevTools 的 port；離開時關掉"""
    chrome = find_chrome()
    blocked = chrome_policy_block()
    if blocked:
        raise LoginError(blocked)
    folder = profile(account)
    if not folder.is_dir():
        if account == 1:
            raise LoginError("還沒有專用的 Chrome 身分：請跟 AI 說「幫我設定」（或執行 tools/kit.ps1 login），登入好再關掉視窗")
        raise LoginError(f"還沒有第 {account} 個帳號的 Chrome 身分：執行 tools/kit.ps1 login {account}，登入好再關掉視窗")
    # 同一個身分同時只能開一個 Chrome：別的指令（例如背景的自動更新）正在用就先排隊，最多等 2 分鐘
    with file_lock(folder.with_name(folder.name + ".lock"), wait=120):
        yield from _run_debug_chrome(chrome, folder, account, url)


def _run_debug_chrome(chrome: str, folder: Path, account: int, url: str):
    port_file = folder / "DevToolsActivePort"
    port_file.unlink(missing_ok=True)
    proc = subprocess.Popen(
        [chrome, "--headless=new", f"--user-data-dir={folder}", "--remote-debugging-port=0",
         "--no-first-run", "--no-default-browser-check", url],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 30
        while not port_file.exists():
            # 同一個身分的視窗還開著時，Chrome 會把工作交給那個視窗、自己馬上結束
            if proc.poll() is not None:
                which = "" if account == 1 else f"第 {account} 個帳號的"
                raise LoginError(f"{which}專用的 Chrome 視窗還開著：請先關掉那個視窗（登入好就要關掉），再試一次")
            if time.time() > deadline:
                raise LoginError("Chrome 開不起來：請關掉所有專用身分的視窗再試一次；還是不行的話，執行 kit doctor 看原因")
            time.sleep(0.2)
        port = port_file.read_text().splitlines()[0].strip()
        yield port
        _close_browser(port)
    finally:
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def _close_browser(port: str) -> None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=10) as res:
            ws = websocket.create_connection(json.load(res)["webSocketDebuggerUrl"], timeout=10, suppress_origin=True)
        ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
        ws.close()
    except Exception:  # noqa: BLE001  已經關了也沒關係
        pass


class _Session:
    """一個分頁的 DevTools 連線：送指令、等回覆，順便把途中的事件交給 on_event"""

    def __init__(self, ws_url: str):
        self.ws = websocket.create_connection(ws_url, timeout=60, suppress_origin=True)
        self.next_id = 0

    def call(self, method: str, params: dict | None = None, on_event=None) -> dict:
        self.next_id += 1
        self.ws.send(json.dumps({"id": self.next_id, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.next_id:
                return msg.get("result", {})
            if on_event and "method" in msg:
                on_event(msg["method"], msg.get("params", {}))

    def wait(self, until, timeout: float = 60) -> None:
        """一直讀事件，直到 until(method, params) 為真"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = json.loads(self.ws.recv())
            if "method" in msg and until(msg["method"], msg.get("params", {})):
                return
        raise TimeoutError

    def pump(self, on_event, seconds: float) -> None:
        """在 seconds 秒內把收到的事件都交給 on_event（沒事件也不會卡住超過 seconds）"""
        deadline = time.time() + seconds
        self.ws.settimeout(0.5)
        try:
            while time.time() < deadline:
                try:
                    msg = json.loads(self.ws.recv())
                except websocket.WebSocketTimeoutException:
                    continue
                if "method" in msg:
                    on_event(msg["method"], msg.get("params", {}))
        finally:
            self.ws.settimeout(60)

    def close(self) -> None:
        self.ws.close()


class NoLogin(LoginError):
    """這個帳號的專用 Chrome 裡沒有登入那個網站"""


def probe_page(url: str, account: int, want, need_cookie: tuple[str, str] | None = None,
               timeout: float = 30) -> tuple[str | None, str]:
    """用第 account 個帳號的專用 Chrome（背景）打開 url，等網頁自己發出的 POST 回應裡有 want(內容) 為真的那一筆。
    回傳 (那筆回應的內容，沒等到就是 None, 頁面上的文字)。只讀資料，不按任何按鈕。
    need_cookie＝(網址, cookie 名稱)：開網頁前先確認有登入，沒有就丟 NoLogin（不用白等）。"""
    with _debug_chrome(account, "about:blank") as port:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as res:
            page = next(t for t in json.load(res) if t.get("type") == "page")
        session = _Session(page["webSocketDebuggerUrl"])
        try:
            posts, finished = set(), []

            def on_event(method, params):
                if method == "Network.requestWillBeSent" and params["request"].get("method") == "POST":
                    posts.add(params["requestId"])
                elif method == "Network.loadingFinished" and params["requestId"] in posts:
                    finished.append(params["requestId"])

            session.call("Network.enable", on_event=on_event)
            if need_cookie:
                cookies = session.call("Network.getCookies", {"urls": [need_cookie[0]]}, on_event=on_event).get("cookies", [])
                if not any(c["name"] == need_cookie[1] for c in cookies):
                    raise NoLogin("還沒登入（或登入過期了）")
            session.call("Page.navigate", {"url": url}, on_event=on_event)
            found, checked, deadline = None, set(), time.time() + timeout
            while found is None and time.time() < deadline:
                session.pump(on_event, 1)
                for rid in finished:
                    if rid in checked:
                        continue
                    checked.add(rid)
                    body = session.call("Network.getResponseBody", {"requestId": rid}, on_event=on_event).get("body", "")
                    if want(body):
                        found = body
                        break
            text = session.call("Runtime.evaluate", {"expression": "document.body ? document.body.innerText : ''",
                                                     "returnByValue": True}, on_event=on_event)
            return found, (text.get("result", {}).get("value") or "")
        finally:
            session.close()


def read_cookies(url: str, keep, account: int = 1) -> dict:
    """用第 account 個帳號的身分開 url 一次（讓會過期的 cookie 更新），回傳 keep(domain) 為真的 cookie：{名稱: 值}"""
    with _debug_chrome(account, url) as port:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=10) as res:
            ws_url = json.load(res)["webSocketDebuggerUrl"]
        time.sleep(5)  # 等網頁載入，讓 Chrome 照平常的方式更新 cookie
        session = _Session(ws_url)
        try:
            cookies = session.call("Storage.getCookies").get("cookies", [])
        finally:
            session.close()
    now = time.time()
    return {
        c["name"]: c["value"]
        for c in cookies
        if keep(c["domain"]) and not (c.get("expires", -1) > 0 and c["expires"] < now)
    }


def fetch_with_chrome(url: str, account: int = 1, referer: str | None = None) -> tuple[int, str, bytes]:
    """用第 account 個帳號的專用 Chrome 打開網址、取回內容：(狀態碼, 類型, 內容)。
    有些網址（例如 Gemini 畫好的圖）只有瀏覽器自己去拿才給，別的程式直接下載會被拒（403）。"""
    with _debug_chrome(account, "about:blank") as port:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as res:
            page = next(t for t in json.load(res) if t.get("type") == "page")
        session = _Session(page["webSocketDebuggerUrl"])
        try:
            state = {"req": None, "status": 0, "mime": "", "done": False}

            def on_event(method, params):
                if method == "Network.requestWillBeSent" and params.get("type") == "Document" and state["req"] is None:
                    state["req"] = params["requestId"]
                elif method == "Network.responseReceived" and params.get("requestId") == state["req"]:
                    state["status"] = params["response"]["status"]
                    state["mime"] = params["response"].get("mimeType", "")
                elif method in ("Network.loadingFinished", "Network.loadingFailed") and params.get("requestId") == state["req"]:
                    state["done"] = True
                return state["done"]

            session.call("Network.enable")
            if referer:
                session.call("Network.setExtraHTTPHeaders", {"headers": {"Referer": referer}})
            session.call("Page.navigate", {"url": url}, on_event=on_event)
            if not state["done"]:
                session.wait(on_event, timeout=60)
            if not state["req"] or state["status"] != 200:
                return state["status"], state["mime"], b""
            body = session.call("Network.getResponseBody", {"requestId": state["req"]})
            data = base64.b64decode(body["body"]) if body.get("base64Encoded") else (body.get("body") or "").encode()
            return state["status"], state["mime"], data
        finally:
            session.close()


def download_with_chrome(url: str, account: int, dest: Path, origin: str | None = None) -> tuple[int, str, int]:
    """用第 account 個帳號的專用 Chrome 下載一個（可能很大的）檔案存到 dest：(狀態碼, 類型, 位元組數)。
    影片這類檔案 fetch_with_chrome 拿不到內容（Chrome 不會留著影片的內容），改用 DevTools 的
    Network.loadNetworkResource：由 Chrome 帶著自己的登入狀態去下載，一段一段讀回來寫進檔案。
    origin：先打開這個網站（例如 https://gemini.google.com/），下載時才算同一個網站、帶得到登入狀態。"""
    with _debug_chrome(account, origin or "about:blank") as port:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as res:
            page = next(t for t in json.load(res) if t.get("type") == "page")
        session = _Session(page["webSocketDebuggerUrl"])
        try:
            deadline = time.time() + 30
            want = "/".join(origin.split("/")[:3]) if origin else ""
            while want and time.time() < deadline:  # 等真的開到那個網站（一開始的空白頁也算「載入完成」，不能只看 readyState）
                state = session.call("Runtime.evaluate", {
                    "expression": "location.origin + ' ' + document.readyState", "returnByValue": True})
                where, _, ready = str((state.get("result") or {}).get("value", "")).partition(" ")
                if where == want and ready in ("interactive", "complete"):
                    break
                time.sleep(0.5)
            frame = session.call("Page.getFrameTree")["frameTree"]["frame"]["id"]
            res = session.call("Network.loadNetworkResource", {
                "frameId": frame, "url": url, "options": {"disableCache": True, "includeCredentials": True}}).get("resource") or {}
            status = int(res.get("httpStatusCode") or 0)
            mime = next((v for k, v in (res.get("headers") or {}).items() if k.lower() == "content-type"), "")
            if not res.get("success") or not res.get("stream"):
                return status, mime, 0
            size = 0
            tmp = dest.with_name(dest.name + ".part")
            try:
                with tmp.open("wb") as f:
                    while True:
                        chunk = session.call("IO.read", {"handle": res["stream"], "size": 1 << 20})
                        data = chunk.get("data") or ""
                        data = base64.b64decode(data) if chunk.get("base64Encoded") else data.encode("latin-1")
                        f.write(data)
                        size += len(data)
                        if chunk.get("eof") or not chunk:
                            break
                session.call("IO.close", {"handle": res["stream"]})
                os.replace(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
            return status, mime.split(";")[0].strip(), size
        finally:
            session.close()


def open_window(account: int, urls: list[str]) -> subprocess.Popen:
    """打開第 account 個帳號的專用 Chrome「看得到的視窗」（讓使用者登入）。不等它關掉；程式結束後視窗也會留著。"""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return subprocess.Popen(
        [find_chrome(), f"--user-data-dir={profile(account)}", "--no-first-run", "--no-default-browser-check", *urls],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True,
    )
