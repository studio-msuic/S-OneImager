"""S-Imager main window (PySide6, Japanese UI)."""
from __future__ import annotations

import html
import json
import os
import sys
import time

from PySide6.QtCore import QByteArray, QObject, QProcess, QProcessEnvironment, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout,
                             QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                             QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                             QScrollArea, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser,
                             QVBoxLayout, QWidget)

from ..timefmt import fmt_finish, fmt_hms
from .. import APP_NAME, __version__, config, i18n
from ..i18n import tr
from ..acqlog.report import STATUS_JA, VERIFY_JA, container_problems, human, text_report, verify_shown
from ..device import bitlocker_plan as bp
from ..device import enumerate as en
from ..device import automount, defrag_pause
from ..device import removable_read
from ..device import trim
from ..device import vss
from ..device import usb_writeblock as usb_wb
from ..device.identity import DiskFingerprint, VolumeFingerprint
from ..device.sources import disk_bitlocker_text, disk_source, media_history, volumes_of_disk
from ..engine import dest_advice
from ..engine import job as jobmod
from ..engine.reader import SegmentError, image_segments
from ..safety import checks
from ..winapi import kernel as k
from . import dropfiles, theme
from .announce import acquired_outcome, headline, image_name, verify_outcome
from .content_view import ContentView
from .disk_tree import DiskTree
from . import smart_view
from .clock_check import ClockCheck
from .naming import EvidenceRow, NameRow, apply_hash_defaults, case_note_label, check_names
from .threads import keep_until_finished

RED, YELLOW, GREEN, ORANGE = QColor("#ffd6d6"), QColor("#fff3c4"), QColor("#dcf5dc"), QColor("#ffe0b3")
STATUS_COLOR = {checks.SAFE: GREEN, checks.UNSAFE: RED, checks.UNKNOWN: YELLOW, checks.NOTICE: ORANGE}
IMPORTANT_COLOR = "#c00000"

COMPRESSIONS = {
    "RAW": [("none", tr("なし"))],
    "E01": [("deflate", "Deflate (zlib)"), ("none", tr("なし"))],
    "AFF4": [("deflate", "Deflate (zlib)"), ("snappy", "Snappy"), ("lz4", tr("LZ4（互換性注意）")), ("none", tr("なし (Stored)"))],
}


class InventoryWorker(QObject):
    done = Signal(object, object, object)

    def run(self):
        try:
            from ..device.sources import scan
            disks, vols = scan()
            self.defrag_info = defrag_pause.task_info()
            self.done.emit(disks, vols, None)
        except Exception as e:
            self.done.emit([], [], e)


VSS_HEADER = "VSS"
APP_HEADER = tr("実行元")
APP_MARK = "S-Imager"
APP_TIP = tr("この S-Imager（EXE・同梱ライブラリ）が置かれている物理ディスクです。このディスクは取得元にできません。")
TRIM_HEADER = tr("前回のトリム")
VSS_TIP = tr("ボリュームシャドウコピーの数。ボリューム内の VSS の管理情報を読み取り専用で直接読んで数えます"
             "（Windows の VSS サービスは使いません）。管理者として起動したときだけ確認できます。")


def history_rows(src: dict, defrag_info: dict | None = None) -> list[tuple[str, str]]:
    rows = [(tr("VSS（シャドウコピー）"), src.get("vss_text", "-")),
            (tr("前回のトリム（この PC の記録）"), src.get("trim_text", "-"))]
    if defrag_info is not None:
        rows.append((tr("次回のトリム予定（予測）"), defrag_pause.next_text(src.get("trim_time"), defrag_info)))
    return rows + [(tr("ファイル削除時の TRIM（この PC の設定）"), src.get("delete_notify_text", "-"))]


def ro_item(text, color: QColor | None = None) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text))
    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
    if color is not None:
        it.setBackground(QBrush(color))
        it.setForeground(QBrush(QColor("#000000")))
    return it



class DetailWindow(QWidget):
    def __init__(self, main):
        super().__init__(main)
        self.main, self.closing = main, False
        self.setWindowTitle(tr("S-Imager — 詳細・構成・中身"))
        QVBoxLayout(self).setContentsMargins(6, 6, 6, 6)
        theme.free_window(self, 0.6)

    def closeEvent(self, e):
        if not self.closing:
            QTimer.singleShot(0, lambda: self.main._set_detail_detached(False))
        super().closeEvent(e)

