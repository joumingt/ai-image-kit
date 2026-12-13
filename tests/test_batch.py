"""一次畫好幾張（runner.make_many、kit draw --count／--and）的單元測試。用假的服務，不會真的畫圖。"""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from kit_test_env import DAY, Base, usage

import accounts
import kit
import runner
from locks import file_lock
from services import NotLoggedIn, Result


class FakeService:
    """假的服務：每個帳號照 plan 回應（ok／limit／fail／nologin，或一個函式），記下同時有幾個帳號在畫"""
    key, name, makes_video, quiet = "muse", "Muse", False, False

    def __init__(self, plan: dict | None = None, wait: float = 0.15, same_name: bool = False):
        self.plan = plan or {}
        self.wait, self.same_name = wait, same_name
        self.lock = threading.Lock()
        self.active: set[int] = set()
        self.most = 0
        self.calls: list[tuple[int, str]] = []
        self.quiet_seen: set[bool] = set()

    def label(self, n: int) -> str:
        return f"Muse 帳號 {n}"

    def no_account_text(self) -> str:
        return "還沒登入"

    def all_failed_text(self) -> str:
        return "每個帳號都沒有給圖"

    def usage(self, n: int) -> dict:
        return {"windows": [{"used": 10, "resets_at": time.time() + DAY}]}

    def draw(self, n: int, prompt: str, out_dir: Path, say) -> Result:
        with self.lock:
            if n in self.active:
                raise AssertionError(f"帳號 {n} 同時畫兩張")
            self.active.add(n)
            self.most = max(self.most, len(self.active))
            self.calls.append((n, prompt))
            self.quiet_seen.add(self.quiet)
        try:
            say(f"{self.label(n)} 畫圖中…")
            time.sleep(self.wait)
            what = self.plan.get(n, "ok")
            if callable(what):
                what = what(prompt)
            if what == "nologin":
                raise NotLoggedIn("還沒登入")
            if what in ("limit", "fail"):
                return Result(what, message=f"{self.label(n)}：{what}")
            name = "same.webp" if self.same_name else f"{prompt}-{n}-{time.monotonic_ns()}.webp"
            path = out_dir / name
            path.write_bytes(f"{n}-{time.monotonic_ns()}".encode())  # 每張內容都不一樣
            (out_dir / "other-file-in-the-folder.webp").write_bytes(b"x")  # 不是這張的檔案：不能被搬進 img
            return Result("ok", [path])
        finally:
            with self.lock:
                self.active.discard(n)


