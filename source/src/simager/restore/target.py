"""復元先ディスクへの書き込み（S-Imager で物理ディスクを書き込み用に開くのはこのモジュールだけ）。"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
from ctypes import POINTER, byref

from ..winapi import kernel as k

GENERIC_WRITE = 0x40000000
FILE_FLAG_WRITE_THROUGH = 0x80000000
FSCTL_LOCK_VOLUME = 0x90018
FSCTL_DISMOUNT_VOLUME = 0x90020
IOCTL_DISK_UPDATE_PROPERTIES = 0x70140

WriteFile = k._fn(k.kernel32, "WriteFile", wt.BOOL,
                  [k.HANDLE, wt.LPCVOID, wt.DWORD, POINTER(wt.DWORD), POINTER(k.OVERLAPPED)])
FlushFileBuffers = k._fn(k.kernel32, "FlushFileBuffers", wt.BOOL, [k.HANDLE])


class _Pending:
    __slots__ = ("ov", "event", "n", "where")

    def __init__(self, offset: int, n: int, where: str):
        self.ov = k.OVERLAPPED()
        self.ov.Offset = offset & 0xFFFFFFFF
        self.ov.OffsetHigh = offset >> 32
        self.event = k.CreateEventW(None, True, False, None)
        if not self.event:
            raise k.last_error("CreateEventW")
        self.ov.hEvent = self.event
        self.n = n
        self.where = where


class DiskTarget:
    """\\\\.\\PhysicalDriveN を書き込み用に開く（OS のキャッシュなし・非同期 I/O で複数を同時に出す）。

    1 回ごとのライトスルー（FUA）は遅い装置があるため使わず、呼び出し側が flush（装置のキャッシュの確定）で順序を保証する。
    """

    def __init__(self, path: str, sector_size: int):
        self.path = path
        self.sector_size = sector_size
        self.handle = None

    def open(self) -> "DiskTarget":
        h = k.CreateFileW(self.path, k.GENERIC_READ | GENERIC_WRITE, k.FILE_SHARE_READ | k.FILE_SHARE_WRITE, None,
                          k.OPEN_EXISTING, k.FILE_FLAG_NO_BUFFERING | k.FILE_FLAG_OVERLAPPED, None)
        if h == k.INVALID_HANDLE_VALUE or h is None:
            raise k.last_error(f"CreateFileW(write) {self.path}")
        self.handle = h
        return self

    def _begin(self, fn, offset: int, buf, n: int, where: str) -> _Pending:
        p = _Pending(offset, n, f"{where} offset={offset}")
        if not fn(self.handle, buf.addr, n, None, byref(p.ov)):
            err = ctypes.get_last_error()
            if err != k.ERROR_IO_PENDING:
                k.close(p.event)
                raise k.WinError(err, p.where)
        return p

    def begin_write(self, offset: int, buf, n: int) -> _Pending:
        return self._begin(WriteFile, offset, buf, n, "WriteFile")

    def begin_read(self, offset: int, buf, n: int) -> _Pending:
        return self._begin(k.ReadFile, offset, buf, n, "ReadFile")

    def end(self, p: _Pending) -> None:
        got = wt.DWORD(0)
        try:
            if not k.GetOverlappedResult(self.handle, byref(p.ov), byref(got), True):
                raise k.last_error(p.where)
            if got.value != p.n:
                raise OSError(f"{p.where}: {got.value} / {p.n} bytes")
        finally:
            k.close(p.event)

    def write_at(self, offset: int, buf, n: int) -> None:
        self.end(self.begin_write(offset, buf, n))

    def read_at(self, offset: int, buf, n: int) -> None:
        self.end(self.begin_read(offset, buf, n))

    def flush(self) -> None:
        if not FlushFileBuffers(self.handle):
            raise k.last_error("FlushFileBuffers")

    def update_properties(self) -> None:
        k.ioctl(self.handle, IOCTL_DISK_UPDATE_PROPERTIES, out_size=0, grow=False)

    def close(self) -> None:
        k.close(self.handle)
        self.handle = None


class VolumeLocks:
    """復元先ディスク上のボリュームをロックしてマウント解除し、書き込みが終わるまでハンドルを保持する。"""

    def __init__(self):
        self.handles: list[int] = []
        self.locked: list[str] = []

    def lock(self, device_path: str) -> None:
        h = k.CreateFileW(device_path, k.GENERIC_READ | GENERIC_WRITE, k.FILE_SHARE_READ | k.FILE_SHARE_WRITE, None,
                          k.OPEN_EXISTING, 0, None)
        if h == k.INVALID_HANDLE_VALUE or h is None:
            raise k.last_error(f"CreateFileW(volume) {device_path}")
        try:
            k.ioctl(h, FSCTL_LOCK_VOLUME, out_size=0, grow=False)
            k.ioctl(h, FSCTL_DISMOUNT_VOLUME, out_size=0, grow=False)
        except OSError:
            k.close(h)
            raise
        self.handles.append(h)
        self.locked.append(device_path)

    def close(self) -> None:
        for h in self.handles:
            k.close(h)
        self.handles = []


def buffer(size: int) -> k.AlignedBuffer:
    return k.AlignedBuffer(size)


def copy_into(buf: k.AlignedBuffer, data, n_total: int) -> None:
    """data を buf の先頭へ写し、n_total まで（セクタ境界までの端数）をゼロで埋める。"""
    mv = buf.view()
    n = len(data)
    mv[:n] = data
    if n_total > n:
        ctypes.memset(buf.addr + n, 0, n_total - n)


def zero(buf: k.AlignedBuffer, n: int) -> None:
    ctypes.memset(buf.addr, 0, n)
