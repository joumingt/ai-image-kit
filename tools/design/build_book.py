"""設計稿教科書：docs/設計稿/book/（結構跟 SeaglowKitchen 的設計稿教科書一樣）。

跟工作用看板（設計稿.html，照主題、新的排前面、一次排很多張）不一樣，教科書是給「沒參與的人」從頭讀的：
  - 目錄（index.html）：書名、一句話介紹；第 0 章「設計原則」放最前，後面照主題分章（canvas.json 的 pages，換成適合讀的順序）。
  - 第 0 章（principles.html）：docs/art-style.md ＋ docs/設計稿/說明/*.md。
  - 章節頁（<主題>.html）：一張一張卡片（縮圖＝稿子本身縮小，捲到才載入）、標題、票號，新的在前；上一章／下一章。
  - 單張稿子（<稿子>.html）：稿子照原樣縮到看得完整寬、上一張／下一張／看原尺寸。
不放外部字型、不放外部連結；公開前 tools/design_publish_check.py 會連 book/ 一起掃。

用法：
  python tools/design/build_book.py          # 改了稿子（add_board.py、build_viewer.py 之後）跑一次，book/ 跟著 commit
  python tools/design/build_book.py --check  # 只檢查是不是最新的（不一致回傳 1）
"""
from __future__ import annotations

import html
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
DESIGN = ROOT / "docs" / "設計稿"
PROJ = DESIGN / "project"
BOOK = DESIGN / "book"
ART_STYLE = ROOT / "docs" / "art-style.md"
NOTES = DESIGN / "說明"

TITLE = "AI 畫圖懶人包 設計稿教科書"
FOOT = "AI 畫圖懶人包 設計稿"
# 讀的順序：照使用者會走的路（第一次打開 → 新增帳號 → 畫圖 → 做影片 → 看剩多少），最後是出錯的時候
ORDER = ["empty", "login", "draw", "video", "accounts", "errors", "ui"]
# art-style.md 裡已經不用的段落（舊版畫風、紀錄）不放進教科書
SKIP_SECTIONS = ("舊版", "紀錄")

CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:'Microsoft JhengHei UI','Microsoft JhengHei','PingFang TC',sans-serif;color:#2B2620;background:#FBF8F3;line-height:1.7}
a{color:#1E7770}
.top{background:#2B2620;color:#FCEAE3;padding:8px 18px;font-size:14px;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.top a{color:#FCEAE3;text-decoration:none}
.hero{background:linear-gradient(120deg,#FCEAE3,#E2F2EF);padding:34px 24px;border-bottom:1px solid #E8E1D7}
.hero h1{margin:0;font-size:clamp(26px,5vw,40px)}
.hero p{margin:8px 0 0;max-width:760px}
main{max-width:1180px;margin:0 auto;padding:18px}
.toc{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px}
.ch{display:block;border:1px solid #E8E1D7;border-radius:16px;padding:12px 14px;background:#fff;text-decoration:none;color:inherit;box-shadow:0 1px 2px rgba(60,40,20,.06),0 4px 16px rgba(60,40,20,.06)}
.ch:hover{transform:translateY(-2px)}
.ch b{display:block;font-size:18px}.ch i{font-style:normal;color:#6E6359;font-size:14px}
.ch.zero{background:#FFF5DB}
.crumb{color:#6E6359;font-size:14px;margin:4px 0 14px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
.card{display:block;border:1px solid #E8E1D7;border-radius:16px;background:#fff;overflow:hidden;text-decoration:none;color:inherit;box-shadow:0 1px 2px rgba(60,40,20,.06),0 4px 16px rgba(60,40,20,.06)}
.thumb{position:relative;height:200px;overflow:hidden;background:#F1ECE4;border-bottom:1px solid #E8E1D7}
.thumb iframe{position:absolute;left:0;top:0;border:0;transform-origin:0 0;pointer-events:none}
.card p{margin:8px 12px 10px;font-size:15px}
.tag{display:inline-block;padding:0 8px;border:2px solid #2B2620;border-radius:99px;background:#FCEAE3;font-size:12px;margin-right:6px;font-weight:700}
.nav{display:flex;justify-content:space-between;gap:10px;margin:18px 0;flex-wrap:wrap}
.nav a,.nav span{border:2px solid #E8E1D7;border-radius:99px;padding:6px 16px;background:#fff;text-decoration:none;color:inherit}
.nav span{opacity:.35}
.stage{border:1px solid #E8E1D7;border-radius:16px;background:#F1ECE4;overflow:auto;-webkit-overflow-scrolling:touch}
.stage .inner{position:relative}
.stage iframe{position:absolute;left:0;top:0;border:0;transform-origin:0 0}
.tip{color:#6E6359;font-size:14px;margin:8px 2px}
.doc h2{border-left:8px solid #C4502C;padding-left:10px;margin-top:34px}
.doc h3,.doc h4{color:#1E7770}
.doc table{border-collapse:collapse;margin:10px 0;display:block;overflow:auto}
.doc td,.doc th{border:1px solid #E8E1D7;padding:4px 8px;vertical-align:top}
.doc code{background:#F1ECE4;border-radius:6px;padding:0 4px;font-size:.92em}
.doc blockquote{margin:10px 0;padding:6px 12px;border-left:5px solid #D69A00;background:#FFF5DB}
footer{text-align:center;color:#6E6359;font-size:13px;padding:24px 10px 30px;border-top:1px dashed #E8E1D7;margin-top:30px}
"""


def page(title: str, body: str, depth_note: str = "") -> str:
    return (
        "<!doctype html><html lang='zh-Hant'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<meta name='robots' content='noindex,nofollow'>"
        f"<title>{html.escape(title)}</title>"
        f"<style>{CSS}</style></head><body>"
        f"<div class='top'><a href='index.html'>📘 {html.escape(TITLE)}</a>{depth_note}</div>"
        f"{body}<footer>{html.escape(FOOT)}</footer>{FIT_JS}</body></html>\n"
    )


# 稿子（iframe）照容器寬度縮放：data-w／data-h 是稿子原尺寸
FIT_JS = """<script>
function fitAll(){document.querySelectorAll('[data-w]').forEach(function(box){
  var f=box.querySelector('iframe');var w=+box.dataset.w,h=+box.dataset.h;
  var k=Math.min(1,box.clientWidth/w);if(box.dataset.min){k=Math.max(k,+box.dataset.min);}
  f.style.width=w+'px';f.style.height=h+'px';f.style.transform='scale('+k+')';
  var inner=box.querySelector('.inner');if(inner){inner.style.width=(w*k)+'px';inner.style.height=(h*k)+'px';}
});}
addEventListener('resize',fitAll);addEventListener('load',fitAll);fitAll();
</script>"""


def short_title(t: str) -> tuple[str, str]:
    """canvas 的標題「#12 畫好了」→（票號, 標題）"""
    t = re.sub(r"^n\d+[a-z]?\s+", "", t.strip())
    m = re.match(r"(#\d+)\s*", t)
    if m:
        return m.group(1), t[m.end():] or t
    return "", t


def board_number(key: str) -> int:
    m = re.match(r"n(\d+)", key)
    return int(m.group(1)) if m else -1


def md_to_html(text: str) -> str:
    """很小的 markdown：標題、清單、表格、粗體、行內 code、引用、段落；連結只留字（不放外部網址）"""
    def inline(s: str) -> str:
        s = html.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
        return s

    out: list[str] = []
    lines = text.splitlines()
    i = 0
    in_list = None
    para: list[str] = []

    def flush():
        nonlocal para
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para = []

    def close_list():
        nonlocal in_list
        if in_list:
            out.append(f"</{in_list}>")
            in_list = None

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            flush(); close_list(); i += 1; continue
        m = re.match(r"(#{1,4})\s+(.*)", s)
        if m:
            flush(); close_list()
            level = min(4, len(m.group(1)) + 1)
            out.append(f"<h{level}>{inline(m.group(2))}</h{level}>")
            i += 1; continue
        if s.startswith("|"):
            flush(); close_list()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            out.append("<table>" + "".join(
                "<tr>" + "".join(f"<{'th' if r == 0 else 'td'}>{inline(c)}</{'th' if r == 0 else 'td'}>" for c in row) + "</tr>"
                for r, row in enumerate(rows)) + "</table>")
            continue
        if s.startswith(">"):
            flush(); close_list()
            out.append("<blockquote>" + inline(s.lstrip("> ")) + "</blockquote>")
            i += 1; continue
        m = re.match(r"(?:[-*]|\d+\.)\s+(.*)", s)
        if m:
            flush()
            kind = "ol" if s[0].isdigit() else "ul"
            if in_list != kind:
                close_list(); out.append(f"<{kind}>"); in_list = kind
            item = m.group(1)
            # 縮排的下一行接在同一項
            while i + 1 < len(lines) and lines[i + 1].startswith("  ") and not re.match(r"\s*(?:[-*]|\d+\.)\s", lines[i + 1]):
                i += 1
                item += " " + lines[i].strip()
            out.append(f"<li>{inline(item)}</li>")
            i += 1; continue
        close_list()
        para.append(s)
        i += 1
    flush(); close_list()
    return "\n".join(out)


def principles_md() -> str:
    """art-style.md 去掉不用的段落（## 層級）＋ 說明/*.md"""
    parts: list[str] = []
    text = ART_STYLE.read_text(encoding="utf-8") if ART_STYLE.is_file() else ""
    keep = True
    for line in text.splitlines():
        if line.startswith("# ") and not line.startswith("## "):
            continue   # 檔案標題：教科書自己有
        if line.startswith("## "):
            keep = not any(k in line for k in SKIP_SECTIONS)
        if keep:
            parts.append(line)
    for note in sorted(NOTES.glob("*.md")) if NOTES.is_dir() else []:
        body = note.read_text(encoding="utf-8")
        body = re.sub(r"^# ", "## ", body, flags=re.M)
        parts.append("\n" + body)
    return "\n".join(parts)


def build() -> dict[str, str]:
    canvas = json.loads((PROJ / "canvas.json").read_text(encoding="utf-8"))
    names = {p["id"]: (p.get("name") or p.get("title") or p["id"]) for p in canvas["pages"]}
    order = [p for p in ORDER if p in names] + [p for p in names if p not in ORDER]
    chapters: dict[str, list[tuple[str, dict]]] = {p: [] for p in order}
    for key, b in canvas["boards"].items():
        if key == "Main.dc.html" or b.get("page") not in chapters:
            continue
        name = key[:-len(".dc.html")]
        if not (DESIGN / "板" / f"{name}.html").is_file():
            continue
        chapters[b["page"]].append((name, b))
    for p in chapters:
        chapters[p].sort(key=lambda kb: (board_number(kb[0]), kb[0]), reverse=True)   # 新的在前
    order = [p for p in order if chapters[p]]

    files: dict[str, str] = {}
    total = sum(len(v) for v in chapters.values())

    # 目錄
    toc = ["<a class='ch zero' href='principles.html'><b>0　設計原則</b><i>給誰用、用字、顏色、插圖</i></a>"]
    for n, p in enumerate(order, 1):
        toc.append(f"<a class='ch' href='{p}.html'><b>{n}　{html.escape(names[p])}</b><i>{len(chapters[p])} 張</i></a>")
    files["index.html"] = page(TITLE, (
        "<div class='hero'><h1>" + html.escape(TITLE) + "</h1>"
        "<p>「AI 畫圖」視窗（讓不太會用電腦的人也能用 Muse、Gemini 畫圖、做影片、管好幾個帳號）每個畫面怎麼設計、為什麼這樣做。"
        f"先讀第 0 章的原則，再挑有興趣的章節看。共 {len(order)} 章、{total} 張設計稿。</p></div>"
        "<main><div class='toc'>" + "".join(toc) + "</div></main>"))

    # 第 0 章
    files["principles.html"] = page("0 設計原則・" + TITLE, (
        "<main class='doc'><div class='crumb'><a href='index.html'>目錄</a> › 0 設計原則</div>"
        "<h1>0　設計原則</h1>"
        "<p class='tip'>做每個畫面之前先看的規矩：給誰用、用字、顏色和樣式、插圖。後面每一章的稿子都照這些做。</p>"
        + md_to_html(principles_md()) +
        f"<div class='nav'><a href='index.html'>‹ 目錄</a><a href='{order[0]}.html'>1 {html.escape(names[order[0]])} ›</a></div></main>"))

    # 章節頁與單張
    flat: list[tuple[str, str, dict]] = [(p, n, b) for p in order for n, b in chapters[p]]
    for ci, p in enumerate(order, 1):
        cards = []
        for name, b in chapters[p]:
            tag, title = short_title(b.get("title", name))
            w, h = int(b.get("w", 1140)), int(b.get("h", 1000))
            cards.append(
                f"<a class='card' href='{name}.html'><div class='thumb' data-w='{w}' data-h='{h}'>"
                f"<iframe loading='lazy' src='../板/{name}.html' title='{html.escape(title)}' tabindex='-1'></iframe></div>"
                f"<p>{('<span class=tag>' + html.escape(tag) + '</span>') if tag else ''}{html.escape(title)}</p></a>")
        prev_link = f"<a href='{order[ci - 2]}.html'>‹ {ci - 1} {html.escape(names[order[ci - 2]])}</a>" if ci > 1 else "<a href='principles.html'>‹ 0 設計原則</a>"
        next_link = f"<a href='{order[ci]}.html'>{ci + 1} {html.escape(names[order[ci]])} ›</a>" if ci < len(order) else "<a href='index.html'>回目錄 ›</a>"
        files[f"{p}.html"] = page(f"{ci} {names[p]}・{TITLE}", (
            f"<main><div class='crumb'><a href='index.html'>目錄</a> › {ci} {html.escape(names[p])}（{len(chapters[p])} 張，新的在前）</div>"
            f"<h1>{ci}　{html.escape(names[p])}</h1>"
            "<div class='cards'>" + "".join(cards) + "</div>"
            f"<div class='nav'>{prev_link}{next_link}</div></main>"))

    for k, (p, name, b) in enumerate(flat):
        ci = order.index(p) + 1
        tag, title = short_title(b.get("title", name))
        w, h = int(b.get("w", 1140)), int(b.get("h", 1000))
        prev_b = f"<a href='{flat[k - 1][1]}.html'>‹ 上一張</a>" if k > 0 else "<span>‹ 上一張</span>"
        next_b = f"<a href='{flat[k + 1][1]}.html'>下一張 ›</a>" if k + 1 < len(flat) else "<span>下一張 ›</span>"
        files[f"{name}.html"] = page(f"{title}・{TITLE}", (
            f"<main><div class='crumb'><a href='index.html'>目錄</a> › <a href='{p}.html'>{ci} {html.escape(names[p])}</a> › {html.escape(title)}</div>"
            f"<h1 style='font-size:clamp(20px,3.5vw,30px)'>{('<span class=tag>' + html.escape(tag) + '</span>') if tag else ''}{html.escape(title)}</h1>"
            f"<div class='stage' data-w='{w}' data-h='{h}' data-min='0.45'><div class='inner'>"
            f"<iframe src='../板/{name}.html' title='{html.escape(title)}'></iframe></div></div>"
            "<p class='tip'>稿子照原樣縮到看得完整。每張稿子下面的說明寫了做的時候要注意什麼、為什麼這樣做。</p>"
            f"<div class='nav'>{prev_b}<a href='../板/{name}.html' target='_blank' rel='noopener'>看原尺寸 ↗</a>{next_b}</div></main>"))
    return files


def main() -> int:
    files = build()
    if "--check" in sys.argv:
        stale = [n for n, body in files.items() if not (BOOK / n).is_file() or (BOOK / n).read_text(encoding="utf-8") != body]
        extra = [p.name for p in BOOK.glob("*.html") if p.name not in files] if BOOK.is_dir() else []
        if stale or extra:
            print(f"教科書不是最新的：{len(stale)} 個要重產、{len(extra)} 個多的。跑 python tools/design/build_book.py")
            return 1
        print(f"教科書是最新的（{len(files)} 頁）")
        return 0
    BOOK.mkdir(parents=True, exist_ok=True)
    for p in BOOK.glob("*.html"):
        if p.name not in files:
            p.unlink()
    for n, body in files.items():
        (BOOK / n).write_text(body, encoding="utf-8", newline="\n")
    print(f"寫好 book/：{len(files)} 頁")
    return 0


if __name__ == "__main__":
    sys.exit(main())
