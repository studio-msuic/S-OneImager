"""Service Control Manager: read-only queries, and the one kernel-driver service of the memory acquisition."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time

from ..i18n import tr

SC_MANAGER_CONNECT = 0x0001
SC_MANAGER_CREATE_SERVICE = 0x0002
SERVICE_QUERY_CONFIG = 0x0001
SERVICE_QUERY_STATUS = 0x0004
SERVICE_START = 0x0010
SERVICE_STOP = 0x0020
DELETE = 0x00010000
SERVICE_KERNEL_DRIVER = 0x1
SERVICE_DEMAND_START = 0x3
SERVICE_ERROR_NORMAL = 0x1
SERVICE_CONTROL_STOP = 0x1
SERVICE_STOPPED = 0x1
ERROR_SERVICE_DOES_NOT_EXIST = 1060
ERROR_SERVICE_NOT_ACTIVE = 1062
ERROR_SERVICE_MARKED_FOR_DELETE = 1072
ERROR_INSUFFICIENT_BUFFER = 122


class SERVICE_STATUS(ctypes.Structure):
    _fields_ = [(n, wt.DWORD) for n in ("dwServiceType", "dwCurrentState", "dwControlsAccepted", "dwWin32ExitCode",
                                         "dwServiceSpecificExitCode", "dwCheckPoint", "dwWaitHint")]


class QUERY_SERVICE_CONFIGW(ctypes.Structure):
    _fields_ = [("dwServiceType", wt.DWORD), ("dwStartType", wt.DWORD), ("dwErrorControl", wt.DWORD),
                ("lpBinaryPathName", wt.LPWSTR), ("lpLoadOrderGroup", wt.LPWSTR), ("dwTagId", wt.DWORD),
                ("lpDependencies", wt.LPWSTR), ("lpServiceStartName", wt.LPWSTR), ("lpDisplayName", wt.LPWSTR)]


def _advapi():
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    a.OpenSCManagerW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, wt.DWORD]
    a.OpenSCManagerW.restype = ctypes.c_void_p
    a.OpenServiceW.argtypes = [ctypes.c_void_p, wt.LPCWSTR, wt.DWORD]
    a.OpenServiceW.restype = ctypes.c_void_p
    a.CloseServiceHandle.argtypes = [ctypes.c_void_p]
    a.CloseServiceHandle.restype = wt.BOOL
    a.CreateServiceW.argtypes = [ctypes.c_void_p, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD,
                                 wt.LPCWSTR, wt.LPCWSTR, wt.LPVOID, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR]
    a.CreateServiceW.restype = ctypes.c_void_p
    a.StartServiceW.argtypes = [ctypes.c_void_p, wt.DWORD, wt.LPVOID]
    a.StartServiceW.restype = wt.BOOL
    a.ControlService.argtypes = [ctypes.c_void_p, wt.DWORD, ctypes.POINTER(SERVICE_STATUS)]
    a.ControlService.restype = wt.BOOL
    a.QueryServiceStatus.argtypes = [ctypes.c_void_p, ctypes.POINTER(SERVICE_STATUS)]
    a.QueryServiceStatus.restype = wt.BOOL
    a.DeleteService.argtypes = [ctypes.c_void_p]
    a.DeleteService.restype = wt.BOOL
    a.QueryServiceConfigW.argtypes = [ctypes.c_void_p, wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD)]
    a.QueryServiceConfigW.restype = wt.BOOL
    return a


def _err(where: str) -> OSError:
    code = ctypes.get_last_error()
    e = OSError(code, f"{where}: {ctypes.FormatError(code).strip()} (Win32 {code})")
    e.winerror = code
    return e


class _Service:
    def __init__(self, name: str, access: int, scm_access: int = SC_MANAGER_CONNECT):
        self.a = _advapi()
        self.scm = self.a.OpenSCManagerW(None, None, scm_access)
        if not self.scm:
            raise _err("OpenSCManagerW")
        self.h = self.a.OpenServiceW(self.scm, name, access) if name else None
        if name and not self.h:
            e = _err(f"OpenServiceW {name}")
            self.a.CloseServiceHandle(self.scm)
            raise e

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.h:
            self.a.CloseServiceHandle(self.h)
        self.a.CloseServiceHandle(self.scm)


def service_exists(name: str) -> bool | None:
    """True / False when the service is / is not registered; None when it cannot be determined."""
    try:
        with _Service(name, SERVICE_QUERY_STATUS):
            return True
    except OSError as e:
        return False if getattr(e, "winerror", None) == ERROR_SERVICE_DOES_NOT_EXIST else None


def service_display_name(name: str) -> str | None:
    try:
        with _Service(name, SERVICE_QUERY_CONFIG) as s:
            need = wt.DWORD(0)
            s.a.QueryServiceConfigW(s.h, None, 0, ctypes.byref(need))
            buf = ctypes.create_string_buffer(max(need.value, ctypes.sizeof(QUERY_SERVICE_CONFIGW)))
            if not s.a.QueryServiceConfigW(s.h, buf, len(buf), ctypes.byref(need)):
                return None
            return ctypes.cast(buf, ctypes.POINTER(QUERY_SERVICE_CONFIGW)).contents.lpDisplayName
    except OSError:
        return None


def create_kernel_service(name: str, display: str, image_path: str) -> None:
    with _Service("", 0, SC_MANAGER_CREATE_SERVICE) as s:
        h = s.a.CreateServiceW(s.scm, name, display, SERVICE_START | SERVICE_STOP | SERVICE_QUERY_STATUS | DELETE,
                               SERVICE_KERNEL_DRIVER, SERVICE_DEMAND_START, SERVICE_ERROR_NORMAL, image_path,
                               None, None, None, None, None)
        if not h:
            raise _err(f"CreateServiceW {name}")
        s.a.CloseServiceHandle(h)


def start_service(name: str) -> None:
    with _Service(name, SERVICE_START) as s:
        if not s.a.StartServiceW(s.h, 0, None):
            raise _err(f"StartServiceW {name}")


def stop_service(name: str, timeout: float = 30.0) -> None:
    with _Service(name, SERVICE_STOP | SERVICE_QUERY_STATUS) as s:
        st = SERVICE_STATUS()
        if not s.a.ControlService(s.h, SERVICE_CONTROL_STOP, ctypes.byref(st)):
            e = _err(f"ControlService(STOP) {name}")
            if e.winerror != ERROR_SERVICE_NOT_ACTIVE:
                raise e
            return
        end = time.monotonic() + timeout
        while s.a.QueryServiceStatus(s.h, ctypes.byref(st)) and st.dwCurrentState != SERVICE_STOPPED:
            if time.monotonic() > end:
                raise OSError(0, tr("サービス {name} が {sec:.0f} 秒以内に停止しませんでした", name=name, sec=timeout))
            time.sleep(0.1)


def delete_service(name: str) -> None:
    with _Service(name, DELETE) as s:
        if not s.a.DeleteService(s.h):
            e = _err(f"DeleteService {name}")
            if e.winerror != ERROR_SERVICE_MARKED_FOR_DELETE:
                raise e
