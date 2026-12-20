"""保存したイメージの中身を表示する窓。BitLocker はイメージの隣の鍵のファイルか、指定した鍵で復号して表示する。"""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                             QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout)

from ..device import image_view as iv
from ..device import rawfs
from ..i18n import tr
from .aff4_volumes import AddVolumesButton, missing_volumes
from .content_view import HEADERS, PreviewPane, entry_spec
from .lazy_tree import LazyTree, NodeSpec
from .theme import free_window

KEY_FILTER = tr("鍵のファイル (*.fvek *.bek *.txt);;すべてのファイル (*)")
IMAGE_FILTER = tr("イメージ (*.E01 *.e01 *.aff4 *.dd *.raw *.img *.001 *.bin *.vhd *.vhdx);;すべてのファイル (*)")


class KeyDialog(QDialog):
    """回復パスワード・パスワード・鍵のファイル。入力欄は伏せ字にし、内容は呼び出し元のメモリにだけ渡す。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("BitLocker の鍵を指定"))
        self.files: list[str] = []
        self.ed_rp = QLineEdit()
        self.ed_rp.setPlaceholderText("000000-000000-000000-000000-000000-000000-000000-000000")
        self.ed_pw = QLineEdit()
        self.ed_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.lbl_files = QLabel(tr("（なし）"))
        self.lbl_files.setWordWrap(True)
        btn_files = QPushButton(tr("ファイルを選ぶ…"))
        btn_files.clicked.connect(self._pick)
        f = QFormLayout()
        f.addRow(tr("回復パスワード（48 桁）"), self.ed_rp)
        f.addRow(tr("BitLocker のパスワード"), self.ed_pw)
        row = QHBoxLayout()
        row.addWidget(self.lbl_files, 1)
        row.addWidget(btn_files)
        f.addRow(tr("鍵のファイル（.fvek・.BEK・.bitlocker.txt）"), row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(f)
        lay.addWidget(bb)
        self.resize(620, 0)

    def _pick(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("鍵のファイルを選択"), "", KEY_FILTER)
        if paths:
            self.files = paths
            self.lbl_files.setText("\n".join(os.path.basename(p) for p in paths))

    def keyset(self) -> iv.KeySet:
        ks = iv.KeySet()
        ks.add_text(self.ed_rp.text())
        ks.add_text(self.ed_pw.text(), password=True)
        for p in self.files:
            ks.add_file(p)
        return ks


class ImageContentDialog(QDialog):
    def __init__(self, path: str, parent=None, extra=()):
        super().__init__(parent)
        self.path = path
        self.extra = list(extra)
        self._need_volumes = False
        self.setWindowTitle(tr("イメージの中身 — {name}", name=os.path.basename(path)))
        free_window(self)
        self._session: iv.ImageSession | None = None
        self._lock = threading.Lock()
        self._closed = False
        self.lbl_path = QLabel(path)
        self.lbl_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status = QPlainTextEdit()
        self.status.setReadOnly(True)
        self.status.setMaximumHeight(90)
        self.tree = LazyTree(HEADERS)
        for col, w in ((0, 320), (1, 60), (2, 90), (3, 140), (4, 70)):
            self.tree.tree.setColumnWidth(col, w)
        self.tree.set_children_loader(self._list_children)
        self.preview = PreviewPane()
        self.tree.entry_selected.connect(self.preview.show_entry)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.tree)
        split.addWidget(self.preview)
        split.setChildrenCollapsible(False)
        split.setSizes([1, 1])
        self.btn_keys = QPushButton(tr("鍵を指定…"))
        self.btn_keys.setEnabled(False)
        self.btn_keys.clicked.connect(self.ask_keys)
        btn_close = QPushButton(tr("閉じる"))
        btn_close.clicked.connect(self.close)
        self.btn_vol = AddVolumesButton()
        self.btn_vol.added.connect(self._volumes_added)
        row = QHBoxLayout()
        row.addWidget(self.btn_vol)
        row.addWidget(self.btn_keys)
        row.addWidget(QLabel(tr("鍵のファイルはこの窓へドラッグしても指定できます")))
        row.addStretch()
        row.addWidget(btn_close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.lbl_path)
        lay.addWidget(self.status)
        lay.addWidget(split, 1)
        lay.addLayout(row)
        self.setAcceptDrops(True)
        self.file_drop = None
        self.tree.tree.model().rowsInserted.connect(self._refresh_status)
        self.tree.load_roots(self._open)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        try:
            from . import dropfiles
            if self.file_drop is None:
                self.file_drop = dropfiles.FileDrop(self, self, self.add_key_files)
            self.file_drop.refresh()
        except Exception:
            self.file_drop = None

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        self.add_key_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def _open(self, cancel) -> list[NodeSpec]:
        try:
            s = iv.open_with_nearby_keys(self.path, self.extra + self.btn_vol.volumes)
        except Exception as e:
            self._need_volumes = missing_volumes(e)
            raise
        with self._lock:
            if self._closed or cancel():
                s.close()
                raise rawfs.RawFsError(rawfs.CLOSED_MSG, "closed")
            old, self._session = self._session, s
        if old is not None:
            old.close()
        return self._roots(s)

    def _unlock(self, keys: iv.KeySet, cancel) -> list[NodeSpec]:
        with self._lock:
            s = self._session
        if s is None:
            raise rawfs.RawFsError(rawfs.CLOSED_MSG, "closed")
        s.unlock(keys, cancel)
        return self._roots(s)

    def _roots(self, s: iv.ImageSession) -> list[NodeSpec]:
        out = []
        for p in s.partitions:
            if p.fs == "BitLocker" and p.offset not in s.keys:
                out.append(NodeSpec([p.caption, "", "", "", ""], error=iv.NEED_KEY_MSG))
            else:
                out.append(NodeSpec([p.caption, "", "", "", ""], payload=p, expandable=True))
        return out

    def _list_children(self, payload, cancel):
        with self._lock:
            s = self._session
        if s is None:
            raise rawfs.RawFsError(rawfs.CLOSED_MSG, "closed")
        fs, target = (s.fs_for(payload), None) if isinstance(payload, rawfs.PartInfo) else (payload.fs, payload)
        entries, total = fs.list_dir(target, None, cancel)
        extra = tr("…ほか {n:,} 件（表示を省略）", n=total - len(entries)) if total > len(entries) else ""
        return [entry_spec(e) for e in entries], extra

    def _volumes_added(self) -> None:
        self._need_volumes = False
        self.btn_vol.hide()
        self.preview.clear()
        self.tree.load_roots(self._open)

    def _refresh_status(self, *_):
        if self._need_volumes:
            self.btn_vol.start_dir = os.path.dirname(self.path)
            self.btn_vol.show()
        with self._lock:
            s = self._session
        if s is None:
            return
        lines = [tr("形式: {fmt}", fmt=s.reader.format_name)] + s.status_lines()
        self.status.setPlainText("\n".join(lines))
        self.btn_keys.setEnabled(bool(s.locked_parts()))

    def ask_keys(self) -> None:
        dlg = KeyDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.apply_keys(dlg.keyset())

    def add_key_files(self, paths: list[str]) -> None:
        ks = iv.KeySet()
        for p in paths:
            if os.path.isfile(p):
                ks.add_file(p)
        if ks.problems:
            self.status.appendPlainText("\n".join(ks.problems))
        if not ks.empty():
            self.apply_keys(ks)

    def apply_keys(self, keys: iv.KeySet) -> None:
        with self._lock:
            s = self._session
        if s is None or not s.locked_parts():
            return
        self.preview.clear()
        self.tree.load_roots(lambda cancel: self._unlock(keys, cancel))

    def shutdown(self) -> None:
        if self.file_drop is not None:
            self.file_drop.close()
            self.file_drop = None
        self.tree.shutdown()
        self.preview.shutdown()
        with self._lock:
            self._closed = True
            s, self._session = self._session, None
        if s is not None:
            s.close()

    def closeEvent(self, e) -> None:
        self.shutdown()
        super().closeEvent(e)


def choose_and_open(parent, start_dir: str = "") -> ImageContentDialog | None:
    path, _ = QFileDialog.getOpenFileName(parent, tr("中身を確認するイメージを選択"), start_dir, IMAGE_FILTER)
    if not path:
        return None
    dlg = ImageContentDialog(path, parent)
    dlg.show()
    return dlg
