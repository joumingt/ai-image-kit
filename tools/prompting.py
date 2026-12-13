"""送出去的描述怎麼補（照 AGENTS.md「描述怎麼寫」）：視窗程式（app.py）和 MCP 服務（mcp_server.py）共用。
使用者看不到補上的那段，畫面上、回給 AI 的都是他自己寫的。"""
import re

SHAPES = {"16:9": "橫式 16:9", "9:16": "直式 9:16", "1:1": "方形 1:1"}
# 提到這些就當作使用者要畫面裡有字（不補「不要有文字」）
TEXT_WORDS = ("文字", "字樣", "字幕", "寫著", "寫上", "標題", "標語", "書法", "招牌", "海報", "商標", "logo", "text",
              "「", "『", '"', "“")
MAX_PROMPT = 2000


def shape_prompt(prompt: str, shape: str | None) -> str:
    """補上比例（描述裡已經寫了比例就不加），沒說要文字的話加「畫面裡不要有文字和商標」"""
    text = " ".join(prompt.split()).rstrip("。，,.、 ")
    extra = []
    if shape in SHAPES and not re.search(r"\d+\s*[:：比]\s*\d+", text):
        extra.append(SHAPES[shape])
    if not any(w in text.lower() for w in TEXT_WORDS):
        extra.append("畫面裡不要有文字和商標")
    return "，".join([text, *extra])
