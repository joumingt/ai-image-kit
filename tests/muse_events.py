"""照 Muse 對話紀錄（muse-cli history --raw）的樣子做假的事件，給 test_muse_files.py 和 fake_muse_cli.py 用。

欄位是 2026-12 實際讀到的樣子（只留用得到的，代號都是假的）。
"""


def user(seq: int, text: str, turn: str | None, at: int) -> dict:
    """使用者傳的一句話：帶著這一輪的代號（turn=None：Muse 正在忙時收到的，併進正在做的那一輪，沒有自己的代號）"""
    return {"seq": seq, "event_name": "message.user", "occurred_at_ms": at,
            "payload": {"seq": seq, "role": "user", "content": text, "display_text": text,
                        "metadata": {"root_message_execution_id": turn} if turn else {}}}


def reply(seq: int, text: str, turn: str, start: int, end: int) -> dict:
    """Muse 這一輪的回覆：同一個代號，還有開始、寫完的時間"""
    return {"seq": seq, "event_name": "message.assistant", "occurred_at_ms": start,
            "payload": {"seq": seq, "role": "assistant", "content": text, "display_text": text, "status": "completed",
                        "message_id": f"assistant-msg-{turn}", "display_text_updated_at_ms": end,
                        "metadata": {"root_message_execution_id": turn, "started_at_ms": start}}}


def picture(seq: int, name: str, at: int, caption: str = "圖") -> dict:
    """一張圖（delta.presentation）：沒有帶代號；caption 是 Muse 寫的說明文字"""
    path = f"sandbox://workspace/imagine_media/{name}"
    return {"seq": seq, "event_name": "delta.presentation", "occurred_at_ms": at,
            "payload": {"seq": seq, "kind": "image", "image_path": path.removeprefix("sandbox://"),
                        "display_text": caption, "fallback_text": f"![{caption}]({path})",
                        "data": {"fallback_text": f"![{caption}]({path})",
                                 "images": [{"path": path, "mime": "image/webp", "label": caption,
                                             "variants": {"original": f"https://vm.example/media/raw/workspace/imagine_media/{name}"}}]}}}


def busy_chat(sent: str, mine: list[str], others: list[str], old: list[str] = ()) -> list[dict]:
    """同一個帳號同時有別人在用：我們傳了 sent，緊接著別的地方也傳了一句；兩邊的回覆和圖交錯出現。
    old：我們傳之前、對話裡就有的圖。"""
    events = [user(1, "之前的一句話", "turn-old", 100)]
    events += [picture(2 + i, name, 150) for i, name in enumerate(old)]
    events += [
        user(10, sent, "turn-mine", 1000),
        user(11, "請生成一張圖片：別的地方要的圖", "turn-other", 1100),
        reply(12, "好了，這是你要的圖。", "turn-mine", 20000, 20400),
    ]
    events += [picture(13 + i, name, 20200) for i, name in enumerate(mine)]
    events.append(reply(20, "好了，這是圓形貼紙。", "turn-other", 30000, 30400))
    events += [picture(21 + i, name, 30200) for i, name in enumerate(others)]
    return events
