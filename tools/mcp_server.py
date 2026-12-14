# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""懶人包的 MCP 服務：讓「別的專案」裡的 AI（Claude Code、OpenCode…）也能叫懶人包畫圖、做影片、轉逐字稿、查剩多少。

接上去：kit mcp setup（幫 Claude Code、OpenCode 登記）；其他支援 MCP 的 AI 看 kit mcp 印出來的設定。
它們會用這個指令開這支（stdio，一行一個 JSON-RPC 訊息）：
  uv run -q --script <懶人包>/tools/mcp_server.py

做法：
- 畫圖、做影片、轉逐字稿跑的是 kit.py draw|video|transcribe（AI_KIT_EVENTS=1）：挑帳號、換帳號、記用完、自動更新都跟在懶人包裡下指令一樣。
  圖存在懶人包的 img/、逐字稿存在錄音旁邊；給了 save_dir 就再複製一份過去（例如那個專案的 assets 資料夾）。
- 各家 AI 等一個工具的時間不一樣（OpenCode 1.x 預設 30 秒、有的 60 秒），所以每個工具最多等 25 秒（AI_KIT_MCP_WAIT 可以改）：
  還沒畫好就先回「還在畫」和工作編號，AI 再用 check_job 查。有 progressToken 的話邊做邊送進度。
