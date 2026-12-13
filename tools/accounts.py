"""帳號：一個帳號一個「專用的 Chrome 身分」，加上每個帳號的狀態（剩餘額度、哪個服務用完了到什麼時候…）。

第 1 個帳號的身分資料夾是 %USERPROFILE%\\.ai-chrome，第 2 個是 .ai-chrome-2，依此類推（kit.ps1 login 2 開第 2 個）。
每個身分裡登入一組各服務的帳號（Muse、Google…）。畫圖時有剩的帳號輪流用（最久沒用的先用），快用完的等別的都不行才用；
用完的帳號記下真正恢復的時間（Muse 每週、Gemini 5 小時或每週），在那之前排到最後；確定沒登入的排在最最後，等重新登入。
狀態記在 .ai-chrome-state.json（只有帳號編號、數字、時間這類資料，沒有登入資料）。
要換資料夾：設環境變數 AI_CHROME_PROFILE。
"""
import datetime
import json
import os
import time
from pathlib import Path

from locks import file_lock

PROFILE = Path(os.environ.get("AI_CHROME_PROFILE") or Path.home() / ".ai-chrome")
MAX_ACCOUNTS = 9
STATE = PROFILE.with_name(PROFILE.name + "-state.json")
LOW = 20  # 剩不到 20% 算「快用完」：別的帳號都不行才用它（20% 以上的帳號輪流用）


def profile(account: int = 1) -> Path:
    """第幾個帳號的專用 Chrome 身分資料夾"""
    return PROFILE if account == 1 else PROFILE.with_name(f"{PROFILE.name}-{account}")


def accounts() -> list[int]:
    """已經建立過專用 Chrome 身分的帳號編號（照順序）"""
    return [n for n in range(1, MAX_ACCOUNTS + 1) if profile(n).is_dir()]


def _tomorrow() -> float:
    """明天 0 點（不知道什麼時候恢復時，先當作隔天）"""
    day = datetime.date.today() + datetime.timedelta(days=1)
    return datetime.datetime.combine(day, datetime.time()).timestamp()


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    """整個檔案一次換掉（先寫暫存檔再改名），別的程式不會讀到寫一半的檔案"""
    try:
        tmp = STATE.with_name(STATE.name + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, STATE)
    except OSError:
        pass  # 記不下來只是下次會先試到用完的帳號，不影響畫圖


def _state_lock():
    """視窗程式和 AI 可能同時改狀態：改之前先鎖住（最多等 5 秒，等不到就照樣改）"""
    return file_lock(STATE.with_name(STATE.name + ".lock"), wait=5)


def update_state(change) -> None:
    """讀出狀態、交給 change(state) 改、再存回去（整段鎖住）"""
    with _state_lock():
        state = load_state()
        change(state)
        save_state(state)


def save_usage(service: str, account: int, usage: dict) -> None:
    """記下這個帳號這個服務的剩餘額度（只有數字和時間，沒有登入資料）"""
    def change(state):
        state.setdefault("usage", {}).setdefault(service, {})[str(account)] = {**usage, "checked_at": time.time()}
    update_state(change)


def cached_usage(service: str, account: int) -> dict | None:
    """上次記下的剩餘額度（沒有就 None）"""
    return load_state().get("usage", {}).get(service, {}).get(str(account))


def spent_until(service: str, account: int, state: dict | None = None) -> float:
    """這個帳號這個服務「用完了」要到什麼時候（unix 秒；0＝沒有用完的紀錄）"""
    state = load_state() if state is None else state
    value = state.get("spent", {}).get(service, {}).get(str(account))
    if value is None:  # 舊版的紀錄：{"muse": {"1": "2026-12-13"}}＝那天用完，隔天恢復
        legacy = state.get(service, {}).get(str(account))
        if isinstance(legacy, str):
            try:
                day = datetime.date.fromisoformat(legacy) + datetime.timedelta(days=1)
                return datetime.datetime.combine(day, datetime.time()).timestamp()
            except ValueError:
                return 0
        return 0
    return float(value)


def remaining(usage: dict | None, now: float | None = None) -> int | None:
    """記下的用量裡最少的那個時段還剩幾 %（已經過了重置時間的時段當作 100）；沒有資料就 None"""
    if not usage or usage.get("unlimited"):
        return None if not usage else 100
    now = now or time.time()
    left = []
    for w in usage.get("windows", []):
        if w.get("used") is None:
            continue
        reset = w.get("resets_at")
        left.append(100 if reset and reset <= now else max(0, 100 - int(w["used"])))
    return min(left) if left else None


def known_no_login(service: str, account: int, state: dict | None = None) -> bool:
    """這個帳號確定沒登入嗎：最近一次檢查是「沒登入」，而且比記下的用量新（之後讀得到用量就是有登入了）。
    重新登入、檢查成功（kit check、畫成功、讀到用量）就不算了。"""
    state = load_state() if state is None else state
    login = last_login(service, account, state)
    if not login or login.get("ok"):
        return False
    usage = state.get("usage", {}).get(service, {}).get(str(account)) or {}
    return login.get("at", 0) >= usage.get("checked_at", 0)


