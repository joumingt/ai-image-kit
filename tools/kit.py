# /// script
# requires-python = ">=3.10"
# dependencies = ["websocket-client", "gemini_webapi"]
# ///
"""AI 畫圖懶人包的 Python 入口（由 tools/kit.ps1 呼叫；使用者和 AI 都用 kit.ps1，不用直接跑這支）。

用法：
  uv run tools/kit.py draw [--via 服務] "描述"   畫一張圖（沒寫 --via 就用 Muse）
  uv run tools/kit.py draw --count 4 "描述" [--and "描述2" …]   一次畫好幾張（分給不同帳號同時畫，一次最多 10 張）
  uv run tools/kit.py draw --image 圖檔 "描述"    附上參考圖畫（--image 可以給好幾個，最多 4 張）
  uv run tools/kit.py video [--via 服務] "描述"  做一段影片（沒寫 --via 就用第一個能做影片的服務）
  uv run tools/kit.py transcribe [--via 服務] "錄音檔" [另外的要求]   錄音轉逐字稿，存成錄音旁邊同名的 .txt
                                                 （沒寫 --via 就先用 Gemini，都沒轉出來再換 Muse：Muse 只能轉很短的；很長的錄音切成 20 分鐘一段轉）
  uv run tools/kit.py check                      每個帳號、每個服務有沒有登入
  uv run tools/kit.py login [N|new]              打開第 N 個帳號（new＝新增一個）的專用 Chrome 視窗讓使用者登入
  uv run tools/kit.py accounts [add|name|disable|enable|remove] …   帳號管理（kit accounts help 看說明）
  uv run tools/kit.py status [--json] [--cached] [--account N]   每個帳號還剩多少額度（--cached：只看上次記下的，不重新查；--account：只看第 N 個）
  uv run tools/kit.py muse [--account N] <…>     muse-cli 的其他指令
  uv run tools/kit.py update                     現在就看懶人包、Muse 工具、Gemini 工具有沒有新版（平常每天自動在背景看一次）
  uv run tools/kit.py version                    懶人包和畫圖工具現在的版本
  uv run tools/kit.py mcp [setup|remove]         讓別的專案的 AI 也能用懶人包畫圖（登記 MCP 服務到 Claude Code、OpenCode）

服務：muse、gemini（清單在 tools/services/__init__.py）。

視窗程式（tools/app.py）跑 draw、video（MCP 服務還有 transcribe）時會設環境變數 AI_KIT_EVENTS=1：進度改成一行一個 JSON 印到 stdout
（{"say": 訊息}、{"step": 種類, "account": 編號, "via": 服務}、{"notice": 自動更新的訊息}、最後 {"done": 結束代碼, "files": [檔案]}），
其他輸出（muse-cli 的回覆這些）改印到 stderr。一次畫好幾張時，跟某一張有關的 step 多一個 "item"（第幾張，從 1 算；種類見 runner.py）。
逐字稿（#25）另外有：{"stage": "split"}（先看錄音多長、要不要切）、
{"parts": [{"start": 秒, "length": 秒}, …], "duration": 秒}（長錄音切成幾段；之後每一段的 step 都帶 "item"＝第幾段）、
{"part_done": 第幾段, "ok": true/false}、{"saved": 逐字稿的路徑}（長錄音每轉好一段就先存一次）。
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner  # noqa: E402
import status  # noqa: E402
import transcript  # noqa: E402
import updater  # noqa: E402
from accounts import (MAX_ACCOUNTS, accounts, disabled, display, last_login, load_state, login_hint,  # noqa: E402
                      next_free, profile, remove_account, set_disabled, set_name)
from chrome_login import LoginError, open_window  # noqa: E402
from services import SERVICES, get  # noqa: E402


EVENTS = None  # 視窗程式要的進度輸出（AI_KIT_EVENTS=1 時是原本的 stdout）


def emit(**event) -> None:
    """印一行給視窗程式看的 JSON（只用英數字元，不管主控台是什麼編碼都不會壞）"""
    try:
        EVENTS.write(json.dumps(event) + "\n")
        EVENTS.flush()
    except (AttributeError, OSError, ValueError):
        pass  # 視窗不在了：照樣做完，檔案還是會存進 img


def _make(via: str, prompts: list[str], job: str = "draw", files: list[Path] | None = None,
          out_dir: Path = runner.IMG, last: bool = True, got: list | None = None) -> int:
    """畫一張（make）或好幾張（make_many）。結束代碼：0＝都做好了、2＝做好一部分、1＝都沒有。
    files：參考圖（draw）或錄音（transcribe）。last＝False：沒做出來的話還會換別的服務再試（先不送 done）。
    got：給一個 list 的話，做好的檔案加進去"""
    svc = get(via)
    if EVENTS is None:
        code, made = runner.make_many(svc, prompts, job=job, files=files, out_dir=out_dir)
        if got is not None:
            got += made
        return code

    def step(kind: str, n: int | None = None, item: int | None = None, **extra) -> None:
        emit(step=kind, account=n, via=svc.key, **({"item": item} if item is not None else {}), **extra)

    code, made = runner.make_many(svc, prompts, say=lambda msg: emit(say=msg), job=job, step=step, files=files,
                                  out_dir=out_dir)
    if got is not None:
        got += made
    if last or code == 0:
        emit(done=code, files=[str(p) for p in made])
    return code


IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic", ".bmp")
MAX_IMAGES = 4
MAX_IMAGE_SIZE = 20 * 1024 * 1024


def take_images(args: list[str]) -> tuple[list[Path], list[str]]:
    """拿出 --image 圖檔（參考圖，#24；可以給好幾個）。回傳 (參考圖, 其他參數)；檔案不對就結束並說明"""
    raw, rest, i = [], [], 0
    while i < len(args):
        if args[i] == "--image" and i + 1 < len(args):
            raw.append(args[i + 1])
            i += 2
        elif args[i].startswith("--image="):
            raw.append(args[i].split("=", 1)[1])
            i += 1
        else:
            rest.append(args[i])
            i += 1
    images = []
    for r in raw:
        f = Path(r.strip('"')).expanduser()
        if not f.is_file():
            sys.exit(f"找不到參考圖：{r}")
        if f.suffix.lower() not in IMAGE_EXT:
            sys.exit(f"參考圖要是圖片檔（{'、'.join(IMAGE_EXT)}）：{r}")
        if f.stat().st_size > MAX_IMAGE_SIZE:
            sys.exit(f"參考圖太大了（最多 {MAX_IMAGE_SIZE // 1024 // 1024} MB）：{r}")
        images.append(f.resolve())
    if len(images) > MAX_IMAGES:
        sys.exit(f"參考圖最多 {MAX_IMAGES} 張")
    return images, rest


