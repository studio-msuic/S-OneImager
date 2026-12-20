"""ctypes bindings for the Win32 calls used by S-Imager.

Source media are only ever opened through :func:`open_source_readonly`, which
hard-codes GENERIC_READ.  No function in this module requests write access to a
device.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
from ctypes import POINTER, byref, sizeof

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
mpr = ctypes.WinDLL("mpr", use_last_error=True)
netapi32 = ctypes.WinDLL("netapi32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)

HANDLE = wt.HANDLE
INVALID_HANDLE_VALUE = HANDLE(-1).value

GENERIC_READ = 0x80000000
FILE_READ_ATTRIBUTES = 0x0080
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
FILE_SHARE_DELETE = 0x4
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_FLAG_OVERLAPPED = 0x40000000
FILE_FLAG_NO_BUFFERING = 0x20000000
FILE_FLAG_SEQUENTIAL_SCAN = 0x08000000

ERROR_IO_PENDING = 997
ERROR_HANDLE_EOF = 38
ERROR_MORE_DATA = 234
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_NO_MORE_FILES = 18
ERROR_OPERATION_ABORTED = 995   # a pending overlapped read cancelled by CancelIoEx

INFINITE = 0xFFFFFFFF
WAIT_OBJECT_0 = 0x0
WAIT_TIMEOUT = 0x102
WAIT_FAILED = 0xFFFFFFFF

MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04

VOLUME_NAME_DOS = 0x0
VOLUME_NAME_GUID = 0x1
FILE_NAME_NORMALIZED = 0x0

DRIVE_UNKNOWN, DRIVE_NO_ROOT_DIR, DRIVE_REMOVABLE, DRIVE_FIXED, DRIVE_REMOTE, DRIVE_CDROM, DRIVE_RAMDISK = range(7)


class OVERLAPPED(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_size_t),
        ("InternalHigh", ctypes.c_size_t),
        ("Offset", wt.DWORD),
        ("OffsetHigh", wt.DWORD),
        ("hEvent", HANDLE),
    ]


class LARGE_INTEGER(ctypes.Structure):
    _fields_ = [("QuadPart", ctypes.c_longlong)]


def _fn(dll, name, restype, argtypes):
    f = getattr(dll, name)
    f.restype = restype
    f.argtypes = argtypes
    return f


CreateFileW = _fn(kernel32, "CreateFileW", HANDLE,
                  [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, HANDLE])
CloseHandle = _fn(kernel32, "CloseHandle", wt.BOOL, [HANDLE])
DeviceIoControl = _fn(kernel32, "DeviceIoControl", wt.BOOL,
                      [HANDLE, wt.DWORD, wt.LPVOID, wt.DWORD, wt.LPVOID, wt.DWORD,
                       POINTER(wt.DWORD), POINTER(OVERLAPPED)])
ReadFile = _fn(kernel32, "ReadFile", wt.BOOL,
               [HANDLE, wt.LPVOID, wt.DWORD, POINTER(wt.DWORD), POINTER(OVERLAPPED)])
GetOverlappedResult = _fn(kernel32, "GetOverlappedResult", wt.BOOL,
                          [HANDLE, POINTER(OVERLAPPED), POINTER(wt.DWORD), wt.BOOL])
CancelIoEx = _fn(kernel32, "CancelIoEx", wt.BOOL, [HANDLE, POINTER(OVERLAPPED)])
CreateEventW = _fn(kernel32, "CreateEventW", HANDLE, [wt.LPVOID, wt.BOOL, wt.BOOL, wt.LPCWSTR])
ResetEvent = _fn(kernel32, "ResetEvent", wt.BOOL, [HANDLE])
WaitForSingleObject = _fn(kernel32, "WaitForSingleObject", wt.DWORD, [HANDLE, wt.DWORD])
GetFileSizeEx = _fn(kernel32, "GetFileSizeEx", wt.BOOL, [HANDLE, POINTER(LARGE_INTEGER)])
VirtualAlloc = _fn(kernel32, "VirtualAlloc", wt.LPVOID, [wt.LPVOID, ctypes.c_size_t, wt.DWORD, wt.DWORD])
VirtualFree = _fn(kernel32, "VirtualFree", wt.BOOL, [wt.LPVOID, ctypes.c_size_t, wt.DWORD])
GetFinalPathNameByHandleW = _fn(kernel32, "GetFinalPathNameByHandleW", wt.DWORD,
                                [HANDLE, wt.LPWSTR, wt.DWORD, wt.DWORD])
GetVolumePathNameW = _fn(kernel32, "GetVolumePathNameW", wt.BOOL, [wt.LPCWSTR, wt.LPWSTR, wt.DWORD])
GetVolumeNameForVolumeMountPointW = _fn(kernel32, "GetVolumeNameForVolumeMountPointW", wt.BOOL,
                                        [wt.LPCWSTR, wt.LPWSTR, wt.DWORD])
GetVolumePathNamesForVolumeNameW = _fn(kernel32, "GetVolumePathNamesForVolumeNameW", wt.BOOL,
                                       [wt.LPCWSTR, wt.LPWSTR, wt.DWORD, POINTER(wt.DWORD)])
FindFirstVolumeW = _fn(kernel32, "FindFirstVolumeW", HANDLE, [wt.LPWSTR, wt.DWORD])
FindNextVolumeW = _fn(kernel32, "FindNextVolumeW", wt.BOOL, [HANDLE, wt.LPWSTR, wt.DWORD])
FindVolumeClose = _fn(kernel32, "FindVolumeClose", wt.BOOL, [HANDLE])
GetVolumeInformationW = _fn(kernel32, "GetVolumeInformationW", wt.BOOL,
                            [wt.LPCWSTR, wt.LPWSTR, wt.DWORD, POINTER(wt.DWORD), POINTER(wt.DWORD),
                             POINTER(wt.DWORD), wt.LPWSTR, wt.DWORD])
GetDriveTypeW = _fn(kernel32, "GetDriveTypeW", wt.UINT, [wt.LPCWSTR])
GetModuleFileNameW = _fn(kernel32, "GetModuleFileNameW", wt.DWORD, [wt.HMODULE, wt.LPWSTR, wt.DWORD])
GetCurrentProcess = _fn(kernel32, "GetCurrentProcess", HANDLE, [])
GetDiskFreeSpaceExW = _fn(kernel32, "GetDiskFreeSpaceExW", wt.BOOL,
                          [wt.LPCWSTR, POINTER(ctypes.c_ulonglong), POINTER(ctypes.c_ulonglong),
                           POINTER(ctypes.c_ulonglong)])
GetTempPathW = _fn(kernel32, "GetTempPathW", wt.DWORD, [wt.DWORD, wt.LPWSTR])
GetWindowsDirectoryW = _fn(kernel32, "GetWindowsDirectoryW", wt.UINT, [wt.LPWSTR, wt.UINT])
GetSystemDirectoryW = _fn(kernel32, "GetSystemDirectoryW", wt.UINT, [wt.LPWSTR, wt.UINT])
QueryDosDeviceW = _fn(kernel32, "QueryDosDeviceW", wt.DWORD, [wt.LPCWSTR, wt.LPWSTR, wt.DWORD])
GetLogicalDrives = _fn(kernel32, "GetLogicalDrives", wt.DWORD, [])
EnumProcessModules = _fn(psapi, "EnumProcessModules", wt.BOOL,
                         [HANDLE, POINTER(wt.HMODULE), wt.DWORD, POINTER(wt.DWORD)])
GetModuleFileNameExW = _fn(psapi, "GetModuleFileNameExW", wt.DWORD, [HANDLE, wt.HMODULE, wt.LPWSTR, wt.DWORD])
WNetGetUniversalNameW = _fn(mpr, "WNetGetUniversalNameW", wt.DWORD,
                            [wt.LPCWSTR, wt.DWORD, wt.LPVOID, POINTER(wt.DWORD)])
WNetGetConnectionW = _fn(mpr, "WNetGetConnectionW", wt.DWORD, [wt.LPCWSTR, wt.LPWSTR, POINTER(wt.DWORD)])
NetShareGetInfo = _fn(netapi32, "NetShareGetInfo", wt.DWORD,
                      [wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, POINTER(wt.LPVOID)])
NetApiBufferFree = _fn(netapi32, "NetApiBufferFree", wt.DWORD, [wt.LPVOID])


class WinError(OSError):
    def __init__(self, code: int, where: str):
        super().__init__(code, f"{where}: {ctypes.FormatError(code).strip()} (Win32 {code})")
        self.winerror = code
        self.where = where


def last_error(where: str) -> WinError:
    return WinError(ctypes.get_last_error(), where)


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def open_query_handle(path: str) -> int:
    """Open a device/volume for IOCTL queries only (no data access)."""
    h = CreateFileW(path, 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, None,
                    OPEN_EXISTING, 0, None)
    if h == INVALID_HANDLE_VALUE or h is None:
        raise last_error(f"CreateFileW(query) {path}")
    return h


def open_source_readonly(path: str, overlapped: bool = True, no_buffering: bool = False) -> int:
    """Open an acquisition source.  Access is fixed to GENERIC_READ."""
    flags = FILE_FLAG_OVERLAPPED if overlapped else 0
    if no_buffering:
        flags |= FILE_FLAG_NO_BUFFERING
    else:
        flags |= FILE_FLAG_SEQUENTIAL_SCAN
    h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, flags, None)
    if h == INVALID_HANDLE_VALUE or h is None:
        raise last_error(f"CreateFileW(read) {path}")
    return h


def open_read_share_all(path: str) -> int:
    """Open a file for sequential reading without blocking other processes from deleting or renaming it."""
    h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, None, OPEN_EXISTING,
                    FILE_FLAG_SEQUENTIAL_SCAN, None)
    if h == INVALID_HANDLE_VALUE or h is None:
        raise last_error(f"CreateFileW(read) {path}")
    return h


def open_read_deny_write(path: str) -> int:
    """Open a file for reading while no other handle may write, rename or delete it (share READ only)."""
    h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, None, OPEN_EXISTING, 0, None)
    if h == INVALID_HANDLE_VALUE or h is None:
        raise last_error(f"CreateFileW(read, deny write) {path}")
    return h


def open_path_attributes(path: str) -> int:
    """Open a file or directory (following reparse points) for metadata queries only."""
    h = CreateFileW(path, FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                    None, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, None)
    if h == INVALID_HANDLE_VALUE or h is None:
        raise last_error(f"CreateFileW(attr) {path}")
    return h


def close(h: int | None) -> None:
    if h and h != INVALID_HANDLE_VALUE:
        CloseHandle(h)


def ioctl(h: int, code: int, in_buf: bytes | ctypes.Array | None = None, out_size: int = 4096,
          grow: bool = True, max_size: int = 1 << 22) -> bytes:
    in_ptr, in_len = None, 0
    if in_buf is not None:
        if isinstance(in_buf, bytes):
            in_c = ctypes.create_string_buffer(in_buf, len(in_buf))
        else:
            in_c = in_buf
        in_ptr, in_len = ctypes.cast(in_c, wt.LPVOID), sizeof(in_c)
    size = out_size
    while True:
        out = ctypes.create_string_buffer(size)
        ret = wt.DWORD(0)
        ok = DeviceIoControl(h, code, in_ptr, in_len, out, size, byref(ret), None)
        if ok:
            return out.raw[: ret.value]
        err = ctypes.get_last_error()
        if grow and err in (ERROR_INSUFFICIENT_BUFFER, ERROR_MORE_DATA) and size < max_size:
            size *= 4
            continue
        raise WinError(err, f"DeviceIoControl(0x{code:X})")


def final_path(path: str, flags: int = VOLUME_NAME_DOS) -> str:
    h = open_path_attributes(path)
    try:
        buf = ctypes.create_unicode_buffer(32768)
        n = GetFinalPathNameByHandleW(h, buf, 32768, flags | FILE_NAME_NORMALIZED)
        if n == 0:
            raise last_error(f"GetFinalPathNameByHandleW {path}")
        return buf.value
    finally:
        close(h)


def volume_path_name(path: str) -> str:
    buf = ctypes.create_unicode_buffer(32768)
    if not GetVolumePathNameW(path, buf, 32768):
        raise last_error(f"GetVolumePathNameW {path}")
    return buf.value


def volume_guid_for_mount_point(mount: str) -> str:
    if not mount.endswith("\\"):
        mount += "\\"
    buf = ctypes.create_unicode_buffer(1024)
    if not GetVolumeNameForVolumeMountPointW(mount, buf, 1024):
        raise last_error(f"GetVolumeNameForVolumeMountPointW {mount}")
    return buf.value


def volume_mount_points(volume_guid: str) -> list[str]:
    size = wt.DWORD(1024)
    while True:
        buf = ctypes.create_unicode_buffer(size.value)
        if GetVolumePathNamesForVolumeNameW(volume_guid, buf, size.value, byref(size)):
            raw = ctypes.wstring_at(ctypes.addressof(buf), size.value)
            return [p for p in raw.split("\0") if p]
        if ctypes.get_last_error() != ERROR_MORE_DATA:
            return []


def list_volume_guids() -> list[str]:
    buf = ctypes.create_unicode_buffer(1024)
    h = FindFirstVolumeW(buf, 1024)
    if h == INVALID_HANDLE_VALUE:
        raise last_error("FindFirstVolumeW")
    out = [buf.value]
    try:
        while FindNextVolumeW(h, buf, 1024):
            out.append(buf.value)
    finally:
        FindVolumeClose(h)
    return out


def volume_information(root: str) -> dict:
    name = ctypes.create_unicode_buffer(261)
    fs = ctypes.create_unicode_buffer(261)
    serial, maxlen, flags = wt.DWORD(), wt.DWORD(), wt.DWORD()
    if not GetVolumeInformationW(root, name, 261, byref(serial), byref(maxlen), byref(flags), fs, 261):
        raise last_error(f"GetVolumeInformationW {root}")
    return {"label": name.value, "filesystem": fs.value, "fs_serial": f"{serial.value:08X}",
            "fs_flags": flags.value}


def drive_type(root: str) -> int:
    return GetDriveTypeW(root)


def disk_free(path: str) -> tuple[int, int] | None:
    free, total, tfree = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
    if not GetDiskFreeSpaceExW(path, byref(free), byref(total), byref(tfree)):
        return None
    return free.value, total.value


def module_paths() -> list[str]:
    """Full paths of every module (EXE, DLL, .pyd) loaded in this process."""
    proc = GetCurrentProcess()
    needed = wt.DWORD(0)
    arr = (wt.HMODULE * 4096)()
    if not EnumProcessModules(proc, arr, sizeof(arr), byref(needed)):
        raise last_error("EnumProcessModules")
    count = min(needed.value // sizeof(wt.HMODULE), 4096)
    buf = ctypes.create_unicode_buffer(32768)
    out = []
    for i in range(count):
        n = GetModuleFileNameExW(proc, arr[i], buf, 32768)
        if n:
            out.append(buf.value)
    return out


def main_module_path() -> str:
    buf = ctypes.create_unicode_buffer(32768)
    n = GetModuleFileNameW(None, buf, 32768)
    if n == 0:
        raise last_error("GetModuleFileNameW")
    return buf.value


def temp_path() -> str:
    buf = ctypes.create_unicode_buffer(32768)
    GetTempPathW(32768, buf)
    return buf.value


def windows_directory() -> str:
    buf = ctypes.create_unicode_buffer(32768)
    GetWindowsDirectoryW(buf, 32768)
    return buf.value


def system_directory() -> str:
    buf = ctypes.create_unicode_buffer(32768)
    GetSystemDirectoryW(buf, 32768)
    return buf.value


def query_dos_device(name: str) -> list[str]:
    buf = ctypes.create_unicode_buffer(65536)
    n = QueryDosDeviceW(name, buf, 65536)
    if n == 0:
        return []
    raw = ctypes.wstring_at(ctypes.addressof(buf), n)
    return [p for p in raw.split("\0") if p]


UNIVERSAL_NAME_INFO_LEVEL = 1


def unc_for_mapped_path(path: str) -> str | None:
    size = wt.DWORD(4096)
    buf = ctypes.create_string_buffer(size.value)
    rc = WNetGetUniversalNameW(path, UNIVERSAL_NAME_INFO_LEVEL, buf, byref(size))
    if rc == ERROR_MORE_DATA:
        buf = ctypes.create_string_buffer(size.value)
        rc = WNetGetUniversalNameW(path, UNIVERSAL_NAME_INFO_LEVEL, buf, byref(size))
    if rc != 0:
        return None
    ptr = ctypes.cast(buf, POINTER(wt.LPWSTR))[0]
    return ptr


def mapped_drive_remote(letter: str) -> str | None:
    size = wt.DWORD(4096)
    buf = ctypes.create_unicode_buffer(size.value)
    rc = WNetGetConnectionW(letter.rstrip("\\"), buf, byref(size))
    return buf.value if rc == 0 else None


class SHARE_INFO_2(ctypes.Structure):
    _fields_ = [("netname", wt.LPWSTR), ("type", wt.DWORD), ("remark", wt.LPWSTR),
                ("permissions", wt.DWORD), ("max_uses", wt.DWORD), ("current_uses", wt.DWORD),
                ("path", wt.LPWSTR), ("passwd", wt.LPWSTR)]


def local_share_path(share: str) -> tuple[str | None, int]:
    """Resolve a share on *this* computer to its local path. Returns (path, win32 rc)."""
    ptr = wt.LPVOID()
    rc = NetShareGetInfo(None, share, 2, byref(ptr))
    if rc != 0:
        return None, rc
    try:
        info = ctypes.cast(ptr, POINTER(SHARE_INFO_2)).contents
        return info.path, 0
    finally:
        NetApiBufferFree(ptr)


class AlignedBuffer:
    """Page-aligned buffer from VirtualAlloc (satisfies sector alignment for unbuffered I/O)."""

    def __init__(self, size: int):
        self.size = size
        self.addr = VirtualAlloc(None, size, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE)
        if not self.addr:
            raise last_error("VirtualAlloc")
        self.cbuf = (ctypes.c_char * size).from_address(self.addr)

    def view(self, n: int | None = None) -> memoryview:
        mv = memoryview(self.cbuf).cast("B")
        return mv if n is None else mv[:n]

    def free(self) -> None:
        if self.addr:
            VirtualFree(self.addr, 0, MEM_RELEASE)
            self.addr = None

    def __del__(self):
        try:
            self.free()
        except Exception:
            pass


def normpath(p: str | os.PathLike) -> str:
    return os.path.normpath(os.path.abspath(os.fspath(p)))
