"""D2D のコピー元: 物理ディスクを読み取り専用で開き、ImageInput と同じ形で読む。"""
from __future__ import annotations

import ctypes.wintypes as wt
from ctypes import byref

from ..convert.inputs import ImageInput
from ..i18n import tr
from ..winapi import kernel as k

CHUNK = 4 << 20


class DiskInput(ImageInput):
    format_name = "PhysicalDrive"

    def __init__(self, disk):
        super().__init__()
        self.disk = disk
        self.path = disk.path
        self.size = disk.size or 0
        self.sector_size = disk.logical_sector_size or 512
        self.metadata = {"model": disk.model, "serial_number": disk.serial}
        self.handle = k.open_source_readonly(self.path, overlapped=False, no_buffering=True)
        self.buf = k.AlignedBuffer(CHUNK)

    def describe(self) -> dict:
        d = super().describe()
        d.update({"path": self.path, "model": self.disk.model, "serial": self.disk.serial, "bus": self.disk.bus_type})
        return d

    def read(self, offset: int, length: int) -> bytes:
        self._check_range(offset, length)
        out = bytearray()
        ss = self.sector_size
        while length > 0:
            n = min(CHUNK, length)
            want = -(-n // ss) * ss
            got = wt.DWORD(0)
            ov = k.OVERLAPPED()
            ov.Offset = offset & 0xFFFFFFFF
            ov.OffsetHigh = offset >> 32
            if not k.ReadFile(self.handle, self.buf.addr, want, byref(got), byref(ov)):
                e = k.last_error(f"ReadFile {self.path} offset={offset}")
                raise OSError(e.errno, tr("コピー元ディスクを読めません（不良セクタの可能性。先にレスキュー保全でイメージにしてから復元してください）: {e}",
                                          e=e))
            if got.value < n:
                raise OSError(tr("コピー元ディスクから {n} バイトを読めませんでした (offset={off})", n=n, off=offset))
            out += self.buf.view(n)
            offset += n
            length -= n
        return bytes(out)

    def close(self) -> None:
        k.close(self.handle)
        self.handle = None
        self.buf.free()
