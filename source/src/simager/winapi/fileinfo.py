"""Per-file metadata for logical acquisition (read-only).

Every handle is opened without write access.  FILE_FLAG_OPEN_REPARSE_POINT keeps
links and junctions from being followed, and FILE_FLAG_BACKUP_SEMANTICS lets an
administrator with SeBackupPrivilege read files regardless of their ACL.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import datetime
import os
import threading
from ctypes import POINTER, byref, sizeof

from ..i18n import tr
from . import kernel as k

advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_fn = k._fn

READ_CONTROL = 0x00020000
ACCESS_SYSTEM_SECURITY = 0x01000000
FILE_READ_DATA = 0x0001
FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
FILE_ATTRIBUTE_DIRECTORY = 0x10
IO_REPARSE_TAG_NAME_SURROGATE = 0x20000000


def is_link(path: str) -> bool:
    """The path itself is a symbolic link or junction / mount point (a name surrogate), checked without following it.
    Other reparse points (cloud files, WOF, dedup) are not links."""
    try:
        st = os.stat(long_path(path), follow_symlinks=False)
    except (OSError, ValueError):
        return False
    return bool(getattr(st, "st_reparse_tag", 0) & IO_REPARSE_TAG_NAME_SURROGATE)
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
FILE_ATTRIBUTE_SPARSE_FILE = 0x200
FILE_ATTRIBUTE_ENCRYPTED = 0x4000
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
NOT_CONTENT_SAFE = FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS

ATTRIBUTE_NAMES = [(0x1, "READONLY"), (0x2, "HIDDEN"), (0x4, "SYSTEM"), (0x10, "DIRECTORY"), (0x20, "ARCHIVE"),
                   (0x40, "DEVICE"), (0x80, "NORMAL"), (0x100, "TEMPORARY"), (0x200, "SPARSE_FILE"),
                   (0x400, "REPARSE_POINT"), (0x800, "COMPRESSED"), (0x1000, "OFFLINE"),
                   (0x2000, "NOT_CONTENT_INDEXED"), (0x4000, "ENCRYPTED"), (0x8000, "INTEGRITY_STREAM"),
                   (0x20000, "NO_SCRUB_DATA"), (0x40000, "RECALL_ON_OPEN"), (0x80000, "PINNED"),
                   (0x100000, "UNPINNED"), (0x400000, "RECALL_ON_DATA_ACCESS")]

REPARSE_TAGS = {0xA0000003: tr("MOUNT_POINT(ジャンクション)"), 0xA000000C: tr("SYMLINK(シンボリックリンク)"),
                0x80000017: tr("WOF(圧縮)"), 0x8000001B: "APPEXECLINK", 0x80000023: "AF_UNIX",
                0x9000001A: "CLOUD", 0x9000101A: "CLOUD_1", 0x9000201A: "CLOUD_2", 0x9000301A: "CLOUD_3",
                0x80000013: "DEDUP", 0x8000000A: "DFS", 0x80000012: "DFSR", 0xC0000014: "APPXSTRM",
                0x80000020: "LX_SYMLINK", 0xA0000019: "GLOBAL_REPARSE", 0x9000001C: "PROJFS"}

FileBasicInfo, FileStandardInfo, FileAttributeTagInfo, FileIdInfo = 0, 1, 9, 18
FSCTL_GET_REPARSE_POINT = 0x000900A8
SE_FILE_OBJECT = 1
OWNER_SECURITY_INFORMATION, GROUP_SECURITY_INFORMATION = 0x1, 0x2
DACL_SECURITY_INFORMATION, SACL_SECURITY_INFORMATION = 0x4, 0x8
SDDL_REVISION_1 = 1


class FILE_BASIC_INFO(ctypes.Structure):
    _fields_ = [("CreationTime", ctypes.c_longlong), ("LastAccessTime", ctypes.c_longlong),
                ("LastWriteTime", ctypes.c_longlong), ("ChangeTime", ctypes.c_longlong),
                ("FileAttributes", wt.DWORD)]


class FILE_STANDARD_INFO(ctypes.Structure):
    _fields_ = [("AllocationSize", ctypes.c_longlong), ("EndOfFile", ctypes.c_longlong),
                ("NumberOfLinks", wt.DWORD), ("DeletePending", ctypes.c_ubyte), ("Directory", ctypes.c_ubyte)]


class FILE_ATTRIBUTE_TAG_INFO(ctypes.Structure):
    _fields_ = [("FileAttributes", wt.DWORD), ("ReparseTag", wt.DWORD)]


class FILE_ID_INFO(ctypes.Structure):
    _fields_ = [("VolumeSerialNumber", ctypes.c_ulonglong), ("FileId", ctypes.c_ubyte * 16)]


class WIN32_FIND_STREAM_DATA(ctypes.Structure):
    _fields_ = [("StreamSize", ctypes.c_longlong), ("cStreamName", ctypes.c_wchar * 296)]


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wt.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wt.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]


GetFileInformationByHandleEx = _fn(k.kernel32, "GetFileInformationByHandleEx", wt.BOOL,
                                   [wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD])
FindFirstStreamW = _fn(k.kernel32, "FindFirstStreamW", wt.HANDLE, [wt.LPCWSTR, ctypes.c_int, wt.LPVOID, wt.DWORD])
FindNextStreamW = _fn(k.kernel32, "FindNextStreamW", wt.BOOL, [wt.HANDLE, wt.LPVOID])
FindClose = _fn(k.kernel32, "FindClose", wt.BOOL, [wt.HANDLE])
LocalFree = _fn(k.kernel32, "LocalFree", wt.HLOCAL, [wt.HLOCAL])
GetSecurityInfo = _fn(advapi32, "GetSecurityInfo", wt.DWORD,
                      [wt.HANDLE, ctypes.c_int, wt.DWORD, POINTER(wt.LPVOID), POINTER(wt.LPVOID),
                       POINTER(wt.LPVOID), POINTER(wt.LPVOID), POINTER(wt.LPVOID)])
ConvertSDToSDDL = _fn(advapi32, "ConvertSecurityDescriptorToStringSecurityDescriptorW", wt.BOOL,
                      [wt.LPVOID, wt.DWORD, wt.DWORD, POINTER(wt.LPWSTR), POINTER(wt.ULONG)])
ConvertSidToStringSidW = _fn(advapi32, "ConvertSidToStringSidW", wt.BOOL, [wt.LPVOID, POINTER(wt.LPWSTR)])
LookupAccountSidW = _fn(advapi32, "LookupAccountSidW", wt.BOOL,
                        [wt.LPCWSTR, wt.LPVOID, wt.LPWSTR, POINTER(wt.DWORD), wt.LPWSTR, POINTER(wt.DWORD),
                         POINTER(wt.DWORD)])
OpenProcessToken = _fn(advapi32, "OpenProcessToken", wt.BOOL, [wt.HANDLE, wt.DWORD, POINTER(wt.HANDLE)])
LookupPrivilegeValueW = _fn(advapi32, "LookupPrivilegeValueW", wt.BOOL, [wt.LPCWSTR, wt.LPCWSTR, POINTER(LUID)])
AdjustTokenPrivileges = _fn(advapi32, "AdjustTokenPrivileges", wt.BOOL,
                            [wt.HANDLE, wt.BOOL, POINTER(TOKEN_PRIVILEGES), wt.DWORD, wt.LPVOID, wt.LPVOID])

EPOCH_DIFF = 116444736000000000


def long_path(p: str) -> str:
    """Win32 extended path (\\\\?\\) so paths over 260 characters work."""
    p = os.path.abspath(p)
    if p.startswith("\\\\?\\"):
        return p
    if p.startswith("\\\\"):
        return "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + p


def display_path(p: str) -> str:
    if p.startswith("\\\\?\\UNC\\"):
        return "\\\\" + p[8:]
    if p.startswith("\\\\?\\"):
        return p[4:]
    return p


def file_state(files) -> dict:
    """Volume, file ID, size and modification time of each existing file (missing files are left out)."""
    out = {}
    for f in files:
        try:
            st = os.stat(long_path(f))
        except FileNotFoundError:
            continue
        out[f] = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    return out


class HoldFiles:
    """Keep files open so that no process can write, rename or delete them until ``close``.

    Readers that only ask for read access can still open the files.  Opening fails when
    another process already has one of them open for writing.
    """

    def __init__(self, files):
        self.files = list(files)
        self.handles: list[int] = []

    def open(self) -> "HoldFiles":
        try:
            for f in self.files:
                self.handles.append(k.open_read_deny_write(long_path(f)))
        except BaseException:
            self.close()
            raise
        return self

    def close(self) -> None:
        for h in self.handles:
            k.close(h)
        self.handles = []

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()


def filetime_iso(ft: int | None) -> str | None:
    """FILETIME (100 ns since 1601, UTC) as ISO 8601 with 7 fractional digits."""
    if not ft or ft <= 0:
        return None
    unix100 = ft - EPOCH_DIFF
    secs, frac = divmod(unix100, 10_000_000)
    try:
        d = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(seconds=secs)
    except OverflowError:
        return None
    return d.strftime("%Y-%m-%dT%H:%M:%S") + f".{frac:07d}Z"


def attribute_names(attrs: int) -> list[str]:
    return [n for bit, n in ATTRIBUTE_NAMES if attrs & bit]


_priv_lock = threading.Lock()
_privileges: dict[str, bool] = {}


def enable_privilege(name: str) -> bool:
    """Enable a privilege in this process's own token (no system setting is changed)."""
    with _priv_lock:
        if name in _privileges:
            return _privileges[name]
        ok = False
        tok = wt.HANDLE()
        if OpenProcessToken(k.GetCurrentProcess(), 0x0020 | 0x0008, byref(tok)):
            luid = LUID()
            if LookupPrivilegeValueW(None, name, byref(luid)):
                tp = TOKEN_PRIVILEGES(1, (LUID_AND_ATTRIBUTES * 1)(LUID_AND_ATTRIBUTES(luid, 0x2)))
                ok = bool(AdjustTokenPrivileges(tok, False, byref(tp), 0, None, None)) and ctypes.get_last_error() == 0
            k.close(tok.value)
        _privileges[name] = ok
        return ok