def account_groups(service: str, spent_key: str | None = None) -> tuple[list[int], list[int]]:
    """畫圖時試帳號的順序，分成兩組：(可以先用的, 最後才試的)。排在前面的先試，失敗就換下一個：
    可以先用的：
    1. 有剩的（20% 以上，或不知道剩多少）輪流用：最久沒用的先用（沒用過的最先），一樣就剩多的、編號小的先。
       剩多少的數字一天才重新讀一次，用「剩最多的先」會一整天都用同一個帳號，所以有剩的就輪流。
    2. 快用完的（不到 20%）：剩多的先。
    最後才試的（別的都不行才試；一次畫好幾張時也不會先拿來同時畫）：
    3. 用完的（有用完的紀錄還沒到恢復時間，或記下的用量是 0）：最快恢復的先（全部用完也還是會試，可能已經恢復）。
    4. 確定沒登入的（known_no_login）：最後，等重新登入。
    spent_key：「用完」另外記的名字（影片的次數跟畫圖分開算，例如 "gemini:video"），剩多少、登入、輪流還是看 service 的。"""
    state, now = load_state(), time.time()
    usage = state.get("usage", {}).get(service, {})
    used = state.get("used", {}).get(service, {})
    ready, low, spent, no_login = [], [], [], []
    for n in enabled_accounts(state):
        left = remaining(usage.get(str(n)), now)
        until = spent_until(spent_key or service, n, state)
        last = float(used.get(str(n), 0))
        if known_no_login(service, n, state):
            no_login.append((n,))
        elif until > now or left == 0:
            spent.append((until, n))
        elif left is not None and left < LOW:
            low.append((-left, last, n))
        else:
            ready.append((last, -(100 if left is None else left), n))

    def flat(*groups):
        return [item[-1] for group in groups for item in sorted(group)]
    return flat(ready, low), flat(spent, no_login)


def account_order(service: str, spent_key: str | None = None) -> list[int]:
    """畫一張時試帳號的順序：account_groups 的兩組接起來"""
    first, last = account_groups(service, spent_key)
    return first + last


def _reset_guess(usage: dict | None, now: float) -> float | None:
    """額度用完時，從記下的用量找出「真的用完了」（95% 以上）的時段，取最晚恢復的那個。
    記下的用量沒有顯示用完（數字太舊、或是用量看不到的限制，例如 Gemini 每天能畫幾張）就回 None：當作隔天恢復，
    免得把只是 5 小時用完的帳號停好幾天。"""
    windows = [w for w in (usage or {}).get("windows", [])
               if (w.get("resets_at") or 0) > now and (w.get("used") or 0) >= 95]
    return float(max(w["resets_at"] for w in windows)) if windows else None


def mark_spent(service: str, account: int, until: float | None = None) -> None:
    """記下這個帳號這個服務額度用完了，到 until 才恢復（沒給就從記下的用量猜，猜不到就當作隔天）"""
    now = time.time()
    until = until or _reset_guess(cached_usage(service, account), now) or _tomorrow()

    def change(state):
        state.setdefault("spent", {}).setdefault(service, {})[str(account)] = until
        state.get(service, {}).pop(str(account), None)  # 拿掉舊版的紀錄
    update_state(change)


def mark_used(service: str, account: int, spent_key: str | None = None) -> None:
    """這個帳號剛做成功：拿掉用完的紀錄、記下這次用的時間（輪流用）、記下有登入（一次存好）"""
    key, now = str(account), time.time()

    def change(s):
        s.get("spent", {}).get(spent_key or service, {}).pop(key, None)
        legacy = s.get(spent_key or service)
        if isinstance(legacy, dict):  # 舊版的用完紀錄
            legacy.pop(key, None)
        s.setdefault("used", {}).setdefault(service, {})[key] = now
        s.setdefault("login", {}).setdefault(service, {})[key] = {"ok": True, "at": now}
        (s.get("usage_tried") or {}).get(service, {}).pop(key, None)
    update_state(change)


def note_usage_failed(service: str, account: int) -> None:
    """讀不到這個帳號的用量（網站改版、服務不支援、視窗開著…）：記下時間，一天內不再為了挑帳號去讀"""
    update_state(lambda s: s.setdefault("usage_tried", {}).setdefault(service, {}).__setitem__(str(account), time.time()))


def last_usage_try(service: str, account: int, state: dict | None = None) -> float:
    """上次為了這個帳號的用量做了什麼的時間：讀到、讀不到、或確定沒登入（取最新的那個；都沒有就 0）"""
    state = load_state() if state is None else state
    key = str(account)
    times = [(state.get("usage", {}).get(service, {}).get(key) or {}).get("checked_at", 0),
             (state.get("usage_tried") or {}).get(service, {}).get(key, 0)]
    login = last_login(service, account, state)
    if login and not login.get("ok"):
        times.append(login.get("at", 0))
    return float(max(times))


