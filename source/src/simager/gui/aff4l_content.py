"""論理保全（AFF4-L）の中身を表示する窓。読むのはコンテナの中だけで、取得元のファイルには触れない。"""
from __future__ import annotations

import datetime
import ntpath
import os
import threading

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSplitter, QVBoxLayout

from ..acqlog.report import human
from ..engine.formats.aff4l import Aff4LReader
from ..i18n import tr
from .content_view import HEADERS, PreviewPane, entry_spec
from .lazy_tree import LazyTree, NodeSpec
from .theme import free_window


def local_time(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError, OSError):
        return iso


class Aff4LFile:
    kind, expandable, deleted, is_link = "file", False, False, False

    def __init__(self, reader: Aff4LReader, rec: dict, name: str):
        self.reader, self.rec, self.name = reader, rec, name
        self.path, self.size = rec["original_path"], rec["size"]
        self.mtime, self.mtime_str = None, local_time(rec.get("modified"))

    def read_at(self, off: int, n: int) -> bytes:
        return self.reader.read_at(self.rec, off, n)

    def read_head(self, limit: int) -> bytes:
        return self.read_at(0, limit)


class Aff4LFolder:
    kind, expandable, deleted, is_link, size, mtime, mtime_str = "dir", True, False, False, None, None, ""

    def __init__(self, name: str):
        self.name = name
        self.children: dict[str, Aff4LFolder | Aff4LFile] = {}

    def folder(self, name: str) -> "Aff4LFolder":
        f = self.children.get(name.lower())
        if not isinstance(f, Aff4LFolder):
            f = self.children[name.lower()] = Aff4LFolder(name)
        return f

    def specs(self) -> list[NodeSpec]:
        items = sorted(self.children.values(), key=lambda e: (e.kind != "dir", e.name.lower()))
        return [entry_spec(e) for e in items]


def build_tree(reader: Aff4LReader) -> Aff4LFolder:
    """Folders come from the original paths of the files (the container holds files only)."""
    top = Aff4LFolder("")
    for rec in reader.images.values():
        drive, rest = ntpath.splitdrive(rec["original_path"])
        parts = [p for p in rest.replace("/", "\\").split("\\") if p]
        if not parts:
            continue
        node = top.folder(drive or "\\")
        for p in parts[:-1]:
            node = node.folder(p)
        node.children[parts[-1].lower()] = Aff4LFile(reader, rec, parts[-1])
    return top


class Aff4LContentDialog(QDialog):
    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path
        self.setWindowTitle(tr("イメージの中身 — {name}", name=os.path.basename(path)))
        free_window(self)
        self._reader: Aff4LReader | None = None
        self._lock = threading.Lock()
        self._closed = False
        self.lbl_path = QLabel(path)
        self.lbl_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_status = QLabel(tr("読み込み中…"))
        self.tree = LazyTree(HEADERS)
        for col, w in ((0, 320), (1, 60), (2, 90), (3, 140), (4, 70)):
            self.tree.tree.setColumnWidth(col, w)
        self.tree.set_children_loader(lambda folder, cancel: (folder.specs(), ""))
        self.preview = PreviewPane()
        self.tree.entry_selected.connect(self.preview.show_entry)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.tree)
        split.addWidget(self.preview)
        split.setChildrenCollapsible(False)
        split.setSizes([1, 1])
        btn_close = QPushButton(tr("閉じる"))
        btn_close.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(btn_close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.lbl_path)
        lay.addWidget(self.lbl_status)
        lay.addWidget(split, 1)
        lay.addLayout(row)
        self.tree.tree.model().rowsInserted.connect(self._refresh_status)
        self.tree.load_roots(self._open)

    def _open(self, cancel) -> list[NodeSpec]:
        r = Aff4LReader(self.path)
        with self._lock:
            if self._closed or cancel():
                r.close()
                return []
            self._reader = r
        return build_tree(r).specs()

    def _refresh_status(self, *_):
        with self._lock:
            r = self._reader
        if r is None:
            return
        recs = r.images.values()
        self.lbl_status.setText(tr("形式: AFF4-L（論理保全）　ファイル {n:,} 件　合計 {size}", n=len(recs),
                                   size=human(sum(x["size"] for x in recs))))

    def shutdown(self) -> None:
        self.tree.shutdown()
        self.preview.shutdown()
        with self._lock:
            self._closed = True
            r, self._reader = self._reader, None
        if r is not None:
            r.close()

    def closeEvent(self, e) -> None:
        self.shutdown()
        super().closeEvent(e)

