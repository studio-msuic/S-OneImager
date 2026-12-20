"""faulthandler wrapper.  Windows raises and handles some exceptions internally inside COM/WMI, which
faulthandler would report as crashes, so it is switched off around those calls."""
from __future__ import annotations

import faulthandler
import os
import sys
import threading
import time
import traceback
from contextlib import contextmanager

_lock = threading.Lock()
_file = None
_depth = 0


def open_file(folder: str, name: str):
    """folder\\name opened for crash output, or None when it cannot be created."""
    from .winapi.fileinfo import long_path as L
    try:
        os.makedirs(L(folder), exist_ok=True)
        return open(L(os.path.join(folder, name)), "w", encoding="utf-8")
    except OSError:
        remove_empty_folder(folder)
        return None


def close_file(f) -> None:
    """Close a crash file opened by open_file; an empty file and an empty crash folder are removed."""
    if f is None:
        return
    try:
        f.close()
    except OSError:
        pass
    try:
        if os.path.getsize(f.name) == 0:
            os.remove(f.name)
    except OSError:
        pass
    remove_empty_folder(os.path.dirname(f.name))


def remove_empty_folder(folder: str) -> None:
    try:
        os.rmdir(folder)
    except OSError:
        pass


def enable(f) -> None:
    global _file
    with _lock:
        _file = f
        if not _depth:
            faulthandler.enable(f)


def log_unhandled(f) -> None:
    """Write unhandled Python exceptions to ``f`` and keep running.

    An exception that leaves a slot must not end the process; that would also stop a running
    acquisition, because the engine stops when the GUI goes away.
    """
    def hook(tp, val, tb):
        try:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "".join(traceback.format_exception(tp, val, tb)) + "\n")
            f.flush()
        except (OSError, ValueError):
            pass
        try:
            sys.__excepthook__(tp, val, tb)
        except Exception:
            pass
    sys.excepthook = hook


def disable() -> None:
    global _file
    with _lock:
        _file = None
        faulthandler.disable()


@contextmanager
def suspended():
    global _depth
    with _lock:
        if _file is not None:
            if not _depth:
                faulthandler.disable()
            _depth += 1
            active = True
        else:
            active = False
    try:
        yield
    finally:
        if active:
            with _lock:
                _depth -= 1
                if not _depth and _file is not None:
                    faulthandler.enable(_file)