- 「自動」：先用 Muse，每個帳號都沒畫出來，再換有人登入的 Gemini（跟視窗、AGENTS.md 一樣）。
- 只用 Python 標準函式庫；stdout 只放協定訊息，其他都寫到 stderr。
"""
import base64
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from accounts import enabled_accounts, last_login  # noqa: E402
from kitrun import ROOT, run_kit, stream_kit  # noqa: E402
from prompting import MAX_PROMPT, SHAPES, shape_prompt  # noqa: E402

NAME = "ai-image-kit"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")  # 新的在前
WAIT = float(os.environ.get("AI_KIT_MCP_WAIT") or 25)
IMG = ROOT / "img"
SERVICE_NAMES = {"muse": "Muse", "gemini": "Gemini"}
MAKERS = {"draw": ["muse", "gemini"], "video": ["muse", "gemini"], "transcribe": ["gemini", "muse"]}
MAX_COUNT = 10  # 一次最多畫幾張（跟 kit draw --count 一樣）
IMAGE_TYPES = {".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif"}
WORDS = {"draw": {"doing": "還在畫", "made": "畫好了", "fail": "沒有畫出來", "out": "畫出來", "what": "圖"},
         "video": {"doing": "影片還在做", "made": "影片做好了", "fail": "沒有做出影片", "out": "做出影片", "what": "影片"},
         "transcribe": {"doing": "還在轉逐字稿", "made": "逐字稿好了", "fail": "沒有轉出逐字稿", "out": "轉出逐字稿",
                        "what": "逐字稿"}}
AUDIO_EXT = (".m4a", ".mp3", ".wav", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wma", ".amr", ".webm", ".mp4", ".mov")

INSTRUCTIONS = (
    "AI 畫圖懶人包：用使用者自己的 Muse、Gemini 帳號畫圖、做影片（不用 API 金鑰），有好幾個帳號時會自己輪流用、用完換下一個。\n"
    "- 畫圖用 draw_image（20～60 秒），做影片用 make_video（1～3 分鐘），錄音轉逐字稿用 transcribe_audio"
    "（25 分鐘以內的錄音大約一兩分鐘；更長的切成 20 分鐘一段、一段一段轉，一小時大約 2 到 5 分鐘）。開始前先跟使用者說大約要等多久。\n"
    "- 參考圖：draw_image 給 reference_images（圖檔的絕對路徑），會照著參考圖畫。\n"
    "- 同一個描述要好幾張：draw_image 給 count（最多 10），會分給不同帳號同時畫。不要同時呼叫好幾次 draw_image，"
    "同一個帳號一次只畫一張，只會排隊。\n"
    "- 工具最多等 25 秒；回「還在畫」時，接著用 check_job 查（它也會等一下），直到畫好或失敗。不要重送同一張，會多花額度。\n"
    "- 描述照使用者說的寫，中文可以；沒說的補上風格。比例用 shape 選；系統會自己補「畫面裡不要有文字和商標」（使用者要字就寫在描述裡）。\n"
    "- 不畫真實的人物（明星、政治人物）和品牌商標：會被拒絕，也有法律問題，建議使用者改成一般的描述。\n"
    "- 要放進專案就給 save_dir（絕對路徑），圖會複製一份過去；原本的留在懶人包的 img 資料夾。\n"
    "- 說沒有登入、找不到 uv、或這台電腦被鎖住：請使用者到懶人包的資料夾，跟那裡的 AI 說「幫我設定」或「幫我檢查這台電腦」。")

_SHAPE = {"type": "string", "enum": list(SHAPES), "description": "比例：16:9 橫的、9:16 直的、1:1 方形。沒給就不指定"}
_SERVICE = {"type": "string", "enum": ["auto", *MAKERS["draw"]], "default": "auto",
            "description": "auto＝先用 Muse，都沒畫出來再換 Gemini；或指定一個"}
_SAVE = {"type": "string", "description": "再複製一份到這個資料夾（絕對路徑，例如專案的 assets）；沒給就只存在懶人包的 img"}
TOOLS = [
    {"name": "draw_image", "title": "畫圖",
     "description": ("用使用者的 Muse／Gemini 帳號畫圖（一張 20～60 秒；count 張會分給不同帳號同時畫）。"
                     "最多等 25 秒，還沒好會回工作編號，再用 check_job 查。"),
     "inputSchema": {"type": "object", "properties": {
         "prompt": {"type": "string", "description": "要畫什麼（中文可以）：主角、場景、風格", "maxLength": MAX_PROMPT},
         "shape": _SHAPE, "service": _SERVICE, "save_dir": _SAVE,
         "count": {"type": "integer", "minimum": 1, "maximum": MAX_COUNT, "default": 1,
                   "description": "同一個描述畫幾張（有好幾個帳號時分給不同帳號同時畫，帳號不夠就排隊）"},
         "preview": {"type": "boolean", "default": False, "description": "true＝結果裡附上圖片本身（讓你看得到畫成怎樣；最多 4 張）"},
         "reference_images": {"type": "array", "items": {"type": "string"}, "maxItems": 4,
                              "description": "參考圖（圖檔的絕對路徑，最多 4 張）：照著它的樣子、風格畫"}},
         "required": ["prompt"], "additionalProperties": False},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}},
    {"name": "make_video", "title": "做一段影片",
     "description": "用使用者的帳號做一段影片（大約 10 秒、有聲音，要 1～3 分鐘）。最多等 25 秒，還沒好會回工作編號，再用 check_job 查。",
     "inputSchema": {"type": "object", "properties": {
         "prompt": {"type": "string", "description": "主角在做什麼、場景、鏡頭（例如慢慢推近）、風格", "maxLength": MAX_PROMPT},
         "shape": {**_SHAPE, "enum": ["16:9", "9:16"], "description": "比例：16:9 橫的、9:16 直的"},
         "service": _SERVICE, "save_dir": _SAVE},
         "required": ["prompt"], "additionalProperties": False},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}},
    {"name": "transcribe_audio", "title": "錄音轉逐字稿",
     "description": ("把一個錄音檔（m4a、mp3、wav…，最多 500 MB）轉成逐字稿（分說話的人、有時間），存成錄音旁邊同名的 .txt。"
                     "很長的錄音會切成 20 分鐘一段、一段一段轉（每一段前面標出時間）。"
                     "錄音越長要等越久；最多等 25 秒，還沒好會回工作編號，再用 check_job 查。"),
     "inputSchema": {"type": "object", "properties": {
         "audio_path": {"type": "string", "description": "錄音檔的絕對路徑"},
         "note": {"type": "string", "maxLength": MAX_PROMPT,
                  "description": "另外的要求（例如說話的人是誰、專有名詞怎麼寫、要不要時間），沒有就不用給"},
         "service": {**_SERVICE, "description": "auto＝先用 Gemini，都沒轉出來再換 Muse（Muse 只能轉幾分鐘內的短錄音）；或指定一個"},
         "save_dir": {"type": "string", "description": "再複製一份逐字稿到這個資料夾（絕對路徑）；沒給就只存在錄音旁邊"}},
         "required": ["audio_path"], "additionalProperties": False},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}},
    {"name": "check_job", "title": "查畫好了沒",
     "description": "查 draw_image／make_video／transcribe_audio 回的工作：做好了回檔案，還在做就最多再等 25 秒。",
     "inputSchema": {"type": "object", "properties": {
         "job": {"type": "string", "description": "工作編號（例如 draw-1）"},
         "preview": {"type": "boolean", "default": False, "description": "true＝結果裡附上圖片本身"}},
         "required": ["job"], "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "check_quota", "title": "查還剩多少",
     "description": "每個帳號、每個服務還剩多少、什麼時候恢復（Muse 每週恢復；Gemini 有 5 小時和每週兩種）。"
                    "預設看上次記下的數字（馬上回）；refresh=true 重新讀（一個帳號大約 15 秒）。",
     "inputSchema": {"type": "object", "properties": {"refresh": {"type": "boolean", "default": False}},
                     "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": True}},
    {"name": "list_accounts", "title": "列出帳號",
     "description": "懶人包裡有哪些帳號（編號、名字、上次檢查有沒有登入、有沒有停用）。",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
]

_out = sys.stdout
_out_lock = threading.Lock()


def log(*parts) -> None:
    print(*parts, file=sys.stderr, flush=True)


def send(msg: dict) -> None:
    line = json.dumps(msg, ensure_ascii=True)  # 只用 ASCII：不管主控台是什麼編碼都不會壞
    with _out_lock:
        _out.write(line + "\n")
        _out.flush()


# ---------- 畫圖、做影片 ----------

class Job:
    def __init__(self, job_id: str, kind: str, prompt: str, shape: str | None, service: str, save_dir: Path | None,
                 count: int = 1):
        self.id, self.kind, self.prompt, self.service, self.save_dir = job_id, kind, prompt, service, save_dir
        self.count = count      # 要畫幾張
        self.missing: dict[int, str] = {}  # 這一輪沒畫出來的：第幾張 → 原因
        self.sent = shape_prompt(prompt, shape)
        self.started, self.ended = time.time(), 0.0
        self.lines: list[str] = []
        self.files: list[Path] = []
        self.copies: list[Path] = []
        self.copy_error = ""
        self.winner = ""
        self.winners: list[str] = []  # 「Muse 帳號 1」…（好幾張時可能有好幾個）
        self.made = 0           # 畫好幾張了（算張數，不算檔案：Muse 有時一張會多給別的檔案）
        self.final = ""         # 為什麼沒做出來：failed／none／disabled／unsupported／crash
        self.tail: list[str] = []
        self.notices: list[str] = []
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.on_line = None     # 有新進度時呼叫（送 progress 用）
        self.files_in: list[Path] = []  # 參考圖（draw）或錄音（transcribe）
        self.after: list[str] = []      # 做好了以後的提醒（例如逐字稿可能不完整）


JOBS: dict[str, Job] = {}
_jobs_lock = threading.Lock()
_count = {"draw": 0, "video": 0, "transcribe": 0}


def may_use(service: str) -> bool:
    """有沒有帳號可能用得了這個服務（有一個沒停用、而且上次檢查不是「沒登入」的帳號）"""
    for n in enabled_accounts():
        last = last_login(service, n)
        if not last or last.get("ok"):
            return True
    return False


def _event(job: Job, event: dict) -> None:
    if "say" in event:
        for part in str(event["say"]).split("\n"):
            text = part.strip()
            if not text or text in ("畫好了：", "影片做好了：", "逐字稿好了：") or (Path(text).is_absolute() and Path(text).exists()):
                continue
            if any(w in text for w in ("可能少了後面", "逐字稿少了", "說話者的編號")):  # 逐字稿可能不完整：做好了也要告訴 AI
                job.after.append(text[:300])
            job.lines.append(text[:300])
            if job.on_line:
                job.on_line(text[:300])
    elif "step" in event:
        kind, n, via = event.get("step"), event.get("account"), str(event.get("via") or "")
        if kind == "ok" and isinstance(n, int):
            job.winner = f"{SERVICE_NAMES.get(via, via)} 帳號 {n}"
            job.made += 1
            if job.winner not in job.winners:
                job.winners.append(job.winner)
            _add_files(job, event.get("files") or [])
        elif kind == "gave_up" and isinstance(event.get("item"), int):
            job.missing[event["item"]] = str(event.get("why") or "")
        elif kind in ("failed", "none", "disabled", "unsupported"):
            job.final = kind
    elif "notice" in event:
        job.notices.append(str(event["notice"]))
    elif "done" in event:
        _add_files(job, event.get("files") or [])


def _add_files(job: Job, files: list) -> None:
    for item in files:
        path = Path(str(item))
        if path.is_file() and path not in job.files:
            job.files.append(path)


def _copy_out(job: Job) -> None:
    if not job.save_dir or not job.files:
        return
    try:
        job.save_dir.mkdir(parents=True, exist_ok=True)
        for src in job.files:
            dest, i = job.save_dir / src.name, 1
            while dest.exists():
                dest, i = job.save_dir / f"{src.stem}-{i}{src.suffix}", i + 1
            shutil.copy2(src, dest)
            job.copies.append(dest)
    except OSError as e:
        job.copy_error = f"沒有複製到 {job.save_dir}：{e}"


def run_job(job: Job) -> None:
    try:
        order = [job.service] if job.service != "auto" else MAKERS[job.kind]
        for i, via in enumerate(order):
            need = job.count - job.made
            if need <= 0:
                break
            if i:
                if job.final == "disabled" or not may_use(via):
                    break
                if job.made:  # 好幾張只畫好一部分：剩下的改用下一個服務
                    job.lines.append(f"{SERVICE_NAMES[order[i - 1]]} 有 {need} 張沒{WORDS[job.kind]['out']}，改用 {SERVICE_NAMES[via]} 畫…")
                else:
                    job.lines.append(f"{SERVICE_NAMES[order[i - 1]]} 都沒有{WORDS[job.kind]['out']}，改用 {SERVICE_NAMES[via]} 試試…")
            job.final = ""
            job.missing = {}
            done = {"seen": False}

            def on_event(event: dict, done=done) -> None:
                with job.lock:
                    _event(job, event)
                done["seen"] = done["seen"] or "done" in event

            if job.kind == "transcribe":
                args = [str(job.files_in[0]), *([job.sent] if job.sent else [])]
            else:
                count = ["--count", str(need)] if need > 1 else []
                images = [w for f in job.files_in for w in ("--image", str(f))]
                args = [*images, *count, job.sent]
            code = stream_kit([job.kind, "--via", via, *args], on_event, job.tail.append)
            if (code is None or not done["seen"]) and not job.final:
                job.final = "crash"
        _copy_out(job)
    except Exception as e:  # noqa: BLE001  回給 AI 說出錯了就好，服務不要停
        job.final = "crash"
        job.tail.append(f"{type(e).__name__}: {e}")
    finally:
        job.ended = time.time()
        job.done.set()


def _paths(raw, kinds: tuple[str, ...], what: str, limit: int) -> list[Path] | str:
    """AI 給的檔案路徑（一個字串或一串）→ 確定存在的絕對路徑；不對就回錯誤訊息"""
    items = [raw] if isinstance(raw, str) else list(raw or [])
    if len(items) > limit:
        return f"{what}最多 {limit} 個"
    found = []
    for item in items:
        f = Path(str(item)).expanduser()
        if not f.is_absolute():
            f = Path.cwd() / f
        if not f.is_file():
            return f"找不到{what}：{item}（要給絕對路徑）"
        if f.suffix.lower() not in kinds:
            return f"{what}要是 {'、'.join(kinds)}：{item}"
        found.append(f.resolve())
    return found


def start_transcribe(args: dict) -> Job | str:
    audio = _paths(str(args.get("audio_path") or ""), AUDIO_EXT, "錄音檔", 1) if args.get("audio_path") else "audio_path 是空的：要給錄音檔的絕對路徑"
    if isinstance(audio, str):
        return audio
    note = " ".join(str(args.get("note") or "").split())
    if len(note) > MAX_PROMPT:
        return f"note 太長了：最多 {MAX_PROMPT} 個字"
    service = str(args.get("service") or "auto")
    if service != "auto" and service not in MAKERS["transcribe"]:
        return f"service 只能是 auto、{'、'.join(MAKERS['transcribe'])}"
    save_dir = None
    if args.get("save_dir"):
        save_dir = Path(str(args["save_dir"])).expanduser()
        if not save_dir.is_absolute():
            save_dir = Path.cwd() / save_dir
    with _jobs_lock:
        _count["transcribe"] += 1
        job = Job(f"transcribe-{_count['transcribe']}", "transcribe", note, None, service, save_dir)
        job.sent, job.files_in = note, audio
        JOBS[job.id] = job
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return job


def start_job(kind: str, args: dict) -> Job | str:
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        return "prompt 是空的：要說畫什麼"
    if len(prompt) > MAX_PROMPT:
        return f"描述太長了：最多 {MAX_PROMPT} 個字"
    shape = args.get("shape")
    if shape is not None and (shape not in SHAPES or (kind == "video" and shape == "1:1")):
        return f"shape 只能是 {'、'.join(s for s in SHAPES if kind == 'draw' or s != '1:1')}"
    service = str(args.get("service") or "auto")
    if service != "auto" and service not in MAKERS[kind]:
        return f"service 只能是 auto、{'、'.join(MAKERS[kind])}"
    count = 1
    if kind == "draw" and args.get("count") is not None:
        try:
            count = int(args["count"])
        except (TypeError, ValueError):
            count = 0
        if not 1 <= count <= MAX_COUNT:
            return f"count 要是 1 到 {MAX_COUNT}"
    images: list[Path] = []
    if kind == "draw" and args.get("reference_images"):
        images = _paths(args["reference_images"], tuple(IMAGE_TYPES) + (".heic", ".bmp"), "參考圖", 4)
        if isinstance(images, str):
            return images
    save_dir = None
    if args.get("save_dir"):
        save_dir = Path(str(args["save_dir"])).expanduser()
        if not save_dir.is_absolute():
            save_dir = Path.cwd() / save_dir
    with _jobs_lock:
        _count[kind] += 1
        job = Job(f"{kind}-{_count[kind]}", kind, prompt, shape, service, save_dir, count)
        job.files_in = images
        JOBS[job.id] = job
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return job


def job_result(job: Job, preview: bool) -> dict:
    w = WORDS[job.kind]
    took = int((job.ended or time.time()) - job.started)
    data = {"job": job.id, "status": "running", "seconds": took}
    if not job.done.is_set():
        last = job.lines[-1] if job.lines else ""
        text = (f"{w['doing']}（已經 {took} 秒{('：' + last) if last else ''}）。"
                f"接著用 check_job 查（job = {job.id}），不要重送，會多花額度。")
        return {"content": [{"type": "text", "text": text}], "structuredContent": data, "isError": False}
    notes = [f"（自動更新：{n}）" for n in job.notices]
    if job.files:
        by = "、".join(job.winners) or job.winner
        data.update(status="done", files=[str(p) for p in job.files], copies=[str(p) for p in job.copies], by=by,
                    count=job.count)
        made = min(job.made or len(job.files), job.count)
        head = w["made"] if job.count <= 1 else (f"{job.count} 張都畫好了" if made >= job.count
                                                 else f"畫好了 {made} 張（共 {job.count} 張）")
        lines = [f"{head}（{by + '，' if by else ''}用了 {took} 秒）："]
        lines += [f"- {p}" for p in job.files]
        if job.copies:
            lines.append("也複製了一份到：")
            lines += [f"- {p}" for p in job.copies]
        if job.copy_error:
            lines.append(job.copy_error)
        if job.count > 1 and made < job.count:
            data["missing"] = job.count - made
            lines.append(f"有 {job.count - made} 張沒畫出來" + (
                "：" + "；".join(f"第 {k} 張：{why}" for k, why in sorted(job.missing.items())) if job.missing else "") +
                "。要補的話再呼叫一次 draw_image（count 給沒畫出來的張數）。")
        if any(p.suffix.lower() == ".webp" for p in job.files):
            lines.append("（.webp 放不進舊版 PowerPoint 的話，要轉成 .png）")
        lines += job.after
        content = [{"type": "text", "text": "\n".join(notes + lines)}]
        if preview:
            for p in job.files[:4]:
                mime = IMAGE_TYPES.get(p.suffix.lower())
                if mime and p.stat().st_size <= 5 * 1024 * 1024:
                    content.append({"type": "image", "data": base64.b64encode(p.read_bytes()).decode("ascii"), "mimeType": mime})
        return {"content": content, "structuredContent": data, "isError": False}
    reason = {
        "none": "沒有可以用的帳號：每個帳號都沒有登入（或專用的 Chrome 視窗還開著）。",
        "disabled": "每個帳號都停用了。",
        "unsupported": "這個服務不能做這件事。",
        "crash": "程式沒有跑完。",
    }.get(job.final, f"每個帳號都試過了，都沒有給{w['what']}：" + (
        "可能是額度用完了，或錄音太長、格式不支援。" if job.kind == "transcribe" else
        "可能是額度用完了，或描述被拒絕（真實的人、品牌商標）。"))
    data.update(status="failed", reason=job.final or "failed")
    lines = [f"{w['fail']}：{reason}"]
    if job.lines:
        lines.append("過程：")
        lines += [f"- {x}" for x in job.lines[-12:]]
    if job.final == "crash" and job.tail:
        lines.append("最後的訊息：")
        lines += [f"  {x}" for x in job.tail[-6:]]
    lines.append("要知道每個帳號還剩多少，用 check_quota。")
    return {"content": [{"type": "text", "text": "\n".join(notes + lines)}], "structuredContent": data, "isError": True}


def wait_for(job: Job, progress) -> None:
    """最多等 WAIT 秒；有新進度、或每 10 秒，送一次 progress（有的 AI 收到進度會繼續等）"""
    if progress:
        job.on_line = progress
    deadline = time.time() + WAIT
    while not job.done.is_set() and time.time() < deadline:
        job.done.wait(min(10.0, max(0.1, deadline - time.time())))
        if progress and not job.done.is_set():
            progress(f"{WORDS[job.kind]['doing']}（已經 {int(time.time() - job.started)} 秒）")
    job.on_line = None


# ---------- 剩多少、帳號 ----------

_refresh = {"thread": None}


def quota(args: dict) -> dict:
    note = ""
    if args.get("refresh"):
        t = _refresh["thread"]
        if not t or not t.is_alive():
            t = threading.Thread(target=run_kit, args=(["status", "--json"], 900), daemon=True)
            _refresh["thread"] = t
            t.start()
        t.join(WAIT)
        if t.is_alive():
            note = "\n（還在重新讀，上面是上次記下的數字；等一下再用 check_quota 查一次，不用加 refresh）"
    _, out, err = run_kit(["status", "--cached"], timeout=60)
    text = (out.strip() or err.strip() or "讀不到") + note
    return {"content": [{"type": "text", "text": text}], "isError": not out.strip()}


def account_list() -> dict:
    _, out, err = run_kit(["accounts"], timeout=60)
    text = out.strip() or err.strip() or "讀不到"
    return {"content": [{"type": "text", "text": text}], "isError": not out.strip()}


# ---------- 協定 ----------

def call_tool(name: str, args: dict, progress) -> dict:
    if name in ("draw_image", "make_video", "transcribe_audio"):
        if name == "transcribe_audio":
            job = start_transcribe(args)
        else:
            job = start_job("draw" if name == "draw_image" else "video", args)
        if isinstance(job, str):
            return {"content": [{"type": "text", "text": job}], "isError": True}
        wait_for(job, progress)
        return job_result(job, bool(args.get("preview")))
    if name == "check_job":
        job = JOBS.get(str(args.get("job") or ""))
        if not job:
            return {"content": [{"type": "text", "text": "沒有這個工作（服務重開過的話，工作編號就不見了；圖還是在懶人包的 img 資料夾）"}],
                    "isError": True}
        wait_for(job, progress)
        return job_result(job, bool(args.get("preview")))
    if name == "check_quota":
        return quota(args)
    if name == "list_accounts":
        return account_list()
    return {"content": [{"type": "text", "text": f"沒有這個工具：{name}"}], "isError": True}


def _version() -> str:
    try:
        return (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0"


def handle(msg: dict) -> None:
    method, mid = msg.get("method"), msg.get("id")
    params = msg.get("params") or {}
    if mid is None:  # 通知：initialized、cancelled…都不用回
        return
    if method == "initialize":
        asked = params.get("protocolVersion")
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": NAME, "title": "AI 畫圖懶人包", "version": _version()},
            "instructions": INSTRUCTIONS}})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        token = (params.get("_meta") or {}).get("progressToken")
        sent = {"n": 0}

        def progress(text: str) -> None:  # progress 一定要越來越大
            sent["n"] += 1
            send({"jsonrpc": "2.0", "method": "notifications/progress",
                  "params": {"progressToken": token, "progress": sent["n"], "message": text}})

        def work():
            try:
                result = call_tool(str(params.get("name")), params.get("arguments") or {}, progress if token is not None else None)
            except Exception as e:  # noqa: BLE001
                log("tools/call", type(e).__name__, e)
                result = {"content": [{"type": "text", "text": f"出錯了：{type(e).__name__}: {e}"}], "isError": True}
            send({"jsonrpc": "2.0", "id": mid, "result": result})
        threading.Thread(target=work, daemon=True).start()  # 畫圖要等很久：不要擋住其他訊息（ping）
    elif method in ("resources/list", "prompts/list"):
        send({"jsonrpc": "2.0", "id": mid, "result": {method.split("/")[0]: []}})
    else:
        send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}})


def main() -> int:
    sys.stdout = sys.stderr  # 協定訊息走 _out（原本的 stdout）；不小心 print 的東西改到 stderr，不要弄壞協定
    stdin = sys.stdin.buffer
    for raw in stdin:
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        for one in msg if isinstance(msg, list) else [msg]:
            if isinstance(one, dict):
                handle(one)
    # 用戶端關掉了：還在畫的等它畫完（檔案照樣存進 img），最多等 5 分鐘
    for job in list(JOBS.values()):
        job.done.wait(300)
    return 0


if __name__ == "__main__":
    sys.exit(main())