class MainWindow(QMainWindow):
    check_leftovers_at_start = True
    rollback_backends: dict | None = None

    def __init__(self):
        super().__init__()
        defrag_pause.restore_leftover()
        self.setWindowTitle(tr("{app} {ver}  —  高速フォレンジックイメージ作成", app=APP_NAME, ver=__version__))
        self.resize(1280, 860)
        self.setWindowIcon(QIcon(config.asset_path("s_imager.ico")))
        self.work_dir = config.default_work_dir()
        self.log_dir = config.default_log_dir()
        self.settings = config.load_settings(self.work_dir)
        from .announce import Announcer
        self.announcer = Announcer(self.settings, self)
        self.disks: list[en.DiskInfo] = []
        self.defrag_info: dict | None = None
        self.vols: list[en.VolumeInfo] = []
        self.source: dict | None = None
        self.report: checks.SafetyReport | None = None
        self.proc: QProcess | None = None
        self._closing = False
        self.last = None
        self.result = None
        self.resolver = None
        self.bl_provider = None
        self.bl_ctx: dict | None = None
        self.smart = smart_view.SmartCache()
        self.smart.ready.connect(self._smart_ready)
        self._detail_disk = None
        self._detail_parts: tuple[list, list] = ([], [])

        self.tabs = QTabWidget()
        self.top = QTabWidget()
        self.tabs.addTab(self._build_source_tab(), tr("1. 取得元選択"))
        self.tabs.addTab(self._build_settings_tab(), tr("2. 取得設定"))
        self.tabs.addTab(self._build_safety_tab(), tr("3. 安全確認・取得開始"))
        self.tabs.addTab(self._build_progress_tab(), tr("4. 取得進捗"))
        self.tabs.addTab(self._build_result_tab(), tr("5. 取得結果"))
        from .bench_tab import BenchTab
        from .convert_tab import ConvertTab
        from .logical_tab import LogicalTab
        from .memory_tab import MemoryTab
        from .rescue_tab import RescueTab
        from .restore_tab import RestoreTab
        from .verify_tab import VerifyTab
        from .writeblock_tab import WriteBlockTab
        from .org_tab import OrgTab
        self.writeblock_tab = WriteBlockTab(self)
        self.verify_tab = VerifyTab(self)
        self.bench = BenchTab(self)
        self.logical_tab = LogicalTab(self)
        self.memory_tab = MemoryTab(self)
        self.convert_tab = ConvertTab(self)
        self.rescue_tab = RescueTab(self)
        self.restore_tab = RestoreTab(self)
        self.top.addTab(self.tabs, tr("物理保全"))
        self.top.addTab(self.logical_tab, tr("論理保全"))
        self.top.addTab(self.memory_tab, tr("メモリ保全"))
        self.top.addTab(self.rescue_tab, tr("レスキュー保全"))
        self.top.addTab(self.verify_tab, tr("イメージ検証"))
        self.top.addTab(self.convert_tab, tr("イメージ変換"))
        self.top.addTab(self.restore_tab, tr("復元・複製"))
        self.top.addTab(self.bench, tr("ベンチマーク"))
        self.top.addTab(self.writeblock_tab, tr("USBライトブロッカー"))
        self.org_tab = OrgTab(self)
        self.top.addTab(self.org_tab, tr("初期設定"))
        from . import theme
        theme.decorate_tools(self.top)
        theme.polish([self, self.logical_tab, self.memory_tab, self.rescue_tab, self.verify_tab, self.convert_tab,
                      self.restore_tab, self.bench, self.writeblock_tab, self.org_tab])
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(theme.header(APP_NAME, tr("高速フォレンジックイメージ作成  ·  v{ver}", ver=__version__),
                                   config.asset_path("s_imager.png"), k.is_admin(), self._build_header_tools(),
                                   self._build_credit()))
        lay.addWidget(self.top, 1)
        self.setCentralWidget(central)
        self.stage = ""
        self.acquired_files: list[str] = []
        self.acquired_sets: dict[str, list[str]] = {}
        self._acq_announced = False
        self._cancel_sent = False
        self.file_drop = None
        if QApplication.platformName() == "windows":
            self.file_drop = dropfiles.FileDrop(self, self.logical_tab.sources, self.logical_tab.add_dropped)
            self.verify_drop = dropfiles.FileDrop(self, self.verify_tab, self.verify_tab.add_dropped)
        self.folder_drops = self._make_folder_drops(QApplication.platformName() == "windows")
        from ..winapi.power import KeepAwake
        self.app_awake = KeepAwake(tr("S-Imager 起動中"))
        self._apply_awake(self.ck_awake.isChecked())
        self.tabs.currentChanged.connect(self._tab_changed)
        admin = k.is_admin()
        self.statusBar().showMessage(
            (tr("管理者権限: あり") if admin else tr("管理者権限: なし（物理ディスク・ボリュームの取得には管理者として起動が必要です）"))
            + tr("   実行ファイル: {path}", path=k.main_module_path()))
        self.refresh_inventory()
        if self.settings.get("source_detail_detached"):
            QTimer.singleShot(0, lambda: self._set_detail_detached(True, save=False))
        if self.check_leftovers_at_start:
            QTimer.singleShot(0, self._check_leftovers)
        org_problem = config.load_org_defaults()[1]
        if org_problem:
            QTimer.singleShot(0, lambda: QMessageBox.warning(
                self, APP_NAME, tr("組織設定ファイルに問題があります。\n\n{problem}\n\n該当する項目は標準の既定値を使います。", problem=org_problem)))

    def _build_header_tools(self) -> QWidget:
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        self.btn_bug_report = QPushButton(tr("バグ報告…"))
        self.btn_bug_report.clicked.connect(self.open_bug_report)
        h.addWidget(self.btn_bug_report)
        self.btn_rollback = QPushButton(tr("Windows の設定を元に戻す…"))
        self.btn_rollback.setToolTip(tr("S-Imager が変えたまま残っている Windows の設定を確かめ、元に戻します"))
        self.btn_rollback.clicked.connect(self.open_rollback)
        h.addWidget(self.btn_rollback)
        h.addWidget(self._build_language_box())
        return box

    def open_bug_report(self) -> None:
        from .bug_report import BugReportDialog
        BugReportDialog(self).exec()

    def _build_credit(self) -> QWidget:
        from . import about
        self.btn_credit = about.credit_button(True, 22, APP_NAME, self.open_about)
        return self.btn_credit

    def open_about(self) -> None:
        from . import about
        about.AboutDialog(self, APP_NAME, __version__, tr("高速フォレンジックイメージ作成")).exec()

    def _show_leftover_count(self, n: int) -> None:
        if n:
            self.btn_rollback.setText(tr("元に戻していない設定 {n} 件…", n=n))
            self.btn_rollback.setStyleSheet("QPushButton { color: #b45309; font-weight: bold; }")
        else:
            self.btn_rollback.setText(tr("Windows の設定を元に戻す…"))
            self.btn_rollback.setStyleSheet("")

    def _check_leftovers(self) -> None:
        from .rollback_dialog import needs_attention
        try:
            items, stopped = needs_attention(self.rollback_backends)
        except Exception:
            return
        self._show_leftover_count(len(items))
        if stopped and self.proc is None:
            self.open_rollback()

    def open_rollback(self):
        from .rollback_dialog import RollbackDialog
        dlg = RollbackDialog(self, self.rollback_backends)
        dlg.finished.connect(lambda *_: self._show_leftover_count(len(dlg.items)))
        dlg.open()
        self._rollback_dialog = dlg
        return dlg

    def _build_language_box(self) -> QWidget:
        self.cmb_lang = QComboBox()
        self.cmb_lang.setObjectName("language")
        for code, name in i18n.LANGUAGES:
            self.cmb_lang.addItem(name, code)
        cur = self.settings.get("language", "auto")
        self.cmb_lang.setCurrentIndex(max(0, self.cmb_lang.findData(cur)))
        self.cmb_lang.setToolTip("表示言語 / Display language")  # i18n-keep
        self.cmb_lang.currentIndexChanged.connect(self._language_changed)
        return self.cmb_lang

    def _language_changed(self, _i: int):
        code = self.cmb_lang.currentData()
        self.settings["language"] = code
        try:
            s = config.load_settings(self.work_dir)
            s["language"] = code
            config.save_settings(self.work_dir, s)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        if i18n.resolve(code) != i18n.LANG:
            QMessageBox.information(self, APP_NAME, "表示言語は次回の起動から切り替わります。\n"  # i18n-keep
                                    "The display language changes the next time S-Imager starts.")

    # ------------------------------------------------------------------ source tab
    def _build_source_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        top = QHBoxLayout()
        self.btn_refresh = QPushButton(tr("再読み込み"))
        self.btn_refresh.clicked.connect(self.refresh_inventory)
        top.addWidget(QLabel(tr("取得対象を選択してください。ディスク番号だけでなくモデル名・シリアル・容量を必ず確認してください。")))
        top.addStretch()
        if not k.is_admin():
            b = QPushButton(tr("管理者として再起動"))
            b.clicked.connect(self.restart_as_admin)
            top.addWidget(b)
        top.addWidget(self.btn_refresh)
        lay.addLayout(top)
        split = QSplitter(Qt.Orientation.Vertical)
        self.disk_table = QTableWidget(0, 16)
        self.disk_table.setHorizontalHeaderLabels(
            ["PhysicalDrive", APP_HEADER, tr("メーカー"), tr("モデル"), tr("シリアル"), tr("容量"), tr("論理セクタ"), tr("物理セクタ"), tr("接続方式"),
             "HDD/SSD", TRIM_HEADER, VSS_HEADER, tr("パーティション"), "BitLocker", tr("読み取り専用"), tr("システム")])
        self.vol_table = QTableWidget(0, 11)
        self.vol_table.setHorizontalHeaderLabels(
            [tr("マウント"), tr("ラベル"), "FS", tr("容量"), TRIM_HEADER, VSS_HEADER, tr("物理ディスク"), "BitLocker", tr("システム"),
             APP_HEADER, tr("ボリュームGUID")])
        for t, (c_trim, c_vss, c_app) in ((self.disk_table, (10, 11, 1)), (self.vol_table, (4, 5, 9))):
            t.horizontalHeaderItem(c_vss).setToolTip(VSS_TIP)
            t.horizontalHeaderItem(c_trim).setToolTip(trim.SOURCE_NOTE)
            t.horizontalHeaderItem(c_app).setToolTip(APP_TIP)
        for t in (self.disk_table, self.vol_table):
            t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            t.verticalHeader().setVisible(False)
            t.verticalHeader().setDefaultSectionSize(t.fontMetrics().height() + 10)
        self.disk_table.itemSelectionChanged.connect(lambda: self._selected("disk"))
        self.vol_table.itemSelectionChanged.connect(lambda: self._selected("volume"))
        self.src_groups = []
        for title, table in ((tr("物理ディスク"), self.disk_table), (tr("論理ボリューム（ドライブレターなしを含む）"), self.vol_table)):
            g = QGroupBox(title)
            QVBoxLayout(g).addWidget(table)
            split.addWidget(g)
            self.src_groups.append(g)
        self.src_split = split
        self.disk_table.verticalScrollBar().rangeChanged.connect(lambda *_: self._update_disk_title())
        self.disk_table.model().rowsInserted.connect(lambda *_: self._update_disk_title())
        self.disk_table.model().rowsRemoved.connect(lambda *_: self._update_disk_title())
        det = QTabWidget()
        self.src_detail_tabs = det
        d1 = QWidget()
        dl = QVBoxLayout(d1)
        self.mode_label = QLabel(tr("取得元を選択してください"))
        self.mode_label.setWordWrap(True)
        self.mode_label.setStyleSheet("font-weight:bold")
        dl.addWidget(self.mode_label)
        self.detail = QTextBrowser()
        dl.addWidget(self.detail, 1)
        det.addTab(d1, tr("詳細"))
        self.tree_group = QGroupBox(tr("選択した媒体の構成（確認用）"))
        QVBoxLayout(self.tree_group)
        self.disk_tree = DiskTree()
        self.disk_tree.tree.setColumnWidth(0, 290)
        self.content_view = ContentView()
        tsplit = QSplitter(Qt.Orientation.Horizontal)
        tsplit.addWidget(self.disk_tree)
        tsplit.addWidget(self.content_view)
        tsplit.setChildrenCollapsible(False)
        tsplit.setSizes([400, 850])
        self.tree_group.layout().addWidget(tsplit)
        det.addTab(self.tree_group, tr("構成・中身"))
        self.btn_detach = QPushButton(tr("別ウインドウで開く"))
        self.btn_detach.clicked.connect(lambda: self._set_detail_detached(self.detail_win is None))
        det.setCornerWidget(self.btn_detach, Qt.Corner.TopRightCorner)
        det.setMinimumHeight(120)
        self.detail_win = None
        self.detail_bar = QWidget()
        bl = QHBoxLayout(self.detail_bar)
        bl.setContentsMargins(8, 4, 8, 4)
        bl.addWidget(QLabel(tr("詳細・構成・中身は別ウインドウに表示しています")))
        bl.addStretch()
        b = QPushButton(tr("元の画面に戻す"))
        b.clicked.connect(lambda: self._set_detail_detached(False))
        bl.addWidget(b)
        split.addWidget(det)
        split.setSizes([160, 160, 380])
        lay.addWidget(split)
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(150)
        self._fit_timer.timeout.connect(self._fit_source_tables)
        return w

    def _save_ui(self, vals: dict) -> None:
        self.settings.update(vals)
        try:
            s = config.load_settings(self.work_dir)
            s.update(vals)
            config.save_settings(self.work_dir, s)
        except OSError as e:
            self.statusBar().showMessage(tr("設定を保存できませんでした（{e}）。今回の起動中だけこの設定で動きます", e=e))

    def _detail_geometry(self) -> dict:
        return {"source_detail_geometry": bytes(self.detail_win.saveGeometry().toBase64()).decode("ascii")}

    def _set_detail_detached(self, on: bool, save: bool = True) -> None:
        det = self.src_detail_tabs
        if on and self.detail_win is None:
            win = DetailWindow(self)
            self.src_split.replaceWidget(2, self.detail_bar)
            self.detail_bar.show()
            win.layout().addWidget(det)
            det.show()
            geo = self.settings.get("source_detail_geometry")
            if not (geo and win.restoreGeometry(QByteArray.fromBase64(geo.encode("ascii")))):
                theme.free_window(win, 0.6)
            self.detail_win = win
            self.btn_detach.setText(tr("元の画面に戻す"))
            win.show()
        elif not on and self.detail_win is not None:
            geo = self._detail_geometry()
            win, self.detail_win = self.detail_win, None
            self.src_split.replaceWidget(2, det)
            det.show()
            self.btn_detach.setText(tr("別ウインドウで開く"))
            win.closing = True
            win.close()
            win.deleteLater()
            if save:
                self._save_ui(geo)
        else:
            return
        self._fit_source_tables()
        if save:
            self._save_ui({"source_detail_detached": on})

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if getattr(self, "_fit_timer", None) is not None:
            self._fit_timer.start()

    def _update_disk_title(self) -> None:
        g, t = self.src_groups[0], self.disk_table
        hidden = t.verticalScrollBar().maximum() > 0
        g.setTitle(tr("物理ディスク（{n} 台）", n=t.rowCount()) +
                   (tr(" — 一覧に入りきらない台があります。スクロールしてすべて確認してください") if hidden else ""))
        g.setStyleSheet("QGroupBox::title { color: #c62828; font-weight: bold; }" if hidden else "")

    def _fit_source_tables(self, disk_rows: int = 8, vol_rows: int = 5) -> None:
        total = sum(self.src_split.sizes())
        if total <= 0:
            return

        def need(g, t, cap):
            n = min(max(t.rowCount(), 1), cap)
            rh = t.rowHeight(0) if t.rowCount() else t.verticalHeader().defaultSectionSize()
            h = t.horizontalHeader().height() + rh * n + 2 * t.frameWidth() + t.horizontalScrollBar().sizeHint().height()
            return h + max(0, g.sizeHint().height() - t.sizeHint().height())

        (gd, gv), (td, tv) = self.src_groups, (self.disk_table, self.vol_table)
        rest_min = self.detail_bar.sizeHint().height() if self.detail_win is not None else self.src_detail_tabs.minimumHeight()
        vol_min = max(need(gv, tv, 1), gv.minimumSizeHint().height())
        disk = max(need(gd, td, 1), min(need(gd, td, disk_rows), total - rest_min - vol_min))
        left = max(0, total - disk - rest_min)
        vol = left if self.detail_win is not None else min(need(gv, tv, vol_rows), left)
        self.src_split.setSizes([disk, vol, max(0, total - disk - vol)])

    def restart_as_admin(self):
        import ctypes
        if getattr(sys, "frozen", False):
            exe, params = sys.executable, ""
        else:
            main = os.path.abspath(sys.modules["__main__"].__file__)
            exe, params = sys.executable, f'"{main}"'
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, os.path.dirname(exe), 1)
        if rc > 32:
            self.close()

    def refresh_inventory(self):
        self.btn_refresh.setEnabled(False)
        self.detail.setPlainText(tr("デバイスを列挙しています…"))
        self._inv_thread = QThread()
        self._inv = InventoryWorker()
        self._inv.moveToThread(self._inv_thread)
        self._inv_thread.started.connect(self._inv.run)
        self._inv.done.connect(self._inventory_done)
        self._inv.done.connect(self._inv_thread.quit)
        self._inv_thread.worker = self._inv
        keep_until_finished(self._inv_thread)
        self._inv_thread.start()

    def _inventory_done(self, disks, vols, err):
        self.btn_refresh.setEnabled(True)
        if err:
            self.detail.setPlainText(tr("列挙に失敗しました: {err}", err=err))
            return
        self.disks, self.vols = disks, vols
        self.defrag_info = getattr(self._inv, "defrag_info", None)
        self.smart.clear()
        self._detail_disk = None
        self.content_view.set_volumes(None)
        bl_by_disk: dict[int, list[str]] = {}
        for v in vols:
            txt = (v.bitlocker or {}).get("text", "")
            if (v.bitlocker or {}).get("encrypted"):
                for n in v.disk_numbers:
                    bl_by_disk.setdefault(n, []).append((v.mount_points or [v.guid_path[-12:]])[0])
        self.disk_table.setRowCount(len(disks))
        for r, d in enumerate(disks):
            ro = tr("OS属性:読み取り専用") if d.os_read_only else (tr("書き込み禁止メディア") if d.writable is False else
                                                           (tr("いいえ") if d.writable else tr("不明")))
            unknown = any((v.bitlocker or {}).get("encrypted") is None for v in vols if d.number in v.disk_numbers)
            raw_bl = getattr(d, "bitlocker_partitions", None)
            bl = tr("暗号化ボリュームあり: {vols}", vols=", ".join(bl_by_disk[d.number])) if d.number in bl_by_disk else \
                tr("暗号化パーティションあり: {parts}", parts=", ".join(f"#{n}" for n in raw_bl)) if raw_bl else \
                (tr("一部ボリューム判定不能") if unknown else tr("検出なし"))
            mine = volumes_of_disk(vols, d)
            vals = [d.number, APP_MARK if d.runs_app else "", d.vendor, d.model, d.serial, human(d.size),
                    d.logical_sector_size, d.physical_sector_size,
                    d.bus_type, d.media_kind, trim.disk_summary(mine), vss.disk_summary(mine),
                    tr("{style} {n}個", style=d.partition_style, n=len(d.partitions)), bl, ro, tr("はい") if d.is_system else ""]
            for c, v in enumerate(vals):
                self.disk_table.setItem(r, c, ro_item(v if v is not None else tr("不明"),
                                                      YELLOW if d.is_system and c == 15 else
                                                      ORANGE if d.runs_app and c == 1 else None))
        self.vol_table.setRowCount(len(vols))
        for r, v in enumerate(vols):
            vals = [", ".join(v.mount_points) or tr("(なし)"), v.label, v.filesystem, human(v.size),
                    (v.trim or {}).get("text", "-"), (v.vss or {}).get("text", "-"), ", ".join(map(str, v.disk_numbers)),
                    (v.bitlocker or {}).get("text", tr("不明")), tr("はい") if v.is_system else "",
                    APP_MARK if v.runs_app else "", v.guid_path]
            for c, x in enumerate(vals):
                self.vol_table.setItem(r, c, ro_item(x, ORANGE if v.runs_app and c == 9 else None))
        self.detail.setPlainText(tr("物理ディスク {nd} 台、ボリューム {nv} 個を検出しました。", nd=len(disks), nv=len(vols)))
        self.restore_tab.set_disks(disks, vols)
        QTimer.singleShot(0, self._fit_source_tables)

    def _selected(self, kind: str):
        if kind == "disk":
            rows = self.disk_table.selectionModel().selectedRows()
            if not rows:
                return
            self.vol_table.blockSignals(True)
            self.vol_table.clearSelection()
            self.vol_table.blockSignals(False)
            d = self.disks[rows[0].row()]
            self._select_disk(d)
        else:
            rows = self.vol_table.selectionModel().selectedRows()
            if not rows:
                return
            self.disk_table.blockSignals(True)
            self.disk_table.clearSelection()
            self.disk_table.blockSignals(False)
            self._select_volume(self.vols[rows[0].row()])

    def _select_disk(self, d: en.DiskInfo):
        fp = DiskFingerprint.from_disk(d)
        self.source = dict(disk_source(d, self.vols), system=d.is_system)
        mode = self.source["mode"]
        self.mode_label.setText(tr("{mode}。パーティションテーブルとパーティション外の領域を含む全セクタを取得します。", mode=jobmod.ACQ_MODE_TEXT[mode]))
        ok, why = fp.identifiable()
        lines = [f"<h3>{d.display_name}</h3>"]
        if not ok:
            lines.append("<p style='color:#b00000'><b>" + tr("識別不能: {why} — 取得できません", why=why) + "</b></p>")
        rows = [(tr("デバイスパス"), d.path), (tr("インターフェースパス"), d.interface_path), (tr("インスタンスID"), d.instance_id),
                *en.usb_rows(getattr(d, "usb", None)), (tr("メーカー"), d.vendor), (tr("モデル"), d.model), (tr("リビジョン"), d.revision), (tr("シリアル番号"), d.serial),
                (tr("固有ID(SHA-256)"), d.unique_id_digest), (tr("容量"), f"{human(d.size)} ({d.size} bytes)"),
                (tr("論理/物理セクタ"), f"{d.logical_sector_size} / {d.physical_sector_size}"),
                (tr("最大転送長"), d.max_transfer_length), (tr("接続方式"), d.bus_type), (tr("種別"), d.media_kind),
                (tr("パーティション形式"), f"{d.partition_style}  ID={d.disk_id}"),
                (tr("OS読み取り専用属性"), d.os_read_only), (tr("メディア書き込み可否"), d.writable), (tr("オフライン"), d.offline),
                (tr("システムディスク"), d.is_system), (APP_HEADER, APP_MARK if d.runs_app else ""), *history_rows(self.source, self.defrag_info)]
        head, lines = lines, []
        lines.append("<table>" + "".join(f"<tr><td><b>{a}</b></td><td>{b}</td></tr>" for a, b in rows) + "</table>")
        lines.append(tr("<p><b>パーティション</b></p><ul>"))
        for p in d.partitions:
            vol = next((v for v in self.vols if any(e["disk_number"] == d.number and e["offset"] == p["offset"]
                                                    for e in v.extents)), None)
            lines.append(f"<li>#{p['number']} offset={p['offset']} length={human(p['length'])} "
                         f"{p.get('gpt_type') or p.get('mbr_type')} {p.get('name', '')}"
                         f"{' → ' + ', '.join(vol.mount_points) + ' ' + vol.bitlocker.get('text', '') if vol else ''}</li>")
        lines.append("</ul>")
        for n in d.notes:
            lines.append(f"<p style='color:#8a5a00'>{n}</p>")
        for e in d.errors:
            lines.append("<p style='color:#888'>" + tr("取得できなかった情報: {e}", e=e) + "</p>")
        lines.append(tr("<p>書き込み防止: 本ツールは読み取り専用ハンドル（GENERIC_READ）でのみ開きます。"
                     "これはソフトウェア上の制御であり、ハードウェアライトブロッカーと同等ではありません。</p>"))
        self._detail_disk, self._detail_parts = d, (head, lines)
        self._render_disk_detail()
        self._show_tree([d])
        self.content_view.set_volumes(volumes_of_disk(self.vols, d), d)
        self._source_changed()

    def _render_disk_detail(self):
        d = self._detail_disk
        head, tail = self._detail_parts
        self.detail.setHtml("".join(head) + smart_view.detail_html(self.smart.request(d)) + "".join(tail))

    def _smart_ready(self, key, _st):
        d = self._detail_disk
        if d is not None and smart_view.disk_key(d) == key:
            self._render_disk_detail()

    def _select_volume(self, v: en.VolumeInfo):
        self._detail_disk = None
        bl = v.bitlocker or {}
        self.source = bp.volume_source(v, self.disks)
        self.source.update(media_history([v]), system=v.is_system)
        mode = self.source["mode"]
        locked = self.source["locked"]
        txt = jobmod.ACQ_MODE_TEXT[mode]
        if mode == "volume_bitlocker":
            txt += tr("。これは復号済みデータの取得であり、物理ディスク全体の完全取得ではありません。")
        if locked:
            txt += tr("  ※ロック中のため復号済み取得はできません。暗号化状態で取得する場合は物理ディスクを選択してください。")
        self.mode_label.setText(txt)
        rows = [(tr("ボリュームGUID"), v.guid_path), (tr("マウント"), ", ".join(v.mount_points) or tr("(なし)")),
                (tr("ラベル"), v.label), (tr("ファイルシステム"), v.filesystem), (tr("FSシリアル"), v.fs_serial),
                (tr("容量"), f"{human(v.size)} ({v.size} bytes)"), ("BitLocker", bl.get("text", tr("不明"))),
                (tr("BitLocker判定根拠"), ", ".join(bl.get("method", [])) or "-"),
                (tr("構成物理ディスク"), ", ".join(f"PhysicalDrive{n}" for n in v.disk_numbers)), *history_rows(self.source, self.defrag_info)]
        html = [f"<h3>{v.display_name}</h3><table>"]
        html += [f"<tr><td><b>{a}</b></td><td>{b}</td></tr>" for a, b in rows]
        html.append(tr("</table><p><b>エクステント</b></p><ul>"))
        html += [f"<li>PhysicalDrive{e['disk_number']} offset={e['offset']} length={human(e['length'])}</li>" for e in v.extents]
        html.append("</ul>")
        html += [f"<p style='color:#8a5a00'>{n}</p>" for n in v.notes]
        html += [f"<p style='color:#888'>{e}</p>" for e in v.errors]
        self.detail.setHtml("".join(html))
        nums = list(dict.fromkeys(list(v.disk_numbers) + [e["disk_number"] for e in v.extents]))
        self._show_tree([d for n in nums for d in self.disks if d.number == n])
        self.content_view.set_volumes([v])
        self._source_changed()

    def use_image_source(self, path: str):
        try:
            segs, notes = image_segments(os.path.abspath(path))
        except SegmentError as e:
            QMessageBox.critical(self, tr("既存 RAW イメージ"), str(e))
            return
        size = sum(os.path.getsize(p) for p in segs)
        self._detail_disk = None
        self.source = {"kind": "image", "mode": "image", "image_paths": segs, "label": os.path.basename(path),
                       "size": size, "sector_size": 512, "bitlocker_text": tr("対象外（イメージファイル）")}
        self.disk_table.clearSelection()
        self.vol_table.clearSelection()
        self.mode_label.setText(jobmod.ACQ_MODE_TEXT["image"])
        self.detail.setHtml("<h3>" + tr("既存 RAW イメージ") + "</h3><p>" + tr("{n} ファイル / {size} ({bytes} bytes)", n=len(segs), size=human(size), bytes=size) + "</p><ul>"
                            + "".join(f"<li>{p}</li>" for p in segs) + "</ul>"
                            + "".join(f"<p style='color:#8a5a00'>{n}</p>" for n in notes))
        self._show_tree([])
        self.content_view.set_volumes(None)
        self._source_changed()

    def _show_tree(self, disks: list):
        self.tree_group.setTitle(tr("選択した媒体の構成（確認用）") if len(disks) < 2 else
                                 tr("選択した媒体の構成（確認用）— {n} 台にまたがるため PhysicalDrive{num} を表示", n=len(disks), num=disks[0].number))
        self.disk_tree.set_disk(disks[0] if disks else None, self.vols if disks else None)

    def _source_changed(self):
        from .. import audit
        audit.stage("source_selected")
        self.bl_ctx = None
        self.bl_group.clear()
        if not self._mem_user_set:
            self.ck_memory_first.setChecked(bool((self.source or {}).get("system")))
        from ..device import pcinfo
        self.clock_group.setVisible(bool(self.source) and pcinfo.applies(self.source))
        if self.source and not self.ed_base.text():
            self.ed_base.setText(time.strftime("%Y%m%d_"))
        self.name_row.refresh_model()
        self.report = None
        self._update_start()

    # ------------------------------------------------------------------ settings tab
    def _build_settings_tab(self) -> QWidget:
        s = self.settings
        w = QWidget()
        lay = QHBoxLayout(w)
        left = QVBoxLayout()
        g = QGroupBox(tr("出力"))
        f = QFormLayout(g)
        self.cb_format = QComboBox()
        self.cb_format.addItems(["E01", "RAW", "AFF4"])
        self.cb_format.setCurrentText(s["format"])
        self.cb_comp = QComboBox()
        self.sp_level = QSpinBox()
        self.sp_level.setRange(1, 9)
        self.sp_level.setValue(s["level"])
        self.sp_seg = QSpinBox()
        self.sp_seg.setRange(0, 1 << 20)
        self.sp_seg.setSuffix(tr(" MiB (0=分割なし)"))
        self.sp_seg.setValue(s["segment_mb"])
        if "segment_mb" in s.get("org_applied", {}):
            self.sp_seg.setToolTip(tr("組織の既定値: {mb} MiB（{file}）", mb=s['org_applied']['segment_mb'], file=config.ORG_FILE))
        self.ed_dest = QLineEdit(s["dest_dir"])
        bd = QPushButton(tr("参照…"))
        bd.clicked.connect(lambda: self._pick_dir(self.ed_dest))
        row = QHBoxLayout()
        row.addWidget(self.ed_dest)
        row.addWidget(bd)
        self.ed_base = QLineEdit()
        self.name_row = NameRow(self.ed_base, model=lambda: (self.source or {}).get("model", ""))
        f.addRow(tr("イメージ形式"), self.cb_format)
        f.addRow(tr("圧縮方式"), self.cb_comp)
        f.addRow(tr("圧縮レベル"), self.sp_level)
        f.addRow(tr("分割サイズ"), self.sp_seg)
        f.addRow(tr("保存先フォルダ"), row)
        f.addRow(tr("ファイル名（拡張子なし）"), self.name_row)
        self.aff4_dist = QListWidget()
        self.aff4_dist.setMaximumHeight(80)
        drow = QHBoxLayout()
        self.btn_dist_add, self.btn_dist_del = QPushButton(tr("分散保存先を追加…")), QPushButton(tr("削除"))
        self.btn_dist_add.clicked.connect(self._add_dist)
        self.btn_dist_del.clicked.connect(self._remove_dist)
        self.aff4_dist.itemSelectionChanged.connect(self._dist_buttons)
        sc = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.aff4_dist)
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(self._remove_dist)
        drow.addWidget(self.btn_dist_add)
        drow.addWidget(self.btn_dist_del)
        self.lbl_dist = QLabel(tr("AFF4 分散保存（2 か所以上指定時のみ有効。独立した物理保存先を指定してください）"))
        self.lbl_dist.setWordWrap(True)
        f.addRow(self.lbl_dist)
        f.addRow(self.aff4_dist)
        f.addRow(drow)
        self.cb_format.currentTextChanged.connect(self._format_changed)
        self._format_changed(s["format"])
        idx = self.cb_comp.findData(s["compression"])
        if idx >= 0:
            self.cb_comp.setCurrentIndex(idx)
        left.addWidget(g)
        g5 = QGroupBox(tr("ケース情報（E01 ヘッダー / AFF4 メタデータ）"))
        f5 = QFormLayout(g5)
        self.ed_case, self.ed_evid, self.ed_exam, self.ed_desc, self.ed_notes = (QLineEdit() for _ in range(5))
        self.ed_exam.setText(s.get("examiner", ""))
        self.evid_row = EvidenceRow(self.ed_desc, self.ed_base)
        for lab, ed in ((tr("事件番号"), self.ed_case), (tr("証拠番号"), self.ed_evid), (tr("担当者"), self.ed_exam),
                        (tr("証拠名（Description）"), self.evid_row), (tr("備考"), self.ed_notes)):
            f5.addRow(lab, ed)
        f5.addRow(case_note_label())
        left.addWidget(g5)
        g2 = QGroupBox(tr("作業領域"))
        f2 = QFormLayout(g2)
        self.ed_work = QLineEdit(s["work_dir"] or self.work_dir)
        self.ed_log = QLineEdit(s["log_dir"] or self.log_dir)
        self.ck_log_to_dest = QCheckBox(tr("ログをイメージの保存先フォルダに保存する"))
        self.ck_log_to_dest.setChecked(bool(s.get("log_to_dest", True)))
        f2.addRow(self.ck_log_to_dest)
        for ed, lab in ((self.ed_work, tr("作業フォルダ（一時・設定・キャッシュ）")), (self.ed_log, tr("ログ保存先"))):
            r = QHBoxLayout()
            r.addWidget(ed)
            b = QPushButton(tr("参照…"))
            b.clicked.connect(lambda _=False, e=ed: self._pick_dir(e))
            r.addWidget(b)
            f2.addRow(lab, r)
            if ed is self.ed_log:
                self.btn_log_pick = b
        self._custom_log = self.ed_log.text()
        self.ck_log_to_dest.toggled.connect(self._log_mode_changed)
        self.ed_dest.textChanged.connect(self._sync_log_to_dest)
        self._log_mode_changed(self.ck_log_to_dest.isChecked())
        left.addWidget(g2)
        gp = QGroupBox(tr("電源"))
        vp = QVBoxLayout(gp)
        self.ck_awake = QCheckBox(tr("起動中は PC をスリープさせない（画面の消灯は可）"))
        self.ck_awake.setChecked(bool(s.get("prevent_sleep", True)))
        self.ck_awake.toggled.connect(self._apply_awake)
        vp.addWidget(self.ck_awake)
        note = QLabel(tr("取得・検証・ベンチマークの実行中は、この設定に関係なく常にスリープを止めます。"
                      "蓋を閉じる・電源ボタン・手動のスリープは止めません。"))
        note.setWordWrap(True)
        vp.addWidget(note)
        left.addWidget(gp)
        left.addWidget(self._build_announce_box())
        left.addStretch()
        right = QVBoxLayout()
        g3 = QGroupBox(tr("性能"))
        f3 = QFormLayout(g3)
        self.sp_qd = QSpinBox()
        self.sp_qd.setRange(1, 64)
        self.sp_qd.setValue(s["queue_depth"])
        self.sp_workers = QSpinBox()
        self.sp_workers.setRange(1, 64)
        self.sp_workers.setValue(s["workers"])
        self.sp_buf = QSpinBox()
        self.sp_buf.setRange(32, 8192)
        self.sp_buf.setSuffix(" MiB")
        self.sp_buf.setValue(s["buffer_mb"])
        self.sp_block = QComboBox()
        for mb in (1, 2, 4, 8, 16):
            self.sp_block.addItem(f"{mb} MiB", mb)
        self.sp_block.setCurrentIndex(self.sp_block.findData(s["block_mb"]))
        f3.addRow(tr("読み込みキュー深度"), self.sp_qd)
        f3.addRow(tr("圧縮ワーカー数"), self.sp_workers)
        f3.addRow(tr("バッファ上限"), self.sp_buf)
        f3.addRow(tr("読み込みブロック"), self.sp_block)
        self.ck_autotune = QCheckBox(tr("取得中に自動最適化する（圧縮ワーカー数・キュー深度を実測で調整）"))
        self.ck_autotune.setChecked(bool(s.get("auto_tune_physical", True)))
        f3.addRow(self.ck_autotune)
        f3.addRow(QLabel(tr("HDD はキュー深度 1〜2、NVMe SSD は 8 以上が目安です。")))
        right.addWidget(g3)
        g4 = QGroupBox(tr("ハッシュ・検証"))
        v4 = QVBoxLayout(g4)
        self.ck_md5, self.ck_sha1, self.ck_sha256 = QCheckBox("MD5"), QCheckBox(tr("SHA-1（E01 digest に格納）")), QCheckBox("SHA-256")
        for ck in (self.ck_md5, self.ck_sha1, self.ck_sha256):
            v4.addWidget(ck)
        apply_hash_defaults(self.ck_md5, self.ck_sha1, self.ck_sha256, self._org_hashes())
        self.ck_verify = QCheckBox(tr("取得後にイメージを再読込して検証する"))
        self.ck_verify.setChecked(s["verify"])
        self.ck_indep = QCheckBox(tr("独立リーダー（E01: libewf / AFF4: pyaff4）で検証する（検証は並列実行。AFF4 は実測 約150MB/s）"))
        self.ck_indep.setChecked(s["verify_independent"])
        self.ck_container = QCheckBox(tr("検証のとき、イメージファイルごとのハッシュも計算する（ファイルをもう一度読むので時間がかかります）"))
        self.ck_container.setChecked(s.get("verify_container_hashes", True))
        v4.addWidget(self.ck_verify)
        v4.addWidget(self.ck_indep)
        v4.addWidget(self.ck_container)
        right.addWidget(g4)
        gm = QGroupBox(tr("メモリ保全（任意）"))
        vm = QVBoxLayout(gm)
        self.ck_memory_first = QCheckBox(tr("ディスクの取得の前にメモリも保全する（同じ保存先に <ファイル名>.mem）"))
        self.ck_memory_first.toggled.connect(self._memory_first_changed)
        self._mem_user_set = False
        self.ck_memory_first.clicked.connect(lambda: setattr(self, "_mem_user_set", True))
        vm.addWidget(self.ck_memory_first)
        mnote = QLabel(tr("稼働中の PC から取得するときに、ディスクより先に物理メモリを保存します。メモリの保全に失敗しても、"
                       "結果をログに記録してディスクの取得は続行します。保存先は Windows が入っているディスク以外にしてください。"))
        mnote.setWordWrap(True)
        vm.addWidget(mnote)
        right.addWidget(gm)
        gb = QGroupBox("BitLocker")
        vb = QVBoxLayout(gb)
        self.ck_bitlocker = QCheckBox(tr("BitLocker の回復キーを取得する"))
        self.ck_bitlocker.setChecked(True)
        self.ck_bitlocker.toggled.connect(self._memory_first_changed)
        vb.addWidget(self.ck_bitlocker)
        bnote = QLabel(tr("取得対象のディスク（ボリューム）の BitLocker 回復パスワードと外部キーを、読み取りのみで取得し、"
                       "保存先に <ファイル名>.bitlocker.txt（外部キーは <ファイル名>.<ID>.BEK）として別ファイルに保存します。"
                       "通常のログには回復パスワードを記録しません。保護・ロックなどの設定は一切変更しません。"))
        bnote.setWordWrap(True)
        vb.addWidget(bnote)
        right.addWidget(gb)
        self.clock_group = g6 = QGroupBox(tr("時刻の照合（PC の時計のずれ）"))
        v6 = QVBoxLayout(g6)
        self.clock_check = ClockCheck(ntp=True)
        v6.addWidget(self.clock_check)
        right.addWidget(g6)
        g6.setVisible(False)
        right.addStretch()
        lay.addLayout(left, 3)
        lay.addLayout(right, 2)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(w)
        return scroll

    def _build_announce_box(self) -> QWidget:
        s = self.settings
        g = QGroupBox(tr("終了の知らせ"))
        f = QFormLayout(g)
        self.ck_announce = QCheckBox(tr("保全が終わったら音で知らせる（物理・論理・メモリ・レスキュー保全）"))
        self.ck_announce.setChecked(bool(s.get("announce", True)))
        f.addRow(self.ck_announce)
        self.cb_announce_lang = QComboBox()
        self.cb_announce_lang.addItem(tr("英語"), "en")
        self.cb_announce_lang.addItem(tr("日本語"), "ja")
        self.cb_announce_lang.setCurrentIndex(max(0, self.cb_announce_lang.findData(s.get("announce_language", "en"))))
        f.addRow(tr("知らせる言語"), self.cb_announce_lang)
        self.ck_announce_name = QCheckBox(tr("イメージ名も読み上げる（声が入っている PC のみ）"))
        self.ck_announce_name.setChecked(bool(s.get("announce_name", True)))
        f.addRow(self.ck_announce_name)
        self.ck_announce_ext = QCheckBox(tr("拡張子（.E01 など）も読み上げる"))
        self.ck_announce_ext.setChecked(bool(s.get("announce_ext", True)))
        f.addRow(self.ck_announce_ext)
        self.cb_announce_voice = QComboBox()
        f.addRow(tr("イメージ名を読む声"), self.cb_announce_voice)
        self.btn_announce_test = QPushButton(tr("試しに鳴らす"))
        self.btn_announce_test.clicked.connect(
            lambda: self.announcer.play("done", self.ed_base.text().strip() or "IMG"))
        f.addRow(self.btn_announce_test)
        self._fill_announce_voices()
        self._announce_enable()
        for sig in (self.ck_announce.toggled, self.ck_announce_name.toggled, self.ck_announce_ext.toggled,
                    self.cb_announce_voice.currentIndexChanged):
            sig.connect(self._announce_changed)
        self.cb_announce_lang.currentIndexChanged.connect(self._announce_lang_changed)
        return g

    def _fill_announce_voices(self):
        lang = self.cb_announce_lang.currentData()
        names = self.announcer.voice_names(lang)
        self.cb_announce_voice.blockSignals(True)
        self.cb_announce_voice.clear()
        self.cb_announce_voice.addItems(names)
        want = self.settings.get("announce_voice_" + lang, "")
        if want in names:
            self.cb_announce_voice.setCurrentIndex(names.index(want))
        self.cb_announce_voice.blockSignals(False)

    def _announce_enable(self):
        on = self.ck_announce.isChecked()
        for wdg in (self.cb_announce_lang, self.ck_announce_name, self.btn_announce_test):
            wdg.setEnabled(on)
        for wdg in (self.ck_announce_ext, self.cb_announce_voice):
            wdg.setEnabled(on and self.ck_announce_name.isChecked() and self.cb_announce_voice.count() > 0)

    def _announce_lang_changed(self, _i: int):
        self._fill_announce_voices()
        self._announce_changed()

    def _announce_changed(self, *_):
        self._announce_enable()
        lang = self.cb_announce_lang.currentData()
        vals = {"announce": self.ck_announce.isChecked(), "announce_language": lang,
                "announce_name": self.ck_announce_name.isChecked(), "announce_ext": self.ck_announce_ext.isChecked()}
        if self.cb_announce_voice.currentText():
            vals["announce_voice_" + lang] = self.cb_announce_voice.currentText()
        self.settings.update(vals)
        try:
            s = config.load_settings(self.work_dir)
            s.update(vals)
            config.save_settings(self.work_dir, s)
        except OSError as e:
            self.statusBar().showMessage(tr("設定を保存できませんでした（{e}）。今回の起動中だけこの設定で動きます", e=e))

    def _format_changed(self, fmt):
        self.cb_comp.clear()
        for key, lab in COMPRESSIONS[fmt]:
            self.cb_comp.addItem(lab, key)
        self.sp_level.setEnabled(fmt != "RAW")
        self.sp_seg.setEnabled(fmt != "AFF4")
        for wdg in (self.aff4_dist, self.lbl_dist, self.btn_dist_add):
            wdg.setEnabled(fmt == "AFF4")
        self._dist_buttons()
        self.report = None
        if hasattr(self, "btn_start"):
            self._update_start()

    def _org_hashes(self) -> list[str] | None:
        return self.settings.get("org_applied", {}).get("hashes")

    def _memory_first_changed(self, _on: bool):
        self.report = None
        if hasattr(self, "btn_start"):
            self._update_start()

    def _log_mode_changed(self, on: bool):
        if on:
            if self.ed_log.isEnabled():
                self._custom_log = self.ed_log.text()
            self.ed_log.setText(self.ed_dest.text())
        else:
            self.ed_log.setText(self._custom_log)
        self.ed_log.setEnabled(not on)
        self.btn_log_pick.setEnabled(not on)

    def _sync_log_to_dest(self, text: str):
        if self.ck_log_to_dest.isChecked():
            self.ed_log.setText(text)

    def log_dir_for(self, dest: str) -> str:
        """ログの保存先。「保存先フォルダに保存する」がオンなら各タブの保存先フォルダ、オフなら ed_log。"""
        return dest.strip() if self.ck_log_to_dest.isChecked() else self.ed_log.text().strip()

    def log_settings(self) -> dict:
        custom = self._custom_log if self.ck_log_to_dest.isChecked() else self.ed_log.text()
        return {"log_dir": custom.strip(), "log_to_dest": self.ck_log_to_dest.isChecked()}

    def _pick_dir(self, ed: QLineEdit):
        d = QFileDialog.getExistingDirectory(self, tr("フォルダを選択"), ed.text())
        if d:
            ed.setText(os.path.normpath(d))
            self.report = None

    def _make_folder_drops(self, native: bool) -> list:
        def setter(ed, after=None):
            def put(d):
                if not ed.isEnabled() or ed.isReadOnly():
                    return
                ed.setText(d)
                if after:
                    after()
            return put

        def add_dist(d):
            if not any(self.aff4_dist.item(i).text().lower() == d.lower() for i in range(self.aff4_dist.count())):
                self.aff4_dist.addItem(d)
                self.aff4_dist.setCurrentRow(self.aff4_dist.count() - 1)

        targets = [(self.ed_dest, setter(self.ed_dest, lambda: setattr(self, "report", None))),
                   (self.ed_work, setter(self.ed_work, lambda: setattr(self, "report", None))),
                   (self.ed_log, setter(self.ed_log, lambda: setattr(self, "report", None))),
                   (self.aff4_dist, add_dist),
                   (self.memory_tab.ed_dest, setter(self.memory_tab.ed_dest)),
                   (self.logical_tab.ed_dest, setter(self.logical_tab.ed_dest)),
                   (self.rescue_tab.ed_dest, setter(self.rescue_tab.ed_dest)),
                   (self.convert_tab.ed_dest, setter(self.convert_tab.ed_dest)),
                   (self.restore_tab.ed_log, setter(self.restore_tab.ed_log, self.restore_tab.fill_targets)),
                   (self.org_tab.ed_dest, setter(self.org_tab.ed_dest))]
        return [dropfiles.FolderDrop(self, w, cb, native) for w, cb in targets]

    def _add_dist(self):
        d = QFileDialog.getExistingDirectory(self, tr("分散保存先フォルダ"))
        if d:
            self.aff4_dist.addItem(os.path.normpath(d))
            self.aff4_dist.setCurrentRow(self.aff4_dist.count() - 1)

    def _remove_dist(self):
        rows = sorted({self.aff4_dist.row(i) for i in self.aff4_dist.selectedItems()}, reverse=True)
        if not rows and self.aff4_dist.currentRow() >= 0:
            rows = [self.aff4_dist.currentRow()]
        for r in rows:
            self.aff4_dist.takeItem(r)
        self._dist_buttons()

    def _dist_buttons(self):
        lst = self.aff4_dist
        self.btn_dist_del.setEnabled(lst.isEnabled() and lst.count() > 0 and
                                     (bool(lst.selectedItems()) or lst.currentRow() >= 0))

    def _hashes(self) -> list[str]:
        return [n for ck, n in ((self.ck_md5, "md5"), (self.ck_sha1, "sha1"), (self.ck_sha256, "sha256")) if ck.isChecked()]

    def build_spec(self) -> dict:
        fmt = self.cb_format.currentText()
        comp = self.cb_comp.currentData()
        dests = [self.aff4_dist.item(i).text() for i in range(self.aff4_dist.count())] if fmt == "AFF4" else []
        out = {"format": fmt, "dest_dir": self.ed_dest.text().strip(), "base_name": self.ed_base.text().strip(),
               "compression": comp, "level": self.sp_level.value(),
               "segment_size": self.sp_seg.value() << 20 if fmt != "AFF4" else 0}
        if len(dests) >= 2:
            out["destinations"] = dests
        spec = {
            "source": dict(self.source or {}),
            "output": out,
            "perf": {"block_size": self.sp_block.currentData() << 20, "queue_depth": self.sp_qd.value(),
                     "workers": self.sp_workers.value(), "buffer_mb": self.sp_buf.value(),
                     "auto_tune": self.ck_autotune.isChecked()},
            "hashes": self._hashes(),
            "verify": self.ck_verify.isChecked(),
            "verify_independent": self.ck_indep.isChecked(),
            "verify_container_hashes": self.ck_container.isChecked(),
            "memory_first": {"enabled": self.ck_memory_first.isChecked(), "hashes": self.memory_tab.hashes()},
            "scan_memory": True,
            "bitlocker_keys": self.ck_bitlocker.isChecked(),
            "bitlocker_targets": bp.targets_for_source(self.source, self.vols),
            "case": {"case_number": self.ed_case.text(), "evidence_number": self.ed_evid.text(),
                     "examiner": self.ed_exam.text(), "description": self.ed_desc.text(), "notes": self.ed_notes.text()},
            "clock_check": self.clock_check.value() if not self.clock_group.isHidden() else None,
            "ntp": self.clock_check.ntp_enabled() and not self.clock_group.isHidden(),
            "work_dir": self.ed_work.text().strip(),
            "log_dir": self.log_dir_for(self.ed_dest.text()),
        }
        if self.bl_ctx and (self.source or {}).get("kind") == "disk":
            spec["bitlocker_plan"] = self.bl_ctx["plan"]
        return spec

    # ------------------------------------------------------------------ safety tab
    def _build_safety_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        top = QHBoxLayout()
        self.btn_check = QPushButton(tr("安全確認を実行"))
        self.btn_check.clicked.connect(self.run_safety)
        self.lbl_overall = QLabel(tr("未実行"))
        f = QFont()
        f.setPointSize(12)
        f.setBold(True)
        self.lbl_overall.setFont(f)
        top.addWidget(self.btn_check)
        top.addWidget(self.lbl_overall)
        top.addStretch()
        lay.addLayout(top)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.safety_table = QTableWidget(0, 6)
        self.safety_table.setHorizontalHeaderLabels([tr("判定"), tr("区分"), tr("項目"), tr("内容"), tr("物理ディスク"), tr("パス")])
        self.safety_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.safety_table.verticalHeader().setVisible(False)
        self.safety_table.itemSelectionChanged.connect(self._safety_detail)
        self.confirm_view = QTextBrowser()
        split.addWidget(self.safety_table)
        split.addWidget(self.confirm_view)
        split.setSizes([760, 480])
        lay.addWidget(split, 1)
        from .bitlocker_view import BitLockerPlanPanel
        self.bl_group = BitLockerPlanPanel()
        lay.addWidget(self.bl_group)
        self.safety_notes = QPlainTextEdit()
        self.safety_notes.setReadOnly(True)
        self.safety_notes.setMaximumHeight(110)
        lay.addWidget(self.safety_notes)
        bottom = QHBoxLayout()
        self.ck_confirm = QCheckBox(tr("取得対象のディスク番号・モデル名・シリアル番号・容量を目視で確認しました"))
        self.ck_confirm.stateChanged.connect(self._update_start)
        self.btn_start = QPushButton(tr("取得開始"))
        self.btn_start.setMinimumHeight(40)
        self.btn_start.clicked.connect(self.start_acquisition)
        bottom.addWidget(self.ck_confirm)
        bottom.addStretch()
        bottom.addWidget(self.btn_start)
        lay.addLayout(bottom)
        self._update_start()
        return w

    def _tab_changed(self, i):
        if self.tabs.widget(i) is self.tabs.widget(2) and self.source and self.report is None:
            self.run_safety()

    def _bitlocker_evaluate(self) -> list:
        """BitLocker rows (never blocking) and, for a disk source, how its unlocked BitLocker volumes are taken."""
        self.bl_ctx = None
        self.bl_group.clear()
        src = self.source or {}
        targets = bp.targets_for_source(src, self.vols)
        if not targets:
            return []
        states, items = bp.evaluate(targets, self.bl_provider)
        vols = bp.readable(states) if src.get("kind") == "disk" else []
        if not vols:
            return items
        fp = src.get("fingerprint") or {}
        disk = next((d for d in self.disks if d.number == fp.get("number")), None)
        rname, rmb = bp.disk_speed(disk)
        dest = self.ed_dest.text().strip()
        res = self.resolver or checks.Resolver()
        try:
            loc = res.resolve(dest) if dest else None
        except Exception:
            loc = None
        wname, wmb = bp.location_speed(loc, self.disks)
        try:
            free = jobmod._dest_volume_info(dest)[1] if dest else None
        except Exception:
            free = None
        mode = self.settings.get("bitlocker_unconfirmed", bp.DEFAULT_MODE)
        size_gb = int(self.settings.get("bitlocker_size_gb") or bp.DEFAULT_SIZE_GB)
        plan = bp.make_plan(vols, self.vols, self.disks, int(src.get("size") or 0), fp.get("number"), mode, size_gb)
        self.bl_ctx = {"plan": plan}
        total = bp.normal_total(plan)
        self.bl_group.set_info(
            [tr("{name}（{size}）", name=s.display, size=human(s.size)) if s.size else s.display for s in vols],
            bp.mode_label(mode, size_gb),
            bp.mode_text(mode, size_gb), total, bp.estimate_text(bp.estimate_seconds(total, rmb, wmb)), free,
            tr("所要時間の前提: 取得元 {rname}（{rmb} MB/s）・保存先 {wname}（{wmb} MB/s）の遅い方",
               rname=rname, rmb=rmb, wname=wname, wmb=wmb), most=bp.max_total(plan))
        return items

    def run_safety(self, *_):
        self.report = None
        self.ck_confirm.setChecked(False)
        if not self.source:
            self.lbl_overall.setText(tr("取得元が選択されていません"))
            self._update_start()
            return
        spec = self.build_spec()
        problems = []
        if not spec["output"]["dest_dir"]:
            problems.append(tr("保存先フォルダを指定してください"))
        if not spec["output"]["base_name"] or any(c in spec["output"]["base_name"] for c in '\\/:*?"<>|'):
            problems.append(tr("ファイル名が不正です"))
        if not spec["hashes"]:
            problems.append(tr("ハッシュ方式を1つ以上選択してください"))
        if self.source.get("locked") and self.source["kind"] == "volume":
            problems.append(tr("ロック中の BitLocker ボリュームは復号済み取得できません（物理ディスクを選択してください）"))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            bl_items = self._bitlocker_evaluate()
            spec = self.build_spec()
            src_spec, _ = jobmod.build_source_spec(spec)
            dests = spec["output"].get("destinations") or [spec["output"]["dest_dir"]]
            rep = checks.run_checks(src_spec, [d for d in dests if d], jobmod.work_paths(spec), self.resolver,
                                    jobmod.planned_outputs(spec))
            rep.items += jobmod.output_checks(spec)
            rep.items += usb_wb.notice_items(spec["source"])
            rep.items += defrag_pause.notice_items(spec["source"])
            if spec["memory_first"]["enabled"]:
                from ..memory import job as memjob
                rep.items.append(memjob.preview_item(spec))
            rep.items = bl_items + rep.items
        finally:
            QApplication.restoreOverrideCursor()
        for p in problems:
            rep.add(tr("設定"), tr("入力"), checks.UNSAFE, p)
        self.report = rep
        self.spec_checked = spec
        self.safety_table.setRowCount(len(rep.items))
        for r, it in enumerate(rep.items):
            col = STATUS_COLOR[it.status]
            vals = [f"{it.status} ({checks.STATUS_JA[it.status]})", it.category, it.label, it.message,
                    ", ".join(f"PD{n}" for n in it.disks), it.path]
            for c, v in enumerate(vals):
                self.safety_table.setItem(r, c, ro_item(v, col))
        ov = rep.overall
        self.lbl_overall.setText(tr("総合判定: {ov}（{ja}）", ov=ov, ja=checks.STATUS_JA[ov]) +
                                 ("" if rep.can_start else tr("  — 取得開始できません")))
        self.lbl_overall.setStyleSheet("color:#006000" if rep.can_start else "color:#b00000")
        self.confirm_view.setHtml(self._confirm_html(spec))
        self._update_start()

    def _safety_detail(self):
        rows = self.safety_table.selectionModel().selectedRows() if self.report else []
        if rows:
            it = self.report.items[rows[0].row()]
            self.safety_notes.setPlainText("\n".join([it.message, it.path] + it.notes))

    def _confirm_html(self, spec) -> str:
        s, o = spec["source"], spec["output"]
        fp = s.get("fingerprint") or {}
        ws = s.get("write_state") or {}
        rows = [
            (tr("取得対象"), s.get("label")), (tr("物理ディスク番号"), fp.get("number", "-") if s["kind"] == "disk" else
                                        ", ".join(str(e[0]) for e in (s.get("volume_fingerprint") or {}).get("extents", []))),
            (tr("モデル名"), s.get("model", "-")), (tr("シリアル番号"), s.get("serial", "-")),
            (tr("容量"), f"{human(s.get('size'))} ({s.get('size')} bytes)"),
            (tr("セクタサイズ"), f"{fp.get('logical_sector_size', '-')} / {fp.get('physical_sector_size', '-')}"),
            (tr("実行ファイル"), k.main_module_path()), (tr("保存先"), ", ".join(o.get("destinations") or [o["dest_dir"]])),
            (tr("作業領域"), spec["work_dir"]), (tr("ログ保存先"), spec["log_dir"]),
            ("BitLocker", s.get("bitlocker_text", "-")), *(history_rows(s, self.defrag_info) if "vss_text" in s else []),
            (tr("取得方式"), jobmod.ACQ_MODE_TEXT.get(s.get("mode"), "-")),
            (tr("イメージ形式"), o["format"]), (tr("圧縮方式"), tr("{comp} (レベル {level})", comp=o['compression'], level=o['level'])),
            (tr("分割サイズ"), human(o["segment_size"]) if o.get("segment_size") else tr("分割なし")),
            (tr("ハッシュ方式"), ", ".join(h.upper() for h in spec["hashes"])),
            (tr("取得後の検証"), (tr("する（独立リーダー）") if spec["verify_independent"] else tr("する（内蔵リーダー）")) if spec["verify"] else tr("しない")),
            (tr("メモリ保全"), tr("ディスクの取得の前に物理メモリも保全する（{path}）", path=f"{o['dest_dir']}\\{o['base_name']}.mem")
             if spec["memory_first"]["enabled"] else tr("しない")),
            (tr("BitLocker 回復キー"), tr("取得する（{path} に別保存。通常のログには記録しません）", path=f"{o['dest_dir']}\\{o['base_name']}.bitlocker.txt")
             if spec.get("bitlocker_keys") else tr("取得しない")),
            (tr("BitLocker ボリュームの取り方"), self._plan_text(spec.get("bitlocker_plan"))),
            (tr("書き込み防止状態"), tr("読み取り専用ハンドルで開きます。OS読み取り専用属性={osro}、メディア書き込み可否={mw}、USB ライトブロッカー={wb}、自動マウント={am}、USB メモリの読み取り拒否={rr}。"
                            "ソフトウェア上の状態であり、ハードウェアライトブロッカーと同等ではありません。",
                            osro=ws.get('os_read_only', '-'), mw=ws.get('media_writable', '-'),
                            wb=ws.get('usb_write_blocker', '-'), am=ws.get('automount', '-'),
                            rr=ws.get('removable_deny_read', '-'))),
        ]
        cell = lambda v: html.escape(str(v)).replace("\n", "<br>")
        return tr("<h3>取得開始前の確認</h3><table cellpadding=3>") + "".join(
            f"<tr><td valign=top><b>{cell(a)}</b></td><td>{cell(b)}</td></tr>" for a, b in rows) + "</table>"

    @staticmethod
    def _plan_text(plan: dict | None) -> str:
        if not plan:
            return tr("対象なし（通常の取得）")
        vols = ", ".join(", ".join(v.get("mount_points") or []) or v.get("suffix", "") for v in plan.get("volumes", []))
        return tr("{title}（対象ボリューム: {vols}）", title=bp.mode_title(plan.get("mode"), plan.get("size_gb")), vols=vols)

    def _update_start(self, *_):
        can = bool(self.report and self.report.can_start and self.proc is None)
        self.ck_confirm.setEnabled(can)
        if not can and self.ck_confirm.isChecked():
            self.ck_confirm.blockSignals(True)
            self.ck_confirm.setChecked(False)
            self.ck_confirm.blockSignals(False)
        self.btn_start.setEnabled(can and self.ck_confirm.isChecked())

    # ------------------------------------------------------------------ run
    def start_acquisition(self):
        spec = self.build_spec()
        if not spec["hashes"]:
            QMessageBox.warning(self, APP_NAME, tr("ハッシュ方式を1つ以上選択してください"))
            return
        if not check_names(self, spec["output"]["base_name"], spec["case"]["description"]):
            return
        if spec != getattr(self, "spec_checked", None):
            QMessageBox.warning(self, APP_NAME, tr("安全確認の後に設定が変更されました。安全確認をやり直してください。"))
            self.report = None
            self._update_start()
            return
        if QMessageBox.question(self, APP_NAME, tr("次の媒体の取得を開始します。\n\n{label}\n容量: {size}\nシリアル: {serial}\n",
                                   label=spec['source'].get('label'), size=human(spec['source'].get('size')),
                                   serial=spec['source'].get('serial', '-'))
                                + (tr("メモリ保全: 取得の前に {name}.mem も保存します\n", name=spec['output']['base_name'])
                                   if spec["memory_first"]["enabled"] else "")
                                + (tr("BitLocker の取り方: {plan}\n", plan=self._plan_text(spec['bitlocker_plan']))
                                   if spec.get("bitlocker_plan") else "")
                                + tr("\nよろしいですか？")) != QMessageBox.StandardButton.Yes:
            return
        # The mount topology can change between the safety check and the start (e.g. the
        # destination or work/log folder is remounted onto the source disk).  Re-verify the
        # source identity and every write location now, BEFORE creating any folder or saving
        # settings, and refuse if the picture is no longer safe.
        try:
            recheck_src, _ = jobmod.build_source_spec(spec)
            recheck_dests = [d for d in (spec["output"].get("destinations") or [spec["output"]["dest_dir"]]) if d]
            recheck = checks.run_checks(recheck_src, recheck_dests, jobmod.work_paths(spec), self.resolver,
                                        jobmod.planned_outputs(spec))
            recheck.items += jobmod.output_checks(spec)
        except Exception as e:
            recheck = None
        if recheck is None or not recheck.can_start:
            QMessageBox.warning(self, APP_NAME, tr("開始直前の再確認で安全な状態を確認できませんでした"
                                "（マウント状態などの変化の可能性）。作業フォルダーの作成・設定保存は行っていません。"
                                "安全確認をやり直してください。"))
            self.report = None
            self._update_start()
            return
        from .. import audit
        audit.stage("acquisition_start")
        work = spec["work_dir"]
        for sub in ("tmp", "engine", "cache"):
            os.makedirs(os.path.join(work, sub), exist_ok=True)
        s = dict(self.settings)
        s.update({"format": spec["output"]["format"], "compression": spec["output"]["compression"],
                  "level": spec["output"]["level"], "segment_mb": self.sp_seg.value(), "dest_dir": spec["output"]["dest_dir"],
                  "queue_depth": self.sp_qd.value(), "workers": self.sp_workers.value(), "buffer_mb": self.sp_buf.value(),
                  "block_mb": self.sp_block.currentData(), "hashes": spec["hashes"], "verify": spec["verify"],
                  "verify_independent": spec["verify_independent"], "examiner": self.ed_exam.text(),
                  "verify_container_hashes": spec["verify_container_hashes"],
                  "prevent_sleep": self.ck_awake.isChecked(),
                  "auto_tune_physical": self.ck_autotune.isChecked(),
                  "work_dir": work})
        s.update(self.log_settings())
        self.settings.update(self.log_settings())
        self.save_settings(s)
        self.top.setCurrentIndex(0)
        self.tabs.setCurrentIndex(3)
        self.prog_log.clear()
        self.lbl_advice.hide()
        self.t_start = time.time()
        self.last = None
        self.result = None
        self.stage = ""
        self.acquired_files = []
        self.acquired_sets = {}
        self._acq_announced = False
        self._cancel_sent = False
        self._set_view_enabled()
        self.btn_cancel.setText(tr("取得中止"))
        self.launch_engine(spec, self._on_event, self._on_finished)
        if self.proc is None:           # not started: _on_finished(-1) has already shown why
            return
        self.btn_cancel.setEnabled(True)
        self._update_start()

    def save_settings(self, s: dict) -> None:
        """Always into the folder read at start-up (next to the program), whatever work folder is chosen: settings
        saved in a chosen work folder would never be read again."""
        work = self.ed_work.text().strip()
        if work:
            s = dict(s, work_dir=work)
            self.settings["work_dir"] = work
        try:
            config.save_settings(self.work_dir, s)
        except OSError:
            pass

    def launch_engine(self, spec, on_event, on_finished):
        work = spec["work_dir"]
        for sub_dir in ("tmp", "engine"):
            os.makedirs(os.path.join(work, sub_dir), exist_ok=True)
        self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        tmp = os.path.join(work, "tmp")
        env.insert("TEMP", tmp)
        env.insert("TMP", tmp)
        env.insert("PYTHONDONTWRITEBYTECODE", "1")
        if not getattr(sys, "frozen", False):
            src_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            env.insert("PYTHONPATH", src_root)
        self.proc.setProcessEnvironment(env)
        self.proc.setWorkingDirectory(os.path.join(work, "engine"))
        self._buf = b""
        self._on_event_cb = on_event
        self.proc.readyReadStandardOutput.connect(self._read_engine)
        self.proc.finished.connect(lambda *_: defrag_pause.restore_leftover())
        self.proc.finished.connect(lambda code, st: on_finished(code))
        if getattr(sys, "frozen", False):
            self.proc.start(sys.executable, ["--engine"])
        else:
            self.proc.start(sys.executable, ["-m", "simager.engine.main"])
        if not self.proc.waitForStarted(10000):
            err = self.proc.errorString()
            self.proc = None
            QMessageBox.critical(self, APP_NAME, tr("取得エンジンを起動できませんでした: {err}", err=err))
            on_finished(-1)
            return
        self.proc.write((json.dumps(spec, ensure_ascii=False) + "\n").encode("utf-8"))

    def _read_engine(self):
        self._buf += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            if line.strip():
                try:
                    self._on_event_cb(json.loads(line.decode("utf-8")))
                except ValueError:
                    pass

    def cancel(self):
        if not self.proc:
            return
        if self.stage == "verify":
            self.proc.write(b"skip_verify\n")
            self.btn_cancel.setEnabled(False)
            self.lbl_stage.setText(tr("検証を止めています…"))
            return
        if QMessageBox.question(self, APP_NAME, tr("取得を中止しますか？（イメージは不完全として残ります）")) \
                == QMessageBox.StandardButton.Yes:
            self.proc.write(b"cancel\n")
            self._cancel_sent = True
            self.btn_cancel.setEnabled(False)

    def _set_view_enabled(self):
        on = bool(getattr(self, "acquired_files", None))
        for b in (self.btn_view, self.btn_view_result, self.btn_verify_result):
            b.setEnabled(on)

    def _pick_acquired(self, act) -> None:
        files = getattr(self, "acquired_files", None) or []
        if len(files) > 1:
            menu = QMenu(self)
            for f in files:
                menu.addAction(os.path.basename(f), lambda f=f: act(f))
            btn = self.sender() if isinstance(self.sender(), QPushButton) else None
            menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()) if btn else self.cursor().pos())
        elif files:
            act(files[0])

    def verify_acquired(self, path: str | None = None) -> None:
        if path is None:
            self._pick_acquired(self.verify_acquired)
            return
        logs = [p for p in ((self.result or {}).get("log_files") or []) if p.lower().endswith(".log.json")]
        self.top.setCurrentWidget(self.verify_tab)
        self.verify_tab.prefill(path, logs[0] if logs else None, self.acquired_sets.get(path, ()))

    def show_acquired_contents(self, path: str | None = None):
        from .image_content import ImageContentDialog
        files = getattr(self, "acquired_files", None) or []
        if path is None:
            if len(files) > 1:
                menu = QMenu(self)
                for f in files:
                    menu.addAction(os.path.basename(f), lambda f=f: self.show_acquired_contents(f))
                btn = self.sender() if isinstance(self.sender(), QPushButton) else None
                menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()) if btn else self.cursor().pos())
                return None
            if not files:
                return None
            path = files[0]
        self._viewers = [d for d in self._viewers if d.isVisible()]
        dlg = ImageContentDialog(path, self, extra=[f for f in self.acquired_sets.get(path, ()) if f != path])
        self._viewers.append(dlg)
        dlg.show()
        return dlg

    # ------------------------------------------------------------------ progress tab
    def _build_progress_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.lbl_stage = QLabel(tr("待機中"))
        f = QFont()
        f.setPointSize(12)
        f.setBold(True)
        self.lbl_stage.setFont(f)
        lay.addWidget(self.lbl_stage)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        lay.addWidget(self.bar)
        self.lbl_advice = QLabel()
        self.lbl_advice.setWordWrap(True)
        self.lbl_advice.setStyleSheet("padding:8px;font-weight:bold;background:#fff3c4;border:1px solid #e0b000")
        self.lbl_advice.hide()
        lay.addWidget(self.lbl_advice)
        grid = QGridLayout()
        self.pv = {}
        names = [("done", tr("取得済み容量")), ("total", tr("総容量")), ("pct", tr("進捗率")), ("rspeed", tr("読み込み速度")),
                 ("wspeed", tr("書き込み速度")), ("avg", tr("平均取得速度")), ("ratio", tr("圧縮率")), ("cpu", tr("CPU 使用率")),
                 ("mem", tr("メモリ使用量")), ("eta", tr("推定残り時間")), ("errors", tr("読み取りエラー数")), ("hash", tr("ハッシュ計算状況")),
                 ("bufs", tr("バッファ使用")), ("elapsed", tr("経過時間")), ("finish", tr("取得完了予定")),
                 ("verify", tr("検証")), ("autotune", tr("自動最適化"))]
        for i, (key, lab) in enumerate(names):
            grid.addWidget(QLabel(lab + ":"), i // 2, (i % 2) * 2)
            v = QLabel("-")
            v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(v, i // 2, (i % 2) * 2 + 1)
            self.pv[key] = v
        lay.addLayout(grid)
        self.prog_log = QPlainTextEdit()
        self.prog_log.setReadOnly(True)
        lay.addWidget(self.prog_log)
        self.btn_cancel = QPushButton(tr("取得中止"))
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel)
        self.btn_view = QPushButton(tr("中身を確認"))
        self.btn_view.setToolTip(tr("取得したイメージの中のファイルを一覧で表示します（検証中も使えます）"))
        self.btn_view.setEnabled(False)
        self.btn_view.clicked.connect(lambda: self.show_acquired_contents())
        self._viewers: list = []
        row = QHBoxLayout()
        row.addWidget(self.btn_cancel, 1)
        row.addWidget(self.btn_view)
        lay.addLayout(row)
        return w

    def _on_event(self, ev: dict):
        t = ev.get("type")
        if t == "stage":
            self.stage = ev.get("stage", "")
            self.last = None
            if self.stage != "acquire":
                self.lbl_advice.hide()
            if self.stage == "verify":
                self.btn_cancel.setText(tr("検証を止める（取得は完了済み）"))
                self.btn_cancel.setEnabled(self.proc is not None)
            elif self.btn_cancel.text() != tr("取得中止"):
                self.btn_cancel.setText(tr("取得中止"))
                self.btn_cancel.setEnabled(self.proc is not None and not self._cancel_sent)
            self.lbl_stage.setText(ev.get("text", ""))
            self.prog_log.appendPlainText(f"{time.strftime('%H:%M:%S')} {ev.get('text')}")
        elif t == "log":
            self.prog_log.appendPlainText(f"{time.strftime('%H:%M:%S')} {ev.get('message')}")
        elif t == "progress":
            self._show_progress(ev)
        elif t == "dest_advice":
            self.lbl_advice.setText(dest_advice.message(ev, bool(ev.get("aff4"))))
            self.lbl_advice.show()
            self.announcer.play("dest_slow", "")
        elif t == "memory_progress":
            tot = ev.get("total") or 1
            done = ev.get("bytes", 0)
            self.bar.setValue(min(1000, int(done / tot * 1000)))
            label = tr("BitLocker の鍵を探索中") if ev.get("phase") == "keyscan" else tr("メモリ保全")
            self.lbl_stage.setText(tr("{label} {pct:.1f}%  {mbps:,.1f} MB/s", label=label, pct=min(100.0, done / tot * 100),
                                      mbps=done / (ev.get('elapsed') or 1) / 1e6))
        elif t == "verify_progress":
            tot = ev.get("total") or 1
            done, el = ev["bytes"], ev.get("elapsed") or 0
            self.bar.setValue(int(done / tot * 1000))
            speed = done / el if el else 0
            eta = (tot - done) / speed if speed else None
            txt = tr("検証中 {pct:.1f}%  {mbps:,.1f} MB/s  経過 {el}", pct=done / tot * 100, mbps=speed / 1e6,
                     el=fmt_hms(el))
            if eta is not None:
                txt += tr("  残り {eta}  完了予定 {fin}", eta=fmt_hms(eta),
                          fin=fmt_finish(eta))
            self.lbl_stage.setText(txt)
            self.pv["verify"].setText(txt)
        elif t == "acquired":
            files = ev.get("files") or []
            if files and files[0] not in self.acquired_files:
                self.acquired_files.append(files[0])
            if files:
                self.acquired_sets[files[0]] = list(files)
            self._set_view_enabled()
            if ev.get("final", True) and ev.get("verify") and not self._acq_announced:
                self._acq_announced = True
                self.announcer.play(acquired_outcome(ev.get("status")),
                                    os.path.basename(self.acquired_files[0]) if self.acquired_files else "")
        elif t == "verify_skipped":
            self.lbl_stage.setText(tr("検証を止めました"))
        elif t == "result":
            self.result = ev["result"]
        elif t == "engine_error":
            self.prog_log.appendPlainText(f"{time.strftime('%H:%M:%S')}" + tr(" エンジン内部エラー: {msg}", msg=ev.get('message')))

    def _show_progress(self, s: dict):
        now = s["elapsed"]
        total = s["total"] or 1
        done = s["bytes_done"]
        if self.last:
            dt = max(now - self.last["elapsed"], 1e-3)
            self.pv["rspeed"].setText(f"{(s['bytes_read'] - self.last['bytes_read']) / dt / 1e6:,.1f} MB/s")
            self.pv["wspeed"].setText(f"{(s['bytes_out'] - self.last['bytes_out']) / dt / 1e6:,.1f} MB/s")
        self.last = s
        avg = done / now if now else 0
        self.bar.setValue(int(done / total * 1000))
        self.pv["done"].setText(human(done))
        self.pv["total"].setText(human(total))
        self.pv["pct"].setText(f"{done / total * 100:.2f} %")
        self.pv["avg"].setText(f"{avg / 1e6:,.1f} MB/s")
        self.pv["ratio"].setText(f"{s['bytes_out'] / done:.3f}" if done else "-")
        self.pv["cpu"].setText(tr("{pct:.1f} %（全コア比）", pct=s.get('cpu_percent', 0)))
        self.pv["mem"].setText(human(s.get("rss")))
        self.pv["eta"].setText(fmt_hms((total - done) / avg) if avg else "-")
        self.pv["finish"].setText(fmt_finish((total - done) / avg) + tr("（この後に検証があります）") if avg else "-")
        self.pv["errors"].setText(str(s["read_errors"]))
        self.pv["errors"].setStyleSheet("color:#b00000;font-weight:bold" if s["read_errors"] else "")
        self.pv["hash"].setText("  ".join(f"{n.upper()} {v / total * 100:.1f}%" for n, v in s["hashed"].items()))
        self.pv["bufs"].setText(f"{s['buffers_in_use']} / {s['buffers_total']}")
        self.pv["elapsed"].setText(fmt_hms(now))
        at = s.get("autotune")
        self.pv["autotune"].setText(
            tr("{state} / 律速: {bn} / 圧縮ワーカー {w} / キュー深度 {qd}", state=at.get('state'),
               bn=at.get('bottleneck_text'), w=s.get('workers'), qd=s.get('queue_depth')) if at else tr("無効"))

    def _on_finished(self, code):
        from .. import audit
        audit.stage("acquisition_finished")
        self.proc = None
        self.btn_cancel.setEnabled(False)
        r = self.result
        if not r:
            self.lbl_stage.setText(tr("取得エンジンが異常終了しました（終了コード {code}）", code=code))
            self.result_view.setPlainText(tr("取得エンジンから結果が返りませんでした。イメージは不完全として扱ってください。"))
            self.top.setCurrentIndex(0)
            self.tabs.setCurrentIndex(4)
            self._update_start()
            self._announce_end(None)
            return
        st = r.get("status")
        vs = r.get("verification", {}).get("status", "NOT_VERIFIED")
        shown = verify_shown(vs)
        self.lbl_stage.setText(tr("{status} / 検証 {vs}", status=STATUS_JA.get(st, st), vs=vs) if shown
                               else STATUS_JA.get(st, st))
        self.result_view.setPlainText(text_report(r))
        cont_bad = container_problems(r)
        good = st == "COMPLETE" and vs != "FAIL" and not cont_bad
        warn = st in ("COMPLETE_WITH_ERRORS", "PARTIAL_PARTS") or (st == "COMPLETE" and vs != "FAIL" and bool(cont_bad))
        ver = r.get("verification", {})
        acq_s = (r.get("pipeline") or {}).get("elapsed")
        times = []
        if acq_s:
            times.append(tr("取得 {t}", t=fmt_hms(acq_s)))
        if shown and ver.get("elapsed") and ver.get("started"):
            times.append(tr("検証 {t}（完了 {fin}）", t=fmt_hms(ver['elapsed']),
                            fin=ver.get('finished', '')[-8:]))
        head = headline(r)
        res_text = (tr("結果: {status}　／　検証: {ver}", status=STATUS_JA.get(st, st), ver=VERIFY_JA.get(vs, vs)) if shown
                    else tr("結果: {status}", status=STATUS_JA.get(st, st)))
        extra = []
        risk = r.get("bitlocker_decrypted_at_risk") or []
        unconfirmed = [d["volume"] for d in r.get("bitlocker_decisions") or []
                       if d.get("decrypted") and not d.get("confirmed", True) and d["volume"] not in risk]
        if unconfirmed:
            extra.append(tr("注意: ディスクを開く鍵を確かめられなかったため、Windows が復号した状態で取得したボリュームがあります（{vols}）",
                            vols=", ".join(unconfirmed)))
        if r.get("bitlocker_ranges"):
            omitted = bp.omitted_bytes(r)
            extra.append(tr("物理ディスク全体のイメージ: 作成なし（暗号化されたまま読まなかった部分 合計 {size}）",
                            size=human(omitted)) if omitted else tr("物理ディスク全体のイメージ: 作成なし"))
        extra += cont_bad
        important = []
        if r.get("bitlocker_decrypted_at_risk"):
            important.append(tr("【重要】鍵を確かめられず、復号した状態のイメージが検証に合格していないボリュームがあります（{vols}）。"
                                "電源を切る前に取り直しを検討してください", vols=", ".join(r["bitlocker_decrypted_at_risk"])))
            warn, good = warn or good, False
        if times:
            extra.append(tr("所要時間: {times}", times=tr("\u3000").join(times)))
        lines = ([head] if head else []) + important + [res_text] + extra
        if important:
            self.result_banner.setTextFormat(Qt.TextFormat.RichText)
            self.result_banner.setText("<br>".join(
                f'<span style="color:{IMPORTANT_COLOR}">{html.escape(x)}</span>' if x in important else html.escape(x)
                for x in lines))
        else:
            self.result_banner.setTextFormat(Qt.TextFormat.PlainText)
            self.result_banner.setText("\n".join(lines))
        self.result_banner.setStyleSheet("padding:8px;font-size:14pt;font-weight:bold;background:" +
                                         ("#dcf5dc" if good else "#fff3c4" if warn else "#ffd6d6"))
        self.top.setCurrentIndex(0)
        self.tabs.setCurrentIndex(4)
        self.report = None
        self._update_start()
        self._set_view_enabled()
        self._announce_end(r)

    def _announce_end(self, r):
        if self._acq_announced:
            key = verify_outcome(r)
            if key:
                self.announcer.play(key, image_name(r), queue=True)
        else:
            self.announcer.notify(r)

    # ------------------------------------------------------------------ result tab
    def _build_result_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.result_banner = QLabel(tr("まだ取得していません"))
        self.btn_view_result = QPushButton(tr("中身を確認"))
        self.btn_view_result.setToolTip(tr("取得したイメージの中のファイルを一覧で表示します"))
        self.btn_view_result.setEnabled(False)
        self.btn_view_result.clicked.connect(lambda: self.show_acquired_contents())
        self.btn_verify_result = QPushButton(tr("イメージ検証"))
        self.btn_verify_result.setToolTip(tr("取得したイメージと取得ログの照合値を入れた状態で「イメージ検証」タブを開きます"))
        self.btn_verify_result.setEnabled(False)
        self.btn_verify_result.clicked.connect(lambda: self.verify_acquired())
        head = QHBoxLayout()
        head.addWidget(self.result_banner, 1)
        head.addWidget(self.btn_view_result, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.btn_verify_result, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)
        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        f = QFont("MS Gothic")
        f.setStyleHint(QFont.StyleHint.Monospace)
        self.result_view.setFont(f)
        lay.addWidget(self.result_view)
        return w

    def closeEvent(self, e):
        if self.proc is not None:
            if self._closing:
                e.ignore()
                return
            if QMessageBox.question(self, APP_NAME, tr("取得中です。中止して終了しますか？")) != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            # no time limit: the engine still has to give back what it changed (driver, SCT ERC, write blocker...)
            self._closing = True
            self.proc.finished.connect(lambda *_: QTimer.singleShot(0, self.close))
            self.proc.write(b"cancel\n")
            self.statusBar().showMessage(tr("取得エンジンを安全に停止しています。止まりしだい終了します（USB を抜かずにお待ちください）"))
            e.ignore()
            return
        if self.detail_win is not None:
            self._save_ui(self._detail_geometry())
            self.detail_win.closing = True
            self.detail_win.close()
        self.writeblock_tab.ask_disable_on_exit()
        self.writeblock_tab.shutdown()
        self.app_awake.stop()
        if self.file_drop is not None:
            self.file_drop.close()
            self.verify_drop.close()
        for fd in self.folder_drops:
            fd.close()
        self.verify_tab.shutdown_viewers()
        for d in self._viewers:
            d.close()
        for tree in (self.disk_tree, self.rescue_tab.disk_tree, self.content_view, self.rescue_tab.content_view):
            tree.shutdown()
        self.smart.shutdown()
        th = getattr(self, "_inv_thread", None)
        if th is not None and th.isRunning():
            th.quit()
            th.wait(10000)
        e.accept()

    def showEvent(self, e):
        super().showEvent(e)
        if self.file_drop is not None:
            QTimer.singleShot(0, self.file_drop.refresh)
            QTimer.singleShot(0, self.verify_drop.refresh)
        for fd in self.folder_drops:
            QTimer.singleShot(0, fd.refresh)

    def _apply_awake(self, on: bool):
        if on:
            self.app_awake.start()
        else:
            self.app_awake.stop()
