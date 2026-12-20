"""Facts about the running PC that are recorded with a memory image."""
from __future__ import annotations

import ctypes
import os
import platform
import time


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64)]


def total_physical() -> int | None:
    st = _MemoryStatusEx()
    st.dwLength = ctypes.sizeof(st)
    try:
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return int(st.ullTotalPhys)
    except (AttributeError, OSError):
        pass
    return None


def computer_name() -> str:
    return os.environ.get("COMPUTERNAME") or platform.node()


def os_text() -> str:
    return f"Windows {platform.release()} ({platform.version()}) {platform.machine()}"


def boot_time() -> str | None:
    """Local boot time derived from GetTickCount64 (approximate: includes time spent asleep)."""
    try:
        ms = ctypes.windll.kernel32.GetTickCount64
        ms.restype = ctypes.c_uint64
        return time.strftime("%Y-%m-%d %H:%M:%S%z", time.localtime(time.time() - ms() / 1000))
    except (AttributeError, OSError):
        return None


def facts() -> dict:
    return {"total_physical": total_physical(), "os": os_text(), "computer_name": computer_name(),
            "boot_time": boot_time()}
