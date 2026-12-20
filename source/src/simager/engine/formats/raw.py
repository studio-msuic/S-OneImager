"""RAW (dd) output: byte-for-byte copy in source order, optional segmenting (.001, .002, ...)."""
from __future__ import annotations

import os

from ...i18n import tr
from .base import ImageWriter, OutputSet, write_all


def raw_segment_name(base: str, index: int, segmented: bool) -> str:
    return f"{base}.{index + 1:03d}" if segmented else f"{base}.dd"


class RawWriter(ImageWriter):
    format_name = "RAW"

    def __init__(self, base_path: str, segment_size: int = 0):
        self.base = base_path
        self.segment_size = segment_size
        self.segmented = segment_size > 0
        self.outputs = OutputSet()
        self._f = None
        self._seg_index = -1
        self._seg_written = 0

    def open(self) -> None:
        self._next_segment()

    def _next_segment(self) -> None:
        if self._f:
            os.fsync(self._f.fileno())
            self._f.close()
        self._seg_index += 1
        self._f = self.outputs.create(raw_segment_name(self.base, self._seg_index, self.segmented))
        self._seg_written = 0

    def write(self, block, payload) -> int:
        data = block.data
        pos, total = 0, 0
        while pos < len(data):
            n = len(data) - pos
            if self.segmented:
                room = self.segment_size - self._seg_written
                if room == 0:
                    self._next_segment()
                    room = self.segment_size
                n = min(n, room)
            total += write_all(self._f, data[pos:pos + n])
            self._seg_written += n
            pos += n
        return total

    def finalize(self, hashes: dict, errors: list) -> None:
        if self._f:
            os.fsync(self._f.fileno())
            self._f.close()

    def describe(self) -> dict:
        return {"format": "RAW", "segment_size": self.segment_size, "compression": tr("なし")}
