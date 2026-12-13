"""挑帳號的規則（accounts.account_order、runner.refresh_stale）的單元測試。

執行（在懶人包資料夾）：
  uv run --with websocket-client python -m unittest discover -s tests -v

只用暫存資料夾，不會碰到真的專用 Chrome 身分、也不會開 Chrome。
"""
import atexit
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HOME = Path(tempfile.mkdtemp(prefix="kit-test-"))
atexit.register(shutil.rmtree, HOME, ignore_errors=True)
os.environ["AI_CHROME_PROFILE"] = str(HOME / ".ai-chrome")  # accounts.py 載入時就決定資料夾，要在 import 前設好
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import accounts  # noqa: E402
import runner  # noqa: E402
from services import NotLoggedIn, NotReady  # noqa: E402

DAY = 24 * 3600


def usage(left: int, checked_at: float | None = None) -> dict:
    """記下的用量：一個每週的時段，還剩 left %"""
    return {"windows": [{"used": 100 - left, "resets_at": time.time() + 3 * DAY}],
            "checked_at": time.time() if checked_at is None else checked_at}


class Base(unittest.TestCase):
    def setUp(self):
        for n in range(1, accounts.MAX_ACCOUNTS + 1):
            folder = accounts.profile(n)
            if folder.exists():
                folder.rmdir()
        accounts.STATE.unlink(missing_ok=True)

    def make_accounts(self, *numbers: int) -> None:
        for n in numbers:
            accounts.profile(n).mkdir(parents=True, exist_ok=True)

    def set_state(self, **groups) -> None:
        accounts.save_state(groups)

    def order(self, service: str = "muse", spent_key: str | None = None) -> list[int]:
        return accounts.account_order(service, spent_key)


