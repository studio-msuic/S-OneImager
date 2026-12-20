"""VSS（ボリュームシャドウコピー）の情報を表示するダイアログ。読み取りは別スレッドで行う。"""
from __future__ import annotations

import csv
import time

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                             QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
                             QVBoxLayout)

from ..device import rawfs, vss
from ..i18n import tr
from .theme import free_window
from .threads import keep_until_finished

INTRO = tr("ボリュームのセクタを読み取り専用で直接読み、VSS の管理情報を解析して表示します（Windows の VSS サービスは使いません）。"
           "No. は作成時刻の古い順の通し番号で、Windows の HarddiskVolumeShadowCopy の番号とは別です。")
COLUMNS = [tr("ボリューム"), "No.", tr("作成時刻（この PC の時刻帯）"), tr("作成時刻（UTC）"), tr("シャドウ コピー ID"), tr("種類"),
           tr("属性"), tr("元のコンピューター"), tr("サービス コンピューター"), tr("シャドウ コピー セット ID"),
           tr("ストア ID"), tr("備考")]


class _Scan(QThread):
    done = Signal(object)

    def __init__(self, target: dict):
        super().__init__()
        self.target, self._stop = target, False

    def cancel(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            r = vss.scan(self.target, lambda: self._stop)
        except Exception as e:
            r = e
        if not self._stop:
            self.done.emit(r)


def _item(text: str, tip: str = "") -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if tip:
        it.setToolTip(tip)
    return it


class VssDialog(QDialog):
    def __init__(self, target: dict, title: str, source_disks: list[int], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("VSS（ボリューム シャドウ コピー）情報 — {name}", name=title))
        free_window(self)
        self.title, self.source_disks = title, list(source_disks)
        self.volumes: list[vss.VolumeVss] = []
        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setPlainText(tr("読み取っています…"))
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.summary)
        split.addWidget(self.table)
        split.setSizes([150, 380])
        self.btn_csv = QPushButton(tr("CSV で保存…"))
        self.btn_copy = QPushButton(tr("テキストでコピー"))
        btn_close = QPushButton(tr("閉じる"))
        for b in (self.btn_csv, self.btn_copy):
            b.setEnabled(False)
        self.btn_csv.clicked.connect(lambda: self.save_csv())
        self.btn_copy.clicked.connect(self.copy_text)
        btn_close.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addWidget(self.btn_csv)
        row.addWidget(self.btn_copy)
        row.addStretch()
        row.addWidget(btn_close)
        lay = QVBoxLayout(self)
        lay.addWidget(intro)
        lay.addWidget(split, 1)
        lay.addLayout(row)
        self._thread = _Scan(target)
        self._thread.done.connect(self._on_done)
        keep_until_finished(self._thread)
        self._thread.start()

    def busy(self) -> bool:
        return self._thread.isRunning()

    def _on_done(self, res) -> None:
        if isinstance(res, Exception):
            self.summary.setPlainText(str(res) if isinstance(res, rawfs.RawFsError) else
                                      tr("読み取りに失敗しました: {err}", err=res))
            return
        self.volumes = res
        self.summary.setPlainText("\n".join(line for v in res for line in vss.volume_lines(v)))
        rows = [(v, s) for v in res for s in v.shadows]
        self.table.setRowCount(len(rows))
        for r, (v, s) in enumerate(rows):
            note_ctx = vss.CONTEXT_NOTES.get(s.context, "") if s.context is not None else ""
            vals = [(v.name or v.caption, v.caption), (str(s.number), ""), (vss.local_time(s.creation_time), ""),
                    (vss.utc_time(s.creation_time), ""), (s.shadow_id, ""), (vss.context_text(s.context), note_ctx),
                    (", ".join(vss.attribute_names(s.attributes)), "\n".join(vss.attribute_notes(s.attributes))),
                    (s.originating_machine, ""), (s.service_machine, ""),
                    (s.set_id, ""),
                    (s.store_id, ""), (s.note, "")]
            for c, (text, tip) in enumerate(vals):
                self.table.setItem(r, c, _item(text, tip))
        self.btn_csv.setEnabled(bool(rows))
        self.btn_copy.setEnabled(True)

    def copy_text(self) -> None:
        QApplication.clipboard().setText(self.title + "\n" + vss.text_report(self.volumes))

    def save_csv(self, path: str | None = None) -> bool:
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, tr("VSS 情報を CSV で保存"),
                                                  time.strftime("VSS_%Y%m%d_%H%M%S.csv"), "CSV (*.csv)")
        if not path:
            return False
        from ..safety import paths
        if set(paths.resolve_location(path).disk_numbers) & set(self.source_disks):
            QMessageBox.critical(self, tr("VSS 情報"), tr("取得元と同じ物理ディスクには保存できません。別の場所を選んでください。"))
            return False
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(vss.CSV_HEADERS)
                w.writerows(vss.csv_rows(self.volumes))
        except OSError as e:
            QMessageBox.critical(self, tr("VSS 情報"), tr("保存に失敗しました: {err}", err=e))
            return False
        return True

    def shutdown(self) -> None:
        self._thread.cancel()
        self._thread.wait(10000)

    def closeEvent(self, e) -> None:
        self.shutdown()
        super().closeEvent(e)
