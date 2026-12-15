"""把新畫的設計稿登記到 docs/設計稿/project/canvas.json（放在那一個主題最右邊），再重產 設計稿.html 與教科書。

用法：
  python tools/design/add_board.py n18_settings ui "#15 設定"
  （主題 id 見 canvas.json 的 pages：draw、video、transcribe、accounts、lang、login、empty、errors、ui）
已經登記過的只更新標題與大小。大小照稿子裡的 $preview（沒寫就當 1140×1000）。
"""
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2] / "docs" / "設計稿"
PROJ = ROOT / "project"


def main(name: str, page: str, title: str) -> None:
    path = PROJ / "canvas.json"
    canvas = json.loads(path.read_text(encoding="utf-8"))
    if page not in {p["id"] for p in canvas["pages"]}:
        sys.exit(f"沒有這個主題：{page}（有 {[p['id'] for p in canvas['pages']]}）")
    src = (PROJ / f"{name}.dc.html").read_text(encoding="utf-8")
    size = re.search(r'"\$preview":\{"width":(\d+),"height":(\d+)\}', src)
    w, h = (int(size.group(1)), int(size.group(2))) if size else (1140, 1000)
    key = f"{name}.dc.html"
    boards = canvas["boards"]
    if key in boards:
        boards[key].update(w=w, h=h, title=title, page=page)
    else:
        same = [b for b in boards.values() if b.get("page") == page]
        right = max((b["x"] + b["w"] for b in same), default=0)
        y = same[0]["y"] if same else max((b["y"] + b["h"] for b in boards.values()), default=0) + 200
        boards[key] = {"x": right + 80 if same else 0, "y": y, "w": w, "h": h, "title": title, "page": page}
        canvas["order"].append(key)
    path.write_text(json.dumps(canvas, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    here = pathlib.Path(__file__).parent
    subprocess.run([sys.executable, str(here / "build_viewer.py")], check=True)
    subprocess.run([sys.executable, str(here / "build_book.py")], check=True)  # 教科書跟著更新
    print(f"登記好了：{key}（{page}，{w}×{h}）")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
