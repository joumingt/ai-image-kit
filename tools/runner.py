"""換帳號、記錄誰用完了、印共同的訊息。服務（services/）自己只管「用第 n 個帳號做一次」。

say 是印訊息的函式：指令列用 print，視窗程式可以換成自己的（把訊息顯示在畫面上）。
step 是給程式看的進度（視窗程式用來標出正在用哪個帳號、最後是哪一種失敗）：
  step("start", n)、step("ok"／"limit"／"fail"／"skip", n)：用第 n 個帳號開始做、做的結果
  step("failed")：每個帳號都試過了；step("none")：沒有可以用的帳號；step("disabled")：每個帳號都停用了；
  step("unsupported")：這個服務不能做這件事
"""
import time
from pathlib import Path

from accounts import (account_order, accounts, disabled, enabled_accounts, last_usage_try, load_state, login_hint,
                      mark_spent, mark_used, note_usage_failed, record_login, save_usage)
from services import SERVICES, NotLoggedIn, NotReady, Service
import updater

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "img"
USAGE_MAX_AGE = 24 * 3600  # 一個帳號的用量一天最多為了挑帳號讀一次（讀到、讀不到、沒登入都算讀過）


def refresh_usage(svc: Service, account: int) -> bool:
    """重新讀這個帳號的剩餘額度並記下來；讀不到（沒登入、服務不支援、網站改版）就算了，不影響畫圖。
    讀不到也記下時間（沒登入的記成「沒登入」），一天內不再為了挑帳號去讀它。"""
    try:
        save_usage(svc.key, account, svc.usage(account))
    except NotLoggedIn:
        record_login(svc.key, account, False)
        return False
    except Exception:  # noqa: BLE001  NotReady（視窗開著）、Unsupported、網站改版…
        note_usage_failed(svc.key, account)
        return False
    record_login(svc.key, account, True)
    return True


def refresh_stale(svc: Service, say=print) -> None:
    """有兩個以上帳號時，挑帳號要靠剩餘額度：記下的數字太舊（或沒有）就先查一次。只有一個帳號不用挑，不查。
    確定沒登入、或讀不到用量的帳號，上次試過不到一天就不再試（不然每張圖都要多等）。"""
    found = enabled_accounts()
    if len(found) < 2:
        return
    now, state = time.time(), load_state()
    stale = [n for n in found if now - last_usage_try(svc.key, n, state) > USAGE_MAX_AGE]
    if not stale:
        return
    say(f"先看一下每個 {svc.name} 帳號還剩多少，好挑要用哪個（一天最多一次，大約 {len(stale) * 8} 秒）…")
    for n in stale:
        refresh_usage(svc, n)


def _no_step(kind: str, account: int | None = None) -> None:
    pass


def make(svc: Service, prompt: str, say=print, out_dir: Path = IMG, retry: bool = True,
         job: str = "draw", step=_no_step) -> tuple[int, list[Path]]:
    """照 accounts.account_order 的順序試帳號（有剩的輪流用；job="video" 是做影片），失敗就換下一個，成功就停。
    回傳 (結束代碼, 新檔案)。
    全部失敗、而且有帳號不是因為額度用完（可能是網站改版、工具要更新）：先看工具有沒有新版，換好就再做一次（retry）。
    影片的次數跟畫圖分開算：影片用完不會讓這個帳號不能畫圖（用完的紀錄記在「服務:video」）。"""
    video = job == "video"
    if video and not svc.makes_video:
        say(f"{svc.name} 不能做影片（可以做影片的：{'、'.join(s.name for s in SERVICES if s.makes_video)}）")
        step("unsupported")
        return 1, []
    spent_key = f"{svc.key}:video" if video else svc.key
    out_dir.mkdir(exist_ok=True)
    refresh_stale(svc, say)
    tried = failed = False
    for n in account_order(svc.key, spent_key):
        step("start", n)
        try:
            result = (svc.video if video else svc.draw)(n, prompt, out_dir, say)
        except NotReady as e:
            if isinstance(e, NotLoggedIn):  # 記下來：下次排到最後，不再先試它
                record_login(svc.key, n, False)
            say(f"{svc.label(n)}：跳過，{e}")
            step("skip", n)
            continue
        tried = True
        step(result.status, n)
        if result.status == "ok":
            mark_used(svc.key, n, spent_key)
            say("\n影片做好了：" if video else "\n畫好了：")
            for path in result.files:
                say(f"  {path}")
            return 0, result.files
        if result.status == "limit":
            refresh_usage(svc, n)  # 讀一下真正的用量，才知道什麼時候恢復
            mark_spent(spent_key, n)
        else:
            failed = True
        if result.message:
            say(result.message)
    if failed and retry:
        tool = updater.after_failure(svc.key, say)
        if tool:
            say("用新版再做一次…")
            if not tool.restart:
                return make(svc, prompt, say, out_dir, retry=False, job=job, step=step)
            if out_dir == IMG:  # 新版的 Python 套件要重開程式才會載入：用新版重跑一次同一個指令
                before = set(out_dir.iterdir())
                code = updater.rerun([job, "--via", svc.key, prompt])
                return code, sorted(set(out_dir.iterdir()) - before)
    if not tried and accounts() and not enabled_accounts():
        step("disabled")
        say("\n每個帳號都停用了：要恢復的話執行 kit accounts enable <編號>")
    elif not tried:
        step("none")
        say("\n" + svc.no_account_text())
    else:
        step("failed")
        say("\n" + (svc.all_failed_video_text() if video else svc.all_failed_text()))
    return 1, []


def check(svc: Service, say=print) -> int:
    """每個帳號一行：登入成功／沒有登入／沒有成功。有一個能用就回 0"""
    found = accounts()
    if not found:
        say(f"{svc.name}：沒有登入（{login_hint()}）")
        return 1
    off = disabled()
    ok = 0
    for n in found:
        if n in off:
            say(f"{svc.label(n)}：已停用，跳過（要恢復：kit accounts enable {n}）")
            continue
        c = svc.check(n, say)
        if c.status != "fail":
            record_login(svc.key, n, c.status == "ok")
        if c.status == "ok":
            ok += 1
            say(f"{svc.label(n)}：登入成功")
        elif c.status == "no_login":
            say(f"{svc.label(n)}：沒有登入（{c.detail}）")
        else:
            say(f"{svc.label(n)}：沒有成功（{c.detail}）")
    return 0 if ok else 1
