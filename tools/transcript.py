"""逐字稿（#23）：Muse、Gemini 共用的部分：怎麼請它寫、怎麼看寫完了沒、怎麼請它接著寫、存檔。

很長的錄音整個丟給 Gemini 不行（2026-12 實測 3 小時的會議：逐字稿只寫到大約前一個小時，後面還自己編了一個
「我們今天就先到這邊」的結尾）。所以比 SPLIT_OVER 長的錄音先切成大約 SPLIT_EVERY 一段（tools/audio_split.py），
一段一段轉，再接起來（kit.py 的 cmd_transcribe）。

一次回覆也可能寫不完（實測 Gemini 一次最多寫 3 萬多字，被切掉的停在一句話中間）：請它全部寫完時最後一行寫 END，
沒寫完就在同一個對話請它從停下的地方接著寫，最多 MAX_ROUNDS 次。請它接著寫時告訴它最後寫到哪裡（時間或最後一句）。
它常常不寫 END（也不寫時間），所以回覆不長（LONG 以下）就算寫完了。不能看最後一句完不完整：切出來的一段，
錄音本來就停在半句話；那時候請它「接著寫」，它會自己編下去（實測編了一段「今天就先到這邊」）。
"""
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from services.base import move_into

END = "（逐字稿結束）"
MAX_ROUNDS = 10  # 一份逐字稿最多分幾次寫（第一次加上接著寫的次數）
AUDIO = (".m4a", ".mp3", ".wav", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wma", ".amr", ".webm", ".mp4", ".mov")
MAX_SIZE = 500 * 1024 * 1024  # 再大就不收（上傳太久，Muse、Gemini 也不一定吃得下）

_STAMP = re.compile(r"\[(\d{1,2}:\d{2}(?::\d{2})?)\]")
LONG = 20000  # 一次回覆有這麼長（字），多半是寫到上限被切掉了（實測 Gemini 一次最多 3 萬多字）
_CITE = re.compile(r"\s*\[cite(?:_start|_end)?(?::[^\]]*)?\]")  # Gemini 有時候在句子後面加的引用標記，例如 [cite: 1]

SPLIT_EVERY = 20 * 60  # 長錄音切成一段大約幾秒（實測 10、20 分鐘的錄音 Gemini 都轉得完整）
SPLIT_OVER = 25 * 60   # 比這個長才切
SPLITTER = Path(__file__).with_name("audio_split.py")
SPLIT_TIMEOUT = 900    # 切錄音最多等幾秒（第一次要先下載 PyAV；搬不了封包的格式要重新編碼）
NOT_DONE = "（這一段沒轉出來）"


def first_prompt(note: str = "") -> str:
    lines = [
        "請把附件的錄音檔完整轉成逐字稿：",
        "- 照順序寫出每一句話，不要摘要、不要省略、不要加自己的說明。",
        "- 只寫錄音裡聽得到的話：錄音停在哪裡就寫到哪裡，不要自己補結尾；聽不清楚的地方寫（聽不清楚）。",
        "- 不同的人說話時換行，開頭標示「說話者 1：」「說話者 2：」（知道名字就寫名字）。",
        "- 每一段開頭加上這段在錄音裡的時間，例如 [00:12:34]。",
        f"- 錄音全部寫完時，最後一行寫「{END}」；一次寫不完沒關係，寫到哪裡停在哪裡，我會請你接著寫。",
    ]
    if note.strip():
        lines.append(f"另外：{note.strip()}")
    return "\n".join(lines)


def last_stamp(text: str) -> str | None:
    found = _STAMP.findall(text or "")
    return found[-1] if found else None


def _last_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip() and END not in line]
    return lines[-1] if lines else ""


def more_prompt(text_so_far: str) -> str:
    stamp, last = last_stamp(text_so_far), _last_line(text_so_far)[-60:]
    where = (f"最後一段是 [{stamp}] 開始的那段" if stamp else
             f"上次最後寫到「{last}」" if last else "上一則回覆的最後一句")
    return (f"還沒寫完。請從上次停下的地方接著寫（{where}，從它的下一句開始，不要重複已經寫過的），"
            f"格式跟前面一樣，直接寫逐字稿、不要加說明。錄音全部寫完時，最後一行寫「{END}」。")


def finished(text: str) -> bool:
    """寫完了沒：最後幾行有 END（模型有時會在後面再加一句客套話）；或是沒寫 END，但回覆不長（LONG 以下：沒寫到上限）"""
    tail = [line.strip() for line in (text or "").strip().splitlines()[-3:]]
    if any(END in line for line in tail):
        return True
    t = (text or "").strip()
    return bool(t) and len(t) < LONG


