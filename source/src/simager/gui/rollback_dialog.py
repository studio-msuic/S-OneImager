"""Windows settings S-Imager changed and has not put back: shown at start-up when a job did not end normally, and
from the button at the top right at any time."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from .. import APP_NAME
from ..device import rollback as rb
from ..i18n import tr
from ..winapi import kernel as k


class RollbackDialog(QDialog):
    def __init__(self, parent=None, backends: dict | None = None, admin=None):
        super().__init__(parent)
        self.backends = backends
        self.admin = k.is_admin() if admin is None else admin
        self.setWindowTitle(tr("Windows の設定を元に戻す"))
        self.resize(820, 340)
        lay = QVBoxLayout(self)
        self.lbl = QLabel()
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([tr("設定"), tr("今の状態"), tr("元に戻すと"), tr("補足")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_undo = QPushButton(tr("チェックしたものを元に戻す"))
        self.btn_undo.clicked.connect(self.undo_checked)
        self.btn_close = QPushButton(tr("閉じる"))
        self.btn_close.clicked.connect(self.accept)
        row.addWidget(self.btn_undo)
        row.addWidget(self.btn_close)
        lay.addLayout(row)
        self.items: list[rb.Item] = []
        self.refresh()

    def refresh(self) -> None:
        self.items, problems = rb.leftovers(self.backends)
        self.table.setRowCount(len(self.items))
        for r, it in enumerate(self.items):
            cell = QTableWidgetItem(it.label)
            cell.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            cell.setCheckState(Qt.CheckState.Checked if it.kind == rb.LEFT_BY_A_STOP else Qt.CheckState.Unchecked)
            self.table.setItem(r, 0, cell)
            note = it.note
            if it.kind == rb.KEPT:
                note = (note + " / " if note else "") + tr("画面で切り替えた設定です。わざと残した場合はそのままで構いません")
            else:
                note = (note + " / " if note else "") + tr("取得が途中で終わったため残っています")
            for c, text in enumerate((it.now, it.after, note), start=1):
                self.table.setItem(r, c, QTableWidgetItem(text))
        lines = []
        if self.items:
            lines.append(tr("S-Imager が変えて、まだ元に戻していない Windows の設定が {n} 件あります。", n=len(self.items)))
        else:
            lines.append(tr("S-Imager が変えたまま残っている Windows の設定はありません。"))
        if problems:
            lines.append(tr("確かめられなかった設定: {p}", p=" / ".join(problems)))
        if self.items and not self.admin:
            lines.append(tr("元に戻すには、S-Imager を管理者として起動してください。"))
        self.lbl.setText("\n".join(lines))
        self.btn_undo.setEnabled(bool(self.items) and self.admin)

    def checked(self) -> list[rb.Item]:
        return [it for r, it in enumerate(self.items)
                if self.table.item(r, 0).checkState() == Qt.CheckState.Checked]

    def undo_checked(self) -> None:
        todo = self.checked()
        if not todo:
            return
        failed = rb.undo(todo)
        if failed:
            QMessageBox.warning(self, APP_NAME, tr("元に戻せなかったものがあります。\n\n{err}", err="\n".join(
                f"{it.label}: {err}" for it, err in failed)))
        else:
            QMessageBox.information(self, APP_NAME, tr("元に戻しました。"))
        self.refresh()


def needs_attention(backends: dict | None = None) -> tuple[list[rb.Item], bool]:
    """(items, any left by a job that did not end normally)."""
    items, _ = rb.leftovers(backends)
    return items, any(it.kind == rb.LEFT_BY_A_STOP for it in items)
