"""設計稿本機版：docs/設計稿/設計稿.html（目錄＋看稿）＋ docs/設計稿/板/<名字>.html（每張稿子一個檔），
直接用瀏覽器打開就能看（不用架伺服器、不用登入），跟程式一起進版控。結構跟 SeaglowKitchen 的設計稿一樣。

  - 每張稿子自己一個檔（板/），總覽頁只放目錄。
  - 左邊照主題分類（canvas.json 的 pages），一類超過 10 張再切成「1～10、11～20」小頁；一次只排一小頁。
  - 稿子捲到畫面附近才載入、離開很遠就卸掉。
  - 左邊的「稿子大小」調縮放（太寬的稿子縮到看得完整）；卡頭的「看說明」開教科書那一頁，「原尺寸 ↗」新分頁開那一張原尺寸。
  - 上方列、下方列、顏色、每個主題的插圖跟教科書共用 site_shell.py；版面見 docs/設計稿/說明/20_設計稿網站.md。

用法：
  python tools/design/build_viewer.py          # 改了 project/ 底下任何檔案後跑一次，連同 設計稿.html、板/ 一起 commit
  python tools/design/build_viewer.py --check  # 只檢查是不是最新的（不一致就回傳 1）
新稿子用 tools/design/add_board.py 登記（要指定主題）。
"""
import html
import json
import pathlib
import re
import sys

import site_shell as shell

ROOT = pathlib.Path(__file__).resolve().parents[2] / "docs" / "設計稿"
PROJ = ROOT / "project"
OUT = ROOT / "設計稿.html"
BOARDS = ROOT / "板"
PER_PAGE = 10


def board_html(src: str, blobs: dict, prefix: str = "../") -> str:
    """把一張 .dc.html 轉成一般網頁（素材換成相對路徑；有 sc-for 樣板的在瀏覽器裡展開）"""
    helmet = re.search(r"<helmet>(.*?)</helmet>", src, re.S).group(1)
    body = re.search(r"</helmet>(.*?)</x-dc>", src, re.S).group(1)
    body = re.sub(r"/_blob/([0-9a-f]{32})", lambda m: prefix + blobs[m.group(1)] if m.group(1) in blobs else "about:blank", body)
    script = re.search(r"<script type=\"text/x-dc\"[^>]*>(.*?)</script>", src, re.S)
    code = script.group(1).strip() if script else ""
    head = f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>{helmet}</head>"
    if "{{" not in body:
        return f"{head}<body style='margin:0'>{body}</body></html>\n"
    # 有樣板：body 先放成字串，renderVals() 的資料展開後再塞進去
    tpl = json.dumps(body, ensure_ascii=False).replace("</", "<\\/")
    runtime = """
class DCLogic { constructor() { this.props = {}; this.state = {}; } }
%s
(function () {
  const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
  const get = (o, path) => path.split('.').reduce((a, k) => a == null ? a : a[k], o);
  const fill = (s, scope) => s.replace(/\\{\\{\\s*([\\w.]+)\\s*\\}\\}/g, (m, p) => { const v = get(scope, p); return v == null ? '' : esc(v); });
  const vals = new Component().renderVals() || {};
  let out = %s.replace(/<sc-for\\s+list="\\{\\{\\s*([\\w.]+)\\s*\\}\\}"\\s+as="(\\w+)"[^>]*>([\\s\\S]*?)<\\/sc-for>/g,
    (m, list, as, inner) => (get(vals, list) || []).map(item => fill(inner, Object.assign({}, vals, { [as]: item }))).join(''));
  document.body.innerHTML = fill(out, vals);
})();
""" % (code, tpl)
    return f"{head}<body style='margin:0'><script>{runtime}</script></body></html>\n"


