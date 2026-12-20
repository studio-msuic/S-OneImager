"""The WinPmem kernel driver driven directly (the bundled winpmem_mini EXE is never executed).

winpmem_mini v4.0.rc1 always stops and deletes a service named ``pmem`` before loading, which is the
name of Windows' own persistent memory disk driver.  Here the signed driver is taken out of the EXE's
resources and registered under ``SERVICE_NAME``; Windows' ``pmem`` service is never opened for change.

Driver interface: kernel/userspace_interface/{ctl_codes.h,winpmem_shared.h} at tag v4.0.rc1.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import hashlib
import struct
import winreg

from ..i18n import tr
from ..winapi import kernel as k
from ..winapi import scm
from ..winapi.fileinfo import long_path as L

SERVICE_NAME = "SImagerPmem"
SERVICE_DISPLAY = "S-Imager memory acquisition (WinPmem driver)"
DEVICE_NAME = "pmem"
DEVICE_PATH = "\\\\.\\pmem"
DRIVER_RESOURCE_X64 = 104
DRIVER_SHA256_X64 = "b1b866f7cf86bd2bbbd8beca081e9df836911d938fd129cd615cfcb04399212b"
DRIVER_SIZE_X64 = 46520

IOCTL_SET_MODE = 0x22C407
IOCTL_GET_INFO = 0x22C40F
MODE_IOSPACE, MODE_PHYSICAL, MODE_PTE = 0, 1, 2
MODE_JA = {MODE_PTE: tr("PTE 再マップ"), MODE_PHYSICAL: "\\Device\\PhysicalMemory", MODE_IOSPACE: "MmMapIoSpace"}
INFO_SIZE = 2936
INFO_RUNS_OFFSET = 2608
MAX_RUNS = 20
PAGE = 0x1000

GENERIC_WRITE = 0x40000000
FILE_BEGIN = 0
LOAD_LIBRARY_AS_DATAFILE = 0x2
LOAD_LIBRARY_AS_IMAGE_RESOURCE = 0x20

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_LoadLibraryExW = k._fn(_k32, "LoadLibraryExW", ctypes.c_void_p, [wt.LPCWSTR, wt.HANDLE, wt.DWORD])
_FreeLibrary = k._fn(_k32, "FreeLibrary", wt.BOOL, [ctypes.c_void_p])
_FindResourceW = k._fn(_k32, "FindResourceW", ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p, wt.LPCWSTR])
_LoadResource = k._fn(_k32, "LoadResource", ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p])
_SizeofResource = k._fn(_k32, "SizeofResource", wt.DWORD, [ctypes.c_void_p, ctypes.c_void_p])
_LockResource = k._fn(_k32, "LockResource", ctypes.c_void_p, [ctypes.c_void_p])
_SetFilePointerEx = k._fn(_k32, "SetFilePointerEx", wt.BOOL,
                          [wt.HANDLE, ctypes.c_longlong, ctypes.POINTER(ctypes.c_longlong), wt.DWORD])


def driver_bytes(exe: str, resource_id: int = DRIVER_RESOURCE_X64) -> bytes:
    """The driver image stored as resource type "FILE" in winpmem_mini (read as data, never executed)."""
    h = _LoadLibraryExW(L(exe), None, LOAD_LIBRARY_AS_DATAFILE | LOAD_LIBRARY_AS_IMAGE_RESOURCE)
    if not h:
        raise k.last_error(f"LoadLibraryExW(datafile) {exe}")
    try:
        r = _FindResourceW(h, ctypes.c_void_p(resource_id), "FILE")
        if not r:
            raise k.last_error(f"FindResourceW({resource_id})")
        n = _SizeofResource(h, r)
        p = _LockResource(_LoadResource(h, r))
        if not p or not n:
            raise k.last_error(f"LoadResource({resource_id})")
        return ctypes.string_at(p, n)
    finally:
        _FreeLibrary(h)


def extract_driver(exe: str, dest: str) -> dict:
    data = driver_bytes(exe)
    sha = hashlib.sha256(data).hexdigest()
    if sha != DRIVER_SHA256_X64 or len(data) != DRIVER_SIZE_X64:
        raise ValueError(tr("同梱ドライバの SHA-256 が想定と異なります（{sha}）。同梱物が差し替えられた可能性があります", sha=sha))
    with open(L(dest), "xb") as f:
        f.write(data)
    return {"path": dest, "sha256": sha, "size": len(data)}


def parse_info(buf: bytes) -> dict:
    """WINPMEM_MEMORY_INFO (pack 2, x64: KPCR[64], Padding[0xfe], Run[20])."""
    if len(buf) < INFO_SIZE:
        raise ValueError(tr("メモリ情報が短すぎます（{n} bytes）", n=len(buf)))
    cr3, build, kbase = struct.unpack_from("<QQQ", buf, 0)
    n = struct.unpack_from("<q", buf, INFO_RUNS_OFFSET)[0]
    if not 0 < n <= MAX_RUNS:
        raise ValueError(tr("メモリ範囲の数が不正です（{n}）", n=n))
    runs = [struct.unpack_from("<QQ", buf, INFO_RUNS_OFFSET + 8 + 16 * i) for i in range(n)]
    return {"cr3": cr3, "nt_build": build & 0xFFFF, "nt_build_raw": build, "kernel_base": kbase,
            "runs": [(int(s), int(ln)) for s, ln in runs]}


def check_runs(runs: list[tuple[int, int]]) -> str | None:
    end = 0
    for s, ln in runs:
        if ln <= 0 or s % PAGE or ln % PAGE or s < end:
            return tr("メモリ範囲が不正です（Start 0x{s:X} Length 0x{ln:X}）", s=s, ln=ln)
        end = s + ln
    return None if runs else tr("メモリ範囲がありません")


def parse_resource_list(v: bytes) -> list[tuple[int, int]]:
    """CM_RESOURCE_LIST of HKLM\\HARDWARE\\RESOURCEMAP\\System Resources\\Physical Memory (x64: 20-byte entries)."""
    out = []
    lists = struct.unpack_from("<I", v, 0)[0]
    pos = 4
    for _ in range(lists):
        count = struct.unpack_from("<I", v, pos + 12)[0]
        pos += 16
        for _ in range(count):
            typ, _share, flags, start, ln = struct.unpack_from("<BBHQI", v, pos)
            pos += 20
            if typ == 3:
                out.append((start, ln))
            elif typ == 7:
                shift = 8 if flags & 0x200 else 16 if flags & 0x400 else 32 if flags & 0x800 else 0
                out.append((start, ln << shift))
    return sorted(out)


def registry_runs() -> list[tuple[int, int]] | None:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\RESOURCEMAP\System Resources\Physical Memory") as key:
            v, _ = winreg.QueryValueEx(key, ".Translated")
        return parse_resource_list(v)
    except (OSError, struct.error):
        return None


def kernel_image_path(path: str, final=None) -> str:
    """The driver path as the kernel sees it.  A SUBST or mapped drive exists only in the user's logon session, so the
    real path is used, in NT form (\\??\\C:\\..., no MAX_PATH limit)."""
    try:
        real = (final or k.final_path)(L(path))
    except OSError:
        return path
    if real.startswith("\\\\?\\UNC\\"):
        return path
    return "\\??\\" + real[4:] if real.startswith("\\\\?\\") else real


def device_exists() -> bool:
    return bool(k.query_dos_device(DEVICE_NAME))


class Driver:
    """Service registration and the \\\\.\\pmem device.  ``note`` receives each step that changes the system."""

    def __init__(self, note=None):
        self.h = None
        self.note = note or (lambda msg: None)

    def load(self, driver_path: str) -> None:
        scm.create_kernel_service(SERVICE_NAME, SERVICE_DISPLAY, driver_path)
        self.note(tr("サービス {name} を登録", name=SERVICE_NAME))
        try:
            scm.start_service(SERVICE_NAME)
        except OSError:
            self._delete()
            raise
        self.note(tr("サービス {name} を開始（ドライバを読み込み）", name=SERVICE_NAME))

    def open(self) -> None:
        h = k.CreateFileW(DEVICE_PATH, k.GENERIC_READ | GENERIC_WRITE, k.FILE_SHARE_READ | k.FILE_SHARE_WRITE,
                          None, k.OPEN_EXISTING, 0, None)
        if h == k.INVALID_HANDLE_VALUE or h is None:
            raise k.last_error(f"CreateFileW {DEVICE_PATH}")
        self.h = h

    def info(self) -> dict:
        return parse_info(k.ioctl(self.h, IOCTL_GET_INFO, out_size=4096, grow=False))

    def set_mode(self, mode: int) -> None:
        k.ioctl(self.h, IOCTL_SET_MODE, struct.pack("<I", mode), out_size=0, grow=False)

    def read(self, offset: int, buf, n: int) -> int:
        if not _SetFilePointerEx(self.h, offset, None, FILE_BEGIN):
            raise k.last_error(f"SetFilePointerEx 0x{offset:X}")
        got = wt.DWORD(0)
        if not k.ReadFile(self.h, buf, n, ctypes.byref(got), None):
            raise k.last_error(f"ReadFile 0x{offset:X}")
        return got.value

    def close(self) -> None:
        k.close(self.h)
        self.h = None

    def unload(self) -> None:
        self.close()
        try:
            scm.stop_service(SERVICE_NAME)
            self.note(tr("サービス {name} を停止（ドライバを解放）", name=SERVICE_NAME))
        finally:
            self._delete()

    def _delete(self) -> None:
        scm.delete_service(SERVICE_NAME)
        self.note(tr("サービス {name} の登録を削除", name=SERVICE_NAME))


def stale_service() -> bool | None:
    """True when a previous run left our service registered; None when the name is used by something else."""
    if not scm.service_exists(SERVICE_NAME):
        return False
    return True if (scm.service_display_name(SERVICE_NAME) or "") == SERVICE_DISPLAY else None


def remove_stale_service() -> None:
    try:
        scm.stop_service(SERVICE_NAME)
    except OSError:
        pass
    scm.delete_service(SERVICE_NAME)
