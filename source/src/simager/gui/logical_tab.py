"""Logical acquisition tab (AFF4-L): files / folders / drives -> .aff4 + manifest."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                             QInputDialog, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
                             QProgressBar, QPushButton, QScrollArea, QSpinBox, QSplitter, QTabWidget, QVBoxLayout, QWidget)

from ..timefmt import fmt_finish, fmt_hms
from .. import APP_NAME, config
from ..acqlog.report import VERIFY_JA, human
from ..device import bitlocker_plan as bp
from ..i18n import tr
from ..logical.job import STATUS_JA, all_on_this_pc, planned_outputs, source_spec, text_report
from ..safety import checks
from .announce import headline
from .clock_check import ClockCheck
from .naming import EvidenceRow, NameRow, case_note_label, check_names, org_or_default
from .safety_view import CheckThread, SafetyPanel
from .threads import keep_until_finished
from .verify_stop import VerifyStop, end_texts

NOTE = (tr("論理保全は AFF4-L 1.1 形式で保存します。所有者・ACL・属性など AFF4-L に項目がない情報は "
        "manifest.json / manifest.csv に記録します。"
        "稼働中の Windows から取得する場合、OS 自体によるアクセス日時の更新等は防げません。"))
GREEN, YELLOW, RED = "#dcf5dc", "#fff3c4", "#ffd6d6"




def format_eta(s: dict) -> str:
    sec = s.get("eta_seconds")
    if sec is None:
        return tr("計算中")
    txt = fmt_hms(sec)
    low, high = s.get("eta_low"), s.get("eta_high")
    if low is not None and high is not None:
        txt = tr("{low} ～ {high}（中心 {mid}）", low=fmt_hms(low), high=fmt_hms(high), mid=txt)
    if s.get("eta_lower_bound"):
        txt = tr("少なくとも {t}", t=txt)
    if s.get("eta_rough"):
        txt += tr("（概算）")
    if s.get("eta_provisional"):
        txt += tr("（列挙中のため暫定）")
    return txt


def safety_text(d: dict) -> str:
    lines = [tr("総合判定: {v}", v=d.get('overall'))]
    for i in d.get("items", []):
        lines.append(f"[{i.get('status')}] {i.get('category')} / {i.get('label')}: {i.get('message')}"
                     + (f"  path={i['path']}" if i.get("path") else "")
                     + (f"  disks={i['disks']}" if i.get("disks") else ""))
        lines += [f"      - {n}" for n in i.get("notes", [])]
    return "\n".join(lines)


def list_drives() -> list[str]:
    if hasattr(os, "listdrives"):
        try:
            return list(os.listdrives())
        except OSError:
            pass
    return [f"{c}:\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")]


def logical_report(spec: dict, resolver=None, bl_provider=None) -> checks.SafetyReport:
    """The same inputs LogicalJob passes to checks.run_checks, plus input problems."""
    res = resolver or checks.Resolver()
    n = lambda p: os.path.normpath(os.path.abspath(p)) if p else p
    o = spec["output"]
    sp = {"output": dict(o, dest_dir=n(o["dest_dir"]))}
    sources = [n(p) for p in spec["sources"]]
    rep = checks.run_checks(source_spec(sources, res), [sp["output"]["dest_dir"]],
                            checks.standard_work_paths(n(spec["work_dir"]), n(spec["log_dir"])), res,
                            planned_outputs(sp), base_name=o["base_name"])
    if sources:
        rep.items = bp.notice_items_for_paths(sources, res, bl_provider) + rep.items
    else:
        rep.add(tr("設定"), tr("入力"), checks.UNSAFE, tr("取得元（ファイル・フォルダ・ドライブ）を追加してください"))
    if not o["dest_dir"]:
        rep.add(tr("設定"), tr("入力"), checks.UNSAFE, tr("保存先フォルダを指定してください"))
    if not o["base_name"] or any(c in o["base_name"] for c in '\\/:*?"<>|'):
        rep.add(tr("設定"), tr("入力"), checks.UNSAFE, tr("ファイル名が不正です"))
    return rep


class SourceList(QListWidget):
    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)

    def add_path(self, p: str) -> None:
        p = os.path.normpath(p)
        if not any(self.item(i).text().lower() == p.lower() for i in range(self.count())):
            self.addItem(p)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self.add_path(u.toLocalFile())
        e.acceptProposedAction()


class LogicalTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.result = None
        self.last = None
        self.engine_error = ""
        self.report = None
        self.spec_checked = None
        self.resolver = None
        self.bl_provider = None
        self._token = 0
        self._threads: list[CheckThread] = []
        self._check_specs: dict = {}
        s = mw.settings
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        page = QWidget()
        page_lay = QVBoxLayout(page)
        cols = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        page_lay.addLayout(cols, 1)
        scroll.setWidget(page)
        self.source_page = scroll

        g = QGroupBox(tr("取得元（ファイル・フォルダ・ドライブ。ドラッグ＆ドロップ可）"))
        v = QVBoxLayout(g)
        self.sources = SourceList()
        self.sources.setMinimumHeight(110)
        v.addWidget(self.sources, 1)
        row = QHBoxLayout()
        for text, fn in ((tr("ファイルを追加…"), self.add_files), (tr("フォルダを追加…"), self.add_folder),
                         (tr("ドライブを追加…"), self.add_drive), (tr("削除"), self.remove_selected)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        v.addLayout(row)
        left.addWidget(g, 1)

        g = QGroupBox(tr("出力"))
        f = QFormLayout(g)
        self.ed_dest = QLineEdit(s.get("logical_dest_dir", ""))
        bd = QPushButton(tr("参照…"))
        bd.clicked.connect(self.pick_dest)
        r = QHBoxLayout()
        r.addWidget(self.ed_dest)
        r.addWidget(bd)
        self.ed_base = QLineEdit(time.strftime("%Y%m%d_"))
        self.name_row = NameRow(self.ed_base)
        self.cb_comp = QComboBox()
        for key, lab in (("deflate", tr("Deflate（標準）")), ("snappy", "Snappy"), ("none", tr("なし"))):
            self.cb_comp.addItem(lab, key)
        i = self.cb_comp.findData(s.get("logical_compression", "deflate"))
        self.cb_comp.setCurrentIndex(max(0, i))
        self.sp_level = QSpinBox()
        self.sp_level.setRange(1, 9)
        self.sp_level.setValue(1)
        f.addRow(tr("保存先フォルダ"), r)
        f.addRow(tr("ファイル名（拡張子なし）"), self.name_row)
        f.addRow(tr("圧縮"), self.cb_comp)
        f.addRow(tr("圧縮レベル"), self.sp_level)
        left.addWidget(g)

        g = QGroupBox(tr("作業フォルダ・ログ保存先"))
        f = QFormLayout(g)
        shared = QLabel(tr("物理保全タブの設定を共用します。ログは「保存先フォルダに保存する」設定に従います。"))
        shared.setWordWrap(True)
        f.addRow(shared)
        self.ro_work, self.ro_log = QLineEdit(), QLineEdit()
        for ed, lab in ((self.ro_work, tr("作業フォルダ")), (self.ro_log, tr("ログ保存先"))):
            ed.setReadOnly(True)
            f.addRow(lab, ed)
        self.ro_work.setText(mw.ed_work.text())
        mw.ed_work.textChanged.connect(self.ro_work.setText)
        for sig in (mw.ed_log.textChanged, mw.ck_log_to_dest.toggled, self.ed_dest.textChanged):
            sig.connect(self.sync_log_display)
        self.sync_log_display()
        left.addWidget(g)

        g = QGroupBox(tr("ハッシュ・検証"))
        v = QVBoxLayout(g)
        self.ck_md5, self.ck_sha1, self.ck_sha256 = QCheckBox(tr("MD5（必須）")), QCheckBox("SHA-1"), QCheckBox(tr("SHA-256（必須）"))
        for ck in (self.ck_md5, self.ck_sha256):
            ck.setChecked(True)
            ck.setEnabled(False)
        self.ck_sha1.setChecked("sha1" in org_or_default(mw.settings, "logical_hashes"))
        self.ck_verify = QCheckBox(tr("取得後に再読込して検証（内蔵リーダー + pyaff4 独立実装）"))
        self.ck_verify.setChecked(True)
        for w in (self.ck_md5, self.ck_sha1, self.ck_sha256, self.ck_verify):
            v.addWidget(w)
        right.addWidget(g)

        g = QGroupBox("BitLocker")
        v = QVBoxLayout(g)
        self.ck_bitlocker = QCheckBox(tr("BitLocker の回復キーを取得する"))
        self.ck_bitlocker.setChecked(True)
        v.addWidget(self.ck_bitlocker)
        bn = QLabel(tr("取得元があるボリュームの回復パスワード・外部キーを読み取りのみで取得し、保存先に別ファイル"
                    "（<ファイル名>.bitlocker.txt）として保存します。通常のログには記録しません。"))
        bn.setWordWrap(True)
        v.addWidget(bn)
        right.addWidget(g)

        g = QGroupBox(tr("自動最適化"))
        v = QVBoxLayout(g)
        self.ck_auto = QCheckBox(tr("取得中に自動最適化する"))
        self.ck_auto.setChecked(bool(s.get("logical_auto_tune", True)))
        v.addWidget(self.ck_auto)
        f = QFormLayout()
        self.sp_mem = QSpinBox()
        self.sp_mem.setRange(256, 16384)
        self.sp_mem.setSuffix(" MiB")
        self.sp_mem.setValue(min(16384, max(256, int(s.get("logical_buffer_mb", 1024)))))
        self.ck_mem_auto = QCheckBox(tr("自動（推奨）"))
        self.ck_mem_auto.setChecked(bool(s.get("logical_memory_auto", True)))
        self.sp_mem.setEnabled(not self.ck_mem_auto.isChecked())
        self.ck_mem_auto.toggled.connect(lambda on: self.sp_mem.setEnabled(not on))
        mem_row = QWidget()
        hb = QHBoxLayout(mem_row)
        hb.setContentsMargins(0, 0, 0, 0)
        hb.addWidget(self.sp_mem)
        hb.addWidget(self.ck_mem_auto)
        hb.addStretch()
        f.addRow(tr("メモリ上限"), mem_row)
        v.addLayout(f)
        self.fixed_box = QWidget()
        ff = QFormLayout(self.fixed_box)
        ff.setContentsMargins(0, 0, 0, 0)
        cpus = os.cpu_count() or 4
        self.sp_workers = {}
        for key, lab, val in (("read", tr("読込ワーカー"), 2), ("metadata", tr("メタデータワーカー"), 2),
                              ("enumerate", tr("列挙ワーカー"), 1), ("compress", tr("圧縮ワーカー"), max(1, min(cpus - 1, 4)))):
            sp = QSpinBox()
            sp.setRange(1, 32)
            sp.setValue(val)
            self.sp_workers[key] = sp
            ff.addRow(tr("{name}（固定値）", name=lab), sp)
        v.addWidget(self.fixed_box)
        self.ck_auto.toggled.connect(lambda on: self.fixed_box.setVisible(not on))
        self.fixed_box.setVisible(not self.ck_auto.isChecked())
        right.addWidget(g)

        g = QGroupBox(tr("ケース情報"))
        f = QFormLayout(g)
        self.ed_case, self.ed_evid, self.ed_exam, self.ed_desc, self.ed_notes = (QLineEdit() for _ in range(5))
        self.ed_exam.setText(s.get("examiner", ""))
        self.evid_row = EvidenceRow(self.ed_desc, self.ed_base)
        for lab, ed in ((tr("事件番号"), self.ed_case), (tr("証拠番号"), self.ed_evid), (tr("担当者"), self.ed_exam),
                        (tr("証拠名（Description）"), self.evid_row), (tr("備考"), self.ed_notes)):
            f.addRow(lab, ed)
        f.addRow(case_note_label())
        right.addWidget(g)
        self.clock_group = g6 = QGroupBox(tr("時刻の照合（PC の時計のずれ）"))
        v6 = QVBoxLayout(g6)
        self.clock_check = ClockCheck(ntp=True)
        v6.addWidget(self.clock_check)
        right.addWidget(g6)
        g6.setVisible(False)
        right.addStretch()

        note = QLabel(NOTE)
        note.setWordWrap(True)
        page_lay.addWidget(note)
        self.tabs.addTab(scroll, tr("1. 取得元・取得設定"))

        self.safety = SafetyPanel(tr("取得元・保存先を確認しました"))
        self.safety.run_clicked.connect(self.run_safety)
        self.safety.ck_confirm.stateChanged.connect(self.refresh_start)
        self.btn_start = QPushButton(tr("取得開始"))
        self.btn_start.setMinimumHeight(40)
        self.btn_start.clicked.connect(self.start)
        self.safety.add_action(self.btn_start)
        self.safety_page = self.safety
        self.tabs.addTab(self.safety, tr("2. 安全確認・取得開始"))

        pg = QWidget()
        pv_lay = QVBoxLayout(pg)
        self.lbl_stage = QLabel(tr("待機中"))
        bold = QFont()
        bold.setPointSize(12)
        bold.setBold(True)
        self.lbl_stage.setFont(bold)
        pv_lay.addWidget(self.lbl_stage)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        pv_lay.addWidget(self.bar)
        split = QSplitter(Qt.Orientation.Horizontal)
        pw = QWidget()
        grid = QGridLayout(pw)
        self.pv = {}
        names = [("total_files", tr("総ファイル数")), ("done_files", tr("処理済み件数")), ("total_bytes", tr("総容量")),
                 ("done_bytes", tr("処理済み容量")), ("fps", "files/sec"), ("lps", tr("論理スループット")),
                 ("rd", tr("速度 Read")), ("hs", tr("速度 Hash")), ("cm", tr("速度 Compression")), ("wr", tr("速度 Write")),
                 ("meta", tr("メタデータ処理速度")), ("eta", "ETA"), ("at_state", tr("自動最適化 状態")),
                 ("at_bn", tr("現在のボトルネック")), ("workers", tr("ワーカー数")), ("queues", tr("キュー")),
                 ("block", tr("読込バッファ")), ("mem", tr("メモリ使用/上限")), ("cpu", "CPU"), ("counts", tr("失敗・変更あり・未取得")),
                 ("comp", tr("構成")), ("media", tr("取得元媒体・保存先")), ("machine", tr("メモリ上限・資源"))]
        for key, lab in names:
            lb = QLabel(lab + ":")
            lb.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            val = QLabel("-")
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.pv[key] = val
            r = grid.rowCount()
            grid.addWidget(lb, r, 0)
            grid.addWidget(val, r, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(grid.rowCount(), 1)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(pw)
        gp = QGroupBox(tr("進捗"))
        QVBoxLayout(gp).addWidget(sc)
        split.addWidget(gp)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        gl = QGroupBox(tr("ログ"))
        QVBoxLayout(gl).addWidget(self.log_view)
        split.addWidget(gl)
        split.setSizes([620, 620])
        pv_lay.addWidget(split, 1)
        row = QHBoxLayout()
        self.btn_cancel = QPushButton(tr("中止"))
        self.btn_cancel.setMinimumHeight(40)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel)
        self.vstop = VerifyStop(self, ("ntp", "hash", "verify"))
        self.acquired_file: str | None = None
        self.btn_view = QPushButton(tr("中身を確認"))
        self.btn_view.setToolTip(tr("取得したイメージの中のファイルを一覧で表示します"))
        self.btn_view.setEnabled(False)
        self.btn_view.clicked.connect(lambda: self.show_contents())
        row.addWidget(self.btn_view)
        row.addStretch()
        row.addWidget(self.btn_cancel)
        pv_lay.addLayout(row)
        self.progress_page = pg
        self.tabs.addTab(pg, tr("3. 取得進捗"))

        rp = QWidget()
        rv = QVBoxLayout(rp)
        self.banner = QLabel(tr("まだ取得していません"))
        self.banner.setWordWrap(True)
        self.btn_view_result = QPushButton(tr("中身を確認"))
        self.btn_view_result.setToolTip(tr("取得したイメージの中のファイルを一覧で表示します"))
        self.btn_view_result.setEnabled(False)
        self.btn_view_result.clicked.connect(lambda: self.show_contents())
        head = QHBoxLayout()
        head.addWidget(self.banner, 1)
        head.addWidget(self.btn_view_result, 0, Qt.AlignmentFlag.AlignTop)
        rv.addLayout(head)
        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        mono = QFont("MS Gothic")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.result_view.setFont(mono)
        rv.addWidget(self.result_view, 1)
        self.result_page = rp
        self.tabs.addTab(rp, tr("4. 取得結果"))

        self.btn_start.setEnabled(False)
        self.btn_start.setToolTip(tr("安全確認を実行し、確認欄にチェックすると開始できます"))
        self.tabs.currentChanged.connect(self.tab_changed)
        self.watch_inputs()

    # ------------------------------------------------------------------ sources
    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("取得するファイル"))
        for p in paths:
            self.sources.add_path(p)

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, tr("取得するフォルダ"))
        if d:
            self.sources.add_path(d)

    def add_drive(self):
        drives = list_drives()
        if not drives:
            QMessageBox.warning(self, APP_NAME, tr("利用できるドライブがありません"))
            return
        d, ok = QInputDialog.getItem(self, tr("ドライブを追加"), tr("取得するドライブ"), drives, 0, False)
        if ok and d:
            self.sources.add_path(d)

    def remove_selected(self):
        for it in self.sources.selectedItems():
            self.sources.takeItem(self.sources.row(it))

    def showEvent(self, e):
        super().showEvent(e)
        fd = getattr(self.mw, "file_drop", None)
        if fd is not None:
            QTimer.singleShot(0, fd.refresh)

    def add_dropped(self, paths: list[str]):
        for p in paths:
            self.sources.add_path(p)

    def sync_log_display(self, *_):
        self.ro_log.setText(self.mw.log_dir_for(self.ed_dest.text()))

    def pick_dest(self):
        d = QFileDialog.getExistingDirectory(self, tr("保存先フォルダ"), self.ed_dest.text())
        if d:
            self.ed_dest.setText(os.path.normpath(d))

    # ------------------------------------------------------------------ safety check
    def watch_inputs(self):
        mw = self.mw
        m = self.sources.model()
        m.rowsInserted.connect(self.update_clock)
        m.rowsRemoved.connect(self.update_clock)
        sigs = [m.rowsInserted, m.rowsRemoved, self.ed_dest.textChanged, self.ed_base.textChanged,
                self.cb_comp.currentIndexChanged, self.sp_level.valueChanged, self.ck_sha1.toggled,
                self.ck_verify.toggled, self.ck_auto.toggled, self.sp_mem.valueChanged, self.ck_mem_auto.toggled,
                self.ck_bitlocker.toggled,
                mw.ed_work.textChanged, mw.ed_log.textChanged, mw.ck_log_to_dest.toggled]
        sigs += [sp.valueChanged for sp in self.sp_workers.values()]
        sigs += [ed.textChanged for ed in (self.ed_case, self.ed_evid, self.ed_exam, self.ed_desc, self.ed_notes)]
        for sg in sigs:
            sg.connect(self.on_inputs_changed)

    def can_start(self, report) -> bool:
        return bool(report is not None and report.can_start)

    def update_clock(self, *_):
        """Only when every source is on this PC's own disks: otherwise the clock is that of the PC they were in."""
        self.clock_group.setVisible(all_on_this_pc(self.source_paths(), self.resolver))

    def tab_changed(self, i):
        if (self.tabs.widget(i) is self.safety_page and self.mw.proc is None and self.safety.btn_check.isEnabled()
                and not self.check_is_current()):
            self.run_safety()

    def check_is_current(self) -> bool:
        return self.report is not None and self.spec_checked == self.build_spec()

    def on_inputs_changed(self, *_):
        if (self.report is not None or not self.safety.btn_check.isEnabled()) and not self.check_is_current():
            self._token += 1
            self.report = None
            self.spec_checked = None
            self.safety.btn_check.setEnabled(True)
            self.safety.clear(tr("設定が変更されました。安全確認をやり直してください"))
        self.refresh_start()

    def refresh_start(self, *_):
        ok = self.can_start(self.report) and self.check_is_current() and self.mw.proc is None
        ck = self.safety.ck_confirm
        ck.setEnabled(ok)
        if not ok and ck.isChecked():
            ck.blockSignals(True)
            ck.setChecked(False)
            ck.blockSignals(False)
        self.btn_start.setEnabled(ok and ck.isChecked())

    def run_safety(self):
        self._token += 1
        token = self._token
        self.report = None
        self.spec_checked = None
        self.safety.ck_confirm.setChecked(False)
        spec = self.build_spec()
        self.safety.clear(tr("安全確認を実行しています…"))
        self.safety.btn_check.setEnabled(False)
        self.refresh_start()
        resolver, bl_provider = self.resolver, self.bl_provider
        t = CheckThread(token, lambda: logical_report(spec, resolver, bl_provider))
        self._check_specs[token] = spec
        t.done.connect(self._check_done)
        self._threads.append(t)
        t.finished.connect(self._check_finished)
        keep_until_finished(t)
        t.start()

    def _check_done(self, token, rep, err):
        spec = self._check_specs.pop(token, None)
        if spec is not None:
            self.on_checked(token, rep, err, spec)

    def _check_finished(self):
        t = self.sender()
        if t is not None:
            self.forget_thread(t)

    def forget_thread(self, t):
        if t in self._threads:
            self._threads.remove(t)
        t.deleteLater()

    def wait_checks(self, msec: int = 30000) -> None:
        for t in list(self._threads):
            t.wait(msec)

    def on_checked(self, token, rep, err, spec):
        if token != self._token:
            return
        self.safety.btn_check.setEnabled(True)
        if rep is None:
            self.safety.clear(tr("安全確認に失敗しました: {err}", err=err))
            self.safety.banner.setStyleSheet("padding:6px;color:#000000;background:#ffd6d6")
            self.refresh_start()
            return
        self.report = rep
        self.spec_checked = spec
        self.safety.show_report(rep)
        self.refresh_start()

    # ------------------------------------------------------------------ spec / start
    def source_paths(self) -> list[str]:
        return [self.sources.item(i).text() for i in range(self.sources.count())]

    def hashes(self) -> list[str]:
        return ["md5"] + (["sha1"] if self.ck_sha1.isChecked() else []) + ["sha256"]

    def build_spec(self) -> dict:
        auto = self.ck_auto.isChecked()
        perf = {"auto_tune": auto, "buffer_mb": self.sp_mem.value(), "memory_auto": self.ck_mem_auto.isChecked(),
                "queue_depth": 64, "read_block_kib": 1024}
        if not auto:
            perf.update({f"{k}_workers": sp.value() for k, sp in self.sp_workers.items()})
        verify = self.ck_verify.isChecked()
        return {
            "mode": "logical",
            "sources": self.source_paths(),
            "output": {"dest_dir": self.ed_dest.text().strip(), "base_name": self.ed_base.text().strip(),
                       "compression": self.cb_comp.currentData(), "level": self.sp_level.value()},
            "perf": perf,
            "hashes": self.hashes(),
            "verify": verify,
            "verify_independent": verify,
            "bitlocker_keys": self.ck_bitlocker.isChecked(),
            "case": {"case_number": self.ed_case.text(), "evidence_number": self.ed_evid.text(),
                     "examiner": self.ed_exam.text(), "description": self.ed_desc.text(), "notes": self.ed_notes.text()},
            "clock_check": self.clock_check.value() if not self.clock_group.isHidden() else None,
            "ntp": self.clock_check.ntp_enabled() and not self.clock_group.isHidden(),
            "work_dir": self.mw.ed_work.text().strip(),
            "log_dir": self.mw.log_dir_for(self.ed_dest.text()),
        }

    def start(self):
        mw = self.mw
        if mw.proc is not None:
            QMessageBox.warning(self, APP_NAME, tr("取得・ベンチマーク・検証のいずれかを実行中です"))
            return
        spec = self.build_spec()
        o = spec["output"]
        if not spec["sources"]:
            QMessageBox.warning(self, APP_NAME, tr("取得元（ファイル・フォルダ・ドライブ）を追加してください"))
            return
        if not o["dest_dir"] or not o["base_name"]:
            QMessageBox.warning(self, APP_NAME, tr("保存先フォルダとファイル名を指定してください"))
            return
        if any(c in o["base_name"] for c in '\\/:*?"<>|'):
            QMessageBox.warning(self, APP_NAME, tr("ファイル名に使用できない文字が含まれています"))
            return
        if not spec["work_dir"] or not spec["log_dir"]:
            QMessageBox.warning(self, APP_NAME, tr("作業フォルダとログ保存先を物理保全タブで指定してください"))
            return
        if not check_names(self, o["base_name"], spec["case"]["description"]):
            return
        if not (self.can_start(self.report) and self.spec_checked == spec):
            QMessageBox.warning(self, APP_NAME, tr("安全確認が未実行、または安全確認の後に設定が変更されました。"
                                "「2. 安全確認・取得開始」タブで安全確認をやり直してください。"))
            self.on_inputs_changed()
            self.tabs.setCurrentWidget(self.safety_page)
            return
        shown = spec["sources"][:15]
        listing = "\n".join(shown) + (tr("\n…ほか {n} 件", n=len(spec['sources']) - 15) if len(spec["sources"]) > 15 else "")
        if QMessageBox.question(self, APP_NAME, tr("次の取得元の論理保全を開始します。\n\n{listing}\n\n"
                                   "保存先: {dest}\nファイル名: {name}.aff4\n\nよろしいですか？",
                                   listing=listing, dest=o['dest_dir'], name=o['base_name'])
                                ) != QMessageBox.StandardButton.Yes:
            return
        work = spec["work_dir"]
        for sub in ("tmp", "engine"):
            os.makedirs(os.path.join(work, sub), exist_ok=True)
        new = {"logical_dest_dir": o["dest_dir"], "logical_compression": o["compression"],
               "logical_auto_tune": spec["perf"]["auto_tune"], "logical_buffer_mb": spec["perf"]["buffer_mb"],
               "logical_memory_auto": spec["perf"]["memory_auto"]}
        mw.settings.update(new)
        mw.settings.update(mw.log_settings())
        mw.save_settings(dict(mw.settings))
        self.result = None
        self.last = None
        self.engine_error = ""
        self.log_view.clear()
        self.result_view.clear()
        self.bar.setValue(0)
        for k in ("media", "machine"):
            self.pv[k].setText("-")
        self.banner.setText(tr("論理保全を実行中です"))
        self.banner.setStyleSheet("padding:8px;font-size:12pt;font-weight:bold")
        self.lbl_stage.setText(tr("開始しています…"))
        self.tabs.setCurrentWidget(self.progress_page)
        self.spec_checked = None
        self.refresh_start()
        self.vstop.reset()
        self.set_acquired(None)
        self.btn_cancel.setEnabled(True)
        mw.launch_engine(spec, self.on_event, self.on_finished)
        mw._update_start()

    def set_acquired(self, path: str | None) -> None:
        self.acquired_file = path
        self.btn_view.setEnabled(bool(path))
        self.btn_view_result.setEnabled(bool(path))

    def show_contents(self):
        from .aff4l_content import Aff4LContentDialog
        if not self.acquired_file:
            return None
        mw = self.mw
        mw._viewers = [d for d in mw._viewers if d.isVisible()]
        dlg = Aff4LContentDialog(self.acquired_file, self)
        mw._viewers.append(dlg)
        dlg.show()
        return dlg

    def cancel(self):
        if self.mw.proc is None or self.vstop.skip():
            return
        if QMessageBox.question(self, APP_NAME, tr("論理保全を中止しますか？（イメージは不完全として残ります）")
                                ) == QMessageBox.StandardButton.Yes and self.mw.proc is not None:
            self.vstop.cancelled()
            self.mw.proc.write(b"cancel\n")
            self.btn_cancel.setEnabled(False)
            self.lbl_stage.setText(tr("中止しています…"))

    # ------------------------------------------------------------------ events
    def on_event(self, ev: dict):
        t = ev.get("type")
        if t == "stage":
            self.stage_name = ev.get("stage", "")
            self.vstop.on_stage(self.stage_name)
            self.lbl_stage.setText(ev.get("text", ""))
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} {ev.get('text')}")
        elif t == "log":
            msg = str(ev.get("message", ""))
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} {msg}")
            src_tag, mem_tag = tr("取得元:"), tr("メモリ上限:")
            if msg.startswith(src_tag) and self.pv["media"].text() == "-":
                self.pv["media"].setText(msg[len(src_tag):].strip())
            elif msg.startswith(mem_tag) and self.pv["machine"].text() == "-":
                self.pv["machine"].setText(msg[len(mem_tag):].strip())
        elif t == "logical_progress":
            self.show_progress(ev)
        elif t == "verify_skipped":
            self.lbl_stage.setText(tr("検証を止めました"))
        elif t == "acquired":
            self.set_acquired((ev.get("files") or [None])[0])
        elif t == "verify_progress":
            tot = ev.get("total") or 1
            done, el = ev.get("bytes", 0), ev.get("elapsed") or 0
            self.bar.setValue(min(1000, int(done / tot * 1000)))
            speed = done / el if el else 0
            fmt = (tr("コンテナのハッシュ計算中 {pct:.1f}%  {speed:,.1f} MB/s") if getattr(self, "stage_name", "") == "hash"
                   else tr("検証中 {pct:.1f}%  {speed:,.1f} MB/s"))
            self.lbl_stage.setText(fmt.format(pct=min(100.0, done / tot * 100), speed=speed / 1e6))
        elif t == "result":
            self.result = ev.get("result")
        elif t == "engine_error":
            self.engine_error = ev.get("message", "")
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} "
                                          + tr("エンジン内部エラー: {err}", err=self.engine_error))

    def show_progress(self, s: dict):
        pv = self.pv
        disc, done = s.get("discovered") or {}, s.get("done") or {}
        total_obj = (disc.get("files", 0) or 0) + (disc.get("dirs", 0) or 0) + (disc.get("ads", 0) or 0)
        objs = done.get("objects", 0) or 0
        self.bar.setValue(min(1000, int(objs / total_obj * 1000)) if total_obj else 0)
        complete = s.get("enumeration_complete")
        nf = disc.get("files", 0) or 0
        pv["total_files"].setText(f"{nf:,}" if complete else tr("{n:,} 以上（列挙中）", n=nf))
        pv["done_files"].setText(tr("{objs:,}（ファイル {files:,} / フォルダ {dirs:,} / ADS {ads:,}）", objs=objs,
                                    files=done.get('files', 0), dirs=done.get('dirs', 0), ads=done.get('ads', 0)))
        pv["total_bytes"].setText(human(disc.get("bytes", 0)) if complete
                                  else tr("{v} 以上（列挙中）", v=human(disc.get("bytes", 0))))
        pv["done_bytes"].setText(human(s.get("bytes_read", 0)))
        pv["fps"].setText(tr("{v:,.1f} 件/秒", v=s.get('files_per_second') or 0))
        pv["lps"].setText(f"{(s.get('bytes_per_second') or 0) / 1e6:,.1f} MB/s")
        cur, prev = s.get("stage_bytes") or {}, (self.last or {}).get("stage_bytes") or {}
        if self.last is not None:
            dt = (s.get("elapsed") or 0) - (self.last.get("elapsed") or 0)
            if dt > 1e-3:
                for key, name in (("read", "rd"), ("hash", "hs"), ("compress", "cm"), ("write", "wr")):
                    pv[name].setText(f"{max(0, cur.get(key, 0) - prev.get(key, 0)) / dt / 1e6:,.1f} MB/s")
                pv["meta"].setText(tr("{v:,.1f} 件/秒", v=max(0, cur.get('metadata', 0) - prev.get('metadata', 0)) / dt))
        self.last = s
        pv["eta"].setText(format_eta(s))
        at = s.get("autotune")
        pv["at_state"].setText(str(at.get("state")) + tr("（変更 {changes} / 試行 {trials}）", changes=at.get('changes'),
                                                           trials=at.get('trials'))
                               if at else tr("無効（固定値）"))
        pv["at_bn"].setText(str(at.get("bottleneck_text") or "-") if at else "-")
        w, q = s.get("workers") or {}, s.get("queues") or {}
        pv["workers"].setText(tr("読込 {read} / メタデータ {meta} / 列挙 {enum} / 圧縮 {comp}", read=w.get('read', '-'),
                                 meta=w.get('metadata', '-'), enum=w.get('enumerate', '-'),
                                 comp=w.get('compress', '-')))
        pv["queues"].setText(tr("メタデータ {meta} / 読込 {read} / 書込 {write} / 圧縮 {comp}", meta=q.get('metadata', '-'),
                                read=q.get('read', '-'), write=q.get('write', '-'), comp=q.get('compress', '-')))
        pv["block"].setText(f"{(s.get('read_block') or 0) >> 10} KiB")
        pv["mem"].setText(f"{human(s.get('memory_used'))} / {human(s.get('memory_budget'))}")
        cpu = s.get("cpu")
        pv["cpu"].setText("-" if cpu is None else f"{cpu:.1f} %")
        pv["counts"].setText(tr("失敗 {failed:,} / 変更あり {changed:,} / 未取得 {not_read:,}", failed=done.get('failed', 0),
                                changed=done.get('changed', 0), not_read=done.get('not_read', 0)))
        pv["counts"].setStyleSheet("color:#b00000;font-weight:bold" if done.get("failed") else "")
        pv["comp"].setText(tr("平均 {avg} / 中央値(概算) {med} / 小ファイル比率 {small:.1f}% / 巨大ファイル比率 {huge:.2f}% / "
                              "ADS {ads:,} 個", avg=human(disc.get('average')), med=human(disc.get('median_approx')),
                              small=(disc.get('small_ratio') or 0) * 100, huge=(disc.get('huge_ratio') or 0) * 100,
                              ads=disc.get('ads', 0)))

    def on_finished(self, code):
        self.mw.proc = None
        self.btn_cancel.setEnabled(False)
        self.refresh_start()
        self.mw._update_start()
        r = self.result
        if not r:
            msg = tr("取得エンジンが異常終了しました（終了コード {code}）", code=code) + (
                f": {self.engine_error}" if self.engine_error else "")
            self.lbl_stage.setText(msg)
            self.banner.setText(msg)
            self.banner.setStyleSheet(f"padding:8px;font-size:12pt;font-weight:bold;background:{RED}")
            self.result_view.setPlainText(tr("取得エンジンから結果が返りませんでした。イメージは不完全として扱ってください。"))
            self.tabs.setCurrentWidget(self.result_page)
            self.mw.announcer.notify(None)
            return
        st = r.get("status")
        out = (r.get("output_files") or [None])[0]
        self.set_acquired(out if out and out.lower().endswith(".aff4") and os.path.isfile(out) else None)
        stage_text, res_text, color = end_texts(r, STATUS_JA)
        self.lbl_stage.setText(stage_text)
        head = headline(r)
        self.banner.setText((head + "\n" if head else "") + res_text)
        self.banner.setStyleSheet(f"padding:8px;font-size:14pt;font-weight:bold;background:{color}")
        text = text_report(r)
        if st == "BLOCKED" and r.get("safety"):
            text = tr("安全確認により取得を開始しませんでした。\n\n") + safety_text(r["safety"]) + "\n\n" + text
        self.result_view.setPlainText(text)
        self.tabs.setCurrentWidget(self.result_page)
        self.mw.announcer.notify(r)
