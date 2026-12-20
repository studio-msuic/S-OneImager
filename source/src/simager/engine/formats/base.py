"""Common output-file handling for all image formats.

Files are created exclusively (never overwrite) under ``<name>.partial`` and are
renamed to their final names only after the format was finalized.  An aborted
acquisition therefore never leaves a file that looks like a finished image.
"""
from __future__ import annotations

import os

from ...i18n import tr
from ...winapi.fileinfo import long_path as L

PARTIAL = ".partial"


class CommitError(OSError):
    """Renaming to the final names failed part-way.  Files already renamed were put back
    to ``.partial``; ``unconfirmed`` lists final names that could not be put back."""

    def __init__(self, msg: str, unconfirmed: list[str]):
        super().__init__(msg)
        self.unconfirmed = unconfirmed


def identity(path: str) -> tuple[int, int, int]:
    st = os.stat(L(path))
    return st.st_dev, st.st_ino, st.st_size


class OutputSet:
    def __init__(self):
        self.files: list[tuple[str, object]] = []  # (final path, file object)
        self.identities: dict[str, tuple[int, int, int]] = {}
        self.guard = None   # callable(path): raises OSError when the destination drive is not the one the job started on

    def create(self, final_path: str):
        if self.guard is not None:
            self.guard(final_path)
        os.makedirs(L(os.path.dirname(final_path) or "."), exist_ok=True)
        if os.path.exists(L(final_path)):
            raise FileExistsError(tr("出力先に同名ファイルがあります: {path}", path=final_path))
        f = open(L(final_path + PARTIAL), "xb", buffering=0)
        self.files.append((final_path, f))
        return f

    def close_all(self) -> None:
        for _p, f in self.files:
            if not f.closed:
                f.close()

    def commit(self) -> list[str]:
        self.close_all()
        for p, _f in self.files:
            if os.path.exists(L(p)):
                raise FileExistsError(tr("確定名のファイルが既に存在します: {path}", path=p))
        out = []
        try:
            for p, _f in self.files:
                os.rename(L(p + PARTIAL), L(p))
                out.append(p)
                self.identities[p] = identity(p)
        except OSError as e:
            unconfirmed = []
            for p in reversed(out):
                try:
                    os.rename(L(p), L(p + PARTIAL))
                except OSError:
                    unconfirmed.append(p)
            self.identities.clear()
            msg = tr("確定名への変更に失敗しました（{n} 件中 {k} 件目）: {e}", n=len(self.files), k=len(out) + 1, e=e)
            if unconfirmed:
                msg += " / " + tr("未完了名に戻せず、完成名のまま残っているファイル（完成品ではありません）: {files}",
                                  files=", ".join(unconfirmed))
            raise CommitError(msg, unconfirmed) from e
        return out

    def changed_since_commit(self) -> list[str]:
        """Final files that are missing or no longer the same file (volume, file ID, size) as at commit."""
        bad = []
        for p, ident in self.identities.items():
            try:
                now = identity(p)
            except OSError as e:
                bad.append(tr("{path}: 確認できません（{e}）", path=p, e=e))
                continue
            if now != ident:
                bad.append(tr("{path}: 確定後に別のファイルに置き換わったか、サイズが変わっています", path=p))
        return bad

    @property
    def final_paths(self) -> list[str]:
        return [p for p, _ in self.files]

    @property
    def partial_paths(self) -> list[str]:
        return [p + PARTIAL for p, _ in self.files]


def write_all(f, data) -> int:
    mv = memoryview(data)
    total = 0
    while total < len(mv):
        n = f.write(mv[total:])
        if n is None or n <= 0:
            raise OSError("write returned 0")
        total += n
    return total


class ImageWriter:
    """Interface used by the pipeline."""

    format_name = ""
    block_alignment = 0

    def open(self) -> None: ...

    def prepare(self, block):  # thread pool, must not touch shared state
        return None

    def write(self, block, payload) -> int:  # writer thread, called in source order
        raise NotImplementedError

    def finalize(self, hashes: dict, errors: list) -> None: ...

    def abort(self) -> None:
        self.outputs.close_all()

    def commit(self) -> list[str]:
        return self.outputs.commit()

    def describe(self) -> dict:
        return {"format": self.format_name}