class OrderTest(Base):
    def test_not_used_yet_goes_by_remaining(self):
        self.make_accounts(1, 2)
        self.set_state(usage={"muse": {"1": usage(51), "2": usage(94)}})
        self.assertEqual(self.order(), [2, 1])

    def test_accounts_with_some_left_take_turns(self):
        """剩 94% 和 51% 都算有剩：最久沒用的先用，畫一張換一個"""
        self.make_accounts(1, 2)
        now = time.time()
        self.set_state(usage={"muse": {"1": usage(51), "2": usage(94)}})
        with mock.patch("accounts.time.time", return_value=now):
            accounts.mark_used("muse", 2)
        self.assertEqual(self.order(), [1, 2])
        with mock.patch("accounts.time.time", return_value=now + 60):
            accounts.mark_used("muse", 1)
        self.assertEqual(self.order(), [2, 1])

    def test_almost_out_waits_for_the_others(self):
        """剩不到 20% 的帳號：就算很久沒用，也排在有剩的後面"""
        self.make_accounts(1, 2, 3)
        now = time.time()
        self.set_state(usage={"muse": {"1": usage(10), "2": usage(60), "3": usage(15)}},
                       used={"muse": {"2": now, "3": now - 60}})
        self.assertEqual(self.order(), [2, 3, 1])

    def test_spent_after_almost_out_soonest_back_first(self):
        self.make_accounts(1, 2, 3, 4)
        now = time.time()
        self.set_state(usage={"muse": {"1": usage(10), "4": usage(0)}},
                       spent={"muse": {"2": now + 5 * DAY, "3": now + DAY}})
        # 1 快用完、還沒用完：在用完的前面；用完的照恢復時間（4 記下的用量是 0、沒有恢復時間的紀錄，排用完的第一個）
        self.assertEqual(self.order(), [1, 4, 3, 2])

    def test_unknown_remaining_counts_as_some_left(self):
        """不知道剩多少（沒查過、服務看不到用量）：當作有剩，跟其他有剩的輪流"""
        self.make_accounts(1, 2)
        self.set_state(usage={"muse": {"1": usage(80)}}, used={"muse": {"1": time.time()}})
        self.assertEqual(self.order(), [2, 1])

    def test_known_not_logged_in_goes_last(self):
        """沒登入的帳號（沒有用量紀錄、不知道剩多少）：以前排第一個，現在排最後"""
        self.make_accounts(1, 2, 3)
        now = time.time()
        self.set_state(usage={"muse": {"1": usage(51), "2": usage(94)}},
                       login={"muse": {"3": {"ok": False, "at": now}}},
                       spent={"muse": {"1": now + DAY}})
        self.assertEqual(self.order(), [2, 1, 3])

    def test_logged_in_again_comes_back(self):
        self.make_accounts(1, 3)
        self.set_state(usage={"muse": {"1": usage(51)}},
                       login={"muse": {"3": {"ok": False, "at": time.time() - 60}}})
        self.assertEqual(self.order(), [1, 3])
        accounts.record_login("muse", 3, True)
        self.assertEqual(self.order(), [3, 1])

    def test_usage_read_after_failed_login_means_logged_in(self):
        """登入失敗的紀錄比讀到的用量舊：之後讀得到用量，就是有登入了"""
        self.make_accounts(1)
        now = time.time()
        self.set_state(usage={"muse": {"1": usage(70, checked_at=now)}},
                       login={"muse": {"1": {"ok": False, "at": now - 60}}})
        self.assertFalse(accounts.known_no_login("muse", 1))

    def test_not_logged_in_is_per_service(self):
        self.make_accounts(1, 2)
        self.set_state(login={"gemini": {"1": {"ok": False, "at": time.time()}}})
        self.assertEqual(self.order("gemini"), [2, 1])
        self.assertEqual(self.order("muse"), [1, 2])

    def test_video_spent_is_separate(self):
        """影片次數用完只影響做影片，畫圖照常；輪流和登入看同一個服務"""
        self.make_accounts(1, 2)
        accounts.mark_spent("gemini:video", 1, until=time.time() + DAY)
        self.assertEqual(self.order("gemini"), [1, 2])
        self.assertEqual(self.order("gemini", "gemini:video"), [2, 1])
        accounts.mark_used("gemini", 1, "gemini:video")
        self.assertEqual(self.order("gemini", "gemini:video"), [2, 1])  # 用過了：輪到 2
        self.assertEqual(accounts.spent_until("gemini:video", 1), 0)  # 做成功就拿掉用完的紀錄

    def test_disabled_accounts_are_left_out(self):
        self.make_accounts(1, 2)
        accounts.set_disabled(1, True)
        self.assertEqual(self.order(), [2])

    def test_mark_used_records_login_and_clears_spent(self):
        self.make_accounts(1)
        accounts.mark_spent("muse", 1, until=time.time() + DAY)
        accounts.record_login("muse", 1, False)
        accounts.mark_used("muse", 1)
        state = accounts.load_state()
        self.assertEqual(accounts.spent_until("muse", 1, state), 0)
        self.assertTrue(accounts.last_login("muse", 1, state)["ok"])
        self.assertIn("1", state["used"]["muse"])

    def test_legacy_spent_record_cleared(self):
        self.make_accounts(1)
        self.set_state(muse={"1": "2099-01-01"})
        self.assertGreater(accounts.spent_until("muse", 1), time.time())
        accounts.mark_used("muse", 1)
        self.assertEqual(accounts.spent_until("muse", 1), 0)

    def test_forget_clears_turns(self):
        self.make_accounts(1)
        accounts.mark_used("muse", 1)
        accounts.note_usage_failed("muse", 1)
        accounts.forget(1)
        state = accounts.load_state()
        self.assertNotIn("1", state["used"]["muse"])
        self.assertNotIn("1", state["usage_tried"]["muse"])


class FakeService:
    """假的服務：記下讀了哪些帳號的用量；raises 指定某個帳號讀用量時丟什麼"""
    key, name = "muse", "Muse"

    def __init__(self, raises: dict | None = None):
        self.raises = raises or {}
        self.reads: list[int] = []

    def usage(self, account: int) -> dict:
        self.reads.append(account)
        if account in self.raises:
            raise self.raises[account]
        return {"windows": [{"used": 30, "resets_at": time.time() + DAY}]}


