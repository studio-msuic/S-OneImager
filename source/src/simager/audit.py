"""File-write audit (chapter 20.5), enabled only when SIMAGER_AUDIT_LOG is set.

Records every write-type file operation performed through Python (open for
write/append/create, mkdir, rename, remove, rmdir) by the GUI and the engine
process, with a stage marker.  Writes made directly by native DLLs are not
visible here; tools/audit_writes.py complements this with a directory snapshot.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
_lock = threading.Lock()
_stage = ["startup"]


def install(role: str) -> None:
    log = os.environ.get("SIMAGER_AUDIT_LOG")
    if not log:
        return
    log = os.path.abspath(log)
    fh = open(log, "a", encoding="utf-8")
    pid = os.getpid()
    busy = threading.local()

    def rec(event, path, extra=""):
        p = os.fspath(path) if isinstance(path, (str, bytes, os.PathLike)) else str(path)
        if isinstance(p, bytes):
            p = p.decode("utf-8", "replace")
        if os.path.abspath(p) == log:
            return
        with _lock:
            fh.write(json.dumps({"t": time.time(), "pid": pid, "role": role, "stage": _stage[0], "event": event,
                                 "path": p, "extra": extra}, ensure_ascii=False) + "\n")
            fh.flush()

    def hook(event, args):
        if getattr(busy, "on", False):
            return
        busy.on = True
        try:
            if event == "open":
                path, mode, flags = args
                if path is None or isinstance(path, int):
                    return
                w = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (flags & _WRITE_FLAGS)
                if w:
                    rec("open-write", path, str(mode))
            elif event in ("os.mkdir", "os.remove", "os.rmdir", "shutil.rmtree"):
                rec(event, args[0])
            elif event in ("os.rename",):
                rec(event, args[0], f"-> {args[1]}")
            elif event == "simager.stage":
                _stage[0] = args[0]
                rec("stage", args[0])
        finally:
            busy.on = False

    sys.addaudithook(hook)
    sys.audit("simager.stage", "startup")


def stage(name: str) -> None:
    sys.audit("simager.stage", name)
