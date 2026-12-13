"""假的 muse-cli（只有 send 和 history --raw），給 test_muse_files.py 用。不連網路。

照環境變數 FAKE_MUSE（一個 JSON 檔）決定要做什麼：
  mine／others：send 會下載的檔名（這次要的／同一個帳號別的地方要的）
  history：ok（照 muse_events.busy_chat 給對話紀錄）、broken（印看不懂的字）、unknown（紀錄裡沒有我們傳的那句話）
send 傳的那句話記在 FAKE_MUSE 旁邊的 .sent 檔，history 會用到。
"""
import json
import os
import sys
from pathlib import Path

import muse_events


def main() -> int:
    scenario_file = Path(os.environ["FAKE_MUSE"])
    scenario = json.loads(scenario_file.read_text(encoding="utf-8"))
    sent_file = scenario_file.with_suffix(".sent")
    args = sys.argv[1:]
    if args[:1] == ["send"]:
        text = args[1]
        sent_file.write_text(text, encoding="utf-8")
        folder = Path(args[args.index("--download") + 1])
        rows = []
        for name in scenario["mine"] + scenario["others"]:
            dest = folder / name
            dest.write_bytes(f"picture {name}".encode())
            rows.append({"path": f"sandbox://workspace/imagine_media/{name}", "file": str(dest.resolve()),
                         "bytes": dest.stat().st_size})
        print("downloaded 0.1 MB", file=sys.stderr)
        print(json.dumps({"sent": True, "stream": "s-1", "downloads": rows,
                          "reply": {"seq": 12, "role": "assistant", "text": "好了"}}, ensure_ascii=False, indent=2))
        return 0
    if args[:2] == ["history", "--raw"]:
        if scenario["history"] == "broken":
            print("Traceback (most recent call last): 讀不到")
            return 1
        text = sent_file.read_text(encoding="utf-8") if scenario["history"] == "ok" else "不是我們傳的"
        events = muse_events.busy_chat(text, scenario["mine"], scenario["others"])
        print(json.dumps({"chat_events": events}, ensure_ascii=False, indent=2))
        return 0
    print(f"假的 muse-cli 不認得：{args}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