def parse_draw(args: list[str], default_via: str) -> tuple[str, list[str]]:
    """kit draw [--via 服務] [--count N] "描述" [--and "描述2" …] → (服務, 每一張的描述)。
    描述裡的字用空白接起來（沒加引號也可以）；--and 隔開不同的描述；--count 是每個描述畫幾張。"""
    via, count, prompts, words = default_via, 1, [], []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("--via", "--count") and i + 1 < len(args):
            value, i = args[i + 1], i + 2
        elif arg.startswith(("--via=", "--count=")):
            arg, value = arg.split("=", 1)
            i += 1
        elif arg == "--and":
            prompts.append(" ".join(words))
            words, i = [], i + 1
            continue
        else:
            words.append(arg)
            i += 1
            continue
        if arg == "--via":
            via = value
        else:
            try:
                count = int(value)
            except ValueError:
                sys.exit(f"--count 後面要寫張數（1 到 {runner.MAX_BATCH}），例如 --count 4")
    prompts.append(" ".join(words))
    prompts = [p.strip() for p in prompts if p.strip()]
    if not 1 <= count <= runner.MAX_BATCH:
        sys.exit(f"--count 要是 1 到 {runner.MAX_BATCH}")
    if len(prompts) * count > runner.MAX_BATCH:
        sys.exit(f"一次最多畫 {runner.MAX_BATCH} 張（現在是 {len(prompts) * count} 張）：分幾次畫，或把 --count 改小")
    return via, [p for p in prompts for _ in range(count)]


def cmd_draw(args: list[str]) -> int:
    images, args = take_images(args)
    via, prompts = parse_draw(args, SERVICES[0].key)
    if not prompts:
        sys.exit('要說畫什麼：kit draw "描述"（一次畫好幾張：kit draw --count 4 "描述"）')
    return _make(via, prompts, files=images or None)


def cmd_video(args: list[str]) -> int:
    makers = [s for s in SERVICES if s.makes_video]
    via = makers[0].key if makers else SERVICES[0].key
    if len(args) >= 2 and args[0] == "--via":
        via, args = args[1], args[2:]
    if not args:
        sys.exit('要說做什麼影片：kit video "描述"')
    return _make(via, [" ".join(args)], job="video")


