"""設計稿教科書：docs/設計稿/book/（結構跟 SeaglowKitchen 的設計稿教科書一樣）。

跟工作用看板（設計稿.html，照主題、新的排前面、一次排很多張）不一樣，教科書是給「沒參與的人」從頭讀的：
  - 首頁（index.html）：書名、一句話介紹、幾章幾張、art-style.md「給誰用」的前三條原則、章節卡片（插圖、章名、幾張、最新兩張的標題）。
    第 0 章「設計原則」放最前，後面照主題分章（canvas.json 的 pages，換成適合讀的順序）。
  - 第 0 章（principles.html）：docs/art-style.md ＋ docs/設計稿/說明/*.md；上面列出各段的小標，點了跳過去。
  - 章節頁（<主題>.html）：章節標頭、一張一張卡片（縮圖＝稿子本身縮小，捲到才載入）、標題、票號，新的在前；上一章／下一章。
  - 單張稿子（<稿子>.html）：稿子照原樣縮到看得完整寬、看原尺寸；上一張／下一張（寫出那一張的標題）。
外框（上方列、下方列、顏色、每章的插圖）跟總覽頁共用 site_shell.py；版面怎麼設計見 docs/設計稿/說明/20_設計稿網站.md。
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

import site_shell as shell

ROOT = pathlib.Path(__file__).resolve().parents[2]
DESIGN = ROOT / "docs" / "設計稿"
PROJ = DESIGN / "project"
BOOK = DESIGN / "book"
ART_STYLE = ROOT / "docs" / "art-style.md"
NOTES = DESIGN / "說明"

TITLE = "AI 畫圖懶人包 設計稿教科書"
P = "../"   # 從 book/ 回到 docs/設計稿/
# 讀的順序：照使用者會走的路（第一次打開 → 新增帳號 → 畫圖 → 做影片 → 看剩多少），最後是出錯的時候
ORDER = ["empty", "login", "draw", "video", "transcribe", "accounts", "lang", "errors", "ui"]
# art-style.md 裡已經不用的段落（舊版畫風、紀錄）不放進教科書
SKIP_SECTIONS = ("舊版", "紀錄")

CSS = """
main.book{max-width:1180px;margin:0 auto;padding:8px 24px 56px}
.band{background:linear-gradient(180deg,var(--cream),var(--bg));border-bottom:1px solid var(--line)}
.hero{display:grid;grid-template-columns:1.1fr .9fr;gap:36px;align-items:center;max-width:1180px;margin:0 auto;padding:40px 24px 28px}
.eyebrow{color:var(--brand);font-weight:800;font-size:15px;letter-spacing:.1em}
.hero h1{margin:6px 0 14px;font-size:clamp(30px,4.2vw,46px);line-height:1.25}
.hero p{margin:0 0 18px;font-size:17px;color:var(--sub);max-width:560px}
.facts{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 24px}
.facts span{background:var(--surface);border:1px solid var(--line);border-radius:999px;padding:3px 14px;font-size:14px;color:var(--sub)}
.facts b{color:var(--brand);font-size:18px;margin-right:3px}
.go{display:flex;gap:12px;flex-wrap:wrap}
.hero .art img{display:block;width:100%;max-width:440px;height:auto;margin:0 auto;border-radius:28px}
h2.sec{display:flex;align-items:center;gap:10px;font-size:24px;margin:40px 0 4px}
h2.sec::before{content:'';flex:none;width:8px;height:26px;border-radius:4px;background:var(--brand)}
.lead{margin:0 0 16px;color:var(--sub)}
.rules{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
.rule{background:var(--surface);border:1px solid var(--line);border-radius:18px;padding:18px 20px;box-shadow:var(--shadow)}
.rule .n{display:inline-grid;place-items:center;width:34px;height:34px;border-radius:50%;background:var(--brand-soft);color:var(--brand);font-weight:800}
.rule b{display:block;font-size:18px;line-height:1.45;margin:10px 0 4px}
.rule p{margin:0;color:var(--sub);font-size:15px}
.more{display:inline-block;margin-top:14px;font-weight:700;text-decoration:none}
.chapters{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:16px;margin-top:16px}
.chap{display:grid;grid-template-columns:96px 1fr;gap:16px;align-items:start;padding:16px;background:var(--surface);border:1px solid var(--line);
border-radius:20px;color:inherit;text-decoration:none;box-shadow:var(--shadow);transition:transform .15s,border-color .15s}
.chap:hover{transform:translateY(-2px);border-color:var(--teal)}
.chap .art{display:grid;place-items:center;width:96px;height:96px;border-radius:16px;background:var(--cream)}
.chap .art img{width:84px;height:84px}
.chap .txt{min-width:0}
.no{color:var(--brand);font-size:13px;font-weight:800;letter-spacing:.08em}
.chap b{display:block;font-size:19px;line-height:1.35}
.chap .meta{font-size:13px;color:var(--sub)}
.chap ul{margin:8px 0 0;padding:0;list-style:none;font-size:14px;color:var(--sub)}
.chap li{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.chap li::before{content:'·';margin-right:6px;color:var(--brand);font-weight:800}
.chap.zero{background:var(--sun);border-color:#EFDDA6}
.chap.zero .art{background:var(--surface)}
.chead{background:var(--cream);border-bottom:1px solid var(--line)}
.chead .in{display:flex;align-items:center;gap:20px;max-width:1180px;margin:0 auto;padding:22px 24px}
.chead.narrow .in{max-width:820px}
.chead .in>img{flex:none;width:112px;height:112px}
.chead .grow{flex:1;min-width:0}
.chead h1{margin:0;font-size:clamp(26px,3.4vw,36px);line-height:1.3}
.chead .meta{color:var(--sub);font-size:15px}
.crumb{font-size:14px;color:var(--sub)}
.crumb a{color:var(--sub)}
.trow{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-top:4px}
.trow h1{flex:1;min-width:0;font-size:clamp(20px,2.8vw,28px)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:18px;margin-top:26px}
.card{display:flex;flex-direction:column;background:var(--surface);border:1px solid var(--line);border-radius:18px;overflow:hidden;
color:inherit;text-decoration:none;box-shadow:var(--shadow);transition:transform .15s,border-color .15s}
.card:hover{transform:translateY(-2px);border-color:var(--teal)}
.thumb{position:relative;height:210px;overflow:hidden;background:var(--cream);border-bottom:1px solid var(--line)}
.thumb iframe,.stage iframe{position:absolute;left:0;top:0;border:0;transform-origin:0 0}
.thumb iframe{pointer-events:none}
.card .cap{display:flex;align-items:flex-start;gap:8px;padding:12px 14px 14px;font-size:16px;font-weight:700;line-height:1.45}
.stage{margin-top:22px;background:var(--cream);border:1px solid var(--line);border-radius:18px;overflow:auto;-webkit-overflow-scrolling:touch;box-shadow:var(--shadow)}
.stage .inner{position:relative}
.tip{color:var(--sub);font-size:14px;margin:10px 2px 0}
.pager{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:36px}
.pager a{display:flex;align-items:center;gap:12px;min-width:0;padding:12px 16px;background:var(--surface);border:1px solid var(--line);border-radius:16px;
color:inherit;text-decoration:none;box-shadow:var(--shadow)}
.pager a:hover{border-color:var(--teal)}
.pager .next{justify-content:flex-end;text-align:right}
.pager i{flex:none;font-style:normal;font-size:26px;color:var(--brand);font-weight:800}
.pager img{flex:none;width:52px;height:52px}
.pager .t{min-width:0}
.pager small{display:block;color:var(--sub);font-size:13px}
.pager b{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;font-size:16px}
.doc{max-width:820px;margin:0 auto;padding:24px 24px 56px;font-size:16.5px}
.jump{background:var(--surface);border:1px solid var(--line);border-radius:18px;padding:12px 16px;box-shadow:var(--shadow)}
.jump div{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:4px 0}
.jump span{color:var(--sub);font-size:13px;font-weight:700;margin-right:4px}
.jump a{padding:3px 14px;border:1px solid var(--line);border-radius:999px;background:var(--bg);color:var(--ink);font-size:14px;text-decoration:none}
.jump a:hover{border-color:var(--teal);color:var(--teal)}
.part{margin:56px 0 0;padding:10px 0;border-top:2px dashed var(--line);color:var(--brand);font-weight:800;letter-spacing:.08em}
.doc h3{margin:40px 0 10px;padding-left:12px;border-left:6px solid var(--brand);font-size:22px;line-height:1.4;scroll-margin-top:16px}
.doc h4{margin:26px 0 6px;color:var(--teal);font-size:18px}
.doc table{display:block;overflow:auto;border-collapse:collapse;margin:10px 0}
.doc td,.doc th{border:1px solid var(--line);padding:4px 8px;vertical-align:top}
.doc code{background:#F1ECE4;border-radius:6px;padding:0 4px;font-size:.92em}
.doc pre{overflow:auto;background:#F1ECE4;border-radius:12px;padding:12px 14px;line-height:1.5}
.doc pre code{background:none;padding:0}
.doc blockquote{margin:10px 0;padding:6px 12px;border-left:5px solid #D69A00;background:var(--sun)}
@media (max-width:760px){
  main.book{padding:4px 14px 40px}
  .hero{grid-template-columns:1fr;gap:6px;padding:20px 16px 18px}
  .hero .art{order:-1}
  .hero .art img{max-width:230px}
  .hero p{font-size:16px}
  h2.sec{font-size:21px;margin-top:30px}
  .rules{grid-template-columns:1fr;gap:12px}
  .chapters{grid-template-columns:1fr;gap:12px}
  .chap{grid-template-columns:72px 1fr;gap:12px;padding:12px}
  .chap .art{width:72px;height:72px}
  .chap .art img{width:62px;height:62px}
  .chead .in{gap:12px;padding:16px 14px}
  .chead .in>img{width:64px;height:64px}
  .cards{grid-template-columns:1fr;margin-top:18px}
  .pager{grid-template-columns:1fr}
  .doc{padding:18px 14px 40px;font-size:16px}
}
"""


def page(title: str, body: str, stat: str) -> str:
    return (
        "<!doctype html><html lang='zh-Hant'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<meta name='robots' content='noindex,nofollow'>"
        f"<title>{html.escape(title)}</title>"
        f"<style>{shell.CSS}{CSS}</style></head><body>"
        + shell.header("book", P, stat) + body + shell.footer(P) + FIT_JS + "</body></html>\n"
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


def inline(s: str) -> str:
    """一行 markdown：粗體、行內 code；連結只留字（不放外部網址）"""
    s = html.escape(s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    return s


def md_to_html(text: str) -> str:
    """很小的 markdown：標題、清單、表格、程式碼區塊、引用、段落"""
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
        if s.startswith("```"):
            flush(); close_list()
            code: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
            i += 1; continue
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


def with_ids(body: str, prefix: str) -> tuple[str, list[tuple[str, str]]]:
    """每個 <h3> 加 id，回傳（html, [(id, 小標)]）給第 0 章上面的跳轉列"""
    found: list[tuple[str, str]] = []

    def add(m: re.Match) -> str:
        sid = f"{prefix}{len(found) + 1}"
        found.append((sid, re.sub(r"<[^>]+>", "", m.group(1))))
        return f"<h3 id='{sid}'>{m.group(1)}</h3>"
    return re.sub(r"<h3>(.*?)</h3>", add, body), found


def art_style() -> str:
    return ART_STYLE.read_text(encoding="utf-8") if ART_STYLE.is_file() else ""


def style_md() -> str:
    """art-style.md 去掉檔案標題和不用的段落（## 層級）"""
    parts: list[str] = []
    keep = True
    for line in art_style().splitlines():
        if line.startswith("# "):
            continue   # 檔案標題：教科書自己有
        if line.startswith("## "):
            keep = not any(k in line for k in SKIP_SECTIONS)
        if keep:
            parts.append(line)
    return "\n".join(parts)


def notes() -> list[str]:
    """說明/*.md：每篇的標題跟 art-style 的段落同一層（h3），裡面的小標低一層（h4）"""
    out = []
    for note in sorted(NOTES.glob("*.md")) if NOTES.is_dir() else []:
        out.append(re.sub(r"^(#{1,3}) ", r"#\1 ", note.read_text(encoding="utf-8"), flags=re.M))
    return out


def first_rules(n: int = 3) -> tuple[str, list[tuple[str, str]]]:
    """art-style.md「給誰用」：開頭那句和前 n 條。「字要大：內文 17px…」→（字要大, 內文 17px…）"""
    m = re.search(r"^## 給誰用\s*\n(.*?)(?=^## |\Z)", art_style(), re.M | re.S)
    if not m:
        return "", []
    lead, rules = "", []
    for line in m.group(1).splitlines():
        item = re.match(r"\s*[-*]\s+(.*)", line)
        if item:
            s = item.group(1).strip()
            cut = re.search(r"[：。]", s)
            rules.append((s[:cut.start()], s[cut.end():].strip()) if cut else (s, ""))
        elif line.strip() and not rules and not lead:
            lead = line.strip()
    return lead, rules[:n]


def pic(src: str) -> str:
    return f"<img class='pic' src='{src}' alt=''>"


def pager(prev: tuple | None, nxt: tuple | None) -> str:
    """上一個／下一個：（href, 小字, 標題, 插圖或 None）；小字和標題要先 escape"""
    def one(item: tuple | None, cls: str, arrow: str) -> str:
        if not item:
            return "<span></span>"
        href, small, title, src = item
        txt = f"<span class='t'><small>{small}</small><b>{title}</b></span>"
        img = pic(src) if src else ""
        inner = f"<i>{arrow}</i>{img}{txt}" if cls == "prev" else f"{txt}{img}<i>{arrow}</i>"
        return f"<a class='{cls}' href='{href}'>{inner}</a>"
    return f"<nav class='pager'>{one(prev, 'prev', '‹')}{one(nxt, 'next', '›')}</nav>"


def band(src: str | None, crumb: str, title_row: str, meta: str = "", narrow: bool = False) -> str:
    """章節頁、單張頁、第 0 章上面那一條（第 0 章跟內文一樣窄）"""
    return (f"<section class='chead{' narrow' if narrow else ''}'><div class='in'>" + (pic(src) if src else "") +
            f"<div class='grow'><div class='crumb'>{crumb}</div>{title_row}"
            + (f"<div class='meta'>{meta}</div>" if meta else "") + "</div></div></section>")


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
    stat = f"{total} 張稿子 · {len(order)} 章"
    icon = f"{P}素材/圖/{shell.ICON}"
    zero_pic = shell.picture("principles", P)
    style_html, style_ids = with_ids(md_to_html(style_md()), "s")
    note_list = notes()
    notes_html, note_ids = with_ids(md_to_html("\n\n".join(note_list)), "n")

    def esc_title(b: dict, name: str) -> str:
        tag, title = short_title(b.get("title", name))
        return html.escape(f"{tag} {title}".strip())

    # 首頁
    lead, rules = first_rules()
    rule_cards = "".join(
        f"<div class='rule'><span class='n'>{k}</span><b>{inline(head)}</b>" + (f"<p>{inline(rest)}</p>" if rest else "") + "</div>"
        for k, (head, rest) in enumerate(rules, 1))

    def chap_card(href: str, no: int, name: str, meta: str, src: str, items: list[str], cls: str = "") -> str:
        lis = "".join(f"<li>{t}</li>" for t in items)
        return (f"<a class='chap{cls}' href='{href}'><span class='art'>{pic(src)}</span>"
                f"<div class='txt'><div class='no'>第 {no} 章</div><b>{html.escape(name)}</b><div class='meta'>{meta}</div>"
                + (f"<ul>{lis}</ul>" if lis else "") + "</div></a>")

    cards = [chap_card("principles.html", 0, "設計原則", "做每個畫面之前先看的規矩", zero_pic,
                       ["、".join(t for _, t in style_ids), f"每個部分的說明（{len(note_list)} 篇）"], " zero")]
    for n, p in enumerate(order, 1):
        cards.append(chap_card(f"{p}.html", n, names[p], f"{len(chapters[p])} 張稿子", shell.picture(p, P),
                               [esc_title(b, name) for name, b in chapters[p][:2]]))
    files["index.html"] = page(TITLE, (
        "<section class='band'><div class='hero'><div class='say'>"
        "<div class='eyebrow'>設計稿教科書</div><h1>「AI 畫圖」視窗<br>是怎麼設計的</h1>"
        "<p>讓不太會用電腦的人也能用 Muse、Gemini 畫圖、做影片、管好幾個帳號。每個畫面怎麼設計、為什麼這樣做，都寫在這裡。"
        "先讀第 0 章的原則，再挑有興趣的章節看。</p>"
        f"<div class='facts'><span><b>{len(order)}</b>章</span><span><b>{total}</b>張設計稿</span><span>第 0 章是設計原則</span></div>"
        "<div class='go'><a class='btn primary' href='principles.html'>從第 0 章開始讀</a>"
        f"<a class='btn' href='{P}設計稿.html'>看全部設計稿</a></div></div>"
        f"<div class='art'>{pic(P + '素材/圖/' + shell.HERO)}</div></div></section>"
        "<main class='book'>"
        + (f"<h2 class='sec'>先記住這幾條</h2><p class='lead'>{inline(lead)}</p><div class='rules'>{rule_cards}</div>"
           "<a class='more' href='principles.html'>看全部原則（第 0 章）›</a>" if rules else "")
        + "<h2 class='sec'>章節</h2><div class='chapters'>" + "".join(cards) + "</div></main>"), stat)

    # 第 0 章
    jump = ("<nav class='jump' aria-label='這一章的段落'>"
            "<div><span>樣式規範</span>" + "".join(f"<a href='#{i}'>{t}</a>" for i, t in style_ids) + "</div>"
            + ("<div><span>每個部分的說明</span>" + "".join(f"<a href='#{i}'>{t}</a>" for i, t in note_ids) + "</div>" if note_ids else "")
            + "</nav>")
    files["principles.html"] = page("0 設計原則・" + TITLE, (
        band(zero_pic, "<a href='index.html'>目錄</a> › 第 0 章", "<h1>設計原則</h1>",
             "做每個畫面之前先看的規矩：給誰用、用字、顏色和樣式、插圖。後面每一章的稿子都照這些做。", narrow=True)
        + "<main class='doc'>" + jump + style_html
        + ("<div class='part'>每個部分的說明</div>" + notes_html if note_list else "")
        + pager(("index.html", "回到", "目錄", icon),
                (f"{order[0]}.html", "下一章 · 第 1 章", html.escape(names[order[0]]), shell.picture(order[0], P)))
        + "</main>"), stat)

    # 章節頁
    for ci, p in enumerate(order, 1):
        cards = []
        for name, b in chapters[p]:
            tag, title = short_title(b.get("title", name))
            w, h = int(b.get("w", 1140)), int(b.get("h", 1000))
            cards.append(
                f"<a class='card' href='{name}.html'><div class='thumb' data-w='{w}' data-h='{h}'>"
                f"<iframe loading='lazy' src='{P}板/{name}.html' title='{html.escape(title)}' tabindex='-1'></iframe></div>"
                f"<div class='cap'>{('<span class=tag>' + html.escape(tag) + '</span>') if tag else ''}<span>{html.escape(title)}</span></div></a>")
        prev = ((f"{order[ci - 2]}.html", f"上一章 · 第 {ci - 1} 章", html.escape(names[order[ci - 2]]), shell.picture(order[ci - 2], P))
                if ci > 1 else ("principles.html", "上一章 · 第 0 章", "設計原則", zero_pic))
        nxt = ((f"{order[ci]}.html", f"下一章 · 第 {ci + 1} 章", html.escape(names[order[ci]]), shell.picture(order[ci], P))
               if ci < len(order) else ("index.html", "讀完了", "回目錄", icon))
        files[f"{p}.html"] = page(f"{ci} {names[p]}・{TITLE}", (
            band(shell.picture(p, P), f"<a href='index.html'>目錄</a> › 第 {ci} 章", f"<h1>{html.escape(names[p])}</h1>",
                 f"{len(chapters[p])} 張稿子 · 新的在前 · 點一張看大圖")
            + "<main class='book'><div class='cards'>" + "".join(cards) + "</div>" + pager(prev, nxt) + "</main>"), stat)

    # 單張稿子
    flat: list[tuple[str, str, dict]] = [(p, n, b) for p in order for n, b in chapters[p]]
    for k, (p, name, b) in enumerate(flat):
        ci = order.index(p) + 1
        tag, title = short_title(b.get("title", name))
        w, h = int(b.get("w", 1140)), int(b.get("h", 1000))

        def near(j: int, word: str) -> tuple | None:
            if not 0 <= j < len(flat):
                return None
            q, other, ob = flat[j]
            where = "" if q == p else f" · 第 {order.index(q) + 1} 章"
            return (f"{other}.html", word + where, esc_title(ob, other), None)
        prev = near(k - 1, "上一張") or (f"{p}.html", "回到", f"第 {ci} 章 {html.escape(names[p])}", shell.picture(p, P))
        nxt = near(k + 1, "下一張") or ("index.html", "看完了", "回目錄", icon)
        title_row = ("<div class='trow'>" + (f"<span class='tag'>{html.escape(tag)}</span>" if tag else "")
                     + f"<h1>{html.escape(title)}</h1>"
                     f"<a class='btn small' href='{P}板/{name}.html' target='_blank' rel='noopener'>看原尺寸 ↗</a></div>")
        files[f"{name}.html"] = page(f"{title}・{TITLE}", (
            band(None, f"<a href='index.html'>目錄</a> › <a href='{p}.html'>第 {ci} 章 {html.escape(names[p])}</a>", title_row)
            + "<main class='book'>"
            f"<div class='stage' data-w='{w}' data-h='{h}' data-min='0.45'><div class='inner'>"
            f"<iframe src='{P}板/{name}.html' title='{html.escape(title)}'></iframe></div></div>"
            "<p class='tip'>稿子照原樣縮到看得完整。每張稿子下面的說明寫了做的時候要注意什麼、為什麼這樣做。</p>"
            + pager(prev, nxt) + "</main>"), stat)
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
