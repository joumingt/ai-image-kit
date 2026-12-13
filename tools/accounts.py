"""帳號：一個帳號一個「專用的 Chrome 身分」，加上每個帳號的狀態（哪個服務今天用完了…）。

第 1 個帳號的身分資料夾是 %USERPROFILE%\\.ai-chrome，第 2 個是 .ai-chrome-2，依此類推（kit.ps1 login 2 開第 2 個）。
每個身分裡登入一組各服務的帳號（Muse、Google…）；畫圖時照順序試，額度用完就換下一個。
狀態記在 .ai-chrome-state.json（只有帳號編號、日期這類資料，沒有登入資料）。
要換資料夾：設環境變數 AI_CHROME_PROFILE。
"""
import datetime
import json
import os
from pathlib import Path

PROFILE = Path(os.environ.get("AI_CHROME_PROFILE") or Path.home() / ".ai-chrome")
MAX_ACCOUNTS = 9
STATE = PROFILE.with_name(PROFILE.name + "-state.json")


def profile(account: int = 1) -> Path:
    """第幾個帳號的專用 Chrome 身分資料夾"""
    return PROFILE if account == 1 else PROFILE.with_name(f"{PROFILE.name}-{account}")


def accounts() -> list[int]:
    """已經建立過專用 Chrome 身分的帳號編號（照順序）"""
    return [n for n in range(1, MAX_ACCOUNTS + 1) if profile(n).is_dir()]


def _today() -> str:
    return datetime.date.today().isoformat()


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    try:
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass  # 記不下來只是下次會先試到用完的帳號，不影響畫圖


def account_order(service: str) -> list[int]:
    """畫圖時試帳號的順序：今天還沒用完的照編號在前，今天用完的排最後（全部用完也還是會試，可能已經恢復）"""
    spent = load_state().get(service, {})
    return sorted(accounts(), key=lambda n: (spent.get(str(n)) == _today(), n))


def mark_spent(service: str, account: int) -> None:
    """記下這個帳號今天的額度用完了"""
    state = load_state()
    state.setdefault(service, {})[str(account)] = _today()
    save_state(state)


def mark_ok(service: str, account: int) -> None:
    """這個帳號畫成功了：拿掉用完的紀錄"""
    state = load_state()
    if state.get(service, {}).pop(str(account), None) is not None:
        save_state(state)


LIMIT_WORDS = ("limit", "quota", "credit", "insufficient", "exceed", "token", "額度", "用完", "上限", "不足", "已達")


def looks_like_limit(text: str) -> bool:
    """回覆看起來是額度用完（不是描述被拒絕）"""
    low = (text or "").lower()
    return any(w in low for w in LIMIT_WORDS)


def login_hint(account: int = 1) -> str:
    cmd = "tools/kit.ps1 login" if account == 1 else f"tools/kit.ps1 login {account}"
    return f"請跟 AI 說「幫我重新登入」（或執行 {cmd}），在新的 Chrome 視窗裡登入，登入好關掉視窗"