PAGE = """<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>__SITE_CSS__
html,body{height:100%}
body{display:flex;flex-direction:column;height:100vh;overflow:hidden}
.wrap{flex:1;min-height:0;display:grid;grid-template-columns:280px 1fr}
aside{overflow:auto;padding:18px 16px;background:var(--cream);border-right:1px solid var(--line);display:flex;flex-direction:column;gap:18px}
.search{position:relative}
.search input{width:100%;font:inherit;font-size:15px;padding:9px 14px 9px 38px;border-radius:12px;border:2px solid var(--line);background:#fff;color:var(--ink)}
.search input:focus{outline:none;border-color:var(--teal)}
.search svg{position:absolute;left:12px;top:50%;transform:translateY(-50%);width:18px;height:18px;stroke:var(--sub)}
.label{font-size:13px;font-weight:700;color:var(--sub);letter-spacing:.08em;margin:0 4px -10px}
#nav{display:flex;flex-direction:column;gap:4px}
#nav button{display:flex;align-items:center;gap:10px;width:100%;font:inherit;font-size:16px;text-align:left;padding:6px 10px 6px 6px;border-radius:14px;border:2px solid transparent;background:none;color:var(--ink);cursor:pointer}
#nav button img{width:40px;height:40px;flex:none;border-radius:10px;background:#fff}
#nav button span{flex:1}
#nav button small{font-size:13px;color:var(--sub);background:#fff;border-radius:999px;padding:0 9px;border:1px solid var(--line)}
#nav button:hover{background:#FFFFFFAA}
#nav button[aria-pressed=true]{background:#fff;border-color:var(--teal);color:var(--teal);font-weight:700;box-shadow:var(--shadow)}
#nav button[aria-pressed=true] small{background:var(--teal-soft);border-color:var(--teal-soft);color:var(--teal)}
.zoom{background:#fff;border:1px solid var(--line);border-radius:16px;padding:12px 14px}
.zoom div{display:flex;justify-content:space-between;font-size:14px;font-weight:700}
.zoom div span{color:var(--teal)}
.zoom input{width:100%;accent-color:var(--teal);margin:8px 0 2px}
.zoom p{margin:0;font-size:13px;color:var(--sub);line-height:1.5}
.tobook{margin-top:auto;display:flex;gap:12px;align-items:center;padding:12px 14px;border-radius:16px;background:var(--sun);color:var(--ink);text-decoration:none;border:1px solid #F1E2B5}
.tobook img{width:64px;height:64px;flex:none}
.tobook b{display:block;font-size:15px}
.tobook small{display:block;font-size:13px;color:var(--sub);line-height:1.5}
.tobook:hover{border-color:var(--teal)}
main{overflow:auto;padding:24px 28px 48px}
.topic{display:flex;align-items:center;gap:18px;flex-wrap:wrap;margin:0 0 22px}
.topic img{width:84px;height:84px;flex:none}
.topic h1{margin:0;font-size:30px;line-height:1.3}
.topic p{margin:2px 0 0;color:var(--sub);font-size:15px}
#parts{display:flex;gap:8px;flex-wrap:wrap;margin-left:auto}
#parts button{font:inherit;font-size:14px;font-weight:700;padding:4px 14px;border-radius:999px;border:2px solid var(--line);background:#fff;cursor:pointer;color:var(--ink)}
#parts button[aria-pressed=true]{background:var(--brand-soft);border-color:var(--brand)}
#list{display:flex;flex-direction:column;align-items:flex-start;gap:28px;width:100%}
.board{display:flex;flex-direction:column;background:#fff;border:1px solid var(--line);border-radius:20px;box-shadow:var(--shadow);overflow:hidden}
.bhead{display:flex;align-items:center;gap:10px;padding:12px 16px;border-bottom:1px solid var(--line);min-width:0}
.bhead h2{margin:0;font-size:17px;line-height:1.4;flex:1;min-width:0}
.bhead .acts{display:flex;gap:8px;flex:none}
.board .box{position:relative;overflow:hidden;background:var(--cream)}
.board iframe{position:absolute;left:0;top:0;border:0;transform-origin:0 0;pointer-events:none}
.board .wait{position:absolute;inset:0;display:grid;place-items:center;color:#8A7F74;font-size:14px}
.none{padding:40px;text-align:center;color:var(--sub)}
@media (max-width:860px){
  body{height:auto;overflow:visible}
  .wrap{display:block}
  aside{flex-direction:row;align-items:center;gap:10px;overflow-x:auto;padding:10px 12px;border-right:0;border-bottom:1px solid var(--line)}
  .search{flex:none;width:170px}
  .label,.zoom,.tobook{display:none}
  #nav{flex-direction:row;gap:6px}
  #nav button{width:auto;white-space:nowrap;padding:4px 12px 4px 4px;font-size:15px}
  #nav button img{width:30px;height:30px}
  main{overflow:visible;padding:18px 14px 40px}
  .topic img{width:60px;height:60px}
  .topic h1{font-size:24px}
  #parts{margin-left:0}
  .board{max-width:100%}
  .bhead{flex-wrap:wrap;row-gap:8px}
  .bhead h2{font-size:16px}
  .bhead .acts{flex-basis:100%}
}
</style>
</head>
<body>
__HEADER__
<div class="wrap">
<aside>
  <label class="search"><svg viewBox="0 0 24 24" fill="none" stroke-width="2.4" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
    <input type="search" id="q" placeholder="找稿子（票號、名字）" aria-label="找稿子"></label>
  <div class="label">主題</div>
  <div id="nav"></div>
  <div class="zoom"><div>稿子大小 <span id="zv">60%</span></div><input type="range" id="zoom" min="20" max="100" value="60" aria-label="稿子大小">
    <p>太寬的稿子會縮到看得完整。點「原尺寸」看原來的大小。</p></div>
  <a class="tobook" href="book/index.html"><img class="pic" src="素材/圖/site-principles.webp" alt=""><span><b>為什麼這樣設計？</b><small>到教科書從頭讀：原則、每一章、每一張的說明</small></span></a>
</aside>
<main id="main"><div class="topic" id="topic"></div><div id="list"></div></main>
</div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const PER = D.per;
let topic = D.topics[0].id, part = 0, zoom = 0.6;
try { const s = JSON.parse(localStorage.getItem('aikit-design') || '{}'); if (s.topic) topic = s.topic; if (s.part) part = s.part; if (s.zoom) zoom = s.zoom; } catch (e) {}
const save = () => { try { localStorage.setItem('aikit-design', JSON.stringify({ topic, part, zoom })); } catch (e) {} };
const $ = id => document.getElementById(id);
const nav = $('nav'), head = $('topic'), list = $('list'), zr = $('zoom'), zv = $('zv'), q = $('q'), main = $('main');
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

// 捲到畫面附近才放進 iframe；離開很遠就卸掉（一次只有幾張在跑）
const io = new IntersectionObserver(es => {
  for (const e of es) {
    const box = e.target, f = box.querySelector('iframe');
    if (e.isIntersecting && !f.getAttribute('src')) f.setAttribute('src', box.dataset.src);
    if (!e.isIntersecting && f.getAttribute('src')) f.removeAttribute('src');
  }
}, { root: window.innerWidth < 860 ? null : main, rootMargin: '600px 0px' });

function boardsOf() {
  const k = q.value.trim().toLowerCase();
  if (k) return D.topics.flatMap(t => t.boards).filter(b => (b.title + ' ' + b.file).toLowerCase().includes(k));
  return D.topics.find(t => t.id === topic).boards;
}
function renderHead(all, n) {
  head.innerHTML = '';
  const k = q.value.trim(), t = D.topics.find(x => x.id === topic);
  const img = el('img', 'pic'); img.alt = ''; img.src = k ? D.icon : t.pic;
  const box = el('div');
  box.append(el('h1', '', k ? `找「${k}」` : t.name), el('p', '', k ? `找到 ${all.length} 張稿子` : `${all.length} 張稿子 · 新的在前`));
  const parts = el('div'); parts.id = 'parts';
  if (n > 1) for (let i = 0; i < n; i++) {
    const b = el('button', '', `${i * PER + 1}～${Math.min(all.length, (i + 1) * PER)}`);
    b.setAttribute('aria-pressed', i === part);
    b.onclick = () => { part = i; save(); render(); main.scrollTop = 0; };
    parts.appendChild(b);
  }
  head.append(img, box, parts);
}
function render() {
  io.disconnect(); list.innerHTML = '';
  for (const b of nav.children) b.setAttribute('aria-pressed', !q.value.trim() && b.dataset.t === topic);
  const all = boardsOf(), n = Math.ceil(all.length / PER);
  if (part >= n) part = 0;
  renderHead(all, n);
  if (!all.length) { list.appendChild(el('div', 'none', '沒有找到符合的稿子，換個字試試。')); return; }
  const room = list.clientWidth - 2;  // 稿子最大縮到看得完整寬，不出現左右捲軸
  for (const b of all.slice(part * PER, part * PER + PER)) {
    const z = Math.min(zoom, room / b.w);
    const card = el('article', 'board');
    const bh = el('div', 'bhead');
    if (b.tag) bh.appendChild(el('span', 'tag', b.tag));
    bh.appendChild(el('h2', '', b.name));
    const acts = el('div', 'acts');
    const doc = el('a', 'btn small', '看說明'); doc.href = 'book/' + b.file;
    const big = el('a', 'btn small', '原尺寸 ↗'); big.href = '板/' + b.file; big.target = '_blank'; big.rel = 'noopener';
    acts.append(doc, big); bh.appendChild(acts);
    const box = el('div', 'box'); box.dataset.src = '板/' + b.file;
    box.style.width = (b.w * z) + 'px'; box.style.height = (b.h * z) + 'px';
    const f = document.createElement('iframe'); f.width = b.w; f.height = b.h; f.style.transform = `scale(${z})`; f.title = b.title; f.tabIndex = -1;
    box.append(el('div', 'wait', '載入中…'), f);
    card.style.width = (b.w * z) + 'px';
    card.append(bh, box); list.appendChild(card); io.observe(box);
  }
}
for (const t of D.topics) {
  const b = el('button'); b.dataset.t = t.id;
  const img = el('img', 'pic'); img.src = t.pic; img.alt = '';
  b.append(img, el('span', '', t.name), el('small', '', t.boards.length));
  b.onclick = () => { topic = t.id; part = 0; q.value = ''; save(); render(); main.scrollTop = 0; window.scrollTo(0, 0); };
  nav.appendChild(b);
}
zr.value = Math.round(zoom * 100); zv.textContent = zr.value + '%';
zr.oninput = () => { zoom = zr.value / 100; zv.textContent = zr.value + '%'; save(); render(); };
q.oninput = () => { part = 0; render(); };
let resized; addEventListener('resize', () => { clearTimeout(resized); resized = setTimeout(render, 200); });
if (!D.topics.some(t => t.id === topic)) topic = D.topics[0].id;
render();
</script>
__FOOTER__
</body>
</html>
"""


