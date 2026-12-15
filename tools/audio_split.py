# /// script
# requires-python = ">=3.10"
# dependencies = ["av"]
# ///
"""把很長的錄音切成好幾段（#23），kit transcribe 再一段一段轉逐字稿。

為什麼要切：2026-12 實測 Gemini 轉一個 3 小時的會議錄音，逐字稿只寫到大約前一個小時，後面還自己編了一個
「好，那我們今天就先到這邊」的結尾；轉 10、20 分鐘的錄音就是完整的。所以長錄音切成大約 20 分鐘一段。

用法（由 tools/transcript.py 用 uv run 呼叫；第一次 uv 會先下載 PyAV）：
  uv run -q tools/audio_split.py 錄音檔 輸出資料夾 [--every 秒] [--over 秒]
  uv run -q tools/audio_split.py --probe 錄音檔     只看錄音有幾秒（視窗選好錄音時用）：{"duration": 秒}
印出一行 JSON：{"duration": 秒, "parts": [{"path": …, "start": 秒, "length": 秒}, …]}
錄音不比 --over 長就不切（parts 是空的）。切的時候盡量不重新編碼（直接搬封包，幾秒鐘就好），
搬不了的格式才轉成 AAC（.m4a）。影片檔只留聲音。
"""
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

import av

EVERY = 20 * 60  # 一段大約幾秒
OVER = 25 * 60   # 比這個長才切

# 不重新編碼時，輸出用的格式：副檔名 →（PyAV 的格式名稱, 輸出的副檔名）
COPY_AS = {
    ".m4a": ("ipod", ".m4a"), ".mp4": ("ipod", ".m4a"), ".mov": ("ipod", ".m4a"), ".aac": ("ipod", ".m4a"),
    ".mp3": ("mp3", ".mp3"), ".wav": ("wav", ".wav"), ".flac": ("flac", ".flac"),
    ".ogg": ("ogg", ".ogg"), ".oga": ("ogg", ".ogg"), ".opus": ("ogg", ".ogg"), ".webm": ("webm", ".webm"),
    ".wma": ("asf", ".wma"), ".amr": ("amr", ".amr"),
}


def duration_of(path: Path) -> float:
    """錄音有幾秒（容器沒寫的話，讀一遍最後一個封包的時間）"""
    with av.open(str(path)) as c:
        if c.duration:
            return c.duration / av.time_base
        st = c.streams.audio[0]
        last = 0.0
        for pkt in c.demux(st):
            if pkt.pts is not None:
                last = max(last, float((pkt.pts + (pkt.duration or 0)) * pkt.time_base))
        return last


def plan(duration: float, every: float) -> list[tuple[float, float]]:
    """平均切成每段不超過 every 秒（不會剩一小段在最後）：[(開始, 長度), …]"""
    n = max(1, math.ceil(duration / every))
    length = duration / n
    return [(i * length, length) for i in range(n)]


def _name(folder: Path, i: int, ext: str) -> Path:
    return folder / f"part-{i + 1:02d}{ext}"


