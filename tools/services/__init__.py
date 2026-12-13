"""服務清單。加一個服務：在這個資料夾多一個檔案（照 base.py 的 Service 寫），再在下面 SERVICES 登記一行。
第一個是預設的服務（kit draw 用它、kit check 的結束代碼看它）。"""
from .base import Check, NotLoggedIn, NotReady, Result, Service, Unsupported
from .gemini import Gemini
from .muse import Muse

SERVICES: list[Service] = [Muse(), Gemini()]


def get(key: str) -> Service:
    for s in SERVICES:
        if s.key == key:
            return s
    raise SystemExit(f"不認得的服務：{key}（可以用的：{'、'.join(s.key for s in SERVICES)}）")


__all__ = ["SERVICES", "Check", "NotLoggedIn", "NotReady", "Result", "Service", "Unsupported", "get"]
