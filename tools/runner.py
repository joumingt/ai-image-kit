"""換帳號、記錄誰用完了、印共同的訊息。服務（services/）自己只管「用第 n 個帳號做一次」。

say 是印訊息的函式：指令列用 print，視窗程式可以換成自己的（把訊息顯示在畫面上）。
step 是給程式看的進度（視窗程式用來標出正在用哪個帳號、最後是哪一種失敗）：
  step("start", n)、step("ok"／"limit"／"fail"／"skip", n)：用第 n 個帳號開始做、做的結果
  step("failed")：每個帳號都試過了；step("none")：沒有可以用的帳號；step("disabled")：每個帳號都停用了；
  step("unsupported")：這個服務不能做這件事
一次畫好幾張（make_many）時，跟某一張有關的 step 多一個 item（第幾張，從 1 算）：step("start", n, 2)；
  step("ok", n, 2, files=[檔案])：第 2 張畫好了（已經搬進 img）；
  step("gave_up", None, 2, why=原因)：第 2 張每個帳號都試過了、沒畫出來（其他張可能有畫好）
"""
import math
import os
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from accounts import (account_groups, account_order, accounts, disabled, enabled_accounts, last_usage_try, load_state,
                      login_hint, mark_spent, mark_used, note_usage_failed, record_login, save_usage)
from services import SERVICES, NotLoggedIn, NotReady, Result, Service
import updater

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "img"
USAGE_MAX_AGE = 24 * 3600  # 一個帳號的用量一天最多為了挑帳號讀一次（讀到、讀不到、沒登入都算讀過）
MAX_BATCH = 10  # 一次最多畫幾張（免得一不小心用掉太多額度）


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


def _no_step(kind: str, account: int | None = None, item: int | None = None, **extra) -> None:
    pass


def _give_up(svc: Service, video: bool, tried: bool, say, step) -> None:
    """一個帳號都沒做出來：說清楚是沒有帳號、都停用了、還是每個帳號都試過了"""
    if not tried and accounts() and not enabled_accounts():
        step("disabled")
        say("\n每個帳號都停用了：要恢復的話執行 kit accounts enable <編號>")
    elif not tried:
        step("none")
        say("\n" + svc.no_account_text())
    else:
        step("failed")
        say("\n" + (svc.all_failed_video_text() if video else svc.all_failed_text()))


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
    _give_up(svc, video, tried, say, step)
    return 1, []


@dataclass
class Piece:
    """一次畫好幾張裡的一張"""
    index: int                                    # 第幾張（從 1 算）
    prompt: str
    files: list[Path] = field(default_factory=list)
    tried: set[int] = field(default_factory=set)  # 這張試過、沒給圖的帳號（這張不再給它畫，別張照樣可以）
    why: str = ""                                 # 沒畫出來的原因（最後一個帳號的訊息）
    tool_trouble: bool = False                    # 有帳號不是因為額度用完而失敗（可能是網站改版、工具要更新）


def _reason(message: str) -> str:
    """「Muse 帳號 2：沒有收到圖，換下一個帳號試試」→「Muse 帳號 2：沒有收到圖」（最後說沒畫出來的原因時用）"""
    return re.sub(r"，換下一個帳號.*$", "", message or "")


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def _move_into(files: list[Path], out_dir: Path) -> list[Path]:
    """把一張的檔案從它自己的暫存資料夾搬進 img，回傳搬進去的（新的）檔案。
    img 裡已經有同名、內容也一樣的就不搬（Muse 的回覆有時會帶上同一個對話裡之前的圖：畫一張時會因為檔案已經有了而略過）；
    同名但內容不一樣（例如 Gemini 用時間當檔名）就加 -2、-3，不蓋掉別的檔案。"""
    moved = []
    for src in files:
        dest, k = out_dir / src.name, 1
        while dest.exists():
            if _same_file(src, dest):
                break
            k += 1
            dest = out_dir / f"{src.stem}-{k}{src.suffix}"
        if dest.exists():
            continue
        try:
            os.replace(src, dest)
        except OSError:
            try:
                shutil.move(str(src), str(dest))
            except OSError:
                continue
        moved.append(dest)
    return moved


