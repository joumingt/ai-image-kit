"""從「專用的 Chrome 身分」讀出網站的登入狀態（cookie），只放在記憶體裡。

為什麼要這樣：Windows 的 Chrome 把登入資料加密了，別的程式不能直接讀你平常那個 Chrome。
所以另外開一個只給 AI 用的 Chrome 身分（資料夾在 %USERPROFILE%\\.ai-chrome），只在裡面登入 Muse 和 Google。
這支程式在背景開那個身分、從 Chrome 裡面讀出 cookie，讀完就關掉。你平常的 Chrome 完全不碰。

要換資料夾：設環境變數 AI_CHROME_PROFILE。

多個帳號：一個帳號一個專用的 Chrome 身分。第 1 個是 %USERPROFILE%\\.ai-chrome，第 2 個是 .ai-chrome-2，依此類推
（kit.ps1 login 2 開第 2 個）。每個身分裡登入一組 Muse 和 Google 帳號；畫圖時照順序試，額度用完就換下一個。
今天額度用完的帳號記在 .ai-chrome-state.json（只有帳號編號和日期，沒有登入資料），排到最後面，隔天自動恢復。
"""
import base64
import contextlib
import datetime
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import websocket  # websocket-client

PROFILE = Path(os.environ.get("AI_CHROME_PROFILE") or Path.home() / ".ai-chrome")
MAX_ACCOUNTS = 9
STATE = PROFILE.with_name(PROFILE.name + "-state.json")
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


def profile(account: int = 1) -> Path:
    """第幾個帳號的專用 Chrome 身分資料夾"""
    return PROFILE if account == 1 else PROFILE.with_name(f"{PROFILE.name}-{account}")


def accounts() -> list[int]:
    """已經建立過專用 Chrome 身分的帳號編號（照順序）"""
    return [n for n in range(1, MAX_ACCOUNTS + 1) if profile(n).is_dir()]


def _today() -> str:
    return datetime.date.today().isoformat()


def _load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(state: dict) -> None:
    try:
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass  # 記不下來只是下次會先試到用完的帳號，不影響畫圖


def account_order(service: str) -> list[int]:
    """畫圖時試帳號的順序：今天還沒用完的照編號在前，今天用完的排最後（全部用完也還是會試，可能已經恢復）"""
    spent = _load_state().get(service, {})
    return sorted(accounts(), key=lambda n: (spent.get(str(n)) == _today(), n))


def mark_spent(service: str, account: int) -> None:
    """記下這個帳號今天的額度用完了"""
    state = _load_state()
    state.setdefault(service, {})[str(account)] = _today()
    _save_state(state)


def mark_ok(service: str, account: int) -> None:
    """這個帳號畫成功了：拿掉用完的紀錄"""
    state = _load_state()
    if state.get(service, {}).pop(str(account), None) is not None:
        _save_state(state)


LIMIT_WORDS = ("limit", "quota", "credit", "insufficient", "exceed", "token", "額度", "用完", "上限", "不足", "已達")


def looks_like_limit(text: str) -> bool:
    """回覆看起來是額度用完（不是描述被拒絕）"""
    low = (text or "").lower()
    return any(w in low for w in LIMIT_WORDS)


def login_hint(account: int = 1) -> str:
    cmd = "tools/kit.ps1 login" if account == 1 else f"tools/kit.ps1 login {account}"
    return f"請跟 AI 說「幫我重新登入」（或執行 {cmd}），在新的 Chrome 視窗裡登入，登入好關掉視窗"


@contextlib.contextmanager
def _debug_chrome(account: int, url: str):
    """在背景開第 account 個帳號的專用 Chrome（看不到視窗），回傳 DevTools 的 port；離開時關掉"""
    chrome = find_chrome()
    folder = profile(account)
    if not folder.is_dir():
        if account == 1:
            raise LoginError("還沒有專用的 Chrome 身分：請跟 AI 說「幫我設定」（或執行 tools/kit.ps1 login），登入好再關掉視窗")
        raise LoginError(f"還沒有第 {account} 個帳號的 Chrome 身分：執行 tools/kit.ps1 login {account}，登入好再關掉視窗")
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
                raise LoginError("Chrome 開不起來：請關掉所有專用身分的視窗再試一次")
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

    def close(self) -> None:
        self.ws.close()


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
