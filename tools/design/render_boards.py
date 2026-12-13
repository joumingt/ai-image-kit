# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright"]
# ///
"""設計稿截圖檢查：把 docs/設計稿/project/*.dc.html 轉成一般網頁、用 Playwright 截圖，
順便列出被截斷的文字、稿子實際的高度跟 $preview 寫的不一樣的，畫完自己看一遍（字夠不夠大、有沒有擠、有沒有蓋住）。

用法（用 uv 跑，會自己準備 Playwright；用這台電腦的 Chrome，不用另外下載瀏覽器）：
  uv run tools/design/render_boards.py n07_drawing n08_done   # 指定幾張
  uv run tools/design/render_boards.py                        # 全部 n*.dc.html
截圖放在 docs/設計稿/_截圖檢查/（不進版控）。
"""
import json
import pathlib
import re
import sys
import tempfile

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[2] / "docs" / "設計稿"
PROJ = ROOT / "project"
OUT = ROOT / "_截圖檢查"
blobs = json.loads((ROOT / "blobs.json").read_text(encoding="utf-8"))["blobs"]


def blob_url(m):
    rel = blobs.get(m.group(1))
    return (ROOT / rel).as_uri() if rel else "about:blank"


def standalone(src: str) -> str:
    helmet = re.search(r"<helmet>(.*?)</helmet>", src, re.S).group(1)
    body = re.search(r"</helmet>(.*?)</x-dc>", src, re.S).group(1)
    html = f"<!doctype html><html><head><meta charset='utf-8'>{helmet}</head><body style='margin:0;background:#ddd'>{body}</body></html>"
    return re.sub(r"/_blob/([0-9a-f]{32})", blob_url, html)


def launch(pw):
    try:
        return pw.chromium.launch(channel="chrome")  # 這台電腦的 Chrome
    except Exception:  # noqa: BLE001
        return pw.chromium.launch()                  # Playwright 自己的 Chromium（有裝的話）


def main(names):
    OUT.mkdir(exist_ok=True)
    if not names:
        names = sorted(p.name[:-8] for p in PROJ.glob("n*.dc.html"))
    with sync_playwright() as pw:
        b = launch(pw)
        for name in names:
            src = (PROJ / f"{name}.dc.html").read_text(encoding="utf-8")
            size = re.search(r'"\$preview":\{"width":(\d+),"height":(\d+)\}', src)
            w, h = (int(size.group(1)), int(size.group(2))) if size else (1140, 1000)
            # 減少動態：動畫停在原位，看得到每個元素的實際位置
            page = b.new_page(viewport={"width": w, "height": h}, reduced_motion="reduce")
            tmp = pathlib.Path(tempfile.gettempdir()) / f"aikit_board_{name}.html"  # 轉好的網頁放系統暫存，不留在 repo 裡
            tmp.write_text(standalone(src), encoding="utf-8")
            page.goto(tmp.as_uri())
            page.wait_for_timeout(800)
            page.screenshot(path=str(OUT / f"{name}.png"))
            cut = page.evaluate("""() => [...document.querySelectorAll('span,div,button,td,b,p,h2,h3')]
                .filter(e => e.children.length === 0 && e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflow !== 'visible')
                .map(e => e.textContent.trim().slice(0, 30))""")
            real = page.evaluate("() => Math.ceil(document.body.firstElementChild.getBoundingClientRect().height)")
            note = "" if abs(real - h) <= 4 else f"；實際高 {real}，$preview 寫 {h}（改成 {real}）"
            print(name, "被截斷：" + ("、".join(cut) if cut else "沒有") + note)
            page.close()
        b.close()


if __name__ == "__main__":
    main(sys.argv[1:])