def parse_transcribe(args: list[str]) -> tuple[str | None, str | None, str]:
    """kit transcribe [--via 服務] "錄音檔" [另外的要求] → (服務（沒寫是 None）, 錄音檔, 另外的要求)"""
    via, words, i = None, [], 0
    while i < len(args):
        if args[i] == "--via" and i + 1 < len(args):
            via, i = args[i + 1], i + 2
        elif args[i].startswith("--via="):
            via, i = args[i].split("=", 1)[1], i + 1
        else:
            words.append(args[i])
            i += 1
    if not words:
        return via, None, ""
    return via, words[0], " ".join(words[1:]).strip()


def _writable(folder: Path) -> bool:
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def cmd_transcribe(args: list[str]) -> int:
    """錄音轉逐字稿（#23）。存在錄音旁邊（那裡不能寫就存在 img）。沒寫 --via：每個能轉的服務照順序試，轉出來就停"""
    via, raw, note = parse_transcribe(args)
    if not raw:
        sys.exit('要說哪個錄音檔：kit transcribe "錄音檔"（可以在後面加另外的要求，例如「說話的是王經理和陳小姐」）')
    audio = Path(raw.strip('"')).expanduser()
    if not audio.is_file():
        sys.exit(f"找不到錄音檔：{raw}")
    audio = audio.resolve()
    if audio.suffix.lower() not in transcript.AUDIO:
        sys.exit(f"這不是錄音檔（可以轉的：{'、'.join(transcript.AUDIO)}）：{audio.name}")
    size = audio.stat().st_size
    if size == 0:
        sys.exit(f"錄音檔是空的：{audio}")
    if size > transcript.MAX_SIZE:
        sys.exit(f"錄音檔太大了（{size / 1e6:.0f} MB，最多 {transcript.MAX_SIZE // 1024 // 1024} MB）：可以切成幾段再分別轉")
    try:  # 轉很久：進度一行一行馬上印出來（輸出被別的程式接走時也是）
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass
    makers = sorted((s for s in SERVICES if s.makes_transcript), key=lambda s: s.transcribe_rank)
    order = [get(via)] if via else makers
    out_dir = audio.parent if _writable(audio.parent) else runner.IMG
    long_ok = [s for s in order if s.makes_transcript and s.transcribe_long]
    if long_ok:  # 很長的錄音整個丟過去會少一大段：先切成幾段（不長就不切）
        if EVENTS is not None:
            emit(stage="split")
        work = Path(tempfile.mkdtemp(prefix="ai-kit-split-"))
        try:
            duration, parts, why = transcript.split_audio(audio, work)
            if why:
                _say(f"（沒辦法把錄音切成幾段：{why}。整個錄音一次轉：很長的錄音，逐字稿可能少了後面的部分）")
            if parts:
                return _transcribe_parts(audio, duration, parts, note, long_ok, out_dir)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    code, made = 1, []
    for i, svc in enumerate(order):
        if i:
            _say(f"\n改用 {svc.name} 再轉一次…")
        code = _make(svc.key, [note], job="transcribe", files=[audio], out_dir=out_dir, last=i == len(order) - 1, got=made)
        if code == 0:
            break
    for path in made:  # 視窗的「最近的逐字稿」
        transcript.remember(path, audio)
    return code


def _say(msg: str) -> None:
    if EVENTS is not None:
        emit(say=msg)
    else:
        print(msg)