def nothing_more(reply: str) -> bool:
    """請它接著寫，回的是「已經寫完了」這類話、沒有新的逐字稿（很短、沒有說話的人、沒有時間）"""
    t = (reply or "").replace(END, "").strip()
    return len(t) < 200 and "說話者" not in t and "：" not in t and not _STAMP.search(t)


_SPEAKER = re.compile(r"^\s*(?:\[[\d:]+\]\s*)?[^\s：:]{1,15}\s?\d{0,2}\s*[：:]", re.M)  # 「說話者 1：」「王經理：」


def not_a_transcript(reply: str) -> bool:
    """第一次回的不是逐字稿：很短、沒有一行是「誰：說了什麼」。
    例如它沒收到錄音（實測 Gemini 偶爾回「目前沒有看到附加的錄音檔」）、拒絕、只回一句客套話"""
    t = _CITE.sub("", reply or "").strip()
    return len(t) < 300 and not _SPEAKER.search(t)


def _lines(text: str) -> list[str]:
    lines = (_CITE.sub("", line).strip() for line in (text or "").splitlines())
    return [line for line in lines if line and line != END]


def join(parts: list[str]) -> str:
    """把每次的回覆接起來：拿掉 END、每行前後的空白，還有接著寫時重複前一段最後幾行的句子"""
    out: list[str] = []
    for part in parts:
        lines = _lines(part)
        recent = set(out[-10:])
        while lines and lines[0] in recent:  # 接著寫常常從前一段的最後一兩句開始
            lines.pop(0)
        out += lines
    return "\n".join(out).replace(END, "").rstrip() + "\n"


def save(audio: Path, text: str, out_dir: Path) -> Path:
    """存成 out_dir 裡跟錄音同名的 .txt（已經有同名、內容不一樣的就加 -2、-3），UTF-8 加 BOM（記事本、Word 打開不會亂碼）"""
    tmp = Path(tempfile.mkdtemp(prefix=".transcript-", dir=out_dir))
    try:
        src = tmp / f"{audio.stem}.txt"
        src.write_text(text, encoding="utf-8-sig")
        moved = move_into([src], out_dir)
        if moved:
            return moved[0]
        return out_dir / src.name  # 一模一樣的逐字稿已經在那裡了
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def incomplete_note(label: str, rounds: int) -> str:
    return (f"{label}：寫了 {rounds} 次還沒寫到錄音結束，逐字稿可能少了後面的部分（存下來的是寫好的部分）。"
            "可以換另一個服務再轉一次（kit transcribe --via …）比對。")


# ---------- 很長的錄音：切成幾段，一段一段轉 ----------

@dataclass
class Part:
    path: Path
    start: float   # 在整個錄音裡從第幾秒開始
    length: float  # 幾秒

    @property
    def end(self) -> float:
        return self.start + self.length


