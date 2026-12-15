"""跑 kit.py 的共用程式：視窗程式（app.py）和 MCP 服務（mcp_server.py）都用這個，跟 AI 下指令是同一套程式、同一份套件版本（pins.txt）。

stream_kit 會設 AI_KIT_EVENTS=1：kit.py 的進度一行一個 JSON 印到 stdout（格式見 kit.py 最上面的說明），其他輸出在 stderr。"""
import json
import os
import subprocess
import threading

import updater

ROOT = updater.ROOT
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NO_UV = "找不到 uv：請跟 AI 說「幫我設定」"


def kit_command(args: list[str]) -> list[str] | None:
    """跟 AI 一樣的方式跑 kit.py（照 pins.txt 的版本）；找不到 uv 回 None"""
    uv = updater.find_uv()
    return [uv, "run", "-q", *updater.pin_args(), str(updater.KIT), *args] if uv else None


def kit_env(**extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}  # 這支自己的環境，不要傳給 kit.py
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1", **extra)
    return env


def run_kit(args: list[str], timeout: float) -> tuple[int, str, str]:
    """跑 kit.py、不跳黑色視窗，等它做完。回傳 (結束代碼, 輸出, 錯誤輸出)"""
    cmd = kit_command(args)
    if not cmd:
        return -1, "", NO_UV
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           env=kit_env(), stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, cwd=str(ROOT))
        return r.returncode, r.stdout or "", r.stderr or ""
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, "", f"{type(e).__name__}: {e}"


def stream_kit(args: list[str], on_event, on_output=None, on_start=None) -> int | None:
    """跑 kit.py draw|video|transcribe（AI_KIT_EVENTS=1）：每個進度事件呼叫 on_event(dict)，其他輸出呼叫 on_output(一行字)。
    on_start(程式)：開始跑了（要停掉它時用，見 stop_tree）。回傳結束代碼；找不到 uv、跑不起來回 None（原因交給 on_output）。"""
    out = on_output or (lambda text: None)
    cmd = kit_command(args)
    if not cmd:
        out(NO_UV)
        return None
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                env=kit_env(AI_KIT_EVENTS="1"), creationflags=NO_WINDOW, cwd=str(ROOT))
    except OSError as e:
        out(f"{type(e).__name__}: {e}")
        return None
    if on_start:
        on_start(proc)

    def drain():
        for raw in proc.stderr:
            text = raw.decode("utf-8", "replace").rstrip()
            if text:
                out(text[:500])
    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    for raw in proc.stdout:
        text = raw.decode("utf-8", "replace").strip()
        try:
            event = json.loads(text)
        except ValueError:
            event = None
        if isinstance(event, dict):
            on_event(event)
        elif text:
            out(text[:500])
    code = proc.wait()
    reader.join(timeout=5)
    return code


def stop_tree(proc: subprocess.Popen) -> None:
    """把 kit 的程式連同它開的程式（uv、python、muse-cli…）整個停掉。帳號的鎖檔 Windows 會自己放開"""
    if proc.poll() is not None:
        return
    try:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=30,
                       stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if proc.poll() is None:
        proc.kill()