def copy_split(src: Path, folder: Path, parts: list[tuple[float, float]]) -> list[Path]:
    """直接搬封包（不重新編碼）。每一段的時間從 0 開始"""
    fmt, ext = COPY_AS[src.suffix.lower()]
    paths: list[Path] = []
    with av.open(str(src)) as inp:
        ist = inp.streams.audio[0]
        zero = None
        out = ost = None
        cur, first = -1, 0
        try:
            for pkt in inp.demux(ist):
                if pkt.pts is None or pkt.size == 0:
                    continue
                if zero is None:
                    zero = pkt.pts
                t = float((pkt.pts - zero) * pkt.time_base)
                idx = min(len(parts) - 1, max(0, int(t // parts[0][1])))
                if idx != cur:
                    if out is not None:
                        out.close()
                    paths.append(_name(folder, idx, ext))
                    out = av.open(str(paths[-1]), "w", format=fmt)
                    ost = out.add_stream_from_template(ist)
                    cur, first = idx, pkt.pts
                pkt.dts = (pkt.dts if pkt.dts is not None else pkt.pts) - first
                pkt.pts -= first
                pkt.stream = ost
                out.mux(pkt)
        finally:
            if out is not None:
                out.close()
    return paths


def encode_split(src: Path, folder: Path, parts: list[tuple[float, float]]) -> list[Path]:
    """解碼再編成 AAC（.m4a）：搬不了封包的格式用這個。用樣本數算時間（有的格式沒有時間戳記）"""
    paths: list[Path] = []
    with av.open(str(src)) as inp:
        ist = inp.streams.audio[0]
        rate = ist.codec_context.sample_rate or 16000
        out = ost = None
        cur, done, in_part = -1, 0, 0

        def finish():
            for p in ost.encode(None):
                out.mux(p)
            out.close()

        try:
            for frame in inp.decode(ist):
                idx = min(len(parts) - 1, int((done / rate) // parts[0][1]))
                if idx != cur:
                    if out is not None:
                        finish()
                    paths.append(_name(folder, idx, ".m4a"))
                    out = av.open(str(paths[-1]), "w", format="ipod")
                    ost = out.add_stream("aac", rate=rate, layout="mono")
                    ost.bit_rate = 64000
                    cur, in_part = idx, 0
                frame.pts = in_part
                frame.time_base = Fraction(1, frame.sample_rate or rate)
                for p in ost.encode(frame):
                    out.mux(p)
                done += frame.samples
                in_part += frame.samples
        finally:
            if out is not None:
                finish()
    return paths


def _good(paths: list[Path], parts: list[tuple[float, float]]) -> bool:
    """每一段都切出來了、長度也對（差不到一成）"""
    if len(paths) != len(parts):
        return False
    for p, (_, length) in zip(paths, parts):
        try:
            if not (p.is_file() and p.stat().st_size > 0 and abs(duration_of(p) - length) <= max(5.0, length * 0.1)):
                return False
        except (av.FFmpegError, OSError, IndexError):
            return False
    return True


def split(src: Path, folder: Path, every: float = EVERY, over: float = OVER) -> dict:
    duration = duration_of(src)
    if duration <= over:
        return {"duration": duration, "parts": []}
    parts = plan(duration, every)
    folder.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    if src.suffix.lower() in COPY_AS:
        try:
            paths = copy_split(src, folder, parts)
        except (av.FFmpegError, ValueError, KeyError) as e:  # 這個格式沒辦法直接搬：改成重新編碼
            print(f"（直接搬封包不行：{type(e).__name__}，改成重新編碼）", file=sys.stderr)
            for p in paths:
                p.unlink(missing_ok=True)
            paths = []
    if not _good(paths, parts):  # 例如 FLAC：直接搬的話，每一段的檔頭還寫著整個錄音的長度
        for p in paths:
            p.unlink(missing_ok=True)
        paths = encode_split(src, folder, parts)
    return {"duration": duration,
            "parts": [{"path": str(p), "start": round(s, 3), "length": round(n, 3)} for p, (s, n) in zip(paths, parts)]}


def main(argv: list[str]) -> int:
    if argv[:1] == ["--probe"] and len(argv) == 2:
        try:
            print(json.dumps({"duration": round(duration_of(Path(argv[1])), 3)}))
        except (av.FFmpegError, OSError, IndexError, ValueError) as e:
            print(json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
            return 1
        return 0
    args, every, over = [], EVERY, OVER
    i = 0
    while i < len(argv):
        if argv[i] in ("--every", "--over") and i + 1 < len(argv):
            if argv[i] == "--every":
                every = float(argv[i + 1])
            else:
                over = float(argv[i + 1])
            i += 2
        else:
            args.append(argv[i])
            i += 1
    if len(args) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        result = split(Path(args[0]), Path(args[1]), every, over)
    except (av.FFmpegError, OSError, IndexError, ValueError) as e:  # IndexError：檔案裡沒有聲音
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