def open_object(path: str, want_data: bool, want_sacl: bool = False) -> int:
    """Open a file or directory read-only without following reparse points."""
    access = k.FILE_READ_ATTRIBUTES | READ_CONTROL | (FILE_READ_DATA if want_data else 0)
    if want_sacl:
        access |= ACCESS_SYSTEM_SECURITY
    flags = k.FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT | k.FILE_FLAG_SEQUENTIAL_SCAN
    h = k.CreateFileW(long_path(path), access, k.FILE_SHARE_READ | k.FILE_SHARE_WRITE | k.FILE_SHARE_DELETE,
                      None, k.OPEN_EXISTING, flags, None)
    if h == k.INVALID_HANDLE_VALUE or h is None:
        raise k.last_error("CreateFileW")
    return h


def _info(h: int, cls: int, struct):
    s = struct()
    if not GetFileInformationByHandleEx(h, cls, byref(s), sizeof(s)):
        raise k.last_error("GetFileInformationByHandleEx")
    return s


def basic(h: int) -> dict:
    b = _info(h, FileBasicInfo, FILE_BASIC_INFO)
    return {"created_ft": b.CreationTime, "modified_ft": b.LastWriteTime, "accessed_ft": b.LastAccessTime,
            "changed_ft": b.ChangeTime, "attributes": b.FileAttributes}


