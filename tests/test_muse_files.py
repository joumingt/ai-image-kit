"""Muse 畫好的檔案只算「這次」要求的（#18）：同一個帳號同時在別的地方用，別人要的圖不會跑進 img。

對話紀錄的判斷（own_files）直接測；整個畫圖流程（Muse.draw／video）用假的 muse-cli（fake_muse_cli.py），不連網路、不開 Chrome。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kit_test_env import Base

from muse_events import busy_chat, picture, reply, user
from services import muse
from services.muse import Muse, _fetched, _norm, own_files

SENT = "請生成一張圖片：木桌上的茶杯"
FAKE = Path(__file__).resolve().parent / "fake_muse_cli.py"


class OwnFilesTest(unittest.TestCase):
    def test_pictures_from_another_request_at_the_same_time_are_not_ours(self):
        events = busy_chat(SENT, mine=["media-generation-1-1-0-aaa.webp"],
                           others=["media-generation-app-23324d-bbb.webp", "sticker-alarm-clock.webp"])
        self.assertEqual(own_files(events, SENT), {"workspace/imagine_media/media-generation-1-1-0-aaa.webp"})

    def test_muse_can_name_our_picture_anything(self):
        events = busy_chat(SENT, mine=["landmark-pond-nobase.webp"], others=["media-generation-1-1-0-ccc.webp"])
        self.assertEqual(own_files(events, SENT), {"workspace/imagine_media/landmark-pond-nobase.webp"})

    def test_pictures_from_before_we_asked_are_not_ours(self):
        events = busy_chat(SENT, mine=["new.webp"], others=[], old=["loading-background.webp"])
        self.assertEqual(own_files(events, SENT), {"workspace/imagine_media/new.webp"})

    def test_the_last_time_we_said_the_same_thing_counts(self):
        """一次畫好幾張：同一個帳號接連傳一樣的話，只算最後一次的"""
        events = [
            user(1, SENT, "turn-1", 1000), reply(2, "好了", "turn-1", 5000, 5400), picture(3, "first.webp", 5200),
            user(4, SENT, "turn-2", 9000), reply(5, "好了", "turn-2", 15000, 15400), picture(6, "second.webp", 15200),
        ]
        self.assertEqual(own_files(events, SENT), {"workspace/imagine_media/second.webp"})

    def test_picture_after_the_reply_text_still_counts_when_nobody_else_spoke(self):
        events = [user(1, SENT, "turn-1", 1000), reply(2, "好了", "turn-1", 5000, 5400), picture(3, "late.mp4", 25000)]
        self.assertEqual(own_files(events, SENT), {"workspace/imagine_media/late.mp4"})

    def test_without_turn_ids_the_latest_message_decides(self):
        """紀錄的格式變了、沒有代號：算它前面最近一則使用者訊息的"""
        events = busy_chat(SENT, mine=["a.webp"], others=["b.webp"])
        for e in events:
            e["payload"].pop("metadata", None)
        self.assertEqual(own_files(events, SENT), set())  # 兩張前面最近的都是別人那句：寧可不算，換下一個帳號
        events = [user(1, SENT, "x", 1000), picture(2, "a.webp", 2000)]
        events[0]["payload"].pop("metadata")
        self.assertEqual(own_files(events, SENT), {"workspace/imagine_media/a.webp"})

    def test_our_message_folded_into_a_turn_that_was_already_running(self):
        """Muse 還在畫別人的圖時收到我們這句：併進那一輪一起回，兩張圖都在那一輪；用說明文字分"""
        apple = "請生成一張圖片：一顆放在白色盤子上的紅蘋果，水彩插畫，方形 1:1，畫面裡不要有文字和商標"
        sticker = "請生成一張圖片：兒童學習 App 的插圖，貼紙風，圓形貼紙：卡通眼睛，方形 1:1，畫面裡不要有文字和商標"
        events = [
            user(1, sticker, "turn-a", 1000), user(2, apple, None, 1500),
            reply(3, "上一張圓形貼紙做好了。", "turn-a", 5000, 5700), picture(4, "eyes.webp", 5600, "圓形貼紙：卡通眼睛"),
            reply(5, "這一張也做好了，一顆紅蘋果。", "turn-a", 5710, 6400), picture(6, "apple.webp", 6300, "盤子上的紅蘋果"),
        ]
        self.assertEqual(own_files(events, apple), {"workspace/imagine_media/apple.webp"})
        self.assertEqual(own_files(events, sticker), {"workspace/imagine_media/eyes.webp"})

    def test_someone_elses_message_folded_into_our_turn(self):
        apple = "請生成一張圖片：一顆放在白色盤子上的紅蘋果，水彩插畫，方形 1:1"
        boat = "請生成一張圖片：小朋友坐在小木船上划槳，圓形貼紙"
        events = [
            user(1, apple, "turn-a", 1000), user(2, boat, None, 1500),
            reply(3, "先補上剛才的紅蘋果。", "turn-a", 5000, 5300), picture(4, "red.webp", 5200, "白色盤子上一顆紅蘋果，水彩插畫"),
            reply(5, "這是圓形貼紙。", "turn-a", 5310, 5700), picture(6, "sticker-rowing.webp", 5600, "小朋友坐在小木船上划槳"),
        ]
        self.assertEqual(own_files(events, apple), {"workspace/imagine_media/red.webp"})

    def test_folded_turn_without_telling_captions_counts_nothing(self):
        """一輪回了兩句話、說明文字分不出來：不算（換下一個帳號再畫），不要拿到別人的圖"""
        events = [user(1, "請生成一張圖片：貓", "turn-a", 1000), user(2, "請生成一張圖片：狗", None, 1500),
                  reply(3, "好了", "turn-a", 5000, 5700), picture(4, "a.webp", 5600, "圖"), picture(5, "b.webp", 5650, "圖")]
        self.assertEqual(own_files(events, "請生成一張圖片：貓"), set())

    def test_cannot_find_what_we_sent(self):
        self.assertIsNone(own_files(busy_chat("別的話", ["a.webp"], []), SENT))
        self.assertIsNone(own_files([], SENT))

    def test_same_file_written_two_ways(self):
        self.assertEqual(_norm("sandbox://workspace/imagine_media/a%20b.webp"), "workspace/imagine_media/a b.webp")
        self.assertEqual(_norm("https://vm.example/media/raw/workspace/imagine_media/a.webp?x=1"),
                         "workspace/imagine_media/a.webp")


class FetchedTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="kit-fetched-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def test_reads_the_download_list_between_other_output(self):
        (self.dir / "a.webp").write_bytes(b"a")
        out = "downloaded 1.0 MB\n" + json.dumps({"sent": True, "downloads": [
            {"path": "sandbox://workspace/imagine_media/a.webp", "file": str(self.dir / "a.webp")},
            {"path": "sandbox://workspace/imagine_media/a.webp", "file": str(self.dir / "a.webp"), "skipped": "exists"},
            {"path": "sandbox://workspace/imagine_media/b.webp", "file": str(self.dir / "b.webp"), "error": "timeout"},
        ]}, indent=2)
        self.assertEqual(_fetched(out, self.dir), [("sandbox://workspace/imagine_media/a.webp", self.dir / "a.webp")])

    def test_unreadable_output_falls_back_to_the_folder(self):
        (self.dir / "a.webp").write_bytes(b"a")
        self.assertEqual(_fetched("看不懂的輸出", self.dir), [(None, self.dir / "a.webp")])


class DrawTest(Base):
    """整個 Muse.draw／video：假的 muse-cli 會同時下載「這次要的」和「別的地方要的」檔案"""

    def setUp(self):
        super().setUp()
        self.make_accounts(1)
        self.work = Path(tempfile.mkdtemp(prefix="kit-muse-"))
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.img = self.work / "img"
        self.img.mkdir()
        self.svc = Muse()
        self.svc.quiet = True
        patches = [
            mock.patch.object(muse, "read_cookies", return_value={"hatch_sess": "test"}),
            mock.patch.dict(os.environ, {"FAKE_MUSE": str(self.work / "scenario.json")}),
            muse.use_command([sys.executable, str(FAKE)], 30),
        ]
        for p in patches:
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)

    def scenario(self, mine: list[str], others: list[str], history: str = "ok") -> None:
        (self.work / "scenario.json").write_text(json.dumps({"mine": mine, "others": others, "history": history}),
                                                 encoding="utf-8")

    def draw(self):
        return self.svc.draw(1, "木桌上的茶杯", self.img, lambda *_: None)

    def left_in_img(self) -> list[str]:
        return sorted(p.name for p in self.img.iterdir())

    def test_only_this_requests_picture_goes_into_img(self):
        self.scenario(["media-generation-1-1-0-aaa.webp"], ["loading-background.webp", "landmark-kite.webp"])
        result = self.draw()
        self.assertEqual(result.status, "ok")
        self.assertEqual([p.name for p in result.files], ["media-generation-1-1-0-aaa.webp"])
        self.assertEqual(self.left_in_img(), ["media-generation-1-1-0-aaa.webp"])  # 也沒有留下暫存資料夾

    def test_unreadable_history_keeps_everything(self):
        self.scenario(["mine.webp"], ["other.webp"], history="broken")
        result = self.draw()
        self.assertEqual(sorted(p.name for p in result.files), ["mine.webp", "other.webp"])

    def test_history_without_our_message_keeps_everything(self):
        self.scenario(["mine.webp"], ["other.webp"], history="unknown")
        self.assertEqual(len(self.draw().files), 2)

    def test_only_other_requests_pictures_means_no_picture(self):
        self.scenario([], ["other.webp"])
        result = self.draw()
        self.assertEqual(result.status, "fail")
        self.assertEqual(self.left_in_img(), [])

    def test_the_same_picture_again_is_not_new(self):
        (self.img / "mine.webp").write_bytes(b"picture mine.webp")
        self.scenario(["mine.webp"], [])
        self.assertEqual(self.draw().status, "fail")
        self.assertEqual(self.left_in_img(), ["mine.webp"])

    def test_video_ignores_other_requests_files(self):
        self.scenario(["clip.mp4"], ["other.webp"])
        result = self.svc.video(1, "海邊", self.img, lambda *_: None)
        self.assertEqual((result.status, [p.name for p in result.files]), ("ok", ["clip.mp4"]))
        self.assertEqual(self.left_in_img(), ["clip.mp4"])


if __name__ == "__main__":
    unittest.main()
