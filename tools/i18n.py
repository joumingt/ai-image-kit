"""「AI 畫圖」視窗的多國語系（#26）。

- 語言檔：tools/ui/i18n/<語言>.json（一個語言一個檔，鍵都一樣；tests/test_i18n.py 檢查）。
  視窗的伺服器（app.py，這支的 t()）和畫面（app.js 的 t()）用同一份。
- 選的語言記在 ~/.ai-image-kit/settings.json 的 "lang"；"auto"＝跟 Windows 的顯示語言一樣，沒有的語言用 English。
- {名字} 換成參數。中文的話，數字結尾的參數後面接中文時空一格（「帳號 3 登入好了」，跟 kit 的寫法一樣；日文、韓文不空）。
- 日期、時間由畫面照語言排（瀏覽器的 Intl）：伺服器給 ⟦w:秒數⟧ 這種記號（when_mark），畫面換成那個語言的寫法。
- kit 指令印的字還是中文（給 AI 看的），這裡只管視窗。
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

# 選單上的順序；名字用每個語言自己的寫法（不懂現在這個語言的人也認得出來）
LANGS = [("zh-TW", "繁體中文"), ("zh-CN", "简体中文"), ("en", "English"), ("ja", "日本語"), ("ko", "한국어"),
         ("es", "Español"), ("fr", "Français"), ("de", "Deutsch"), ("pt", "Português"), ("ru", "Русский"),
         ("it", "Italiano"), ("vi", "Tiếng Việt"), ("th", "ไทย"), ("id", "Bahasa Indonesia")]
CODES = [code for code, _ in LANGS]
SOURCE = "zh-TW"   # 原文：其他語言少了哪個鍵就用它
FALLBACK = "en"    # Windows 的語言不在 LANGS 裡時用這個
DIR = Path(__file__).resolve().parent / "ui" / "i18n"
HOME = Path(os.environ.get("AI_KIT_HOME") or Path.home() / ".ai-image-kit")
SETTINGS = HOME / "settings.json"
# 視窗的名字（Windows 工作列上的標題）：找已經開著的視窗時，每一種都要認得
TITLES = ("AI 畫圖", "AI 画图", "AI Image Kit")

_tables: dict[str, dict] = {}
_lock = threading.Lock()
_current: str | None = None
_CJK = re.compile(r"[㐀-鿿]")
_PARAM = re.compile(r"\{(\w+)\}")


def table(code: str) -> dict:
    """一個語言的整份字（讀過就留著）；沒有這個檔回空的"""
    with _lock:
        if code not in _tables:
            try:
                _tables[code] = json.loads((DIR / f"{code}.json").read_text(encoding="utf-8")) if code in CODES else {}
            except (OSError, ValueError):
                _tables[code] = {}
        return _tables[code]


def fill(text: str, params: dict, spaced: bool = True) -> str:
    """把 {名字} 換成參數；spaced（中文）的話，數字結尾的參數後面接中文時空一格（日文、韓文平常不空）"""
    def put(m: re.Match) -> str:
        if m.group(1) not in params:
            return m.group(0)
        value = str(params[m.group(1)])
        after = text[m.end():m.end() + 1]
        if spaced and value[-1:].isdigit() and after and _CJK.match(after):
            value += " "
        return value
    return _PARAM.sub(put, text)


def match(raw: str | None) -> str:
    """「zh-Hant-TW」「zh_TW」「ja-JP」「pt-BR」這類寫法 → LANGS 裡的代碼（沒有的回 FALLBACK）"""
    tag = (raw or "").replace("_", "-").lower()
    if tag.startswith("zh"):
        simplified = any(x in tag for x in ("hans", "-cn", "-sg", "-my")) or tag in ("zh", "zh-chs")
        return "zh-CN" if simplified and "hant" not in tag else "zh-TW"
    base = tag.split("-")[0]
    return next((code for code in CODES if code == base), FALLBACK)


def system_lang() -> str:
    """Windows 的顯示語言（設定 → 時間與語言 → Windows 顯示語言）"""
    try:
        import ctypes
        import locale
        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return match(locale.windows_locale.get(lcid))
    except (AttributeError, OSError, ImportError):
        return match(os.environ.get("LANG"))


def load_settings() -> dict:
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def setting() -> str:
    """使用者選的："auto" 或 LANGS 裡的代碼"""
    value = load_settings().get("lang")
    return value if value in CODES else "auto"


def choose(value: str) -> str:
    """換語言（"auto" 或代碼），記進 settings.json；回傳實際用的語言"""
    global _current
    if value != "auto" and value not in CODES:
        raise ValueError(value)
    data = load_settings()
    data["lang"] = value
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_name(SETTINGS.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, SETTINGS)
    _current = system_lang() if value == "auto" else value
    return _current


def current() -> str:
    """現在用的語言（第一次問的時候讀 settings.json）"""
    global _current
    if _current is None:
        value = setting()
        _current = system_lang() if value == "auto" else value
    return _current


def plural(code: str, n: int) -> str:
    """跟 Intl.PluralRules 一樣的分類（只做這幾個語言用得到的）：one／few／many／other"""
    if code == "ru":
        if n % 10 == 1 and n % 100 != 11:
            return "one"
        return "few" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "many"
    if code in ("fr", "pt"):
        return "one" if n in (0, 1) else "other"
    if code in ("en", "es", "de", "it"):
        return "one" if n == 1 else "other"
    return "other"


def t(key: str, lang: str | None = None, **params) -> str:
    code = lang or current()
    text = None
    if isinstance(params.get("n"), int):  # 「鍵#one」這種單複數（app.js 的 pick 也一樣）
        text = table(code).get(f"{key}#{plural(code, params['n'])}")
    if not isinstance(text, str):
        text = table(code).get(key)
    if not isinstance(text, str):
        text = table(SOURCE).get(key)
    if not isinstance(text, str):
        text = key
    return fill(text, params, code.startswith("zh"))


def title(lang: str | None = None) -> str:
    return t("app.title", lang)


def raw_ok(lang: str | None = None) -> bool:
    """kit 印的中文進度能不能直接給使用者看（只有繁體中文）"""
    return (lang or current()) == SOURCE


def when_mark(ts: float | None, kind: str = "w") -> str:
    """給畫面換成那個語言的日期、時間：w＝之後的時間（今天 16:08／明天 09:00／12/17（四）），
    d＝之前的日子（今天 16:08／昨天／12/11），f＝之前的時間（今天 16:08／昨天 16:08／12/11 16:08），a＝多久以前更新"""
    return f"⟦{kind}:{int(ts)}⟧" if ts else ""
