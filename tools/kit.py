# /// script
# requires-python = ">=3.10"
# dependencies = ["websocket-client", "gemini_webapi"]
# ///
"""AI 畫圖懶人包的 Python 入口（由 tools/kit.ps1 呼叫；使用者和 AI 都用 kit.ps1，不用直接跑這支）。

用法：
  uv run tools/kit.py draw [--via 服務] "描述"   畫一張圖（沒寫 --via 就用 Muse）
  uv run tools/kit.py check                      每個帳號、每個服務有沒有登入
  uv run tools/kit.py login [N]                  打開第 N 個帳號的專用 Chrome 視窗讓使用者登入
  uv run tools/kit.py status [--json] [--cached] 每個帳號還剩多少額度（--cached：只看上次記下的，不重新查）
  uv run tools/kit.py muse [--account N] <…>     muse-cli 的其他指令

服務：muse、gemini（清單在 tools/services/__init__.py）。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner  # noqa: E402
import status  # noqa: E402
from accounts import MAX_ACCOUNTS, accounts, login_hint  # noqa: E402
from chrome_login import LoginError, open_window  # noqa: E402
from services import SERVICES, get  # noqa: E402


def cmd_draw(args: list[str]) -> int:
    via = SERVICES[0].key
    if len(args) >= 2 and args[0] == "--via":
        via, args = args[1], args[2:]
    if not args:
        sys.exit('要說畫什麼：kit draw "描述"')
    return runner.make(get(via), " ".join(args))[0]


def cmd_check(args: list[str]) -> int:
    services = [get(k) for k in args] if args else SERVICES
    first = SERVICES[0]
    code = 0
    for svc in services:
        rc = runner.check(svc)
        if svc is first:
            code = rc
            if rc:
                print(f"{svc.name}：沒有可以用的帳號，照上面的訊息做")
        elif rc:
            print(f"（{svc.name} 沒有登入的話，只用 {first.name} 可以不管）")
    return code


def cmd_login(args: list[str]) -> int:
    n = 1
    if args:
        if not (args[0].isdigit() and 1 <= int(args[0]) <= MAX_ACCOUNTS):
            sys.exit(f"[錯誤] login 後面接第幾個帳號（1 到 {MAX_ACCOUNTS}），例如 login 2")
        n = int(args[0])
    try:
        open_window(n, [s.login_url for s in SERVICES])
    except LoginError:
        sys.exit("[錯誤] 找不到 Google Chrome。請使用者先安裝 Chrome。")
    if n == 1:
        print("已經打開一個「新的 Chrome 視窗」（專門給 AI 用的 Chrome 身分，跟平常的 Chrome 分開，裡面什麼都沒登入是正常的）。請使用者：")
        steps = [s.login_step_first for s in SERVICES]
    else:
        print(f"已經打開「第 {n} 個帳號」專用的 Chrome 視窗（跟第 1 個帳號、跟平常的 Chrome 都分開，裡面什麼都沒登入是正常的）。請使用者：")
        steps = [s.login_step_more.format(n=n) for s in SERVICES]
    steps.append("登入好，把這個 Chrome 視窗整個關掉（右上角的 X），再跟你說「好了」")
    for i, step in enumerate(steps, 1):
        print(f"  {i}. {step}")
    print("使用者說好了之後，執行 check。")
    return 0


def cmd_status(args: list[str]) -> int:
    as_json, cached = "--json" in args, "--cached" in args
    keys = [a for a in args if not a.startswith("--")]
    services = [get(k) for k in keys] if keys else SERVICES
    if not accounts():
        if as_json:
            print(json.dumps({"accounts": []}, ensure_ascii=False))
        else:
            print(f"還沒有任何帳號：{login_hint()}")
        return 1
    if not as_json and not cached:
        print(f"正在看每個帳號還剩多少（{len(accounts())} 個帳號，每個大約要 15 秒）…\n")
    rows = status.collect(fresh=not cached, services=services)
    if as_json:
        print(json.dumps({"accounts": rows}, ensure_ascii=False, indent=2))
    else:
        print(status.render(rows, services))
    return 0


def cmd_muse(args: list[str]) -> int:
    account = 1
    if len(args) >= 2 and args[0] in ("--account", "-a") and args[1].isdigit():
        account, args = int(args[1]), args[2:]
    if not args:
        print(__doc__)
        return 0
    return get("muse").passthrough(args, account)


COMMANDS = {"draw": cmd_draw, "check": cmd_check, "login": cmd_login, "status": cmd_status, "muse": cmd_muse}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help") or args[0] not in COMMANDS:
        print(__doc__)
        return 0
    return COMMANDS[args[0]](args[1:])


if __name__ == "__main__":
    sys.exit(main())
