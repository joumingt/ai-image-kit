"""外部工具自動更新：muse-cli（畫 Muse 用）、gemini-webapi（畫 Gemini 用）。

這兩個都是非官方的開源工具，網站一改版就得跟著更新，不然會突然畫不出圖。所以每天最多查一次 PyPI：

1. 有新版 → 先「試用」，還不裝進去：用 uv 暫時下載那一版，拿第一個登入成功的帳號做一次不花額度的檢查
   （muse-cli 跑 status；gemini-webapi 做 client.init()，也就是 kit check 做的事）。
2. 試用過了才換：muse-cli 用 `uv tool install muse-cli==新版` 裝；gemini-webapi 把版本寫進 pins.txt，
   kit.ps1 每次用 `uv run --with-requirements pins.txt` 帶上（腳本本身不釘版本）。
   換完再確認一次版本對不對，不對就裝回上一版（PyPI 上的舊版都還在）。
3. 新版試用沒過、而目前的版本同樣的檢查是過的 → 記下「這一版有問題」，跳過它，之後出更新的版本再試。
   目前的版本也過不了 → 是網站或網路的問題，不是新版的錯：什麼都不改，幾個小時後再試。
4. 沒有網路、沒登入、專用的 Chrome 視窗開著（沒辦法試）→ 不報錯、不換，幾個小時後再試。
5. 畫圖失敗、而且不是額度用完（runner.make 呼叫 after_failure）→ 馬上查一次（6 小時最多一次），換好就再畫一次。

平常的查詢在背景跑（kit 指令做完才開始，不拖慢那次畫圖），使用者只會在下一次指令看到一行
「（自動更新：已經把 Muse 工具更新到 0.3.33）」。
更新紀錄放在 %USERPROFILE%\\.ai-image-kit\\（update-state.json、update.log、pins.txt），不放進懶人包資料夾。
要整個關掉：設環境變數 AI_KIT_NO_AUTO_UPDATE=1。
"""
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from locks import file_lock

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "tools" / "kit.py"
DATA = Path(os.environ.get("AI_KIT_HOME") or Path.home() / ".ai-image-kit")
STATE = DATA / "update-state.json"
PINS = DATA / "pins.txt"
LOG = DATA / "update.log"

CHECK_EVERY = 24 * 3600   # 正常每天查一次
RETRY_AFTER = 3 * 3600    # 沒辦法試、沒網路：3 小時後再試
FORCE_EVERY = 6 * 3600    # 畫圖失敗時馬上查：6 小時最多一次
TEST_TIMEOUT = 300        # 試用一次最多等 5 分鐘（第一次要下載）
KEEP_BAD = 10
KEEP_HISTORY = 30
# 測試用：fail-test＝新版試用一律當作沒過；fail-switch＝換完的確認一律當作沒過（會裝回上一版）
SIMULATE = os.environ.get("AI_KIT_UPDATE_SIMULATE", "")

OFFLINE_WORDS = ("network", "dns", "connect", "timed out", "timeout", "tls", "certificate", "failed to fetch",
                 "request failed", "proxy", "unreachable", "resolve", "os error 10")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def disabled() -> bool:
    return bool(os.environ.get("AI_KIT_NO_AUTO_UPDATE"))


# ---------- 紀錄 ----------

def load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def change(fn) -> None:
    """讀出紀錄、交給 fn(state) 改、存回去（整段鎖住，背景和前景同時改也不會互相蓋掉）"""
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        with file_lock(DATA / "update-state.lock", wait=5):
            state = load()
            fn(state)
            tmp = STATE.with_name(STATE.name + ".tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, STATE)
    except OSError:
        pass  # 記不下來頂多是明天多查一次


def log(msg: str) -> None:
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        if LOG.exists() and LOG.stat().st_size > 256 * 1024:  # 太大就只留後半段
            LOG.write_bytes(LOG.read_bytes()[-128 * 1024:])
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{os.getpid()}] {msg}\n")
    except OSError:
        pass


