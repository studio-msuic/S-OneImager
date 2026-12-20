"""Engine process: reads one job (JSON line) from stdin, writes JSON-line events to stdout.

Sending the line ``cancel`` on stdin stops the acquisition safely.
"""
from __future__ import annotations

import io
import json
import os
import sys
import threading


def _std_binary(name: str, std_id: int, flags: int):
    """Pipe handles also work for a windowed (GUI-subsystem) EXE where sys.stdout is None."""
    s = getattr(sys, name)
    if s is not None and hasattr(s, "buffer"):
        return s.buffer
    import ctypes
    import msvcrt
    h = ctypes.windll.kernel32.GetStdHandle(std_id)
    fd = msvcrt.open_osfhandle(h, flags)
    return os.fdopen(fd, "rb" if flags == os.O_RDONLY else "wb", buffering=0)


def _read_first_line(fd: int) -> bytes:
    """Read exactly one line without buffering ahead (later bytes belong to the watcher)."""
    out = bytearray()
    while True:
        b = os.read(fd, 1)
        if not b:
            return bytes(out)
        out += b
        if b == b"\n":
            return bytes(out)


def _commands(lines, cancel: threading.Event, verify_cancel: threading.Event | None) -> None:
    for line in lines:
        cmd = line.strip()
        if cmd == b"cancel":
            cancel.set()
        elif cmd == b"skip_verify" and verify_cancel is not None:
            verify_cancel.set()


def _watch_stdin(fd: int, cancel: threading.Event, verify_cancel: threading.Event | None = None) -> None:
    """Set ``cancel`` on a "cancel" line or when the GUI side of the pipe goes away.

    The pipe is polled with PeekNamedPipe instead of a blocking read: a pending
    synchronous read on the inherited stdin pipe makes child processes (the AFF4
    verification workers) hang at start-up while they query their std handles.
    """
    import ctypes
    import ctypes.wintypes as wt
    import msvcrt
    import time
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.PeekNamedPipe.argtypes = [wt.HANDLE, wt.LPVOID, wt.DWORD, wt.LPVOID, ctypes.POINTER(wt.DWORD), wt.LPVOID]
    k32.PeekNamedPipe.restype = wt.BOOL
    h = msvcrt.get_osfhandle(fd)
    avail = wt.DWORD(0)
    buf = b""
    if not k32.PeekNamedPipe(h, None, 0, None, ctypes.byref(avail), None) and ctypes.get_last_error() != 109:
        # not a pipe (e.g. an interactive console): plain blocking reads
        while True:
            data = os.read(fd, 4096)
            if not data:
                break
            _commands(data.split(b"\n"), cancel, verify_cancel)
        cancel.set()
        return
    while True:
        if not k32.PeekNamedPipe(h, None, 0, None, ctypes.byref(avail), None):
            cancel.set()  # broken pipe: GUI went away, stop safely
            return
        if avail.value:
            data = os.read(fd, avail.value)
            if not data:
                cancel.set()
                return
            buf += data
            *lines, buf = buf.split(b"\n")
            _commands(lines, cancel, verify_cancel)
        time.sleep(0.2)


def prepare_crash_log(spec: dict, emit):
    """Open a native-crash log in the job's log folder, but only once that folder is
    confirmed not to be on (or indistinguishable from) the acquisition source.

    Returns the open file object (crash logging enabled) or ``None`` when the location
    is unsafe/unverifiable; in that case the reason is reported over IPC and nothing is
    written to the medium.
    """
    from .. import crashlog
    from ..i18n import tr
    from ..safety import checks
    try:
        log_write = checks.write_safety(spec)
    except Exception as e:
        emit({"type": "log", "message": tr("ログ書き込み先の安全確認に失敗しました: {e}", e=e)})
        return None
    if not log_write.can_start:
        reasons = "; ".join(f"{i.label}: {i.message}" for i in log_write.items if i.status != checks.SAFE)
        emit({"type": "log_dir_unsafe", "message": reasons, "safety": log_write.to_dict()})
        emit({"type": "log", "message": tr("ログ・クラッシュログの書き込み先が安全でないため、ファイル出力は行わず結果のみ返します: {why}",
                                           why=reasons or tr("確認できません"))})
        return None
    crash = crashlog.open_file(os.path.join(spec["log_dir"], "crash"), f"engine_{os.getpid()}.txt")
    if crash is None:
        if not (spec.get("verify_only") or spec.get("verify_batch")):
            emit({"type": "log", "message": tr("クラッシュログを準備できませんでした: {e}", e=spec["log_dir"])})
        return None
    crashlog.enable(crash)
    return crash


