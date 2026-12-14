"""每個 AI 服務都要提供的幾件事。加一個服務＝在 services/ 多一個檔案，再到 services/__init__.py 登記一行。

服務本身只管「用第 n 個帳號做一次」；換帳號、記錄誰用完了、印給使用者看的共同訊息，都在 runner.py。
使用者看得到的字一律白話（不要出現 cookie、token、CLI、API）。
"""
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from accounts import accounts, login_hint, name_of


class NotReady(Exception):
    """這個帳號不能用（沒登入、專用 Chrome 視窗還開著…）。訊息是給使用者看的。"""


class NotLoggedIn(NotReady):
    """這個帳號確定沒有登入（或登入過期了）：挑帳號時排到最後，等重新登入（runner.py）"""


class Unsupported(Exception):
    """這個服務不支援這件事（例如不能做影片、讀不到剩餘額度）。"""


@dataclass
class Result:
    """用一個帳號做一次的結果。
    status：ok＝成功；limit＝額度用完（換下一個帳號、記下用完）；fail＝其他失敗（換下一個帳號）
    message：要印給使用者看的一句話（已經帶好「Muse 帳號 2：」這類前綴），沒有就不印
    final：換別的帳號也一樣（例如錄音太長，這個服務轉不了）：不用再試這個服務的其他帳號
    """
    status: str
    files: list[Path] = field(default_factory=list)
    message: str = ""
    final: bool = False


@dataclass
class Check:
    """檢查登入的結果。status：ok／no_login（沒登入，detail 是原因）／fail（登入了但出錯，detail 是錯誤）"""
    status: str
    detail: str = ""


class Service:
    key = ""           # 程式裡用的名字，例如 "muse"
    name = ""          # 給人看的名字，例如 "Muse"
    login_url = ""     # 登入視窗要幫這個服務開的網址
    draw_wait = "大約要等一分鐘"  # 「畫圖中，＿＿…」
    video_wait = "大約要等幾分鐘"
    video_quota_hidden = False  # True＝影片另外算次數、而且看不到還剩幾支（視窗程式的「做影片」分頁寫「次數看不到」）
    quiet = False      # True＝不要把工具的原始回覆印出來（一次畫好幾張時好幾個帳號同時在畫，印出來會混在一起）

    # kit login 印給使用者看的步驟（第 1 個帳號、第 n 個帳號），{n} 會換成帳號編號
    login_step_first = ""
    login_step_more = ""

    def label(self, account: int) -> str:
        """「Muse」（只有一個帳號時）、「Muse 帳號 2」、「Muse 帳號 2（公司的）」"""
        if len(accounts()) <= 1:
            return self.name
        name = name_of(account)
        return f"{self.name} 帳號 {account}" + (f"（{name}）" if name else "")

    def check(self, account: int, say=print) -> Check:
        raise NotImplementedError

    def draw(self, account: int, prompt: str, out_dir: Path, say, images: list[Path] | None = None) -> Result:
        """用這個帳號畫一張。開始畫的時候自己 say「＿＿ 畫圖中，＿＿…」；不能用時丟 NotReady。
        images：參考圖（#24，使用者附的圖片檔），沒有就是 None。"""
        raise NotImplementedError

    def video(self, account: int, prompt: str, out_dir: Path, say) -> Result:
        """用這個帳號做一段影片（跟 draw 一樣：開始時自己 say「＿＿ 做影片中…」）。這個服務不能做影片就丟 Unsupported。"""
        raise Unsupported

    @property
    def makes_video(self) -> bool:
        return type(self).video is not Service.video

    transcribe_wait = "錄音越長要等越久"
    transcribe_rank = 9  # kit transcribe 沒指定服務時，照這個順序試（小的先）
    transcribe_long = False  # 長錄音切成一段一段（大約 20 分鐘）轉的時候，拿不拿來轉（聽得了 20 分鐘的才拿）

    def transcribe(self, account: int, audio: Path, note: str, out_dir: Path, say) -> Result:
        """用這個帳號把錄音轉成逐字稿（#23），存成 out_dir 裡跟錄音同名的 .txt（放在 Result.files）。
        note 是使用者另外的要求（沒有就是空字串）。開始時自己 say「＿＿ 轉逐字稿中…」。不能做丟 Unsupported。
        寫完但可能不完整時，Result 照樣是 ok，message 說明哪裡可能不完整。"""
        raise Unsupported

    @property
    def makes_transcript(self) -> bool:
        return type(self).transcribe is not Service.transcribe

    def usage(self, account: int) -> dict:
        """這個帳號的剩餘額度。格式（存檔、kit status --json、視窗程式都用這個）：
        {"plan": "免費方案", "windows": [{"label": "每週", "used": 49, "resets_at": 1797476045}], "unlimited": False}
        used＝用了幾 %（0～100），resets_at＝什麼時候重置（unix 秒，不知道就 None）。
        沒登入丟 NotReady；這個服務做不到丟 Unsupported；其他讀不到的情況丟一般的例外。"""
        raise Unsupported

    # 全部帳號都失敗時的最後一句話
    def all_failed_text(self) -> str:
        return f"每個 {self.name} 帳號都沒有給圖：可能是額度都用完了。"

    def all_failed_video_text(self) -> str:
        return (f"每個 {self.name} 帳號都沒有做出影片：可能是今天的影片額度用完了、這個帳號的方案不能做影片，"
                "或描述被拒絕（真人、品牌）。")

    def all_failed_transcript_text(self) -> str:
        return f"每個 {self.name} 帳號都沒有轉出逐字稿：可能是額度用完了，或錄音太長、格式不支援。"

    def no_account_text(self) -> str:
        return f"{self.name} 沒有可以用的帳號：{login_hint()}"

def same_file(a: Path, b: Path) -> bool:
    try:
        return a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def move_into(files: list[Path], out_dir: Path) -> list[Path]:
    """把檔案從暫存資料夾搬進 out_dir（通常是 img），回傳搬進去的（新的）檔案。
    已經有同名、內容也一樣的就不搬（Muse 的回覆有時會帶上同一個對話裡之前的圖）；
    同名但內容不一樣（例如 Gemini 用時間當檔名）就加 -2、-3，不蓋掉別的檔案。"""
    moved = []
    for src in files:
        dest, k = out_dir / src.name, 1
        while dest.exists():
            if same_file(src, dest):
                break
            k += 1
            dest = out_dir / f"{src.stem}-{k}{src.suffix}"
        if dest.exists():
            continue
        try:
            os.replace(src, dest)
        except OSError:
            try:
                shutil.move(str(src), str(dest))
            except OSError:
                continue
        moved.append(dest)
    return moved
