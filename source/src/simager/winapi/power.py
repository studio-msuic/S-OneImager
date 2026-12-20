"""Keep the PC awake (no system sleep) while S-Imager works.

Uses PowerCreateRequest/PowerSetRequest so the reason is visible in
``powercfg /requests``; falls back to SetThreadExecutionState.  Only system
sleep is prevented: the display may still turn off.  A user-initiated sleep
(lid close, power button, Start menu) is not blocked.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import threading

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

POWER_REQUEST_CONTEXT_VERSION = 0
POWER_REQUEST_CONTEXT_SIMPLE_STRING = 0x1
PowerRequestSystemRequired = 1
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


class REASON_CONTEXT(ctypes.Structure):
    _fields_ = [("Version", wt.ULONG), ("Flags", wt.DWORD), ("SimpleReasonString", wt.LPWSTR),
                ("_pad", ctypes.c_void_p * 2)]


_k32.PowerCreateRequest.restype = wt.HANDLE
_k32.PowerCreateRequest.argtypes = [ctypes.POINTER(REASON_CONTEXT)]
_k32.PowerSetRequest.restype = wt.BOOL
_k32.PowerSetRequest.argtypes = [wt.HANDLE, ctypes.c_int]
_k32.PowerClearRequest.restype = wt.BOOL
_k32.PowerClearRequest.argtypes = [wt.HANDLE, ctypes.c_int]
_k32.SetThreadExecutionState.restype = wt.DWORD
_k32.SetThreadExecutionState.argtypes = [wt.DWORD]
_k32.CloseHandle.argtypes = [wt.HANDLE]


class KeepAwake:
    """Context manager / explicit start()-stop() holder of a 'system required' power request."""

    def __init__(self, reason: str):
        self.reason = reason
        self._h = None
        self._fallback = False
        self._lock = threading.Lock()
        self.active = False

    def start(self) -> bool:
        with self._lock:
            if self.active:
                return True
            self._reason_buf = ctypes.create_unicode_buffer(self.reason)
            ctx = REASON_CONTEXT(POWER_REQUEST_CONTEXT_VERSION, POWER_REQUEST_CONTEXT_SIMPLE_STRING,
                                 ctypes.cast(self._reason_buf, wt.LPWSTR))
            h = _k32.PowerCreateRequest(ctypes.byref(ctx))
            if h and h != wt.HANDLE(-1).value and _k32.PowerSetRequest(h, PowerRequestSystemRequired):
                self._h = h
            else:
                if h and h != wt.HANDLE(-1).value:
                    _k32.CloseHandle(h)
                self._fallback = bool(_k32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED))
            self.active = bool(self._h) or self._fallback
            return self.active

    def stop(self) -> None:
        with self._lock:
            if self._h:
                _k32.PowerClearRequest(self._h, PowerRequestSystemRequired)
                _k32.CloseHandle(self._h)
                self._h = None
            if self._fallback:
                _k32.SetThreadExecutionState(ES_CONTINUOUS)
                self._fallback = False
            self.active = False

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()
        return False