def handle_metadata(h: int) -> dict:
    out = basic(h)
    st = _info(h, FileStandardInfo, FILE_STANDARD_INFO)
    out.update(size=st.EndOfFile, allocation_size=st.AllocationSize, links=st.NumberOfLinks)
    try:
        tag = _info(h, FileAttributeTagInfo, FILE_ATTRIBUTE_TAG_INFO)
        out["reparse_tag"] = tag.ReparseTag if out["attributes"] & FILE_ATTRIBUTE_REPARSE_POINT else 0
    except OSError:
        out["reparse_tag"] = None
    try:
        fid = _info(h, FileIdInfo, FILE_ID_INFO)
        out["file_id"] = f"{fid.VolumeSerialNumber:016X}:{bytes(fid.FileId)[::-1].hex().upper()}"
    except OSError as e:
        out["file_id"] = None
        out.setdefault("unavailable", {})["file_id"] = str(e)
    return out


def reparse_target(h: int) -> dict:
    """Reparse data of a link/junction: tag and the substitute/print names when present."""
    try:
        buf = k.ioctl(h, FSCTL_GET_REPARSE_POINT, None, 16 * 1024)
    except OSError as e:
        return {"error": str(e)}
    tag = int.from_bytes(buf[0:4], "little")
    out = {"tag": f"0x{tag:08X}", "tag_name": REPARSE_TAGS.get(tag, tr("不明"))}
    try:
        if tag in (0xA0000003, 0xA000000C):
            base = 8 + (12 if tag == 0xA000000C else 8)
            so, sl, po, pl = (int.from_bytes(buf[8 + i * 2:10 + i * 2], "little") for i in range(4))
            out["substitute_name"] = bytes(buf[base + so:base + so + sl]).decode("utf-16-le")
            out["print_name"] = bytes(buf[base + po:base + po + pl]).decode("utf-16-le")
            if tag == 0xA000000C:
                out["relative"] = bool(int.from_bytes(buf[16:20], "little") & 1)
    except Exception as e:
        out["parse_error"] = str(e)
    return out