def hms(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def length_text(seconds: float) -> str:
    """「3 小時 11 分」「25 分鐘」"""
    m = max(1, int(round(seconds / 60)))
    return f"{m // 60} 小時 {m % 60} 分" if m >= 60 else f"{m} 分鐘"


def wait_minutes(seconds: float) -> tuple[int, int]:
    """長錄音大約要等幾分鐘：一小時的錄音 2 到 5 分鐘（實測 3 小時 11 分的會議，一段 19 分鐘：7 到 13 分鐘）"""
    hours = seconds / 3600
    lo = max(1, round(hours * 2))
    return lo, max(lo + 1, math.ceil(hours * 5))


def _uv() -> str | None:
    from updater import find_uv  # 用到才載入（updater 很大）
    return find_uv()


def split_audio(audio: Path, folder: Path, every: float = SPLIT_EVERY, over: float = SPLIT_OVER,
                timeout: float = SPLIT_TIMEOUT) -> tuple[float | None, list[Part], str]:
    """長錄音切成幾段放進 folder（audio_split.py，用 uv run 跑：要 PyAV，第一次 uv 會先下載）。
    回傳 (錄音有幾秒, 每一段, 切不了的原因)；錄音不長就不切（每一段是空的、原因也是空的）"""
    uv = _uv()
    if not uv:
        return None, [], "找不到 uv"
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    cmd = [uv, "run", "-q", str(SPLITTER), str(audio), str(folder), "--every", str(every), "--over", str(over)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return None, [], "切太久了"
    except OSError as e:
        return None, [], f"執行不了 uv（{e}）"
    lines = [line for line in (r.stdout or "").splitlines() if line.strip().startswith("{")]
    try:
        data = json.loads(lines[-1])
    except (IndexError, ValueError):
        why = (r.stderr or "").strip().splitlines()[-1:] or ["沒有回應"]
        return None, [], f"切錄音的工具出錯了（{why[0][:200]}）"
    if data.get("error"):
        return None, [], f"讀不了這個錄音（{str(data['error'])[:200]}）"
    parts = [Part(Path(p["path"]), float(p["start"]), float(p["length"])) for p in data.get("parts") or []]
    return float(data.get("duration") or 0) or None, parts, ""


def probe_duration(audio: Path, timeout: float = SPLIT_TIMEOUT) -> float | None:
    """錄音有幾秒（audio_split.py --probe；第一次 uv 要先下載 PyAV）。讀不到回 None"""
    uv = _uv()
    if not uv:
        return None
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    try:
        r = subprocess.run([uv, "run", "-q", str(SPLITTER), "--probe", str(audio)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        lines = [line for line in (r.stdout or "").splitlines() if line.strip().startswith("{")]
        return float(json.loads(lines[-1]).get("duration") or 0) or None
    except (OSError, subprocess.TimeoutExpired, IndexError, ValueError, TypeError):
        return None


# ---------- 最近的逐字稿（視窗的「最近的逐字稿」用） ----------
# 逐字稿存在各個錄音旁邊，視窗掃不到：kit 每轉好一份就記在這裡（只有路徑、時間、字數，沒有內容）。

HOME = Path(os.environ.get("AI_KIT_HOME") or Path.home() / ".ai-image-kit")  # 跟 updater.DATA 一樣
HISTORY = HOME / "transcripts.json"
HISTORY_MAX = 30


def _history_lock():
    from locks import file_lock
    return file_lock(HISTORY.with_suffix(".lock"), wait=5)


def load_history() -> list[dict]:
    try:
        items = json.loads(HISTORY.read_text(encoding="utf-8")).get("items")
        return [i for i in items if isinstance(i, dict) and isinstance(i.get("path"), str)] if isinstance(items, list) else []
    except (OSError, ValueError, AttributeError):
        return []


def remember(path: Path, audio: Path, **info) -> None:
    """記下（或更新）一份逐字稿：path、audio、at（時間）、chars（字數），info 是其他的（parts 幾段、missing 少了哪幾段）"""
    try:
        chars = len(path.read_text(encoding="utf-8-sig", errors="replace"))
    except OSError:
        chars = 0
    entry = {"path": str(path), "audio": str(audio), "at": time.time(), "chars": chars, **info}
    with _history_lock():
        items = [i for i in load_history() if i["path"].lower() != str(path).lower()]
        items.insert(0, entry)
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = HISTORY.with_name(HISTORY.name + ".tmp")
        tmp.write_text(json.dumps({"items": items[:HISTORY_MAX]}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, HISTORY)


def part_note(note: str, part: Part, before: str = "") -> str:
    """一段的另外要求：這一段在錄音裡的哪裡、前一段最後幾句（說話者的編號盡量接得上）"""
    # 不寫「第幾段」：實測它會把「第八段」寫進逐字稿裡（「今天我們第八段就先到這邊」）
    lines = [f"這個錄音是從一個很長的錄音切出來的一部分（整個錄音的 {hms(part.start)} 到 {hms(part.end)}）；"
             f"時間請從 [{hms(part.start)}] 開始算。開頭和結尾可能是半句話，照聽到的寫，不要補完。"]
    if before.strip():
        lines.append(f"它前面的錄音最後幾句是：\n{before.strip()}\n說話者的編號請盡量跟前面一樣（聽得出是同一個人就用同一個編號）。")
    if note.strip():
        lines.append(note.strip())
    return "\n".join(lines)


def tail(text: str, count: int = 4) -> str:
    """最後幾行（每行最多 80 字），給下一段參考"""
    return "\n".join(line[:80] for line in _lines(text)[-count:])


def _seconds(stamp: str) -> int:
    total = 0
    for piece in stamp.split(":"):
        total = total * 60 + int(piece)
    return total


def shift_stamps(text: str, offset: float) -> str:
    """一段的時間是從 0 算的（沒照「從 [01:00:00] 開始算」做）：加上這一段開始的時間"""
    found = _STAMP.findall(text or "")
    if offset < 1 or not found or _seconds(found[0]) >= offset - 60:
        return text
    return _STAMP.sub(lambda m: f"[{hms(_seconds(m.group(1)) + offset)}]", text)


def assemble(parts: list[Part], texts: list[str | None], waiting: str = "") -> str:
    """把每一段的逐字稿接起來，每一段前面標出它在錄音裡的時間。
    texts[i] 是 None：這一段沒轉出來（waiting 有給：還沒轉到，用 waiting 那句話）"""
    out: list[str] = []
    for i, part in enumerate(parts):
        text = texts[i] if i < len(texts) else None
        out.append(f"──── {hms(part.start)} ～ {hms(part.end)} ────")
        out.append(shift_stamps(text, part.start).strip() if text else (waiting if waiting and i >= len(texts) else NOT_DONE))
        out.append("")
    return "\n".join(out).rstrip() + "\n"