def build() -> dict:
    """要寫的檔：{路徑: 內容}"""
    canvas = json.loads((PROJ / "canvas.json").read_text(encoding="utf-8"))
    blobs = json.loads((ROOT / "blobs.json").read_text(encoding="utf-8"))["blobs"]
    files = {}
    topics = [{"id": p["id"], "name": p["name"], "boards": []} for p in canvas["pages"]]
    by_id = {t["id"]: t for t in topics}
    # 新的在前面（最近畫的最常看）
    for name in reversed(canvas["order"]):
        b = canvas["boards"].get(name)
        if not b or b.get("page") not in by_id or name == "Main.dc.html":
            continue
        stem = name[:-len(".dc.html")] if name.endswith(".dc.html") else name
        files[BOARDS / f"{stem}.html"] = board_html((PROJ / name).read_text(encoding="utf-8"), blobs)
        title = b.get("title", stem)
        tag = re.match(r"(#\d+)\s*", title)
        by_id[b["page"]]["boards"].append({"file": f"{stem}.html", "title": title, "w": b["w"], "h": b["h"],
                                            "tag": tag.group(1) if tag else "", "name": title[tag.end():] if tag else title})
    shown = [t for t in topics if t["boards"]]
    for t in shown:
        t["pic"] = shell.picture(t["id"], "")
    data = {"per": PER_PAGE, "icon": shell.picture("", ""), "topics": shown}
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    count = sum(len(t["boards"]) for t in shown)
    files[OUT] = (PAGE.replace("__TITLE__", html.escape(canvas.get("title", "設計稿")))
                  .replace("__SITE_CSS__", shell.CSS)
                  .replace("__HEADER__", shell.header("viewer", "", f"{count} 張稿子 · {len(shown)} 個主題"))
                  .replace("__FOOTER__", "")
                  .replace("__DATA__", payload))
    return files


def main():
    files = build()
    stale = sorted(p for p in BOARDS.glob("*.html") if p not in files) if BOARDS.exists() else []
    if "--check" in sys.argv:
        bad = [p for p, t in files.items() if not p.exists() or p.read_text(encoding="utf-8") != t] + stale
        print("設計稿是最新的" if not bad else f"設計稿跟 project/ 不一致（{len(bad)} 個檔）：跑 python tools/design/build_viewer.py")
        sys.exit(0 if not bad else 1)
    BOARDS.mkdir(exist_ok=True)
    for p in stale:
        p.unlink()
    for p, t in files.items():
        if not p.exists() or p.read_text(encoding="utf-8") != t:
            p.write_text(t, encoding="utf-8", newline="\n")
    print(f"寫好 {OUT.name}（{len(files[OUT]) // 1024} KB）＋ 板/ {len(files) - 1} 張")


if __name__ == "__main__":
    main()
