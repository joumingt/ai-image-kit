"""跨程式的檔案鎖：AI 下的指令、背景更新、之後的視窗程式可能同時在跑，用同一個鎖檔排隊。

程式結束（就算是被強制關掉）Windows 會自動放開鎖，不會卡住。
"""
import contextlib
import time
from pathlib import Path


@contextlib.contextmanager
def file_lock(path: Path, wait: float = 5, required: bool = False, on_wait=None):
    """鎖住 path（最多等 wait 秒）。拿到鎖 yield True；等不到時 required 就丟 TimeoutError，否則 yield False 照樣做。
    on_wait：別人鎖著、要開始等的時候呼叫一次（例如跟使用者說在排隊）"""
    try:
        import msvcrt
    except ImportError:  # 不是 Windows：沒有其他程式會搶
        yield True
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        f = open(path, "a+b")
    except OSError:
        if required:
            raise TimeoutError(f"鎖檔開不起來：{path}")
        yield False
        return
    locked = False
    try:
        deadline = time.time() + wait
        while True:
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                locked = True
                break
            except OSError:
                if time.time() >= deadline:
                    break
                if on_wait:
                    on_wait()
                    on_wait = None
                time.sleep(0.05)
        if not locked and required:
            raise TimeoutError(f"等不到鎖：{path}")
        yield locked
    finally:
        if locked:
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        f.close()