class RefreshTest(Base):
    def test_not_logged_in_is_read_once_a_day(self):
        self.make_accounts(1, 2, 3)
        svc = FakeService({3: NotLoggedIn("還沒登入")})
        runner.refresh_stale(svc, say=lambda *_: None)
        self.assertEqual(svc.reads, [1, 2, 3])
        self.assertTrue(accounts.known_no_login("muse", 3))
        self.assertEqual(self.order(), [1, 2, 3])

        svc.reads.clear()
        runner.refresh_stale(svc, say=lambda *_: None)
        self.assertEqual(svc.reads, [])  # 第二張圖：不用再等

        with mock.patch("runner.time.time", return_value=time.time() + DAY + 60):
            runner.refresh_stale(svc, say=lambda *_: None)
        self.assertEqual(svc.reads, [1, 2, 3])  # 過了一天才再看一次

    def test_other_read_failures_wait_a_day_too(self):
        self.make_accounts(1, 2)
        svc = FakeService({2: NotReady("專用的 Chrome 視窗還開著"), 1: RuntimeError("網站改版")})
        runner.refresh_stale(svc, say=lambda *_: None)
        self.assertEqual(svc.reads, [1, 2])
        self.assertFalse(accounts.known_no_login("muse", 2))  # 視窗開著不算沒登入
        svc.reads.clear()
        runner.refresh_stale(svc, say=lambda *_: None)
        self.assertEqual(svc.reads, [])

    def test_logged_in_again_is_read_next_time(self):
        self.make_accounts(1, 2)
        svc = FakeService({2: NotLoggedIn("還沒登入")})
        runner.refresh_stale(svc, say=lambda *_: None)
        accounts.record_login("muse", 2, True)  # kit check：重新登入成功
        svc = FakeService()
        runner.refresh_stale(svc, say=lambda *_: None)
        self.assertEqual(svc.reads, [2])

    def test_one_account_is_never_read(self):
        self.make_accounts(1)
        svc = FakeService()
        runner.refresh_stale(svc, say=lambda *_: None)
        self.assertEqual(svc.reads, [])


class MakeTest(Base):
    """runner.make 換帳號：沒登入的記下來、成功的記下用的時間"""

    def setUp(self):
        super().setUp()
        self.make_accounts(1, 2, 3)
        accounts.save_state({"usage": {"muse": {str(n): usage(80) for n in (1, 2, 3)}}})

    def run_make(self, draw) -> tuple[int, list]:
        svc = mock.Mock(key="muse", makes_video=True)
        svc.name = "Muse"
        svc.label = lambda n: f"Muse 帳號 {n}"
        svc.draw = draw
        steps = []
        with tempfile.TemporaryDirectory() as out:
            code, _ = runner.make(svc, "一隻貓", say=lambda *_: None, out_dir=Path(out), retry=False,
                                  step=lambda kind, n=None: steps.append((kind, n)))
        return code, steps

    def test_draws_take_turns_and_skip_not_logged_in(self):
        def draw(n, prompt, out_dir, say):
            if n == 1:
                raise NotLoggedIn("還沒登入")
            return runner_result("ok")

        code, steps = self.run_make(draw)
        self.assertEqual(code, 0)
        self.assertEqual(steps, [("start", 1), ("skip", 1), ("start", 2), ("ok", 2)])
        self.assertEqual(self.order(), [3, 2, 1])  # 1 沒登入排最後；2 剛用過，輪到 3
        code, steps = self.run_make(draw)
        self.assertEqual(steps, [("start", 3), ("ok", 3)])  # 不再先試沒登入的 1


def runner_result(status: str):
    from services import Result
    return Result(status)


if __name__ == "__main__":
    unittest.main()
