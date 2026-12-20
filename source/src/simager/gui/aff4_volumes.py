"""AFF4: volumes stored in another folder are added by hand (matched by volume URN, not by name)."""
from __future__ import annotations

import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog, QPushButton

from ..engine.formats.aff4_set import MissingVolumes
from ..i18n import tr


def missing_volumes(e: BaseException | None) -> bool:
    seen = set()
    while e is not None and id(e) not in seen:
        if isinstance(e, MissingVolumes):
            return True
        seen.add(id(e))
        e = e.__cause__ or e.__context__
    return False


class AddVolumesButton(QPushButton):
    """Shown only while the chosen AFF4 lacks volumes; the files picked are kept in ``volumes``."""

    added = Signal()

    def __init__(self, parent=None):
        super().__init__(tr("ボリュームを追加…"), parent)
        self.setToolTip(tr("別のフォルダに保存した AFF4 のボリュームを選んで加えます"))
        self.volumes: list[str] = []
        self.start_dir = ""
        self.hide()
        self.clicked.connect(self.pick)

    def reset(self) -> None:
        self.volumes = []
        self.hide()

    def preset(self, paths) -> None:
        """Volumes already known (from the acquisition or its log): used without asking."""
        have = {os.path.normcase(v) for v in self.volumes}
        for p in paths:
            p = os.path.normpath(p)
            if os.path.normcase(p) not in have:
                self.volumes.append(p)
                have.add(os.path.normcase(p))

    def show_for(self, error: BaseException | None, path: str) -> None:
        self.start_dir = os.path.dirname(path)
        self.setVisible(missing_volumes(error))

    def pick(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("足りない AFF4 ボリュームを選択"), self.start_dir,
                                                tr("AFF4 ボリューム (*.aff4);;すべてのファイル (*)"))
        if not paths:
            return
        have = {os.path.normcase(v) for v in self.volumes}
        for p in paths:
            p = os.path.normpath(p)
            if os.path.normcase(p) not in have:
                self.volumes.append(p)
                have.add(os.path.normcase(p))
        self.added.emit()
