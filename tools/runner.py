"""換帳號、記錄誰用完了、印共同的訊息。服務（services/）自己只管「用第 n 個帳號做一次」。

say 是印訊息的函式：指令列用 print，視窗程式可以換成自己的（把訊息顯示在畫面上）。
"""
from pathlib import Path

from accounts import account_order, accounts, login_hint, mark_ok, mark_spent
from services import NotReady, Service

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "img"


def make(svc: Service, prompt: str, say=print, out_dir: Path = IMG) -> tuple[int, list[Path]]:
    """照順序用每個帳號試著畫一張，成功就停。回傳 (結束代碼, 新檔案)"""
    out_dir.mkdir(exist_ok=True)
    tried = False
    for n in account_order(svc.key):
        try:
            result = svc.draw(n, prompt, out_dir, say)
        except NotReady as e:
            say(f"{svc.label(n)}：跳過，{e}")
            continue
        tried = True
        if result.status == "ok":
            mark_ok(svc.key, n)
            say("\n畫好了：")
            for path in result.files:
                say(f"  {path}")
            return 0, result.files
        if result.status == "limit":
            mark_spent(svc.key, n)
        if result.message:
            say(result.message)
    say("\n" + (svc.all_failed_text() if tried else svc.no_account_text()))
    return 1, []


def check(svc: Service, say=print) -> int:
    """每個帳號一行：登入成功／沒有登入／沒有成功。有一個能用就回 0"""
    found = accounts()
    if not found:
        say(f"{svc.name}：沒有登入（{login_hint()}）")
        return 1
    ok = 0
    for n in found:
        c = svc.check(n, say)
        if c.status == "ok":
            ok += 1
            say(f"{svc.label(n)}：登入成功")
        elif c.status == "no_login":
            say(f"{svc.label(n)}：沒有登入（{c.detail}）")
        else:
            say(f"{svc.label(n)}：沒有成功（{c.detail}）")
    return 0 if ok else 1
