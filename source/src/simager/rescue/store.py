"""レスキュー用の一時スパース RAW（<base>.rescue.raw）。保存先にだけ書く。取得元には一切書かない。

読めた範囲だけを書き込み、読めなかった範囲は穴（ゼロ）のまま残る。マップが FINISHED を記録するのは
write_at -> sync（fsync）の後だけ、という順序を呼び出し側が守る。
"""
from __future__ import annotations

import msvcrt
import os
import threading

from ..i18n import tr
from ..winapi import kernel as k
from ..winapi.fileinfo import long_path as L

FSCTL_SET_SPARSE = 0x000900C4


class RescueStore:
    def __init__(self, path: str, size: int, f, sparse: bool):
        self.path = path
        self.size = size
        self._f = f
        self.sparse = sparse
        self._lock = threading.Lock()
        self.closed = False

    @classmethod
    def create(cls, path: str, size: int) -> "RescueStore":
        fd = os.open(L(path), os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_BINARY)
        f = os.fdopen(fd, "r+b", buffering=0)
        sparse = False
        try:
            try:
                k.ioctl(msvcrt.get_osfhandle(f.fileno()), FSCTL_SET_SPARSE, None, 0, grow=False)
                sparse = True
            except OSError:
                sparse = False
            f.truncate(size)
            f.flush()
            os.fsync(f.fileno())
        except Exception:
            f.close()
            try:
                os.remove(L(path))
            except OSError:
                pass
            raise
        return cls(path, size, f, sparse)

    @classmethod
    def open_existing(cls, path: str, size: int | None = None) -> "RescueStore":
        f = open(L(path), "r+b", buffering=0)
        real = os.fstat(f.fileno()).st_size
        return cls(path, real if size is None else size, f, False)

    def write_at(self, offset: int, data) -> None:
        mv = memoryview(data).cast("B")
        with self._lock:
            self._f.seek(offset)
            pos = 0
            while pos < len(mv):
                n = self._f.write(mv[pos:])
                if not n:
                    raise OSError(28, tr("書き込みが 0 バイトで返りました"))
                pos += n

    def read_at(self, offset: int, length: int) -> bytes:
        with self._lock:
            self._f.seek(offset)
            out = bytearray()
            while len(out) < length:
                b = self._f.read(length - len(out))
                if not b:
                    break
                out += b
            return bytes(out)

    def sync(self) -> None:
        with self._lock:
            os.fsync(self._f.fileno())

    def file_id(self) -> dict:
        st = os.fstat(self._f.fileno())
        return {"ino": st.st_ino, "dev": st.st_dev, "size": st.st_size}

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self._f.close()


def path_file_id(path: str) -> dict | None:
    try:
        st = os.stat(L(path))
    except OSError:
        return None
    return {"ino": st.st_ino, "dev": st.st_dev, "size": st.st_size}
