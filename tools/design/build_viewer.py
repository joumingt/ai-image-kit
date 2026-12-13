"""設計稿本機版：docs/設計稿/設計稿.html（目錄＋看稿）＋ docs/設計稿/板/<名字>.html（每張稿子一個檔），
直接用瀏覽器打開就能看（不用架伺服器、不用登入），跟程式一起進版控。結構跟 SeaglowKitchen 的設計稿一樣。

  - 每張稿子自己一個檔（板/），總覽頁只放目錄。
  - 左邊照主題分類（canvas.json 的 pages），一類超過 10 張再切成「1～10、11～20」小頁；一次只排一小頁。
  - 稿子捲到畫面附近才載入、離開很遠就卸掉。
  - 上面的「大小」調縮放；點稿子標題＝新分頁開那一張原尺寸。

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
<style>
:root{--ink:#2B2620;--paper:#FFFFFF;--bg:#FBF8F3}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--bg);font-family:'Microsoft JhengHei UI','Microsoft JhengHei',sans-serif;color:#2B2620}
body{display:grid;grid-template-columns:250px 1fr;grid-template-rows:auto 1fr;height:100vh}
header{grid-column:1/3;display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding:10px 16px;background:var(--paper);border-bottom:1px solid #E8E1D7}
header h1{margin:0 8px 0 0;font-size:20px;font-weight:400}
header input[type=search]{font:inherit;font-size:15px;padding:5px 12px;border-radius:999px;border:2px solid #E8E1D7;width:240px}
header label{font-size:14px;display:flex;align-items:center;gap:6px}
header .hint{font-size:13px;color:#6E6359;margin-left:auto}
nav{overflow:auto;background:#fff;border-right:1px solid #E8E1D7;padding:8px}
nav button{display:flex;width:100%;justify-content:space-between;font:inherit;font-size:15px;text-align:left;padding:7px 12px;margin:2px 0;border-radius:12px;border:2px solid transparent;background:none;cursor:pointer}
nav button:hover{background:#F6F1EA}
nav button[aria-pressed=true]{background:#E2F2EF;border-color:#1E7770;color:#1E7770;font-weight:700}
nav button small{color:#6E6359}
main{overflow:auto;padding:14px 18px 40px}
#parts{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}
#parts button{font:inherit;font-size:14px;padding:4px 14px;border-radius:999px;border:2px solid #E8E1D7;background:#fff;cursor:pointer}
#parts button[aria-pressed=true]{background:#FCEAE3;border-color:#C4502C}
.board{margin:0 0 26px}
.board a{display:inline-block;font-size:17px;margin-bottom:6px;padding:2px 12px;border-radius:999px;border:2px solid #E8E1D7;background:#fff;color:inherit;text-decoration:none}
.board .box{position:relative;overflow:hidden;border-radius:14px;background:#fff;box-shadow:0 1px 2px rgba(60,40,20,.06),0 4px 16px rgba(60,40,20,.08)}
.board iframe{position:absolute;left:0;top:0;border:0;transform-origin:0 0;pointer-events:none}
.board .wait{position:absolute;inset:0;display:grid;place-items:center;color:#8A7F74;font-size:14px}
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <input type="search" id="q" placeholder="找稿子（票號、名字）">
  <label>大小 <input type="range" id="zoom" min="20" max="100" value="60"> <span id="zv">60%</span></label>
  <span class="hint">一次只排一小頁；捲到才載入。點標題＝新分頁看原尺寸</span>
</header>
<nav id="nav"></nav>
<main id="main"><div id="parts"></div><div id="list"></div></main>
<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const PER = D.per;
let topic = D.topics[0].id, part = 0, zoom = 0.6;
try { const s = JSON.parse(localStorage.getItem('aikit-design') || '{}'); if (s.topic) topic = s.topic; if (s.part) part = s.part; if (s.zoom) zoom = s.zoom; } catch (e) {}
const save = () => { try { localStorage.setItem('aikit-design', JSON.stringify({ topic, part, zoom })); } catch (e) {} };
const nav = document.getElementById('nav'), parts = document.getElementById('parts'), list = document.getElementById('list');
const zr = document.getElementById('zoom'), zv = document.getElementById('zv'), q = document.getElementById('q');

// 捲到畫面附近才放進 iframe；離開很遠就卸掉（一次只有幾張在跑）
const io = new IntersectionObserver(es => {
  for (const e of es) {
    const box = e.target, f = box.querySelector('iframe');
    if (e.isIntersecting && !f.getAttribute('src')) f.setAttribute('src', box.dataset.src);
    if (!e.isIntersecting && f.getAttribute('src')) f.removeAttribute('src');
  }
}, { root: document.getElementById('main'), rootMargin: '600px 0px' });

function boardsOf() {
  const k = q.value.trim().toLowerCase();
  if (k) return D.topics.flatMap(t => t.boards).filter(b => (b.title + ' ' + b.file).toLowerCase().includes(k));
  return D.topics.find(t => t.id === topic).boards;
}
function render() {
  io.disconnect(); list.innerHTML = ''; parts.innerHTML = '';
  for (const b of nav.children) b.setAttribute('aria-pressed', !q.value.trim() && b.dataset.t === topic);
  const all = boardsOf(), n = Math.ceil(all.length / PER);
  if (part >= n) part = 0;
  if (n > 1) for (let i = 0; i < n; i++) {
    const b = document.createElement('button');
    b.textContent = `${i * PER + 1}～${Math.min(all.length, (i + 1) * PER)}`;
    b.setAttribute('aria-pressed', i === part);
    b.onclick = () => { part = i; save(); render(); document.getElementById('main').scrollTop = 0; };
    parts.appendChild(b);
  }
  for (const b of all.slice(part * PER, part * PER + PER)) {
    const el = document.createElement('div'); el.className = 'board';
    const a = document.createElement('a'); a.href = '板/' + b.file; a.target = '_blank'; a.textContent = b.title;
    const box = document.createElement('div'); box.className = 'box'; box.dataset.src = '板/' + b.file;
    box.style.width = (b.w * zoom) + 'px'; box.style.height = (b.h * zoom) + 'px';
    const f = document.createElement('iframe'); f.width = b.w; f.height = b.h; f.style.transform = `scale(${zoom})`; f.title = b.title;
    const w = document.createElement('div'); w.className = 'wait'; w.textContent = '載入中…';
    box.append(w, f); el.append(a, box); list.appendChild(el); io.observe(box);
  }
}
for (const t of D.topics) {
  const b = document.createElement('button'); b.dataset.t = t.id;
  b.innerHTML = `<span></span><small>${t.boards.length}</small>`; b.firstChild.textContent = t.name;
  b.onclick = () => { topic = t.id; part = 0; q.value = ''; save(); render(); document.getElementById('main').scrollTop = 0; };
  nav.appendChild(b);
}
zr.value = Math.round(zoom * 100); zv.textContent = zr.value + '%';
zr.oninput = () => { zoom = zr.value / 100; zv.textContent = zr.value + '%'; save(); render(); };
q.oninput = () => { part = 0; render(); };
if (!D.topics.some(t => t.id === topic)) topic = D.topics[0].id;
render();
</script>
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
        by_id[b["page"]]["boards"].append({"file": f"{stem}.html", "title": b.get("title", stem), "w": b["w"], "h": b["h"]})
    data = {"per": PER_PAGE, "topics": [t for t in topics if t["boards"]]}
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    files[OUT] = PAGE.replace("__TITLE__", html.escape(canvas.get("title", "設計稿"))).replace("__DATA__", payload)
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
