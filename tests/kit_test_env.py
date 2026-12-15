"""測試共用的環境：暫存的帳號資料夾（不會碰到真的專用 Chrome 身分、也不會開 Chrome）。

accounts.py 載入時就決定資料夾，所以每個測試檔都要先 import 這個，再 import 懶人包的程式。
"""
import atexit
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HOME = Path(tempfile.mkdtemp(prefix="kit-test-"))
atexit.register(shutil.rmtree, HOME, ignore_errors=True)
os.environ["AI_CHROME_PROFILE"] = str(HOME / ".ai-chrome")
os.environ["AI_KIT_HOME"] = str(HOME / ".ai-image-kit")  # 自動更新的紀錄、最近的逐字稿
os.environ.setdefault("AI_KIT_NO_AUTO_UPDATE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import accounts  # noqa: E402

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
