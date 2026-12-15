"""#26 視窗的多國語系：每個語言檔的鍵、參數都跟原文（繁體中文）一樣，程式用到的鍵都有。"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import i18n  # noqa: E402

PARAM = re.compile(r"\{(\w+)\}")
PLURALS = {"zero", "one", "two", "few", "many", "other"}


def load(code):
    return json.loads((i18n.DIR / f"{code}.json").read_text(encoding="utf-8"))


class LanguageFilesTest(unittest.TestCase):
    def setUp(self):
        self.source = load(i18n.SOURCE)

    def test_every_language_has_a_file(self):
        files = sorted(p.stem for p in i18n.DIR.glob("*.json"))
        self.assertEqual(files, sorted(i18n.CODES))

    def test_same_keys_and_params_as_source(self):
        for code in i18n.CODES:
            with self.subTest(code):
                table = load(code)
                base = [k for k in table if "#" not in k]
                self.assertEqual(sorted(set(self.source) - set(base)), [], "少了這些鍵")
                self.assertEqual(sorted(set(base) - set(self.source)), [], "多了這些鍵")
                for key, text in table.items():
                    self.assertIsInstance(text, str, key)
                    root, _, form = key.partition("#")
                    want = set(PARAM.findall(self.source[root]))
                    got = set(PARAM.findall(text))
                    if form:  # 單複數：鍵#one 這種，參數可以少（「The finished part…」不用寫數字）
                        self.assertIn(form, PLURALS, key)
                        self.assertLessEqual(got, want, key)
                    elif key == "when.date":  # 星期幾可以用短的（Sat）或一個字的（六）
                        self.assertTrue("md" in got and got & {"wd", "wdn"} and got <= {"md", "wd", "wdn"}, f"{code} {key}")
                    else:
                        self.assertEqual(got, want, key)
                    if self.source[root] and not form:
                        self.assertTrue(text.strip(), f"{code} {key} 是空的")

    def test_separators_kept(self):
        """接在別的字前面的（「第 1 張 · 」、「● 第 4 段…：」）結尾要留空白或分隔，不然會黏在一起"""
        for code in i18n.CODES:
            table = load(code)
            for key, text in self.source.items():
                if text.endswith(" · "):
                    self.assertTrue(table[key].endswith(" · "), f"{code} {key}")
            self.assertEqual(table["common.dot"], " · ", code)

    def test_native_names_and_titles(self):
        for code, name in i18n.LANGS:
            table = load(code)
            self.assertEqual(table["_lang"], name, code)
            self.assertIn(table["app.title"], i18n.TITLES, code)  # 找已經開著的視窗要認得標題

    def test_keys_used_in_code_exist(self):
        """程式裡寫死的鍵（T("…")、t("…")、tn("…")）都要在語言檔裡"""
        py = (ROOT / "tools" / "app.py").read_text(encoding="utf-8")
        js = (ROOT / "tools" / "ui" / "app.js").read_text(encoding="utf-8")
        used = set(re.findall(r"\bT\(\s*\"([a-z_][\w.]*)\"", py))
        used |= set(re.findall(r"\bi18n\.t\(\s*\"([a-z_][\w.]*)\"", py))
        used |= set(re.findall(r"\btn?\(\s*\"([a-z_][\w.]*)\"", js))
        self.assertGreater(len(used), 150)
        self.assertEqual(sorted(used - set(self.source)), [])


class HelpersTest(unittest.TestCase):
    def test_match_windows_languages(self):
        for raw, want in (("zh_TW", "zh-TW"), ("zh-Hant-HK", "zh-TW"), ("zh_HK", "zh-TW"), ("zh-CN", "zh-CN"), ("zh_SG", "zh-CN"),
                          ("zh-Hans", "zh-CN"), ("ja_JP", "ja"), ("pt_BR", "pt"), ("de-AT", "de"), ("ar_SA", "en"),
                          ("", "en"), (None, "en")):
            self.assertEqual(i18n.match(raw), want, raw)

    def test_fill_spaces_numbers_before_cjk(self):
        self.assertEqual(i18n.fill("帳號 {n}登入好了", {"n": 3}), "帳號 3 登入好了")
        self.assertEqual(i18n.fill("Account {n} is ready", {"n": 3}), "Account 3 is ready")
        self.assertEqual(i18n.fill("{a}／{b}", {"a": "x"}), "x／{b}")
        self.assertEqual(i18n.fill("{n}枚", {"n": 3}, spaced=False), "3枚")  # 日文、韓文不空
        self.assertEqual(i18n.t("acct.n", "ja", n=2), i18n.table("ja")["acct.n"].replace("{n}", "2"))

    def test_plural(self):
        self.assertEqual([i18n.plural("en", n) for n in (0, 1, 2)], ["other", "one", "other"])
        self.assertEqual([i18n.plural("ru", n) for n in (1, 2, 5, 11, 21, 22, 25)], ["one", "few", "many", "many", "one", "few", "many"])
        self.assertEqual(i18n.plural("fr", 0), "one")
        self.assertEqual(i18n.plural("ja", 1), "other")

    def test_t_falls_back_and_picks_plural(self):
        self.assertEqual(i18n.t("tr.missing_n", "en", n=1), "1 part missing")
        self.assertEqual(i18n.t("tr.missing_n", "en", n=2), "2 parts missing")
        self.assertEqual(i18n.t("no.such.key", "en"), "no.such.key")
        self.assertEqual(i18n.t("acct.n", "zh-TW", n=2), "帳號 2")

    def test_when_mark(self):
        self.assertEqual(i18n.when_mark(1765800000.7), "⟦w:1765800000⟧")
        self.assertEqual(i18n.when_mark(1765800000, "a"), "⟦a:1765800000⟧")
        self.assertEqual(i18n.when_mark(None), "")


if __name__ == "__main__":
    unittest.main()