def _remember(tool: "Tool", **entry) -> None:
    def fn(state):
        t = state.setdefault("tools", {}).setdefault(tool.key, {})
        t["history"] = (t.get("history", []) + [{"at": time.time(), **entry}])[-KEEP_HISTORY:]
    change(fn)


def bad_versions(tool: "Tool") -> list[str]:
    return load().get("tools", {}).get(tool.key, {}).get("bad", [])


def _mark_bad(tool: "Tool", version: str) -> None:
    def fn(state):
        t = state.setdefault("tools", {}).setdefault(tool.key, {})
        t["bad"] = ([v for v in t.get("bad", []) if v != version] + [version])[-KEEP_BAD:]
    change(fn)


def _notice(text: str) -> None:
    change(lambda s: s.__setitem__("notice", (s.get("notice") or []) + [text]))


def pop_notices() -> list[str]:
    """背景更新留下的訊息（下一次指令印一行給使用者看），拿了就清掉"""
    if not load().get("notice"):
        return []
    got: list[str] = []

    def fn(state):
        got.extend(state.pop("notice", None) or [])
    change(fn)
    return got


# ---------- 小工具 ----------

def find_uv() -> str | None:
    """kit.ps1 會把它找到的 uv 放在 AI_KIT_UV"""
    for c in (os.environ.get("AI_KIT_UV"), shutil.which("uv"), Path.home() / ".local" / "bin" / "uv.exe",
              Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "uv.exe"):
        if c and Path(c).is_file():
            return str(c)
    return None