def make_many(svc: Service, prompts: list[str], say=print, out_dir: Path = IMG, retry: bool = True,
              job: str = "draw", step=_no_step) -> tuple[int, list[Path]]:
    """一次畫好幾張（kit draw --count、--and）：分給不同帳號同時畫，每個帳號一次一張，帳號不夠就排隊。
    - 挑帳號跟畫一張一樣（accounts.account_groups）：有剩的輪流；用完的、沒登入的不拿來同時畫，
      某一張在每個可以先用的帳號都沒畫出來，才拿它們試。
    - 一個帳號額度用完、沒登入、視窗開著：這次不再用它，它手上那張交給別的帳號。
    - 一個帳號沒給圖（例如描述被拒絕）：那一張換別的帳號畫，這個帳號照樣畫別張。
    - 每張畫在自己的暫存資料夾（img 裡的 .drawing-…），畫好才搬進 img：同時畫的檔案不會被算到別張去。
    回傳 (結束代碼, 新檔案)：0＝全部畫好、2＝畫好一部分、1＝一張都沒有。只有一張就跟 make 一樣。"""
    if len(prompts) == 1:
        return make(svc, prompts[0], say, out_dir, retry, job, step)
    video = job == "video"
    if video and not svc.makes_video:
        say(f"{svc.name} 不能做影片（可以做影片的：{'、'.join(s.name for s in SERVICES if s.makes_video)}）")
        step("unsupported")
        return 1, []
    spent_key = f"{svc.key}:video" if video else svc.key
    unit, made, missed = ("支", "做好了", "沒做出來") if video else ("張", "畫好了", "沒畫出來")
    out_dir.mkdir(exist_ok=True)
    talk = threading.Lock()  # 好幾個帳號同時在畫：一次印一行，不會混在一起

    def say_(msg: str) -> None:
        with talk:
            say(msg)

    def step_(kind: str, n: int | None = None, item: int | None = None, **extra) -> None:
        with talk:
            step(kind, n, item, **extra)

    refresh_stale(svc, say)
    pieces = [Piece(i + 1, p) for i, p in enumerate(prompts)]
    first, last = account_groups(svc.key, spent_key)
    hands = min(len(pieces), len(first) or (1 if last else 0))
    if hands:
        rounds = math.ceil(len(pieces) / hands) * (2 if video else 1)
        say(f"一次{'做' if video else '畫'} {len(pieces)} {unit}：分給 {hands} 個帳號同時{'做' if video else '畫'}，"
            f"每個帳號一次一{unit}（大約要等 {rounds} 分鐘）…")
    tried_any = False
    quiet, svc.quiet = svc.quiet, True  # 工具的原始回覆不印（好幾個帳號同時在畫，印出來會混在一起）
    try:
        tried_any = _schedule(svc, pieces, out_dir, video, spent_key, say_, step_)
        failed = [p for p in pieces if not p.files]
        if failed and retry and any(p.tool_trouble for p in failed):
            tool = updater.after_failure(svc.key, say)
            if tool and not tool.restart:
                say(f"用新版再{'做' if video else '畫'}一次{missed}的…")
                for p in failed:
                    p.tried.clear()
                    p.tool_trouble = False
                _schedule(svc, failed, out_dir, video, spent_key, say_, step_)
            elif tool and out_dir == IMG:  # 新版的 Python 套件要重開程式才會載入：用新版重跑沒畫好的那幾張
                say(f"用新版再{'做' if video else '畫'}一次{missed}的…")
                before = set(out_dir.iterdir())
                again = [word for p in failed for word in ("--and", p.prompt)][1:]
                code = updater.rerun([job, "--via", svc.key, *again])
                extra = sorted(set(out_dir.iterdir()) - before)
                done = [f for p in pieces for f in p.files] + extra
                return (0 if code == 0 else 2 if done else 1), done
    finally:
        svc.quiet = quiet
    files = [f for p in pieces for f in p.files]
    failed = [p for p in pieces if not p.files]
    if files:
        say(f"\n{len(pieces)} {unit}都{made}：" if not failed else
            f"\n{made} {len(pieces) - len(failed)} {unit}（共 {len(pieces)} {unit}）：")
        for path in files:
            say(f"  {path}")
    for p in failed:
        say(f"第 {p.index} {unit}{missed}：{p.why or '沒有帳號可以用'}")
    if not files:
        _give_up(svc, video, tried_any, say, step)
        return 1, []
    return (2 if failed else 0), files