class BatchTest(Base):
    def setUp(self):
        super().setUp()
        self.out = Path(tempfile.mkdtemp(prefix="img-", dir=accounts.PROFILE.parent))
        self.lines: list[str] = []
        self.steps: list[tuple] = []

    def run_many(self, svc: FakeService, prompts: list[str]) -> tuple[int, list[Path]]:
        return runner.make_many(svc, prompts, say=self.lines.append, out_dir=self.out, retry=False,
                                step=lambda kind, n=None, item=None, **extra: self.steps.append((kind, n, item)))

    def fresh(self, *numbers: int, **left) -> None:
        """建立帳號，記下剛讀過的用量（不用在測試裡讀用量）"""
        self.make_accounts(*numbers)
        self.set_state(usage={"muse": {str(n): usage(left.get(f"a{n}", 80)) for n in numbers}})

    def test_two_accounts_draw_four_at_the_same_time(self):
        self.fresh(1, 2)
        svc = FakeService()
        code, files = self.run_many(svc, ["貓"] * 4)
        self.assertEqual(code, 0)
        self.assertEqual(len(files), 4)
        self.assertEqual(svc.most, 2)  # 兩個帳號同時在畫
        self.assertEqual(sorted(n for n, _ in svc.calls), [1, 1, 2, 2])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), sorted(p.name for p in files))  # 暫存資料夾清掉了
        self.assertTrue(svc.quiet_seen == {True} and svc.quiet is False)  # 畫的時候不印原始回覆，做完恢復
        self.assertTrue(any("4 張都畫好了" in line for line in self.lines))
        self.assertEqual({item for kind, _, item in self.steps if kind == "ok"}, {1, 2, 3, 4})

    def test_spent_account_hands_over_to_the_others(self):
        self.fresh(1, 2)
        svc = FakeService({1: "limit"})
        code, files = self.run_many(svc, ["貓"] * 4)
        self.assertEqual((code, len(files)), (0, 4))
        self.assertEqual([n for n, _ in svc.calls].count(1), 1)  # 用完就不再拿它畫
        self.assertGreater(accounts.spent_until("muse", 1), time.time())

    def test_not_logged_in_is_skipped_and_remembered(self):
        self.fresh(1, 2)
        svc = FakeService({2: "nologin"})
        code, files = self.run_many(svc, ["貓"] * 3)
        self.assertEqual((code, len(files)), (0, 3))
        self.assertTrue(accounts.known_no_login("muse", 2))
        self.assertTrue(any(kind == "skip" and n == 2 for kind, n, _ in self.steps))
        self.assertEqual([n for n, _ in svc.calls].count(2), 1)  # 沒登入：這次不再試它

    def test_refused_piece_tries_other_accounts_then_gives_up(self):
        """「狗」每個帳號都不給：只有那一張沒畫出來，說清楚是哪一張、為什麼；其他張照畫"""
        self.fresh(1, 2)
        svc = FakeService({1: lambda p: "fail" if p == "狗" else "ok", 2: lambda p: "fail" if p == "狗" else "ok"})
        code, files = self.run_many(svc, ["貓", "狗", "魚"])
        self.assertEqual(code, 2)
        self.assertEqual(len(files), 2)
        self.assertEqual(sorted(n for n, p in svc.calls if p == "狗"), [1, 2])  # 兩個帳號都試過
        self.assertIn(("gave_up", None, 2), self.steps)
        self.assertTrue(any(line.startswith("第 2 張沒畫出來：Muse 帳號") for line in self.lines))
        self.assertTrue(any("畫好了 2 張（共 3 張）" in line for line in self.lines))

    def test_spent_account_is_not_used_while_a_good_one_is_busy(self):
        """用完的帳號（最後才試的）不拿來同時畫：好的帳號忙的時候等它"""
        self.make_accounts(1, 2)
        self.set_state(usage={"muse": {"1": usage(80), "2": usage(80)}},
                       spent={"muse": {"2": time.time() + DAY}})
        svc = FakeService()
        code, files = self.run_many(svc, ["貓"] * 3)
        self.assertEqual((code, len(files)), (0, 3))
        self.assertEqual({n for n, _ in svc.calls}, {1})
        self.assertEqual(svc.most, 1)

    def test_spent_account_is_tried_last_for_a_piece(self):
        """某一張在好的帳號沒畫出來：才拿用完的帳號試（可能已經恢復）"""
        self.make_accounts(1, 2)
        self.set_state(usage={"muse": {"1": usage(80), "2": usage(80)}},
                       spent={"muse": {"2": time.time() + DAY}})
        svc = FakeService({1: lambda p: "fail" if p == "狗" else "ok"})
        code, files = self.run_many(svc, ["貓", "狗"])
        self.assertEqual((code, len(files)), (0, 2))
        self.assertIn((2, "狗"), svc.calls)

    def test_same_file_names_are_kept_apart(self):
        """兩個帳號同時存出同名的檔案（例如 Gemini 用時間當檔名）：兩個都留著，不互相蓋掉"""
        self.fresh(1, 2)
        code, files = self.run_many(FakeService(same_name=True), ["貓"] * 2)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(p.name for p in files), ["same-2.webp", "same.webp"])

    def test_files_from_earlier_are_not_counted_again(self):
        """Muse 的回覆帶上之前的圖（同名、內容一樣）：不再搬一份，也不算這張畫好了"""
        self.fresh(1)
        (self.out / "old.webp").write_bytes(b"img")

        def draw(n, prompt, out_dir, say):
            (out_dir / "old.webp").write_bytes(b"img")
            if prompt == "貓":
                (out_dir / "new.webp").write_bytes(b"new")
                return Result("ok", [out_dir / "old.webp", out_dir / "new.webp"])
            return Result("ok", [out_dir / "old.webp"])

        svc = FakeService()
        svc.draw = draw
        code, files = self.run_many(svc, ["貓", "狗"])
        self.assertEqual(code, 2)
        self.assertEqual([p.name for p in files], ["new.webp"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["new.webp", "old.webp"])
        self.assertTrue(any("第 2 張：Muse 帳號 1：沒有收到新的圖" in line for line in self.lines))

    def test_no_accounts(self):
        code, files = self.run_many(FakeService(), ["貓"] * 2)
        self.assertEqual((code, files), (1, []))
        self.assertIn(("none", None, None), self.steps)

    def test_one_prompt_is_the_same_as_make(self):
        self.fresh(1)
        with mock.patch("runner.make", return_value=(0, [])) as make:
            runner.make_many(FakeService(), ["貓"], out_dir=self.out, retry=False)
        make.assert_called_once()


class OtherProgramTest(BatchTest):
    """別的程式（另一個 kit 指令、視窗、別的專案的 AI）正在用某個帳號：先用空著的，都在用就排隊（#18）"""

    def hold(self, n: int, seconds: float) -> None:
        """在另一個執行緒鎖住帳號 n（像別的程式正在用它），seconds 秒後放開"""
        ready = threading.Event()

        def holder():
            with file_lock(runner._account_lock(FakeService(), n), wait=1) as got:
                self.assertTrue(got)
                ready.set()
                time.sleep(seconds)

        thread = threading.Thread(target=holder, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        ready.wait(2)
        self.assertTrue(runner.busy_elsewhere(FakeService(), n))

    def make(self, svc: FakeService) -> tuple[int, list[Path]]:
        return runner.make(svc, "貓", say=self.lines.append, out_dir=self.out, retry=False)

    def test_single_draw_uses_a_free_account_first(self):
        self.fresh(1, 2, a1=90, a2=60)  # 平常會先用 1
        self.hold(1, 1.0)
        svc = FakeService()
        self.assertEqual(self.make(svc)[0], 0)
        self.assertEqual(svc.calls, [(2, "貓")])
        self.assertFalse(any("正在做別的" in line for line in self.lines))

    def test_waits_when_the_only_account_is_busy(self):
        self.fresh(1)
        self.hold(1, 0.6)
        svc = FakeService()
        started = time.monotonic()
        self.assertEqual(self.make(svc)[0], 0)
        self.assertGreater(time.monotonic() - started, 0.4)
        self.assertTrue(any("Muse 帳號 1 正在做別的" in line for line in self.lines))
        self.assertFalse(runner.busy_elsewhere(svc, 1))  # 畫完放開了

    def test_batch_starts_with_the_free_account(self):
        self.fresh(1, 2, a1=90, a2=60)
        self.hold(1, 0.6)
        svc = FakeService()
        code, files = self.run_many(svc, ["貓", "狗"])
        self.assertEqual((code, len(files)), (0, 2))
        self.assertEqual(svc.calls[0][0], 2)  # 空著的先畫
        self.assertTrue(any("正在做別的" in line for line in self.lines))  # 另一張排隊等帳號 1


class ParseTest(unittest.TestCase):
    def test_count_and_and(self):
        self.assertEqual(kit.parse_draw(["--count", "3", "一隻", "貓"], "muse"), ("muse", ["一隻 貓"] * 3))
        self.assertEqual(kit.parse_draw(["貓", "--and", "狗", "--count=2", "--via", "gemini"], "muse"),
                         ("gemini", ["貓", "貓", "狗", "狗"]))
        self.assertEqual(kit.parse_draw(["--via", "gemini", "a cat on a sofa"], "muse"), ("gemini", ["a cat on a sofa"]))

    def test_limits(self):
        for args in (["--count", "0", "貓"], ["--count", "11", "貓"], ["--count", "x", "貓"],
                     ["--count", "6", "貓", "--and", "狗"]):
            with self.assertRaises(SystemExit):
                kit.parse_draw(args, "muse")


if __name__ == "__main__":
    unittest.main()