def _transcribe_parts(audio: Path, duration: float | None, parts: list, note: str, services: list, out_dir: Path) -> int:
    """很長的錄音切成好幾段（transcript.split_audio），一段一段轉（每一段照樣換帳號、換服務），再接成一份逐字稿。
    每轉好一段就先存一次（中途斷掉也留得下轉好的部分）。結束代碼：0＝每一段都轉好了、2＝少了幾段、1＝一段都沒有"""
    total = len(parts)
    minutes = round(parts[0].length / 60)
    lo, hi = transcript.wait_minutes(duration or parts[-1].end)
    if EVENTS is not None:
        emit(parts=[{"start": round(p.start, 3), "length": round(p.length, 3)} for p in parts], duration=duration)
    _say(f"錄音有 {transcript.length_text(duration or parts[-1].end)}，整個一次轉會少一大段：切成 {total} 段"
         f"（一段大約 {minutes} 分鐘），一段一段轉，大約要等 {lo} 到 {hi} 分鐘。")
    texts: list[str | None] = []
    path: Path | None = None
    for i, part in enumerate(parts, 1):
        _say(f"\n第 {i}/{total} 段（{transcript.hms(part.start)}～{transcript.hms(part.end)}）：")
        before = next((t for t in reversed(texts) if t), "")
        ask = transcript.part_note(note, part, transcript.tail(before) if before else "")
        text = None
        for j, svc in enumerate(services):
            if j:
                _say(f"改用 {svc.name} 再轉這一段…")

            def step(kind: str, n: int | None = None, item: int | None = None, svc=svc, **extra) -> None:
                if EVENTS is not None and kind not in ("failed", "none"):  # 一段沒轉出來不算整個失敗
                    emit(step=kind, account=n, via=svc.key, item=i, **extra)

            code, made = runner.make(svc, ask, say=_say, out_dir=part.path.parent, job="transcribe", step=step,
                                     files=[part.path], announce=False)
            if code == 0 and made:
                text = made[0].read_text(encoding="utf-8-sig")
                break
        texts.append(text)
        if EVENTS is not None:
            emit(part_done=i, ok=bool(text))
        if text or path:  # 先存一次：還沒轉到的段落標「還沒轉」
            body = transcript.assemble(parts, texts, waiting="（還沒轉到這一段）")
            if path is None:
                path = transcript.save(audio, body, out_dir)
                if EVENTS is not None:
                    emit(saved=str(path))  # 視窗按「停止」時，轉好的段落在這裡
            else:
                path.write_text(body, encoding="utf-8-sig")
            transcript.remember(path, audio, parts=total, missing=[k for k, t in enumerate(texts, 1) if not t],
                                pending=total - len(texts))
    missing = [i for i, t in enumerate(texts, 1) if not t]
    if path is None:
        _say(f"\n{total} 段都沒有轉出逐字稿：可能是額度用完了，或錄音的格式不支援。")
        if EVENTS is not None:
            emit(done=1, files=[])
        return 1
    _say(f"\n{runner.DONE_TEXT['transcribe']}\n  {path}")
    if missing:
        spans = "、".join(f"第 {i} 段（{transcript.hms(parts[i - 1].start)}～{transcript.hms(parts[i - 1].end)}）"
                         for i in missing)
        _say(f"{spans}沒轉出來，逐字稿裡標了「{transcript.NOT_DONE}」：逐字稿少了這幾段，可以等一下再轉一次整個錄音。")
    _say("（每一段前面標了它在錄音裡的時間；說話者的編號是一段一段編的，不同段的「說話者 1」不一定是同一個人）")
    code = 2 if missing else 0
    if EVENTS is not None:
        emit(done=code, files=[str(path)])
    return code


def cmd_check(args: list[str]) -> int:
    services = [get(k) for k in args] if args else SERVICES
    first = SERVICES[0]
    code = 0
    for svc in services:
        rc = runner.check(svc)
        if svc is first:
            code = rc
            if rc:
                print(f"{svc.name}：沒有可以用的帳號，照上面的訊息做")
        elif rc:
            print(f"（{svc.name} 沒有登入的話，只用 {first.name} 可以不管）")
    return code


def cmd_login(args: list[str]) -> int:
    n = 1
    if args and args[0] == "new":  # 新增帳號：用最小的空號
        n = next_free()
        if n is None:
            sys.exit(f"[錯誤] 已經有 {MAX_ACCOUNTS} 個帳號了，最多 {MAX_ACCOUNTS} 個。要換的話先移除一個（kit accounts remove <編號>）")
    elif args:
        if not (args[0].isdigit() and 1 <= int(args[0]) <= MAX_ACCOUNTS):
            sys.exit(f"[錯誤] login 後面接第幾個帳號（1 到 {MAX_ACCOUNTS}）或 new（新增一個帳號），例如 login 2")
        n = int(args[0])
    try:
        open_window(n, [s.login_url for s in SERVICES])
    except LoginError:
        sys.exit("[錯誤] 找不到 Google Chrome。請使用者先安裝 Chrome。")
    if n == 1:
        print("已經打開一個「新的 Chrome 視窗」（專門給 AI 用的 Chrome 身分，跟平常的 Chrome 分開，裡面什麼都沒登入是正常的）。請使用者：")
        steps = [s.login_step_first for s in SERVICES]
    else:
        print(f"已經打開「第 {n} 個帳號」專用的 Chrome 視窗（跟第 1 個帳號、跟平常的 Chrome 都分開，裡面什麼都沒登入是正常的）。請使用者：")
        steps = [s.login_step_more.format(n=n) for s in SERVICES]
    steps.append("登入好，把這個 Chrome 視窗整個關掉（右上角的 X），再跟你說「好了」")
    for i, step in enumerate(steps, 1):
        print(f"  {i}. {step}")
    print("使用者說好了之後，執行 check。")
    return 0


