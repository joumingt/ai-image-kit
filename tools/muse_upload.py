"""把檔案附在訊息裡傳給 Muse（#23、#24）：muse-cli 的 send 只能傳文字，這支照 Muse 網頁的做法補上。

在 muse-cli 的 Python 環境裡跑（services/muse.py 的 muse_session 叫它，登入狀態、裝置代號都跟 muse-cli 一樣）：
  python muse_upload.py send --file 檔案 [--file 檔案2] [--upload] [--wait 秒] [--settle 秒] [--download 資料夾] [--cleanup] -- 訊息
    --upload：小的檔案也先上傳（知道它在 Muse 主機上的路徑，用完可以 remove）
  python muse_upload.py remove 路徑 [路徑2]   刪掉之前上傳到 Muse 主機的檔案（逐字稿寫完才刪）
  python muse_upload.py check     這版 muse-cli 有沒有這支要用的東西（自動更新試用新版時跑；結束代碼 0＝有）
send 最後在 stdout 印一個 JSON，跟 muse-cli send 一樣有 sent、reply、downloads，另外：
  replies＝這次每一則回覆（逐字稿可能分好幾則；text 是完整的內容）、uploaded＝上傳到 Muse 主機的檔案、
  settled＝有等到 Muse 講完、speech＝附了錄音時 Muse 的語音辨識結果（timeout＝錄音太長，辨識逾時，見 speech_status）。
進度印在 stderr，一行一個「進度：…」（上傳每 10% 一行）。

Muse 網頁怎麼附檔案（2026-12 讀網頁的程式、實測過）：
- 大的請求要切成好幾個加密封包：同一個 chunk_id，每個最多 65489 bytes，最多 256 個（muse-cli 只送一個，最多 64 KB）。
- 圖片、10 MB 以下的檔案直接放進訊息：items 裡的 {"type": "image"／"file", mime_type, data_base64, filename}。
- 更大的先上傳：fs.write 每段 512 KB 寫到 workspace/user/files/.upload-<亂數>.part（第一段覆蓋、之後接在後面），
  fs.stat 確認大小，fs.rename 成正式檔名，訊息裡放 {"type": "file_ref", mime_type, path, filename}。
- 路徑一定要是相對路徑（workspace/…），開頭有 / 會被拒絕。剛寫完大檔案時 fs.stat 偶爾回 502，等一下再試就好。

這支用到 muse-cli 的內部函式（不是它公開的指令），muse-cli 改版可能會壞：check 會檢查，自動更新試用新版時跑它，
不能用就不換（updater.py）。
"""
import argparse
import base64
import json
import mimetypes
import os
import random
import re
import string
import struct
import sys
import time
import uuid
from pathlib import Path

FRAME = 65489               # 一個加密封包裝多少（網頁的數字：65535 扣掉封包本身的欄位和加密的 16 bytes）
MAX_FRAMES = 256            # 一個請求最多幾個封包
UPLOAD_CHUNK = 512 * 1024   # 上傳每段多大（跟網頁一樣）
INLINE_MAX = 10 * 1024 * 1024        # 圖片以外的檔案，這麼大以上要先上傳（跟網頁一樣）
INLINE_BUDGET = 14 * 1024 * 1024     # 直接放進訊息的檔案，base64 之後加起來最多多大（一個請求最多約 16 MB）
FOLDER = "workspace/user/files"
POLL = 3                    # 等回覆時，幾秒讀一次對話紀錄
SPEECH_GRACE = 120          # 錄音辨識失敗以後，再等 Muse 回覆多久（2026-12 實測：辨識逾時以後它一直沒有回）
SPEECH_FAILED = ("timeout", "failed", "error", "unavailable")
TRIES = 4                   # 一個呼叫失敗最多試幾次

# mimetypes 在每台電腦不一定認得（看登錄檔），常見的自己寫
TYPES = {".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".aac": "audio/aac", ".ogg": "audio/ogg",
         ".oga": "audio/ogg", ".opus": "audio/opus", ".flac": "audio/flac", ".wma": "audio/x-ms-wma",
         ".amr": "audio/amr", ".webm": "audio/webm", ".mp4": "video/mp4", ".mov": "video/quicktime",
         ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
         ".heic": "image/heic", ".pdf": "application/pdf", ".txt": "text/plain"}


