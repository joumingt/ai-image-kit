"""設計稿公開前把關：這個 repo 是公開的，docs/設計稿/ 底下的東西（看板、板/、教科書）誰都看得到，
所以 commit／推上去之前掃一遍要公開的文字，有一筆就擋下（回傳 1）。結構跟 SeaglowKitchen 的 design_publish_check 一樣。

掃：docs/設計稿/ 底下的 設計稿.html、板/*.html、book/*.html、project/*.dc.html、說明/*.md、README.md、docs/art-style.md
（素材/ 是圖，掃不到字，只檢查檔名）
擋：
  - email（example.com／example.org 以外；稿子裡的假資料一律寫 user@example.com）
  - 台灣手機號碼、IP（127.0.0.1、0.0.0.0 以外）、內網主機名（.local、.lan、.internal）
  - 帶使用者名稱的路徑（使用者資料夾底下的完整路徑；說明裡要寫路徑就寫 %USERPROFILE%）
稿子裡的帳號一律用編號和假名字（「帳號 2（公司的）」），剩多少用假的數字，不要貼真的帳號、方案和用量。

用法：
  python tools/design_publish_check.py          # 改了 docs/設計稿/ 之後、commit 前跑
  python tools/design_publish_check.py --list   # 列出會掃的檔案
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DESIGN = ROOT / "docs" / "設計稿"

EMAIL = re.compile(r"[A-Za-z0-9._%+\-*…]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
ALLOWED_EMAIL = re.compile(r"@example\.(com|org|net)$", re.I)
PHONE = re.compile(r"(?<!\d)09\d{2}[- ]?\d{3}[- ]?\d{3}(?!\d)")
IP = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])")
INTERNAL_HOST = re.compile(r"\b[a-z0-9\-]+\.(local|lan|internal|intranet)\b", re.I)
USER_PATH = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+(?!Public\b|Default\b)[^\\/\s\"'<>]+", re.I)


def public_files() -> list[pathlib.Path]:
    files = [DESIGN / "設計稿.html", DESIGN / "README.md", ROOT / "docs" / "art-style.md"]
    for folder, pattern in (("板", "*.html"), ("book", "*.html"), ("project", "*.dc.html"), ("說明", "*.md")):
        files += sorted((DESIGN / folder).glob(pattern))
    return [f for f in files if f.is_file()]


def check_text(rel: str, text: str) -> list[str]:
    problems: list[str] = []
    for no, line in enumerate(text.splitlines(), 1):
        for m in EMAIL.finditer(line):
            if not ALLOWED_EMAIL.search(m.group(0)):
                problems.append(f"{rel}:{no} email：{m.group(0)}（假資料請寫 user@example.com）")
        for m in PHONE.finditer(line):
            problems.append(f"{rel}:{no} 手機號碼：{m.group(0)}")
        for m in IP.finditer(line):
            parts = [int(x) for x in m.groups()]
            if any(x > 255 for x in parts) or m.group(0) in {"127.0.0.1", "0.0.0.0"}:
                continue
            problems.append(f"{rel}:{no} IP：{m.group(0)}")
        for m in INTERNAL_HOST.finditer(line):
            problems.append(f"{rel}:{no} 內網主機名：{m.group(0)}")
        for m in USER_PATH.finditer(line):
            problems.append(f"{rel}:{no} 帶使用者名稱的路徑：{m.group(0)}（改寫成 %USERPROFILE%）")
    return problems


def main() -> int:
    files = public_files()
    if "--list" in sys.argv:
        for f in files:
            print(f.relative_to(ROOT))
        return 0
    problems: list[str] = []
    for f in files:
        rel = str(f.relative_to(ROOT)).replace("\\", "/")
        problems += check_text(rel, f.read_text(encoding="utf-8", errors="replace"))
    # 素材是圖：掃不到字，至少檔名不能帶 email、手機
    for f in sorted((DESIGN / "素材").rglob("*")) if (DESIGN / "素材").is_dir() else []:
        if f.is_file():
            problems += check_text(str(f.relative_to(ROOT)).replace("\\", "/"), f.name)
    if problems:
        print(f"設計稿公開前把關：{len(problems)} 筆不能公開")
        for p in problems[:200]:
            print("  " + p)
        return 1
    print(f"設計稿公開前把關：{len(files)} 個檔案 0 筆")
    return 0


if __name__ == "__main__":
    sys.exit(main())