ACCOUNTS_HELP = """帳號管理：
  kit accounts                     列出每個帳號（編號、名字、上次檢查的登入結果、有沒有停用）
  kit accounts add                 新增一個帳號（跟 kit login new 一樣，打開新的專用 Chrome 視窗）
  kit accounts name 2 "公司的"     幫帳號取名字（名字留空 "" 就是拿掉）
  kit accounts disable 2           停用：不拿來畫圖、也不查用量
  kit accounts enable 2            恢復使用
  kit accounts remove 2            說明會移除什麼（不會真的刪）
  kit accounts remove 2 --yes      真的移除：把專用 Chrome 身分丟到資源回收筒（要先問過使用者）"""


def _d(n: int) -> str:
    """「帳號 3 」「帳號 2（公司的）」：後面接中文時，數字後面空一格比較好讀"""
    s = display(n)
    return s + " " if s[-1].isdigit() else s


def _account_arg(args: list[str]) -> int:
    if not args or not args[0].isdigit() or int(args[0]) not in accounts():
        have = "、".join(str(n) for n in accounts()) or "（還沒有）"
        sys.exit(f"[錯誤] 要寫哪一個帳號：現在有的帳號是 {have}")
    return int(args[0])


def cmd_accounts(args: list[str]) -> int:
    sub, rest = (args[0], args[1:]) if args else ("list", [])
    if sub in ("-h", "--help", "help"):
        print(ACCOUNTS_HELP)
        return 0
    if sub == "add":
        return cmd_login(["new"])
    if sub == "list":
        found = accounts()
        if not found:
            print(f"還沒有任何帳號：{login_hint()}")
            return 1
        state = load_state()
        off = disabled(state)
        for n in found:
            parts = []
            for svc in SERVICES:
                last = last_login(svc.key, n, state)
                parts.append(f"{svc.name} " + ("✓" if last and last["ok"] else "✗" if last else "？"))
            note = "　已停用" if n in off else ""
            print(f"{display(n, state)}　{'　'.join(parts)}{note}")
        print("（✓＝上次檢查有登入、✗＝上次檢查沒登入、？＝還沒檢查過；要重新檢查：kit check）")
        return 0
    if sub == "name":
        n = _account_arg(rest)
        name = " ".join(rest[1:]).strip()
        set_name(n, name)
        print(f"好了：帳號 {n} 的名字" + (f"是「{name}」" if name else "拿掉了"))
        return 0
    if sub in ("disable", "enable"):
        n = _account_arg(rest)
        set_disabled(n, sub == "disable")
        print(f"好了：{display(n)} " + ("停用了，不會拿來畫圖、也不查用量（要恢復：kit accounts enable %d）" % n
                                        if sub == "disable" else "恢復使用了"))
        return 0
    if sub == "remove":
        n = _account_arg(rest)
        folder = profile(n)
        if "--yes" not in rest:
            print(f"這會把{_d(n)}的專用 Chrome 身分（{folder}）丟到資源回收筒，裡面的登入狀態會一起移除；"
                  "img 裡畫好的圖不受影響。")
            print(f"跟使用者確認過之後，執行：kit accounts remove {n} --yes")
            return 0
        title = _d(n)
        problem = remove_account(n)
        if problem == "open":
            sys.exit(f"{title}的專用 Chrome 視窗還開著：請先關掉那個視窗，再試一次")
        if problem:
            # Chrome 被強制關掉時，Windows 偶爾會把裡面的檔案鎖到重新開機為止
            sys.exit(f"沒有移除成功（{folder}）：請確認那個 Chrome 視窗已經關掉，再試一次；"
                     "還是不行的話，重新開機後再試一次")
        print(f"好了：{title}已經移除（專用 Chrome 身分在資源回收筒，後悔的話可以從那裡還原）")
        return 0
    print(ACCOUNTS_HELP)
    return 1