def _schedule(svc: Service, pieces: list[Piece], out_dir: Path, video: bool, spent_key: str, say, step) -> bool:
    """把 pieces 分給帳號畫（每個帳號一次一張），全部畫好或放棄才回來。有用到哪個帳號就回 True"""
    unit = "支" if video else "張"
    cond = threading.Condition()
    busy: set[int] = set()   # 正在畫的帳號
    dead: set[int] = set()   # 這次不再用的帳號：額度用完、沒登入、視窗開著
    waiting = list(pieces)   # 還沒畫好、也還沒放棄的（照第幾張排）
    running = 0
    tried_any = False

    def choose(piece: Piece) -> int | None:
        """這張現在交給哪個帳號：帳號編號；None＝等有帳號空下來；0＝沒有帳號可以試了（放棄這張）"""
        for group in account_groups(svc.key, spent_key):
            left = [n for n in group if n not in dead and n not in piece.tried]
            if left:  # 可以先用的帳號還有沒試過的：等它們空下來，不先拿用完的、沒登入的同時畫
                return next((n for n in left if n not in busy), None)
        return 0

    def work(piece: Piece, n: int) -> None:
        nonlocal running, tried_any
        tag, label = f"第 {piece.index} {unit}：", svc.label(n)
        outcome, result, why = "fail", None, ""
        tmp = None
        try:
            tmp = Path(tempfile.mkdtemp(prefix=".drawing-", dir=out_dir))
            step("start", n, piece.index)
            try:
                result = (svc.video if video else svc.draw)(n, piece.prompt, tmp, lambda msg: say(tag + msg))
            except NotReady as e:
                if isinstance(e, NotLoggedIn):
                    record_login(svc.key, n, False)
                outcome, why = "skip", f"{label}：{e}"
                say(f"{tag}{label}：跳過，{e}")
                step("skip", n, piece.index)
            except Exception as e:  # noqa: BLE001  一張出錯不要讓其他張停下來
                result = Result("fail", message=f"{label}：出錯了（{type(e).__name__}: {e}）")
            if result is not None:
                outcome, why = result.status, _reason(result.message)
                if outcome != "ok":  # 做好的等搬進 img 再說（可能只有之前就有的檔案）
                    step(outcome, n, piece.index)
                if outcome == "limit":
                    refresh_usage(svc, n)  # 讀一下真正的用量，才知道什麼時候恢復
                    mark_spent(spent_key, n)
                elif outcome == "ok":
                    mark_used(svc.key, n, spent_key)
                if result.message and outcome != "ok":
                    say(tag + result.message)
        except Exception as e:  # noqa: BLE001  暫存資料夾開不起來這類
            outcome, why = "fail", f"{label}：出錯了（{type(e).__name__}: {e}）"
        finally:
            with cond:
                busy.discard(n)
                running -= 1
                tried_any = tried_any or outcome != "skip"
                if outcome == "ok" and result is not None:
                    piece.files = _move_into(result.files, out_dir)
                    if piece.files:
                        step("ok", n, piece.index, files=[str(f) for f in piece.files])
                    else:
                        step("fail", n, piece.index)
                    if not piece.files:  # 只有之前就有的檔案：等於沒給新的圖
                        why = f"{label}：沒有收到新的{'影片' if video else '圖'}"
                        say(tag + why + "，換下一個帳號試試")
                if piece.files:
                    say(f"{tag}{'做' if video else '畫'}好了（{label}）")
                else:
                    piece.why = why or piece.why
                    if outcome in ("limit", "skip"):
                        dead.add(n)
                    else:
                        piece.tried.add(n)
                        piece.tool_trouble = True
                    waiting.append(piece)
                    waiting.sort(key=lambda p: p.index)
                if tmp:  # 這張的暫存資料夾（不是這張的檔案也一起清掉）
                    shutil.rmtree(tmp, ignore_errors=True)
                cond.notify_all()

    with cond:
        while waiting or running:
            for piece in list(waiting):
                n = choose(piece)
                if n is None:
                    continue
                waiting.remove(piece)
                if n == 0:
                    step("gave_up", None, piece.index, why=piece.why or "沒有帳號可以用")
                    continue
                busy.add(n)
                running += 1
                threading.Thread(target=work, args=(piece, n), daemon=True).start()
            if waiting or running:
                cond.wait(timeout=5)
    return tried_any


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
