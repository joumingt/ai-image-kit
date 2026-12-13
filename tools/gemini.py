# /// script
# requires-python = ">=3.10"
# dependencies = ["gemini_webapi", "websocket-client"]
# ///
"""叫 Gemini 畫圖（透過開源的 gemini-webapi，非 Google 官方；用網頁版的額度，不用 API 金鑰）。
平常請用 tools/kit.ps1；這支留著讓舊的用法還能跑。

用法：
  uv run tools/gemini.py draw "一隻橘貓趴在窗邊曬太陽，溫暖寫實，橫式 16:9"
  uv run tools/gemini.py check         確認每個帳號有沒有登入

程式本體在 tools/services/gemini.py（Gemini 怎麼畫）和 tools/runner.py（換帳號）。畫好的圖存在 img/。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kit  # noqa: E402


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help") or args[0] not in ("draw", "check"):
        print(__doc__)
        return 0
    if args[0] == "draw":
        return kit.cmd_draw(["--via", "gemini", *args[1:]])
    return kit.runner.check(kit.get("gemini"))


if __name__ == "__main__":
    sys.exit(main())