def cmd_status(args: list[str]) -> int:
    as_json, cached = "--json" in args, "--cached" in args
    only, keys, rest = None, [], iter(args)
    for a in rest:
        if a == "--account":  # 只看這個帳號（視窗程式一個帳號一個帳號更新用）
            only = [_account_arg([next(rest, "")])]
        elif not a.startswith("--"):
            keys.append(a)
    services = [get(k) for k in keys] if keys else SERVICES
    if not accounts():
        if as_json:
            print(json.dumps({"accounts": []}, ensure_ascii=False))
        else:
            print(f"還沒有任何帳號：{login_hint()}")
        return 1
    if not as_json and not cached:
        count = len(only or accounts())
        print(f"正在看每個帳號還剩多少（{count} 個帳號，每個大約要 15 秒）…\n")
    rows = status.collect(fresh=not cached, services=services, only=only)
    if as_json:
        print(json.dumps({"accounts": rows}, ensure_ascii=False, indent=2))
    else:
        print(status.render(rows, services))
    return 0


def cmd_muse(args: list[str]) -> int:
    account = 1
    if len(args) >= 2 and args[0] in ("--account", "-a") and args[1].isdigit():
        account, args = int(args[1]), args[2:]
    if not args:
        print(__doc__)
        return 0
    return get("muse").passthrough(args, account)


def cmd_update(args: list[str]) -> int:
    if "--background" in args:
        return updater.background_main()
    print("看看懶人包、Muse 工具（muse-cli）、Gemini 工具（gemini-webapi）有沒有新版；有的話先試用，能用才換（可能要一兩分鐘）…")
    results = updater.run_updates(say=print)
    if "updated" in results.values():
        print("更新好了。")
    elif "retry" in results.values():
        print("這次有些沒辦法更新（看上面的訊息），之後會自動再試，現在照常可以畫圖。")
    return 0


def cmd_version(args: list[str]) -> int:
    import time
    for tool in updater.TOOLS:
        version = tool.installed() or "（還沒裝）"
        note = f"（{tool.skip_reason()}）" if tool.skip_reason() else ""
        print(f"{tool.name}：{version}{note}")
    state = updater.load()
    if state.get("next_check"):
        print("下次自動檢查更新：" + time.strftime("%m/%d %H:%M", time.localtime(state["next_check"])))
    return 0


def cmd_selftest(args: list[str]) -> int:
    """（自動更新內部用）用這個環境裡的版本做一次不花額度的檢查。結束代碼：0＝過、1＝沒過、3＝沒辦法試"""
    if not args:
        return 3
    svc = get(args[0])
    if svc.key == "gemini":
        import importlib.metadata
        version = importlib.metadata.version("gemini_webapi")
        if "--version-only" in args:
            print(version)
            return 0
        if "--expect" in args and args[args.index("--expect") + 1:args.index("--expect") + 2] != [version]:
            print(f"版本不對：這個環境是 {version}")
            return 3
    n = updater.test_account(svc.key)
    if n is None:
        print("還沒有帳號")
        return 3
    try:
        c = svc.check(n, say=print)
    except Exception as e:  # noqa: BLE001
        print(f"{type(e).__name__}: {e}")
        return 1
    print(c.status, c.detail)
    return {"ok": 0, "no_login": 3}.get(c.status, 1)


def cmd_mcp(args: list[str]) -> int:
    import mcp_setup
    return mcp_setup.main(args)


COMMANDS = {"draw": cmd_draw, "video": cmd_video, "transcribe": cmd_transcribe, "check": cmd_check, "login": cmd_login, "status": cmd_status, "accounts": cmd_accounts,
            "muse": cmd_muse, "update": cmd_update, "version": cmd_version, "selftest": cmd_selftest, "mcp": cmd_mcp}
QUIET = ("update", "selftest", "version")  # 自動更新自己的指令：不印更新訊息、不再開背景檢查


def main(argv: list[str] | None = None) -> int:
    global EVENTS
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help") or args[0] not in COMMANDS:
        print(__doc__)
        return 0
    if os.environ.get("AI_KIT_EVENTS") == "1" and args[0] in ("draw", "video", "transcribe"):
        EVENTS, sys.stdout = sys.stdout, sys.stderr  # stdout 只留給進度；muse-cli 的回覆這些印到 stderr
    if args[0] not in QUIET:
        for line in updater.pop_notices():  # 背景更新好了：告訴使用者一行就好（--json 時印到 stderr，不弄壞 JSON）
            if EVENTS is not None:
                emit(notice=line)
            else:
                print(f"（自動更新：{line}）", file=sys.stderr if "--json" in args else sys.stdout)
    try:
        return COMMANDS[args[0]](args[1:])
    finally:
        if args[0] not in QUIET:
            updater.maybe_start_background()


if __name__ == "__main__":
    sys.exit(main())