# ---- 帳號管理：名字、停用、移除（kit accounts）----

def name_of(account: int, state: dict | None = None) -> str:
    return ((load_state() if state is None else state).get("names") or {}).get(str(account), "")


def display(account: int, state: dict | None = None) -> str:
    """「帳號 2（公司的）」"""
    name = name_of(account, state)
    return f"帳號 {account}（{name}）" if name else f"帳號 {account}"


def set_name(account: int, name: str) -> None:
    def change(state):
        names = state.setdefault("names", {})
        if name:
            names[str(account)] = name
        else:
            names.pop(str(account), None)
    update_state(change)


def disabled(state: dict | None = None) -> set[int]:
    return {int(n) for n in (load_state() if state is None else state).get("disabled", [])}


def set_disabled(account: int, flag: bool) -> None:
    def change(state):
        items = {int(n) for n in state.get("disabled", [])}
        (items.add if flag else items.discard)(account)
        state["disabled"] = sorted(items)
    update_state(change)


def enabled_accounts(state: dict | None = None) -> list[int]:
    """沒有停用的帳號（畫圖、查用量只用這些）"""
    off = disabled(state)
    return [n for n in accounts() if n not in off]


def next_free() -> int | None:
    """新增帳號用的編號：最小的空號（移除後留下的空號可以再用）；滿了就 None"""
    return next((n for n in range(1, MAX_ACCOUNTS + 1) if not profile(n).exists()), None)


def in_use(account: int) -> bool:
    """這個帳號的專用 Chrome 現在開著嗎（Chrome 開著時會把身分資料夾裡的 lockfile 鎖住）"""
    lock = profile(account) / "lockfile"
    if not lock.exists():
        return False
    try:
        lock.unlink()  # 沒人用的話刪得掉（Chrome 下次開會再建）
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def record_login(service: str, account: int, ok: bool) -> None:
    """記下最近一次檢查的結果（kit accounts 不用重新檢查就能列出來；沒登入的帳號挑帳號時排最後）。
    登入成功時也拿掉「讀不到用量」的時間：剛重新登入的帳號，下次畫圖前就會讀它的用量。"""
    def change(s):
        s.setdefault("login", {}).setdefault(service, {})[str(account)] = {"ok": ok, "at": time.time()}
        if ok:
            (s.get("usage_tried") or {}).get(service, {}).pop(str(account), None)
    update_state(change)


def last_login(service: str, account: int, state: dict | None = None) -> dict | None:
    return ((load_state() if state is None else state).get("login") or {}).get(service, {}).get(str(account))


def forget(account: int) -> None:
    """移除帳號後，把它的名字、停用、用量、用完紀錄、登入紀錄都清掉"""
    key = str(account)

    def change(state):
        (state.get("names") or {}).pop(key, None)
        state["disabled"] = [n for n in state.get("disabled", []) if int(n) != account]
        for group in ("usage", "spent", "login", "used", "usage_tried"):
            for per_service in (state.get(group) or {}).values():
                per_service.pop(key, None)
    update_state(change)


def remove_account(account: int) -> str | None:
    """移除帳號（kit accounts remove、視窗程式共用）：專用 Chrome 身分丟到資源回收筒，再清掉它的狀態。
    成功回 None；"open"＝那個帳號的專用 Chrome 視窗還開著；"failed"＝沒有移除成功（多半是檔案被鎖住，重新開機就好）"""
    folder = profile(account)
    lock = folder.with_name(folder.name + ".lock")  # chrome_login.py 排隊用的鎖：背景正在讀這個帳號就等它讀完
    with file_lock(lock, wait=120):
        if in_use(account):
            return "open"
        if not to_recycle_bin(folder):
            return "failed"
        forget(account)
    for f in [lock, *folder.parent.glob(f"{folder.name}.*.lock")]:  # 鎖檔（還有 runner.py 的帳號鎖）留著也沒關係，刪得掉就刪
        try:
            f.unlink(missing_ok=True)
        except OSError:
            pass
    return None


def to_recycle_bin(path: Path) -> bool:
    """把資料夾丟到資源回收筒（不是直接刪掉，後悔還拿得回來）。成功回 True"""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, str(path) + "\0", None,
                         FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return rc == 0 and not op.fAnyOperationsAborted and not path.exists()


LIMIT_WORDS = ("limit", "quota", "credit", "insufficient", "exceed", "token", "額度", "用完", "上限", "不足", "已達")


def looks_like_limit(text: str) -> bool:
    """回覆看起來是額度用完（不是描述被拒絕）"""
    low = (text or "").lower()
    return any(w in low for w in LIMIT_WORDS)


def login_hint(account: int = 1) -> str:
    cmd = "tools/kit.ps1 login" if account == 1 else f"tools/kit.ps1 login {account}"
    return f"請跟 AI 說「幫我重新登入」（或執行 {cmd}），在新的 Chrome 視窗裡登入，登入好關掉視窗"