def main() -> int:
    sys.dont_write_bytecode = True
    stdin_bin = _std_binary("stdin", -10, os.O_RDONLY)
    stdin_fd = stdin_bin.fileno()
    out = io.TextIOWrapper(_std_binary("stdout", -11, os.O_WRONLY), encoding="utf-8", line_buffering=True,
                           write_through=True)
    lock = threading.Lock()

    def emit(ev: dict) -> None:
        from ..acqlog.report import jsonable
        if ev.get("type") == "stage":
            audit.stage(ev["stage"])
        with lock:
            out.write(json.dumps(jsonable(ev), ensure_ascii=False) + "\n")

    from .. import audit
    from .. import crashlog
    from ..i18n import tr
    audit.install("engine")
    line = _read_first_line(stdin_fd)
    if not line.strip():
        return 2
    spec = json.loads(line.decode("utf-8"))

    # Safety first: never create a crash log (or any file) in the log folder until it is
    # confirmed not to sit on the acquisition source.  If it is not safe, keep the crash
    # log off and report the reason over IPC instead of writing to the medium.
    crash = prepare_crash_log(spec, emit)

    from .job import Job
    cancel = threading.Event()
    verify_cancel = threading.Event()

    threading.Thread(target=_watch_stdin, args=(stdin_fd, cancel, verify_cancel), daemon=True).start()
    from ..winapi.power import KeepAwake
    from ..i18n import tr
    reason = (tr("S-Imager: イメージ検証中") if spec.get("verify_only") or spec.get("verify_batch") else
              tr("S-Imager: 論理保全中") if spec.get("mode") == "logical" else
              tr("S-Imager: メモリ保全中") if spec.get("mode") == "memory" else
              tr("S-Imager: レスキュー保全中") if spec.get("mode") == "rescue" else
              tr("S-Imager: イメージ変換中") if spec.get("mode") == "convert" else
              tr("S-Imager: イメージ復元中") if spec.get("mode") == "restore" else
              tr("S-Imager: ベンチマーク実行中") if spec.get("benchmark") else tr("S-Imager: 証拠イメージ取得・検証中"))
    awake = KeepAwake(reason)
    try:
        # sleep during acquisition would disconnect USB sources/destinations and abort the job
        if awake.start():
            emit({"type": "log", "message": tr("作業中は PC のスリープを止めています（画面の消灯は通常どおり）")})
        if spec.get("verify_batch"):
            from ..verification.batch import run_batch_job
            run_batch_job(spec, emit, cancel)
        elif spec.get("verify_only"):
            from ..verification.standalone import run_verify_job
            run_verify_job(spec, emit, cancel)
        elif spec.get("mode") == "logical":
            from ..logical.job import run_logical_job
            run_logical_job(spec, emit, cancel, verify_cancel)
        elif spec.get("mode") == "memory":
            from ..memory.job import run_memory_job
            run_memory_job(spec, emit, cancel, verify_cancel)
        elif spec.get("mode") == "rescue":
            from ..rescue.job import run_rescue_job
            run_rescue_job(spec, emit, cancel, verify_cancel)
        elif spec.get("mode") == "convert":
            from ..convert.converter import run_convert_job
            run_convert_job(spec, emit, cancel)
        elif spec.get("mode") == "restore":
            from ..restore.job import run_restore_job
            run_restore_job(spec, emit, cancel)
        elif spec.get("benchmark"):
            from ..benchmark.bench import run_benchmark
            run_benchmark(spec, emit, cancel)
        else:
            Job(spec, emit, cancel, verify_cancel=verify_cancel).run()
    except Exception as e:
        import traceback
        emit({"type": "engine_error", "message": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()})
    awake.stop()
    if crash is not None:
        crashlog.disable()
        crashlog.close_file(crash)
    with lock:
        out.flush()
    # The stdin watcher is still blocked in a read while the GUI keeps the pipe open;
    # normal interpreter shutdown would crash on its stdin lock, so end the process here.
    # All results, logs and image files are already written and closed at this point.
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
