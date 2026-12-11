"""從「專用的 Chrome 身分」讀出網站的登入狀態（cookie），只放在記憶體裡。

為什麼要這樣：Windows 的 Chrome 把登入資料加密了，別的程式不能直接讀你平常那個 Chrome。
所以另外開一個只給 AI 用的 Chrome 身分（資料夾在 %USERPROFILE%\\.ai-chrome），只在裡面登入 Muse 和 Google。
這支程式在背景開那個身分、從 Chrome 裡面讀出 cookie，讀完就關掉。你平常的 Chrome 完全不碰。

要換資料夾：設環境變數 AI_CHROME_PROFILE。
"""
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import websocket  # websocket-client

PROFILE = Path(os.environ.get("AI_CHROME_PROFILE") or Path.home() / ".ai-chrome")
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


def read_cookies(url: str, keep) -> dict:
    """開 url 一次（讓會過期的 cookie 更新），回傳 keep(domain) 為真的 cookie：{名稱: 值}"""
    chrome = find_chrome()
    if not PROFILE.is_dir():
        raise LoginError("還沒有專用的 Chrome 身分：請跟 AI 說「幫我設定」（或執行 tools/kit.ps1 login），登入好再關掉視窗")
    port_file = PROFILE / "DevToolsActivePort"
    port_file.unlink(missing_ok=True)
    proc = subprocess.Popen(
        [chrome, "--headless=new", f"--user-data-dir={PROFILE}", "--remote-debugging-port=0",
         "--no-first-run", "--no-default-browser-check", url],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 30
        while not port_file.exists():
            # 同一個身分的視窗還開著時，Chrome 會把工作交給那個視窗、自己馬上結束
            if proc.poll() is not None:
                raise LoginError("專用的 Chrome 視窗還開著：請先關掉那個視窗（登入好就要關掉），再試一次")
            if time.time() > deadline:
                raise LoginError("Chrome 開不起來：請關掉所有專用身分的視窗再試一次")
            time.sleep(0.2)
        port = port_file.read_text().splitlines()[0].strip()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=10) as res:
            ws_url = json.load(res)["webSocketDebuggerUrl"]
        time.sleep(5)  # 等網頁載入，讓 Chrome 照平常的方式更新 cookie
        ws = websocket.create_connection(ws_url, timeout=30, suppress_origin=True)
        try:
            ws.send(json.dumps({"id": 1, "method": "Storage.getCookies"}))
            while True:
                msg = json.loads(ws.recv())
                if msg.get("id") == 1:
                    break
            cookies = msg.get("result", {}).get("cookies", [])
            ws.send(json.dumps({"id": 2, "method": "Browser.close"}))
        finally:
            ws.close()
        now = time.time()
        return {
            c["name"]: c["value"]
            for c in cookies
            if keep(c["domain"]) and not (c.get("expires", -1) > 0 and c["expires"] < now)
        }
    finally:
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