def _child_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env.update(AI_KIT_NO_AUTO_UPDATE="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    return env


def _run(cmd: list[str], timeout: float) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           env=_child_env(), stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, f"{type(e).__name__}: {e}"


def _offline(text: str) -> bool:
    low = (text or "").lower()
    return any(w in low for w in OFFLINE_WORDS)


def version_key(v: str | None) -> tuple | None:
    """'0.3.32' → (0, 3, 32)；有字母的（a1、rc1、dev）是測試版，不拿來更新"""
    if not v or re.search(r"[a-zA-Z]", v):
        return None
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return None


def newer(latest: str, current: str) -> bool:
    a, b = version_key(latest), version_key(current)
    return bool(a and b and a > b)


def pypi_latest(package: str) -> str:
    req = urllib.request.Request(f"https://pypi.org/pypi/{package}/json", headers={"User-Agent": "ai-image-kit-updater"})
    with urllib.request.urlopen(req, timeout=15) as res:
        return json.load(res)["info"]["version"]


def read_pins() -> dict[str, str]:
    pins = {}
    try:
        for line in PINS.read_text(encoding="utf-8").splitlines():
            if "==" in line and not line.strip().startswith("#"):
                name, ver = line.split("==", 1)
                pins[name.strip().lower().replace("-", "_")] = ver.strip()
    except OSError:
        pass
    return pins


def write_pins(pins: dict[str, str]) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    if not pins:
        PINS.unlink(missing_ok=True)
        return
    text = "# 懶人包自動更新試用過、確定能用的版本（kit.ps1 用 uv run --with-requirements 帶上）\n"
    text += "".join(f"{k}=={v}\n" for k, v in sorted(pins.items()))
    tmp = PINS.with_name(PINS.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, PINS)


def pin_args() -> list[str]:
    return ["--with-requirements", str(PINS)] if read_pins() else []


def test_account(service: str) -> int | None:
    """試用新版用哪個帳號：沒停用、上次檢查有登入的第一個；都沒紀錄就用第一個沒停用的"""
    from accounts import enabled_accounts, last_login, load_state
    state = load_state()
    found = enabled_accounts(state)
    ok = [n for n in found if (last_login(service, n, state) or {}).get("ok")]
    return (ok or found or [None])[0]


def _muse_running() -> bool:
    _, out = _run(["tasklist", "/FI", "IMAGENAME eq muse-cli.exe", "/NH"], 30)
    return "muse-cli.exe" in out.lower()


# ---------- 兩個工具 ----------

class Tool:
    key = ""          # 紀錄用的名字
    package = ""      # PyPI 上的名字
    service = ""      # 哪個服務用它
    name = ""         # 給使用者看的
    restart = False   # 換完要重開程式才會用到新版（Python 套件已經載入了）

    def installed(self) -> str | None:
        raise NotImplementedError

    def test(self, version: str | None) -> tuple[str, str]:
        """version＝要試的新版（None＝目前的版本）。回傳 (ok|bad|unknown, 說明)"""
        raise NotImplementedError

    def switch(self, new: str, old: str) -> tuple[str, str]:
        """換成 new。回傳 (switched|rolled_back|busy, 說明)"""
        raise NotImplementedError


class MuseCli(Tool):
    key = package = "muse-cli"
    service = "muse"
    name = "Muse 工具"

    def installed(self) -> str | None:
        from services.muse import find_muse_cli
        try:
            exe = find_muse_cli()
        except SystemExit:
            return None
        code, out = _run([exe, "--version"], 60)
        m = re.search(r"(\d+(?:\.\d+)+)", out)
        return m.group(1) if code == 0 and m else None

    def test(self, version: str | None) -> tuple[str, str]:
        from services import get
        from services.muse import find_muse_cli, use_command
        n = test_account("muse")
        if n is None:
            return "unknown", "還沒有帳號"
        if version is None:
            try:
                cmd = [find_muse_cli()]
            except SystemExit as e:
                return "unknown", str(e)
        else:
            uv = find_uv()
            if not uv:
                return "unknown", "找不到 uv"
            cmd = [uv, "tool", "run", "-q", "--from", f"muse-cli=={version}", "muse-cli"]
            code, out = _run(cmd + ["--version"], TEST_TIMEOUT)  # 先下載好那一版，也確認裝得起來
            if code != 0 or version not in out:
                return ("unknown" if code == -1 or _offline(out) else "bad"), out.strip()[-300:]
        if _muse_running():  # 正在畫圖：同一個帳號同時連兩次可能把畫圖那邊擠掉，等它畫完
            for _ in range(60):
                time.sleep(10)
                if not _muse_running():
                    break
            else:
                return "unknown", "muse-cli 一直在用"
        try:
            with use_command(cmd, TEST_TIMEOUT):
                c = get("muse").check(n, say=log)
        except subprocess.TimeoutExpired:
            return "unknown", "檢查逾時"
        except Exception as e:  # noqa: BLE001
            return "unknown", f"{type(e).__name__}: {e}"
        if version and SIMULATE == "fail-test":
            return "bad", "（模擬試用沒過）"
        return {"ok": "ok", "no_login": "unknown"}.get(c.status, "bad"), c.detail

    def switch(self, new: str, old: str) -> tuple[str, str]:
        uv = find_uv()
        if not uv:
            return "busy", "找不到 uv"
        if _muse_running():  # 正在跑的 muse-cli.exe 換不掉
            return "busy", "muse-cli 正在用"
        code, out = _run([uv, "tool", "install", f"muse-cli=={new}"], TEST_TIMEOUT)
        now = self.installed()
        if code == 0 and now == new and SIMULATE != "fail-switch":
            return "switched", ""
        log(f"muse-cli {new} 換不上去（code={code}, 現在={now}）：{out.strip()[-300:]}；裝回 {old}")
        code2, out2 = _run([uv, "tool", "install", f"muse-cli=={old}"], TEST_TIMEOUT)
        if self.installed() != old:
            log(f"裝回 {old} 也失敗（code={code2}）：{out2.strip()[-300:]}")
        return "rolled_back", out.strip()[-300:]


class GeminiWebapi(Tool):
    key = package = "gemini-webapi"
    service = "gemini"
    name = "Gemini 工具"
    restart = True

    def installed(self) -> str | None:
        pinned = read_pins().get("gemini_webapi")
        if pinned:
            return pinned
        try:
            return importlib.metadata.version("gemini_webapi")
        except importlib.metadata.PackageNotFoundError:
            return None

    def _selftest(self, uv_args: list[str], extra: list[str]) -> tuple[int, str]:
        uv = find_uv()
        if not uv:
            return -1, "找不到 uv"
        return _run([uv, "run", "-q", *uv_args, str(KIT), "selftest", "gemini", *extra], TEST_TIMEOUT)

    def test(self, version: str | None) -> tuple[str, str]:
        if test_account("gemini") is None:
            return "unknown", "還沒有帳號"
        if version is None:
            code, out = self._selftest(pin_args(), [])
        else:
            code, out = self._selftest(["--with", f"gemini_webapi=={version}"], ["--expect", version])
            if SIMULATE == "fail-test":
                return "bad", "（模擬試用沒過）"
        detail = out.strip()[-300:]
        if code == 0:
            return "ok", detail
        if code in (-1, 3) or _offline(out):
            return "unknown", detail
        return "bad", detail

    def switch(self, new: str, old: str) -> tuple[str, str]:
        before = read_pins()
        write_pins({**before, "gemini_webapi": new})
        code, out = self._selftest(["--with-requirements", str(PINS)], ["--version-only"])
        lines = out.strip().splitlines()
        if code == 0 and lines and lines[-1].strip() == new and SIMULATE != "fail-switch":
            return "switched", ""
        write_pins(before)  # 換回原本的（原本沒釘就拿掉 pins.txt，回到腳本預設的版本）
        return "rolled_back", out.strip()[-300:]


TOOLS = [MuseCli(), GeminiWebapi()]


# ---------- 流程 ----------

def check_tool(tool: Tool, say=print) -> str:
    """查一個工具、有新版就試用和更換。回傳 updated／latest／retry／skip"""
    def tell(msg):
        log(f"{tool.key}: {msg}")
        if say is not log:
            say(msg)

    current = tool.installed()
    if current is None:
        tell(f"{tool.name}：還沒裝好，跳過（要裝：kit setup）")
        return "skip"
    try:
        latest = pypi_latest(tool.package)
    except Exception as e:  # noqa: BLE001  沒網路、PyPI 掛了
        tell(f"{tool.name}：連不上 PyPI（可能沒有網路），之後再試（{type(e).__name__}）")
        return "retry"
    if not newer(latest, current):
        tell(f"{tool.name}：{current} 已經是最新版")
        return "latest"
    if latest in bad_versions(tool):
        tell(f"{tool.name}：新版 {latest} 之前試過不能用，繼續用 {current}（之後出更新的版本會再試）")
        return "latest"
    tell(f"{tool.name}：有新版 {latest}（現在是 {current}），先試試看能不能用…")
    result, detail = tool.test(latest)
    log(f"{tool.key}: 試用 {latest} → {result} {detail}")
    if result == "unknown":
        tell(f"{tool.name}：現在沒辦法試（{detail.splitlines()[-1] if detail else '原因不明'}），先不換，之後再試")
        _remember(tool, version=latest, result="untested")
        return "retry"
    if result == "bad":
        base, base_detail = tool.test(None)
        log(f"{tool.key}: 目前的 {current} 同樣檢查 → {base} {base_detail}")
        if base != "ok":
            tell(f"{tool.name}：新版和現在的版本都檢查不過，應該是網站或網路的問題，先不換，之後再試")
            _remember(tool, version=latest, result="untested")
            return "retry"
        _mark_bad(tool, latest)
        _remember(tool, version=latest, result="bad", detail=detail)
        tell(f"{tool.name}：新版 {latest} 試用沒過，繼續用 {current}（之後出更新的版本會再試）")
        return "latest"
    outcome, detail = tool.switch(latest, current)
    if outcome == "switched":
        _remember(tool, version=latest, previous=current, result="updated")
        tell(f"已經把 {tool.name}更新到 {latest}")
        return "updated"
    if outcome == "busy":
        tell(f"{tool.name}：正在使用中，等一下再換（{detail}）")
        return "retry"
    _remember(tool, version=latest, previous=current, result="rolled_back", detail=detail)
    fails = sum(1 for h in load().get("tools", {}).get(tool.key, {}).get("history", [])
                if h.get("version") == latest and h.get("result") == "rolled_back")
    if fails >= 2:  # 換了兩次都換不上去：當作這一版有問題
        _mark_bad(tool, latest)
    tell(f"{tool.name}：新版 {latest} 換不上去，已經裝回 {current}，之後再試")
    return "retry"


def run_updates(say=print, only: list[str] | None = None) -> dict[str, str]:
    """查每個工具（同一時間只有一個程式在更新）。回傳每個工具的結果"""
    with file_lock(DATA / "update.lock", wait=0) as got:
        if not got:
            say("另一個更新正在跑，這次先跳過")
            return {}
        results = {t.key: check_tool(t, say) for t in TOOLS if only is None or t.key in only}
    wait = RETRY_AFTER if "retry" in results.values() else CHECK_EVERY
    change(lambda s: s.__setitem__("next_check", time.time() + wait))
    return results


def background_main() -> int:
    """kit.py update --background：在背景跑，訊息只寫進 update.log，更新成功留一行給下一次指令"""
    log("背景檢查開始")
    try:
        results = run_updates(say=log)
    except Exception as e:  # noqa: BLE001
        log(f"背景檢查出錯：{type(e).__name__}: {e}")
        return 1
    for tool in TOOLS:
        if results.get(tool.key) == "updated":
            history = load().get("tools", {}).get(tool.key, {}).get("history", [])
            version = history[-1].get("version") if history else ""
            _notice(f"已經把 {tool.name}更新到 {version}")
    log(f"背景檢查結束：{results}")
    return 0


def maybe_start_background() -> None:
    """到了該查的時間就開一個背景程式去查（每天最多一次）。這個程式自己馬上結束，不等它"""
    if disabled() or time.time() < load().get("next_check", 0):
        return
    # 先把下次時間往後推，同時跑的其他指令就不會再開一個（背景程式查完會改成明天）
    change(lambda s: s.__setitem__("next_check", time.time() + RETRY_AFTER))
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        out = LOG.open("a", encoding="utf-8")
    except OSError:
        return
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP：AI 的指令結束也不會被關掉
    cmd = [sys.executable, "-X", "utf8", str(KIT), "update", "--background"]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    with out:
        for extra in (0x01000000, 0):  # 先試 CREATE_BREAKAWAY_FROM_JOB（有些終端機會把子程式綁在一起關）
            try:
                subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env,
                                 creationflags=flags | extra, close_fds=True, cwd=str(ROOT))
                return
            except OSError:
                continue
    log("背景程式開不起來")


def after_failure(service: str, say=print) -> Tool | None:
    """畫圖失敗、而且不是額度用完：查一次這個服務的工具有沒有新版，換好了就回傳那個工具（呼叫的人再畫一次）"""
    if disabled():
        return None
    tool = next((t for t in TOOLS if t.service == service), None)
    if tool is None or time.time() - load().get("forced", {}).get(tool.key, 0) < FORCE_EVERY:
        return None
    change(lambda s: s.setdefault("forced", {}).__setitem__(tool.key, time.time()))
    say(f"\n先看看 {tool.name}有沒有新版（網站改版時要跟著更新，大約半分鐘）…")
    with file_lock(DATA / "update.lock", wait=120) as got:
        if not got:
            return None
        result = check_tool(tool, say)
    return tool if result == "updated" else None


def rerun(argv: list[str]) -> int:
    """用剛換好的版本重跑一次 kit 指令（Python 套件換版要重開程式才會載入新版）"""
    uv = find_uv()
    if not uv:
        return 1
    try:
        return subprocess.run([uv, "run", "-q", *pin_args(), str(KIT), *argv], env=_child_env()).returncode
    except OSError:
        return 1
