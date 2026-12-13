"""剩餘額度：每個帳號、每個服務讀一次（或用上次記下的），排成給人看的表格或給程式讀的 JSON。

給人看的時候一律講「還剩多少」：條越滿＝剩越多，旁邊寫白話（還很多／剩一半左右／剩不多／快用完了／用完了）和恢復時間。
"""
import datetime
import time
import unicodedata

from accounts import accounts, cached_usage, disabled, load_state, name_of, record_login, save_usage
from services import SERVICES, NotLoggedIn, NotReady, Unsupported

WEEKDAY = "一二三四五六日"
BAR = 20


def remaining_words(remaining: int) -> str:
    if remaining <= 0:
        return "用完了"
    if remaining < 15:
        return "快用完了"
    if remaining < 40:
        return "剩不多"
    if remaining < 70:
        return "剩一半左右"
    return "還很多"


def when_text(ts: float | None, now: float | None = None) -> str:
    """恢復時間：今天 16:08／明天 09:00／12/17（四）"""
    if not ts:
        return ""
    at = datetime.datetime.fromtimestamp(ts)
    today = datetime.datetime.fromtimestamp(now or time.time()).date()
    if at.date() == today:
        return f"今天 {at:%H:%M}"
    if at.date() == today + datetime.timedelta(days=1):
        return f"明天 {at:%H:%M}"
    return f"{at.month}/{at.day}（{WEEKDAY[at.weekday()]}）"


def bar(remaining: int) -> str:
    full = round(max(0, min(100, remaining)) * BAR / 100)
    return "█" * full + "░" * (BAR - full)


def _enrich(usage: dict) -> dict:
    """幫每個時段補上 remaining（剩幾 %）、words（白話）、resets_text（恢復時間的白話）"""
    now = time.time()
    for w in usage.get("windows", []):
        used = w.get("used")
        if w.get("resets_at") and w["resets_at"] <= now:
            used = 0  # 已經過了重置時間：上次記下的數字不準了，當作恢復了
        w["remaining"] = None if used is None else max(0, 100 - used)
        w["words"] = "" if used is None else remaining_words(w["remaining"])
        w["resets_text"] = when_text(w.get("resets_at"), now)
    return usage


def read_one(svc, account: int, fresh: bool = True) -> dict:
    """一個帳號一個服務的狀態：status＝ok／no_login／not_ready（例如視窗還開著）／unsupported／error／unknown"""
    if not fresh:
        cached = cached_usage(svc.key, account)
        return _enrich({"status": "ok", **cached}) if cached else {"status": "unknown"}
    for attempt in (1, 2):  # 偶爾網頁慢、沒等到：再試一次
        try:
            usage = svc.usage(account)
            break
        except NotReady as e:
            detail = str(e)
            status = "no_login" if isinstance(e, NotLoggedIn) or "還沒登入" in detail else "not_ready"
            if status == "no_login":
                record_login(svc.key, account, False)
            return {"status": status, "detail": detail}
        except Unsupported:
            return {"status": "unsupported"}
        except Exception as e:  # noqa: BLE001  網站改版、網路不通…：不讓整個指令失敗
            if attempt == 2:
                return {"status": "error", "detail": f"{type(e).__name__}: {e}"}
    save_usage(svc.key, account, usage)
    record_login(svc.key, account, True)
    return _enrich({"status": "ok", **usage, "checked_at": time.time()})


def collect(fresh: bool = True, services=None, only: list[int] | None = None) -> list[dict]:
    """每個帳號一筆：{"account": 2, "name": "公司的", "disabled": False, "services": {...}}；停用的帳號不查"""
    services = services or SERVICES
    state = load_state()
    off = disabled(state)
    rows = []
    for n in only or accounts():
        row = {"account": n, "name": name_of(n, state), "disabled": n in off, "services": {}}
        if n not in off:
            row["services"] = {svc.key: read_one(svc, n, fresh) for svc in services}
        rows.append(row)
    return rows


def _width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)


def _pad(s: str, width: int) -> str:
    return s + " " * max(0, width - _width(s))


def render(rows: list[dict], services=None) -> str:
    services = services or SERVICES
    names = {s.key: s.name for s in services}
    name_w = max(_width(n) for n in names.values()) + 2
    lines = []
    for row in rows:
        title = f"帳號 {row['account']}" + (f"（{row['name']}）" if row.get("name") else "")
        if row.get("disabled"):
            lines.append(f"{title}：已停用（不查、也不拿來畫圖；要恢復：kit accounts enable {row['account']}）")
            continue
        lines.append(title)
        for key, info in row["services"].items():
            head = "  " + _pad(names.get(key, key), name_w)
            status = info["status"]
            if status == "ok":
                plan = info.get("plan") or ""
                if info.get("unlimited"):
                    lines.append(head + _pad(plan, 10) + "沒有上限")
                    continue
                windows = info.get("windows") or []
                if not windows:
                    lines.append(head + _pad(plan, 10) + "看不到剩多少")
                    continue
                for i, w in enumerate(windows):
                    prefix = head + _pad(plan, 10) if i == 0 else " " * (2 + name_w + 10)
                    if w.get("remaining") is None:
                        lines.append(prefix + _pad(w["label"], 8) + "看不到剩多少")
                        continue
                    text = w.get("resets_text") or ""
                    reset = (f"{text} 恢復" if text[-1:].isdigit() else f"{text}恢復") if text else ""
                    lines.append(prefix + _pad(w["label"], 8) + bar(w["remaining"]) + "  "
                                 + _pad(f"剩 {w['remaining']}%", 9) + _pad(w["words"], 12) + reset)
            elif status == "no_login":
                lines.append(head + "沒有登入")
            elif status == "not_ready":
                lines.append(head + f"現在讀不到（{info['detail']}）")
            elif status == "unsupported":
                lines.append(head + "這個服務看不到剩多少")
            elif status == "unknown":
                lines.append(head + "還沒查過（執行 kit status 查一次）")
            else:
                lines.append(head + "暫時看不到剩多少（網站可能改版了，畫圖照常）")
    return "\n".join(lines)
