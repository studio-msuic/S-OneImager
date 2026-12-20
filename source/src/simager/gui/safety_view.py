"""Safety-check table shared by acquisition tabs (table + overall banner + detail + confirm checkbox)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit,
                             QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..i18n import tr
from ..safety import checks

HEX = {checks.SAFE: "#dcf5dc", checks.UNSAFE: "#ffd6d6", checks.UNKNOWN: "#fff3c4", checks.NOTICE: "#ffe0b3"}
STATUS_COLOR = {k: QColor(v) for k, v in HEX.items()}
RTC = QHeaderView.ResizeMode.ResizeToContents
HEADERS = [tr("区分"), tr("項目"), tr("判定"), tr("内容"), tr("パス"), tr("物理ディスク")]


def ro_item(text, color: QColor | None = None) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text))
    it.setToolTip(str(text))
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if color is not None:
        it.setBackground(QBrush(color))
        it.setForeground(QBrush(QColor("#000000")))
    return it


class CheckThread(QThread):
    done = Signal(int, object, str)

    def __init__(self, token: int, fn):
        super().__init__()
        self.token, self._fn = token, fn

    def run(self) -> None:
        try:
            self.done.emit(self.token, self._fn(), "")
        except Exception as e:
            self.done.emit(self.token, None, f"{type(e).__name__}: {e}")


class SafetyPanel(QWidget):
    run_clicked = Signal()

    def __init__(self, confirm_text: str):
        super().__init__()
        self.report: checks.SafetyReport | None = None
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.btn_check = QPushButton(tr("安全確認を実行"))
        self.btn_check.clicked.connect(self.run_clicked)
        top.addWidget(self.btn_check)
        top.addStretch()
        lay.addLayout(top)
        self.banner = QLabel()
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        f = QFont()
        f.setPointSize(12)
        f.setBold(True)
        self.banner.setFont(f)
        lay.addWidget(self.banner)
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        hh = self.table.horizontalHeader()
        for c, mode in enumerate((RTC, RTC, RTC, QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.Interactive, RTC)):
            hh.setSectionResizeMode(c, mode)
        hh.setStretchLastSection(False)
        self.table.setColumnWidth(4, 460)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.table.verticalHeader().setSectionResizeMode(RTC)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self.show_detail)
        lay.addWidget(self.table, 1)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(110)
        lay.addWidget(self.notes)
        self.bottom = QHBoxLayout()
        self.ck_confirm = QCheckBox(confirm_text)
        self.bottom.addWidget(self.ck_confirm)
        self.bottom.addStretch()
        lay.addLayout(self.bottom)
        self.clear(tr("未実行"))

    def add_action(self, w: QWidget) -> None:
        self.bottom.addWidget(w)

    def clear(self, text: str) -> None:
        self.report = None
        self.table.setRowCount(0)
        self.notes.clear()
        self.banner.setText(text)
        self.banner.setStyleSheet("padding:6px")

    def show_report(self, rep: checks.SafetyReport) -> None:
        self.report = rep
        self.table.setRowCount(len(rep.items))
        for r, it in enumerate(rep.items):
            col = STATUS_COLOR[it.status]
            vals = [it.category, it.label, f"{it.status} ({checks.STATUS_JA[it.status]})", it.message, it.path,
                    ", ".join(f"PD{n}" for n in it.disks)]
            for c, v in enumerate(vals):
                self.table.setItem(r, c, ro_item(v, col))
        ov = rep.overall
        self.banner.setText(tr("総合判定: {ov}（{ja}）", ov=ov, ja=checks.STATUS_JA[ov]) +
                            ("" if rep.can_start else tr("  — 取得開始できません")))
        self.banner.setStyleSheet(f"padding:6px;color:#000000;background:{HEX[ov]}")
        self.notes.clear()

    def show_detail(self) -> None:
        rows = self.table.selectionModel().selectedRows() if self.report else []
        if rows:
            it = self.report.items[rows[0].row()]
            self.notes.setPlainText("\n".join([it.message, it.path] + it.notes))
