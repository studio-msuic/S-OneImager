"""Host volumes of a volume that lives on a virtual disk (VHD/VHDX) file."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

GET_STORAGE_DEPENDENCY_FLAG_HOST_VOLUMES = 0x1
GET_STORAGE_DEPENDENCY_FLAG_DISK_HANDLE = 0x2
STORAGE_DEPENDENCY_INFO_VERSION_2 = 2
ERROR_INSUFFICIENT_BUFFER = 122
NOT_VIRTUAL = {1, 50, 0xC03A0015}


class _Guid(ctypes.Structure):
    _fields_ = [("d1", wt.DWORD), ("d2", wt.WORD), ("d3", wt.WORD), ("d4", ctypes.c_ubyte * 8)]


class _Entry2(ctypes.Structure):
    _fields_ = [("DependencyTypeFlags", wt.ULONG), ("ProviderSpecificFlags", wt.ULONG),
                ("DeviceId", wt.ULONG), ("VendorId", _Guid), ("AncestorLevel", wt.ULONG),
                ("DependencyDeviceName", wt.LPWSTR), ("HostVolumeName", wt.LPWSTR),
                ("DependentVolumeName", wt.LPWSTR), ("DependentVolumeRelativePath", wt.LPWSTR)]


class _Head(ctypes.Structure):
    _fields_ = [("Version", ctypes.c_int), ("NumberEntries", wt.ULONG)]


def host_volumes(handle: int, disk: bool = False) -> list[dict]:
    """[] when the volume (or disk) is not a virtual disk; raises OSError when it cannot be determined."""
    flags = GET_STORAGE_DEPENDENCY_FLAG_HOST_VOLUMES | (GET_STORAGE_DEPENDENCY_FLAG_DISK_HANDLE if disk else 0)
    fn = ctypes.WinDLL("virtdisk", use_last_error=True).GetStorageDependencyInformation
    fn.argtypes = [wt.HANDLE, ctypes.c_int, wt.ULONG, ctypes.c_void_p, ctypes.POINTER(wt.ULONG)]
    fn.restype = wt.DWORD
    off = ctypes.sizeof(_Head) + (-ctypes.sizeof(_Head)) % ctypes.alignment(_Entry2)
    size = off + 4 * ctypes.sizeof(_Entry2) + 4096
    for _ in range(4):
        buf = ctypes.create_string_buffer(size)
        head = _Head.from_buffer(buf)
        head.Version = STORAGE_DEPENDENCY_INFO_VERSION_2
        used = wt.ULONG(0)
        rc = fn(handle, flags, size, buf, ctypes.byref(used))
        if rc == ERROR_INSUFFICIENT_BUFFER and used.value > size:
            size = used.value
            continue
        if rc in NOT_VIRTUAL:
            return []
        if rc:
            raise OSError(rc, f"GetStorageDependencyInformation: {ctypes.FormatError(rc).strip()} ({rc:#x})")
        entries = (_Entry2 * head.NumberEntries).from_buffer(buf, off)
        return [{"host_volume": e.HostVolumeName or "", "path": e.DependentVolumeRelativePath or "",
                 "level": e.AncestorLevel} for e in entries]
    raise OSError(ERROR_INSUFFICIENT_BUFFER, "GetStorageDependencyInformation: buffer")
