"""假的 muse_upload.py（send、remove），給 test_transcribe.py 用。不連網路。

照環境變數 FAKE_UPLOAD（一個 JSON 檔）決定要做什麼：
  rounds：每次 send 回的內容，一次一個 {"replies": ["回覆", …]}（可以加 "sent": false、"files": {"檔名": "內容"}）；
          用完了就回沒有回覆
每次呼叫的參數記在 FAKE_UPLOAD 旁邊的 .calls（一行一個 JSON），測試拿來看送了什麼、有沒有刪掉上傳的檔案。
"""
import json
import os
import sys
from pathlib import Path


def main() -> int:
    scenario_file = Path(os.environ["FAKE_UPLOAD"])
    scenario = json.loads(scenario_file.read_text(encoding="utf-8"))
    calls_file = scenario_file.with_suffix(".calls")
    args = sys.argv[1:]
    with open(calls_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(args, ensure_ascii=False) + "\n")
    if args[:1] == ["remove"]:
        return 0
    if args[:1] != ["send"]:
        print(f"假的 muse_upload 不認得：{args}", file=sys.stderr)
        return 2
    sends = sum(1 for line in calls_file.read_text(encoding="utf-8").splitlines() if json.loads(line)[:1] == ["send"])
    rounds = scenario["rounds"]
    now = rounds[sends - 1] if sends <= len(rounds) else {"replies": []}
    files = [args[i + 1] for i, a in enumerate(args) if a == "--file"]
    for f in files:
        print(f"進度：上傳 {Path(f).name} 1／1 MB", file=sys.stderr, flush=True)
    result = {"sent": now.get("sent", True), "uploaded": [f"workspace/user/files/{Path(f).stem}_0_test{Path(f).suffix}"
                                                          for f in files], "baseline": 10}
    replies = [{"seq": 11 + i, "role": "assistant", "text": t} for i, t in enumerate(now["replies"])]
    result.update(replies=replies, settled=bool(replies))
    if now.get("speech"):
        result["speech"] = now["speech"]
    if replies:
        result["reply"] = replies[0]
    if "--download" in args and now.get("files"):
        folder = Path(args[args.index("--download") + 1])
        rows = []
        for name, text in now["files"].items():
            (folder / name).write_text(text, encoding="utf-8")
            rows.append({"path": f"sandbox://workspace/{name}", "file": str((folder / name).resolve())})
        result["downloads"] = rows
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
