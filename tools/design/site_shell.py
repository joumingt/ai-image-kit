"""設計稿網站兩頁（總覽頁 build_viewer.py、教科書 build_book.py）共用的外框：上方列、下方列、顏色、每個主題的插圖。

版面怎麼設計見 docs/設計稿/說明/20_設計稿網站.md。顏色、字型照 docs/art-style.md（跟視窗一樣）。
prefix 是從那一頁回到 docs/設計稿/ 的相對路徑：總覽頁是 ""，教科書是 "../"。
"""
import html

PRODUCT = "AI 畫圖懶人包"

# 每個主題（canvas.json 的 pages id）一張插圖，跟視窗的插圖同一個畫風（Muse 畫的，在 素材/圖/）
PICTURES = {
    "principles": "site-principles.webp",
    "empty": "empty-works.webp",
    "login": "empty-accounts.webp",
    "draw": "site-draw.webp",
    "video": "site-video.webp",
    "transcribe": "empty-transcripts.webp",
    "lang": "site-lang.webp",
    "accounts": "site-accounts.webp",
    "errors": "locked.webp",
}
HERO = "site-hero.webp"
ICON = "app-icon.webp"


def picture(topic: str, prefix: str) -> str:
    return f"{prefix}素材/圖/{PICTURES.get(topic, ICON)}"


CSS = """
:root{--ink:#2B2620;--sub:#6E6359;--line:#E8E1D7;--bg:#FBF8F3;--cream:#F4EEE5;--surface:#FFFFFF;--brand:#C4502C;--brand-dark:#A8401F;
--brand-soft:#FCEAE3;--teal:#1E7770;--teal-soft:#E2F2EF;--sun:#FFF5DB;--shadow:0 1px 2px rgba(60,40,20,.06),0 6px 22px rgba(60,40,20,.08)}
*{box-sizing:border-box}
body{margin:0;font-family:'Microsoft JhengHei UI','Microsoft JhengHei','PingFang TC','Noto Sans TC',sans-serif;color:var(--ink);background:var(--bg);line-height:1.7}
a{color:var(--teal)}
img.pic{mix-blend-mode:multiply}
header.site{display:flex;align-items:center;gap:22px;min-height:64px;padding:8px 24px;background:var(--surface);border-bottom:1px solid var(--line)}
header.site .brand{display:flex;align-items:center;gap:10px;color:var(--ink);text-decoration:none;white-space:nowrap}
header.site .brand img{width:36px;height:36px;border-radius:10px}
header.site .brand b{font-size:19px}
header.site .brand span{font-size:13px;color:var(--sub);border:1px solid var(--line);border-radius:999px;padding:0 10px}
header.site .switch{display:flex;gap:4px;padding:4px;background:#F1ECE4;border-radius:14px}
header.site .switch a{padding:6px 18px;border-radius:10px;color:var(--sub);text-decoration:none;font-size:15px;font-weight:700;white-space:nowrap}
header.site .switch a:hover{color:var(--ink)}
header.site .switch a[aria-current]{background:var(--surface);color:var(--ink);box-shadow:0 1px 3px rgba(60,40,20,.14)}
header.site .stat{margin-left:auto;font-size:13px;color:var(--sub);white-space:nowrap}
footer.site{display:flex;align-items:center;justify-content:center;gap:10px;flex-wrap:wrap;padding:26px 16px 34px;color:var(--sub);font-size:13px;border-top:1px solid var(--line);background:var(--surface)}
footer.site img{width:22px;height:22px;border-radius:6px}
.tag{display:inline-block;flex:none;padding:0 9px;border:2px solid var(--ink);border-radius:999px;background:var(--brand-soft);font-size:13px;font-weight:700;line-height:1.5;white-space:nowrap}
.pill{display:inline-block;padding:1px 10px;border-radius:999px;background:var(--teal-soft);color:var(--teal);font-size:13px;font-weight:700;white-space:nowrap}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-height:44px;padding:0 20px;border-radius:12px;border:2px solid var(--line);
background:var(--surface);color:var(--ink);font:inherit;font-size:16px;font-weight:700;text-decoration:none;white-space:nowrap;cursor:pointer}
.btn:hover{border-color:var(--teal);color:var(--teal)}
.btn.primary{background:var(--brand);border-color:var(--brand);color:#fff;min-height:52px;padding:0 26px;font-size:17px}
.btn.primary:hover{background:var(--brand-dark);border-color:var(--brand-dark);color:#fff}
.btn.small{min-height:34px;padding:0 12px;font-size:14px;border-radius:10px}
@media (max-width:760px){
  header.site{flex-wrap:wrap;gap:10px 14px;padding:10px 14px}
  header.site .brand span,header.site .stat{display:none}
  header.site .switch{margin-left:auto}
  header.site .switch a{padding:5px 12px;font-size:14px}
  footer.site .dot{display:none}
}
"""


def header(current: str, prefix: str, stat: str) -> str:
    """current：viewer（設計稿總覽）或 book（教科書）"""
    def tab(key: str, href: str, text: str) -> str:
        cur = " aria-current='page'" if key == current else ""
        return f"<a href='{href}'{cur}>{text}</a>"
    return (
        "<header class='site'>"
        f"<a class='brand' href='{prefix}設計稿.html'><img src='{prefix}素材/圖/{ICON}' alt=''><b>{PRODUCT}</b><span>設計稿</span></a>"
        "<nav class='switch' aria-label='切換'>"
        + tab("viewer", f"{prefix}設計稿.html", "設計稿總覽") + tab("book", f"{prefix}book/index.html", "教科書") +
        f"</nav><span class='stat'>{html.escape(stat)}</span></header>"
    )


def footer(prefix: str) -> str:
    return (f"<footer class='site'><img src='{prefix}素材/圖/{ICON}' alt=''><span>{PRODUCT} 設計稿</span>"
            "<span class='dot'>·</span><span>稿子裡的帳號、用量都是示範用的；圖是 Muse 畫的</span></footer>")