_account_cache: dict[str, str] = {}
_account_lock = threading.Lock()


def _sid_string(psid) -> str | None:
    s = wt.LPWSTR()
    if not ConvertSidToStringSidW(psid, byref(s)):
        return None
    try:
        return s.value
    finally:
        LocalFree(ctypes.cast(s, wt.HLOCAL))


def _account(psid, sid: str) -> str | None:
    with _account_lock:
        if sid in _account_cache:
            return _account_cache[sid]
    name, dom = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
    nl, dl, use = wt.DWORD(256), wt.DWORD(256), wt.DWORD()
    val = None
    if LookupAccountSidW(None, psid, name, byref(nl), dom, byref(dl), byref(use)):
        val = f"{dom.value}\\{name.value}" if dom.value else name.value
    with _account_lock:
        _account_cache[sid] = val
    return val


def security(h: int, want_sacl: bool) -> dict:
    """Owner, group and the security descriptor as SDDL.  Failures are reported, never hidden."""
    flags = OWNER_SECURITY_INFORMATION | GROUP_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION
    if want_sacl:
        flags |= SACL_SECURITY_INFORMATION
    owner, group, sd = wt.LPVOID(), wt.LPVOID(), wt.LPVOID()
    rc = GetSecurityInfo(h, SE_FILE_OBJECT, flags, byref(owner), byref(group), None, None, byref(sd))
    if rc != 0:
        err = str(k.WinError(rc, "GetSecurityInfo"))
        return {"owner": None, "owner_sid": None, "group_sid": None, "sddl": None, "sacl": False,
                "error": err}
    try:
        out = {"sacl": want_sacl}
        sid = _sid_string(owner) if owner.value else None
        out["owner_sid"] = sid
        out["owner"] = _account(owner, sid) if sid else None
        out["group_sid"] = _sid_string(group) if group.value else None
        s, n = wt.LPWSTR(), wt.ULONG()
        if ConvertSDToSDDL(sd, SDDL_REVISION_1, flags, byref(s), byref(n)):
            out["sddl"] = s.value
            LocalFree(ctypes.cast(s, wt.HLOCAL))
        else:
            out["sddl"] = None
            out["error"] = str(k.last_error("ConvertSecurityDescriptorToStringSecurityDescriptorW"))
        if sid and out["owner"] is None:
            out["owner_note"] = tr("SID をアカウント名に変換できません（別 PC・削除済みアカウント等）")
        return out
    finally:
        LocalFree(ctypes.cast(sd, wt.HLOCAL))


def streams(path: str) -> tuple[list[tuple[str, int]], str | None]:
    """Named data streams (ADS) as (name, size); the unnamed main stream is excluded."""
    data = WIN32_FIND_STREAM_DATA()
    h = FindFirstStreamW(long_path(path), 0, byref(data), 0)
    if h == k.INVALID_HANDLE_VALUE or h is None:
        err = ctypes.get_last_error()
        if err in (38, 18):          # no streams (directories without ADS)
            return [], None
        return [], str(k.WinError(err, "FindFirstStreamW"))
    out = []
    try:
        while True:
            name = data.cStreamName
            if name != "::$DATA":
                if name.endswith(":$DATA"):
                    name = name[1:-6]
                out.append((name, data.StreamSize))
            if not FindNextStreamW(h, byref(data)):
                err = ctypes.get_last_error()
                if err != 38:
                    return out, str(k.WinError(err, "FindNextStreamW"))
                break
    finally:
        FindClose(h)
    return out, None


def open_stream(path: str, stream: str) -> int:
    h = k.CreateFileW(long_path(path) + ":" + stream + ":$DATA", k.GENERIC_READ,
                      k.FILE_SHARE_READ | k.FILE_SHARE_WRITE | k.FILE_SHARE_DELETE, None, k.OPEN_EXISTING,
                      k.FILE_FLAG_BACKUP_SEMANTICS | k.FILE_FLAG_SEQUENTIAL_SCAN, None)
    if h == k.INVALID_HANDLE_VALUE or h is None:
        raise k.last_error("CreateFileW(ADS)")
    return h


def read_into(h: int, buf, n: int) -> int:
    got = wt.DWORD()
    if not k.ReadFile(h, buf, n, byref(got), None):
        raise k.last_error("ReadFile")
    return got.value

