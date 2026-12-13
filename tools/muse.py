# /// script
# requires-python = ">=3.10"
# dependencies = ["websocket-client"]
# ///
"""叫 Muse 畫圖（透過開源的 muse-cli，非 Muse 官方）。平常請用 tools/kit.ps1；這支留著讓舊的用法還能跑。

用法：
  uv run tools/muse.py draw "一隻橘貓趴在窗邊曬太陽，溫暖寫實，橫式 16:9"
  uv run tools/muse.py check           確認每個帳號有沒有登入
  uv run tools/muse.py [--account 2] <muse-cli 的其他指令…>   （沒寫 --account 就用第 1 個帳號）

程式本體在 tools/services/muse.py（Muse 怎麼畫）和 tools/runner.py（換帳號）。畫好的圖存在 img/。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kit  # noqa: E402


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "draw":
        return kit.cmd_draw(["--via", "muse", *args[1:]])
    if args[0] == "check":
        return kit.runner.check(kit.get("muse"))
    return kit.cmd_muse(args)


if __name__ == "__main__":
    sys.exit(main())
