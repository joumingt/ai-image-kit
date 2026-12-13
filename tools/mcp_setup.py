"""kit mcp：把懶人包的 MCP 服務（tools/mcp_server.py）登記到 Claude Code、OpenCode，
讓使用者在「別的專案」裡也能叫 AI 用懶人包畫圖、做影片、查剩多少。

  kit mcp            看登記了沒，印出給其他 AI（Cursor、Codex…）用的設定
  kit mcp setup      幫 Claude Code、OpenCode 登記（使用者層級：每個專案都看得到）；懶人包搬了位置再跑一次
  kit mcp remove     拿掉

怎麼登記：
- Claude Code：claude mcp add --scope user（它自己的指令，不直接改它的設定檔）。
- OpenCode 2.x：opencode mcp add --global。
- OpenCode 1.x 沒有不用問答的指令：改 ~/.config/opencode/opencode.json（1.x 的格式：mcp 底下直接放名字），
  改之前留一份 .ai-image-kit.bak；檔案有註解、讀不懂就不動它，印出要加的那段。
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import updater

NAME = "ai-image-kit"
SERVER = updater.ROOT / "tools" / "mcp_server.py"
OPENCODE_TIMEOUT = 120000  # OpenCode 1.x 預設 30 秒就放棄一個工具；畫圖每次最多等 25 秒，留寬一點


def server_command() -> list[str] | None:
    uv = updater.find_uv()
    return [uv, "run", "-q", "--script", str(SERVER)] if uv else None


def _run(cmd: list[str], timeout: float = 90) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, f"{type(e).__name__}: {e}"


# ---------- Claude Code ----------

def claude_registered(claude: str) -> bool:
    code, out = _run([claude, "mcp", "get", NAME], timeout=60)
    return code == 0 and NAME in out


def claude_setup(claude: str, cmd: list[str]) -> str:
    _run([claude, "mcp", "remove", NAME, "--scope", "user"], timeout=60)  # 舊的位置先拿掉（沒有也沒關係）
    code, out = _run([claude, "mcp", "add", "--scope", "user", NAME, "--", *cmd])
    if code != 0:
        return f"Claude Code：沒有登記成功（{out.strip().splitlines()[-1] if out.strip() else code}）"
    return "Claude Code：登記好了（每個專案都看得到；已經開著的 Claude Code 要重開一次）"


def claude_remove(claude: str) -> str:
    code, _ = _run([claude, "mcp", "remove", NAME, "--scope", "user"], timeout=60)
    return "Claude Code：拿掉了" if code == 0 else "Claude Code：本來就沒有登記"


# ---------- OpenCode ----------

def opencode_major(opencode: str) -> int | None:
    code, out = _run([opencode, "--version"], timeout=60)
    m = re.search(r"(\d+)\.\d+", out) if code == 0 else None
    return int(m.group(1)) if m else None


def opencode_config() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
    for name in ("opencode.json", "opencode.jsonc", "config.json"):
        if (base / name).is_file():
            return base / name
    return base / "opencode.json"


def opencode_entry(cmd: list[str]) -> dict:
    return {"type": "local", "command": cmd, "enabled": True, "timeout": OPENCODE_TIMEOUT}


def _load(path: Path) -> dict | None:
    """讀得懂就回內容（沒有這個檔回空的）；有註解、格式不對回 None"""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = path.with_name(path.name + f".{NAME}.bak")
    if path.exists() and not backup.exists():
        shutil.copy2(path, backup)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def opencode_registered(opencode: str) -> bool:
    data = _load(opencode_config()) or {}
    mcp = data.get("mcp") or {}
    return NAME in mcp or NAME in (mcp.get("servers") or {})


def opencode_setup(opencode: str, cmd: list[str]) -> str:
    major = opencode_major(opencode)
    if major is not None and major >= 2:
        code, out = _run([opencode, "mcp", "add", NAME, "--global", "--", *cmd])
        if code == 0:
            return "OpenCode：登記好了（每個專案都看得到；已經開著的 OpenCode 要重開一次）"
        return f"OpenCode：沒有登記成功（{out.strip().splitlines()[-1] if out.strip() else code}）"
    path = opencode_config()
    data = _load(path)
    if data is None:
        snippet = json.dumps({"mcp": {NAME: opencode_entry(cmd)}}, ensure_ascii=False, indent=2)
        return (f"OpenCode：{path} 裡有註解或格式看不懂，沒有改它。請把下面這段加進去（放在 mcp 底下）：\n{snippet}")
    if not data:
        data = {"$schema": "https://opencode.ai/config.json"}
    mcp = data.setdefault("mcp", {})
    if not isinstance(mcp, dict):
        return f"OpenCode：{path} 的 mcp 格式看不懂，沒有改它"
    mcp[NAME] = opencode_entry(cmd)
    try:
        _save(path, data)
    except OSError as e:
        return f"OpenCode：沒有寫進 {path}（{e}）"
    return "OpenCode：登記好了（每個專案都看得到；已經開著的 OpenCode 要重開一次）"


def opencode_remove(opencode: str) -> str:
    major = opencode_major(opencode)
    if major is not None and major >= 2:
        code, _ = _run([opencode, "mcp", "remove", NAME, "--global"])
        return "OpenCode：拿掉了" if code == 0 else "OpenCode：沒有拿掉（可能本來就沒有，或要在 OpenCode 裡 /mcps 拿掉）"
    path = opencode_config()
    data = _load(path)
    if not data or NAME not in (data.get("mcp") or {}):
        return "OpenCode：本來就沒有登記"
    del data["mcp"][NAME]
    _save(path, data)
    return "OpenCode：拿掉了"


# ---------- kit mcp ----------

def manual_config(cmd: list[str]) -> str:
    return json.dumps({"mcpServers": {NAME: {"command": cmd[0], "args": cmd[1:]}}}, ensure_ascii=False, indent=2)


def main(args: list[str]) -> int:
    sub = args[0] if args else "status"
    cmd = server_command()
    if not cmd:
        print("找不到 uv：請先執行 kit setup")
        return 3
    claude, opencode = shutil.which("claude"), shutil.which("opencode")
    if sub == "setup":
        if not claude and not opencode:
            print("這台電腦沒有找到 Claude Code 或 OpenCode（claude、opencode 指令）。其他支援 MCP 的 AI，把下面這段加進它的 MCP 設定：")
            print(manual_config(cmd))
            return 1
        for tool, fn in ((claude, claude_setup), (opencode, opencode_setup)):
            if tool:
                print(fn(tool, cmd))
        print("之後在別的專案跟 AI 說「用懶人包畫一張…」就可以了（第一次用可能要等幾秒，它在準備）。")
        return 0
    if sub == "remove":
        for tool, fn in ((claude, claude_remove), (opencode, opencode_remove)):
            if tool:
                print(fn(tool))
        return 0
    if sub in ("status", "list"):
        if claude:
            print("Claude Code：" + ("已經登記" if claude_registered(claude) else "還沒登記（kit mcp setup）"))
        if opencode:
            print("OpenCode：" + ("已經登記" if opencode_registered(opencode) else "還沒登記（kit mcp setup）"))
        if not claude and not opencode:
            print("這台電腦沒有找到 Claude Code 或 OpenCode。")
        print("其他支援 MCP 的 AI（Cursor、Codex、Gemini CLI…），把下面這段加進它的 MCP 設定：")
        print(manual_config(cmd))
        return 0
    print(__doc__)
    return 1