def mime_of(path: Path) -> str:
    return TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def split_frames(data: bytes) -> list[bytes]:
    """一個請求切成幾個封包的內容（網頁的切法）"""
    total = max(1, -(-len(data) // FRAME))
    if total > MAX_FRAMES:
        raise ValueError(f"請求太大（{len(data)} bytes），一次最多 {FRAME * MAX_FRAMES} bytes")
    return [data[i * FRAME:(i + 1) * FRAME] for i in range(total)]


def patch_gateway(gateway) -> None:
    """讓 muse-cli 的連線可以送大的請求（切成好幾個封包）"""
    Frame, Request = gateway.NoiseTransportFrame, gateway.ServiceRequest

    def _send_envelope(self, service_id, frame_bytes):
        pieces = split_frames(Request(service=service_id, payload=frame_bytes).SerializeToString())
        chunk_id = struct.unpack("<q", os.urandom(8))[0]
        with self._send_lock:
            for i, piece in enumerate(pieces):
                fr = Frame(chunk_id=chunk_id, chunk_index=i, total_chunks=len(pieces), payload=piece)
                self.ws.send_bytes(bytes(self.noise.encrypt(fr.SerializeToString())))

    gateway.Gateway._send_envelope = _send_envelope


def remote_name(filename: str) -> str:
    """上傳到 Muse 主機的檔名（跟網頁一樣：只留英數字，加一段亂數免得撞名）"""
    stem, ext = os.path.splitext(filename)
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", stem).strip("_.") or "file"
    ext = re.sub(r"[^A-Za-z0-9.]", "_", ext)
    tag = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
    return f"{FOLDER}/{stem}_0_{tag}{ext}"


def call(gw, method: str, body: dict, tries: int = TRIES, pause: float = 3):
    """呼叫一次，失敗就等一下再試（剛寫完大檔案時 Muse 偶爾回 502）"""
    for i in range(tries):
        try:
            return gw.call_json(method, body=body)
        except Exception:  # noqa: BLE001
            if i == tries - 1:
                raise
            time.sleep(pause * (i + 1))


def _size(gw, path: str) -> int | None:
    try:
        st = gw.call_json("fs.stat", body={"path": path})
    except Exception:  # noqa: BLE001
        return None
    return st.get("size") if st.get("kind") == "file" else None


def _write(gw, part: str, body: dict, before: int, after: int, pause: float) -> None:
    """寫一段。失敗的話先看主機上的檔案有多大：已經寫進去了就不再寫（免得同一段寫兩次），還沒寫才重寫"""
    for i in range(TRIES):
        try:
            gw.call_json("fs.write", body=body)
            return
        except Exception:  # noqa: BLE001
            if i == TRIES - 1:
                raise
            time.sleep(pause * (i + 1))
            now = _size(gw, part)
            if now == after:
                return
            if now is not None and now != before:
                raise RuntimeError(f"上傳到一半檔案大小不對（{now}，應該是 {before}）")


def upload(gw, path: Path, progress=lambda done, size: None, pause: float = 3) -> str:
    """把檔案上傳到 Muse 主機，回傳主機上的路徑（相對路徑）。先寫成 .part，大小對了才改名（跟網頁一樣）"""
    size = path.stat().st_size
    remote = remote_name(path.name)
    part = f"{FOLDER}/.upload-{uuid.uuid4()}.part"
    done = 0
    try:
        with open(path, "rb") as fh:
            first = True
            while first or done < size:
                chunk = fh.read(UPLOAD_CHUNK)
                if not chunk and not first:
                    break
                body = {"path": part, "data_base64": base64.b64encode(chunk).decode("ascii"),
                        "overwrite": first, "append": not first, "create_parent": first}
                _write(gw, part, body, done, done + len(chunk), pause)
                done += len(chunk)
                first = False
                progress(done, size)
        got = None
        for i in range(TRIES):
            got = _size(gw, part)
            if got is not None:
                break
            time.sleep(pause * (i + 1))
        if got != size:
            raise RuntimeError(f"上傳後的大小不對（{got}，應該是 {size}）")
        call(gw, "fs.rename", {"source": part, "destination": remote, "create_parent": True, "overwrite": True},
             pause=pause)
    except BaseException:
        try:
            gw.call_json("fs.delete", body={"path": part, "recursive": False})
        except Exception:  # noqa: BLE001
            pass
        raise
    return remote


def attach(gw, files: list[Path], progress=lambda name, done, size: None, pause: float = 3,
           upload_all: bool = False) -> tuple[list, list]:
    """每個檔案變成訊息裡的一項。小的直接放進去，大的（或放不下的、upload_all 時全部）先上傳。
    回傳 (items, 上傳到主機的路徑)"""
    items, uploaded, budget = [], [], INLINE_BUDGET
    for path in files:
        mime, size = mime_of(path), path.stat().st_size
        image = mime.startswith("image/")
        inline = 4 * -(-size // 3)
        if not upload_all and (image or size < INLINE_MAX) and inline <= budget:
            budget -= inline
            items.append({"type": "image" if image else "file", "mime_type": mime,
                          "data_base64": base64.b64encode(path.read_bytes()).decode("ascii"), "filename": path.name})
            continue
        remote = upload(gw, path, lambda done, total, name=path.name: progress(name, done, total), pause)
        uploaded.append(remote)
        items.append({"type": "file_ref", "mime_type": mime, "path": remote, "filename": path.name})
    return items, uploaded


def _payload(ev: dict) -> dict:
    p = ev.get("payload")
    return p if isinstance(p, dict) else {}


def reply_row(ev: dict) -> dict:
    """一則回覆給 kit 看的樣子：完整的內容（display_text、content 哪個長用哪個：逐字稿很長，不要用到縮短的）"""
    p = _payload(ev)
    texts = [t for t in (p.get("display_text"), p.get("content")) if isinstance(t, str)]
    return {"seq": ev.get("seq"), "role": p.get("role") or ev.get("event_name"),
            "message_id": p.get("message_id") or ev.get("message_id"),
            "text": max(texts, key=len) if texts else ""}


def still_writing(events: list, baseline: int) -> bool:
    """有回覆還在寫（還沒有 status）"""
    return any(e.get("event_name") == "message.assistant" and (e.get("seq") or 0) > baseline
               and not _payload(e).get("status") for e in events if isinstance(e, dict))


def speech_status(events: list, baseline: int) -> str | None:
    """我們傳的錄音，Muse 的語音辨識結果（2026-12 實測）。
    Muse 把錄音當「語音訊息」，在帳號的主機上用很小的辨識模型（faster-whisper-tiny）先轉成文字接在訊息後面，AI 才開始回；
    長一點的錄音（實測 10 分鐘）會逾時：metadata.transcription_status＝"timeout"，訊息裡只剩「[Voice note]」，AI 也一直沒有回。"""
    for ev in events:
        if ev.get("event_name") == "message.user" and (ev.get("seq") or 0) > baseline:
            md = _payload(ev).get("metadata")
            if isinstance(md, dict) and md.get("transcription_status"):
                return str(md["transcription_status"])
    return None


def wait_replies(gw, cli, baseline: int, wait: float, settle: float, clock=time.time, sleep=time.sleep,
                 info: dict | None = None):
    """等 Muse 回覆：等到第一則，再等到對話紀錄安靜 settle 秒（逐字稿可能分好幾則、圖會晚一點才出現）。
    錄音辨識失敗（speech_status）的話，再等 SPEECH_GRACE 秒沒有回覆就不等了。info 給的話，把辨識結果記在 info["speech"]。
    回傳 (每一則回覆（照順序）, 這次的事件（baseline 之後）, 有沒有等到安靜)"""
    deadline = clock() + wait
    replies, events_after = {}, {}
    last_seq, quiet_since = baseline, clock()
    speech, failed_at = None, None
    while clock() < deadline:
        sleep(POLL)
        try:
            h = gw.call_json("chat.history", body={"limit": 50})
        except Exception:  # noqa: BLE001  連線不穩：下次再讀
            continue
        events = [e for e in h.get("chat_events", []) if isinstance(e, dict)]
        for ev in events:
            seq = ev.get("seq") or 0
            if seq > baseline:
                events_after[seq] = ev
            if cli.is_reply(ev, baseline):
                replies[seq] = reply_row(ev)
        newest = max([e.get("seq") or 0 for e in events] or [0])
        if newest > last_seq:
            last_seq, quiet_since = newest, clock()
        speech = speech_status(events, baseline) or speech
        if info is not None and speech:
            info["speech"] = speech
        if speech in SPEECH_FAILED and failed_at is None:
            failed_at = clock()
        if failed_at is not None and not replies and clock() - failed_at >= SPEECH_GRACE:
            break
        if replies and clock() - quiet_since >= settle and not still_writing(events, baseline):
            return [replies[k] for k in sorted(replies)], [events_after[k] for k in sorted(events_after)], True
    return [replies[k] for k in sorted(replies)], [events_after[k] for k in sorted(events_after)], False


def cmd_send(a) -> int:
    from muse_cli import cli, gateway
    patch_gateway(gateway)
    files = [Path(f) for f in a.file]
    for f in files:
        if not f.is_file():
            print(f"找不到檔案：{f}", file=sys.stderr)
            return 2
    text = " ".join(a.text).strip()
    cfg = cli.load_config()
    gw = cli.connect(cfg)
    result = {"sent": False}
    try:
        shown = {}

        def progress(name, done, size):
            step = 10 * done // max(size, 1)  # 每 10% 印一行
            if shown.get(name) != step:
                shown[name] = step
                print(f"進度：上傳 {name} {done / 1e6:.0f}／{size / 1e6:.0f} MB", file=sys.stderr, flush=True)

        items, uploaded = attach(gw, files, progress, upload_all=a.upload)
        result["uploaded"] = uploaded
        try:
            h = gw.call_json("chat.history", body={"limit": 1})  # 讀不到就不送（不然分不出哪些是這次的回覆）
            baseline = max((e.get("seq") or 0 for e in h.get("chat_events", [])), default=0)
            params = {"items": [{"type": "text", "text": text}, *items], "node_id": cfg["node_id"],
                      "capabilities": {}}
            gw._open("chat.stream", body=params)
        except BaseException:  # 沒送出去：上傳的檔案留著也沒用
            for path in uploaded:
                try:
                    gw.call_json("fs.delete", body={"path": path, "recursive": False})
                except Exception:  # noqa: BLE001
                    pass
            raise
        result.update(sent=True, baseline=baseline)
        if not a.wait:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        print("進度：已經送出，等 Muse 回覆", file=sys.stderr, flush=True)
        info = {}
        replies, events, settled = wait_replies(gw, cli, baseline, a.wait, a.settle, info=info)
        result.update(replies=replies, settled=settled, **info)
        if replies:
            result["reply"] = replies[0]
        else:
            result["note"] = f"no assistant reply within {a.wait}s"
        if a.download and replies:
            found = []
            for ev in events:
                for r in cli.event_resources(ev):
                    if r["path"] not in [x["path"] for x in found]:
                        found.append(r)
            result["downloads"] = cli.save_resources(gw, found, a.download)
        if a.cleanup and settled:
            for path in uploaded:
                try:
                    gw.call_json("fs.delete", body={"path": path, "recursive": False})
                except Exception:  # noqa: BLE001
                    pass
    finally:
        gw.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_remove(paths: list[str]) -> int:
    """刪掉上傳到 Muse 主機的檔案。只刪 FOLDER 裡的（免得刪錯別的東西）"""
    from muse_cli import cli
    gw = cli.connect(cli.load_config())
    failed = 0
    try:
        for path in paths:
            if not path.startswith(FOLDER + "/") or ".." in path:
                print(f"不刪：{path}（不是上傳的檔案）", file=sys.stderr)
                failed += 1
                continue
            try:
                call(gw, "fs.delete", {"path": path, "recursive": False})
            except Exception as e:  # noqa: BLE001
                print(f"刪不掉 {path}：{e}", file=sys.stderr)
                failed += 1
    finally:
        gw.close()
    return 1 if failed else 0


def cmd_check() -> int:
    """這版 muse-cli 有沒有這支要用的內部東西"""
    try:
        import inspect

        from muse_cli import cli, gateway
        for name in ("load_config", "connect", "is_reply", "fmt_event", "event_resources", "save_resources"):
            if not callable(getattr(cli, name, None)):
                raise AttributeError(f"cli.{name}")
        for name in ("_send_envelope", "_open", "call_json", "close"):
            if not callable(getattr(gateway.Gateway, name, None)):
                raise AttributeError(f"Gateway.{name}")
        source = inspect.getsource(gateway.Gateway)
        for name in ("self._send_lock", "self.ws.send_bytes", "self.noise.encrypt"):
            if name not in source:
                raise AttributeError(name)
        gateway.NoiseTransportFrame(chunk_id=1, chunk_index=0, total_chunks=1, payload=b"")
        gateway.ServiceRequest(service=0, payload=b"").SerializeToString()
    except Exception as e:  # noqa: BLE001
        print(f"這版 muse-cli 不能用來附檔案：{type(e).__name__}: {e}")
        return 1
    print("ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="把檔案附在訊息裡傳給 Muse")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("send")
    s.add_argument("--file", action="append", default=[])
    s.add_argument("--upload", action="store_true", help="小的檔案也先上傳（用完可以 remove）")
    s.add_argument("--wait", type=float, default=300)
    s.add_argument("--settle", type=float, default=15)
    s.add_argument("--download")
    s.add_argument("--cleanup", action="store_true", help="講完以後把上傳到主機的檔案刪掉")
    s.add_argument("text", nargs="+")
    r = sub.add_parser("remove")
    r.add_argument("path", nargs="+")
    sub.add_parser("check")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        return cmd_check()
    if a.cmd == "remove":
        return cmd_remove(a.path)
    return cmd_send(a)


if __name__ == "__main__":
    sys.exit(main())
