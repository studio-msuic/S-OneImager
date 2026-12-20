"""復元・複製タブ: イメージ → ディスク、ディスク → ディスク（D2D）。"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFormLayout,
                             QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox,
                             QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QScrollArea, QTableWidget,
                             QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import APP_NAME, config
from ..acqlog.report import VERIFY_JA, human
from ..convert.inputs import InputError, open_input
from ..i18n import tr
from ..restore.job import disk_label, outcome_text, target_spec, write_place_problems
from ..safety import checks
from ..winapi import kernel as k
from .aff4_volumes import AddVolumesButton
from .convert_tab import FILTER, fmt_hms

NOTE = tr("選んだ復元先ディスクの内容はすべて消え、コピー元の内容で上書きされます。元に戻せません。"
          "Windows が入っているディスク、書き込み禁止のディスク、イメージ・ログと同じディスクは選べません。"
          "書き込み中は復元先のボリュームをロックし、パーティション表は最後に書きます。管理者として起動してください。")
AFTER_NOTE = tr("書き込み後、Windows が復元先のボリュームを認識してマウントすると、Windows 自身が書き込むことがあります。"
                "照合値は書き込み直後に読み戻した値です。")
HEADERS = [tr("ディスク"), tr("状態"), tr("容量"), tr("接続"), tr("モデル"), tr("シリアル")]
GREEN, YELLOW, RED, GREY = "#dcf5dc", "#fff3c4", "#ffd6d6", "#e5e7eb"


def result_text(r: dict) -> str:
    st = r.get("status")
    vr = r.get("verification_result", "NOT_VERIFIED")
    t = r.get("target") or {}
    L = [tr("状態: {s} ({code})", s=outcome_text(r), code=st), tr("照合: {v}", v=VERIFY_JA.get(vr, vr))]
    if r.get("input_check_result"):
        L.append(tr("入力の照合: {v}", v=VERIFY_JA.get(r["input_check_result"], r["input_check_result"])))
    L += [tr("復元先の状態: {v}", v=r.get("target_state", "-")), ""]
    sd = r.get("source_disk")
    if sd:
        L.append(tr("コピー元ディスク: {v}", v=sd.get("label")))
    else:
        L.append(tr("コピー元イメージ（{fmt}）:", fmt=r.get("source_format", "-")))
        L += [f"    {p}" for p in r.get("source_image") or ["-"]]
    L.append(tr("復元先: {v}", v=t.get("label", "-")))
    L += ["", tr("コピー元のハッシュ:")]
    L += [f"    {n.upper()}: {v}" for n, v in (r.get("source_evidence_stream_hashes") or {}).items()] or [tr("    （なし）")]
    L += [tr("読み戻したハッシュ:")]
    L += [f"    {n.upper()}: {v}" for n, v in (r.get("readback_hashes") or {}).items()] or [tr("    （なし）")]
    if r.get("warnings"):
        L += ["", tr("警告:")] + [f"    - {w}" for w in r["warnings"]]
    L += ["", tr("ログファイル:")] + ([f"    - {x}" for x in r.get("log_files") or []] or [tr("    なし")])
    return "\n".join(L) + "\n"


class RestoreTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.result = None
        self.engine_error = ""
        self.src_size = None
        self.src_sector = None
        self.src_files: list[str] = []
        self.disks: list = []
        self.usable: dict[int, str] = {}
        s = mw.settings
        outer = QHBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        left_w = QWidget()
        left = QVBoxLayout(left_w)
        scroll.setWidget(left_w)

        g = QGroupBox(tr("コピー元"))
        v = QVBoxLayout(g)
        self.rb_image = QRadioButton(tr("イメージファイル（E01 / Ex01 / AFF4 / RAW / VHD / VHDX）"))
        self.rb_disk = QRadioButton(tr("ディスク（ディスク → ディスクの直接複製）"))
        self.rb_image.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.rb_image)
        grp.addButton(self.rb_disk)
        v.addWidget(self.rb_image)
        row = QHBoxLayout()
        self.ed_input = QLineEdit()
        self.ed_input.editingFinished.connect(self.inspect_input)
        self.btn_pick = QPushButton(tr("参照…"))
        self.btn_pick.clicked.connect(self.pick_input)
        self.btn_vol = AddVolumesButton()
        self.btn_vol.added.connect(self._volumes_added)
        self._inspected = ""
        row.addWidget(self.ed_input)
        row.addWidget(self.btn_pick)
        row.addWidget(self.btn_vol)
        v.addLayout(row)
        v.addWidget(self.rb_disk)
        self.cb_source = QComboBox()
        self.cb_source.currentIndexChanged.connect(lambda *_: self.source_changed())
        v.addWidget(self.cb_source)
        self.lbl_src = QLabel(tr("未選択"))
        self.lbl_src.setWordWrap(True)
        v.addWidget(self.lbl_src)
        self.rb_image.toggled.connect(lambda *_: self.source_changed())
        left.addWidget(g)

        g = QGroupBox(tr("復元先ディスク"))
        v = QVBoxLayout(g)
        warn = QLabel(NOTE)
        warn.setWordWrap(True)
        warn.setStyleSheet("color:#8a0000;background:#ffe4e4;padding:4px")
        v.addWidget(warn)
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setMinimumHeight(150)
        self.table.itemSelectionChanged.connect(self.target_changed)
        v.addWidget(self.table)
        row = QHBoxLayout()
        self.lbl_target = QLabel(tr("未選択"))
        self.lbl_target.setWordWrap(True)
        b = QPushButton(tr("一覧を更新"))
        b.clicked.connect(mw.refresh_inventory)
        row.addWidget(self.lbl_target, 1)
        row.addWidget(b)
        v.addLayout(row)
        left.addWidget(g)

        g = QGroupBox(tr("オプション"))
        v = QVBoxLayout(g)
        self.ck_zero = QCheckBox(tr("コピー元より後ろの領域をゼロで埋める（復元先が大きいとき、以前のデータを残さない）"))
        self.ck_verify = QCheckBox(tr("書き込み後に読み戻してハッシュを照合する"))
        self.ck_verify.setChecked(True)
        self.ck_pre = QCheckBox(tr("書き込む前にコピー元を最後まで読んで確かめる（時間がかかります）"))
        self.ck_pre.setToolTip(tr("読めない所や、イメージに記録されたハッシュとの不一致があれば、復元先に書き込まずに止めます"))
        v.addWidget(self.ck_zero)
        v.addWidget(self.ck_verify)
        v.addWidget(self.ck_pre)
        f = QFormLayout()
        self.ed_log = QLineEdit(s.get("restore_log_dir") or mw.log_settings().get("log_dir") or mw.log_dir)
        self.ed_log.editingFinished.connect(self.fill_targets)
        bl = QPushButton(tr("参照…"))
        bl.clicked.connect(self.pick_log)
        r = QHBoxLayout()
        r.addWidget(self.ed_log)
        r.addWidget(bl)
        f.addRow(tr("ログ保存先"), r)
        v.addLayout(f)
        after = QLabel(AFTER_NOTE)
        after.setWordWrap(True)
        v.addWidget(after)
        left.addWidget(g)

        g = QGroupBox(tr("ケース情報（任意）"))
        f = QFormLayout(g)
        self.ed_case, self.ed_evid, self.ed_exam, self.ed_notes = (QLineEdit() for _ in range(4))
        self.ed_exam.setText(s.get("examiner", ""))
        for lab, ed in ((tr("事件番号"), self.ed_case), (tr("証拠番号"), self.ed_evid), (tr("担当者"), self.ed_exam),
                        (tr("備考"), self.ed_notes)):
            f.addRow(lab, ed)
        left.addWidget(g)

        row = QHBoxLayout()
        self.btn_start = QPushButton(tr("書き込み開始"))
        self.btn_start.setMinimumHeight(40)
        self.btn_start.clicked.connect(self.start)
        self.btn_cancel = QPushButton(tr("中止"))
        self.btn_cancel.setMinimumHeight(40)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel)
        row.addStretch()
        row.addWidget(self.btn_start)
        row.addWidget(self.btn_cancel)
        left.addLayout(row)
        left.addStretch()

        right = QVBoxLayout()
        self.banner = QLabel(tr("まだ書き込んでいません"))
        self.banner.setWordWrap(True)
        right.addWidget(self.banner)
        self.lbl_stage = QLabel(tr("待機中"))
        bold = QFont()
        bold.setPointSize(12)
        bold.setBold(True)
        self.lbl_stage.setFont(bold)
        self.lbl_stage.setWordWrap(True)
        right.addWidget(self.lbl_stage)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        right.addWidget(self.bar)
        self.right_tabs = QTabWidget()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        mono = QFont("MS Gothic")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.result_view.setFont(mono)
        self.right_tabs.addTab(self.log_view, tr("ログ"))
        self.right_tabs.addTab(self.result_view, tr("結果"))
        right.addWidget(self.right_tabs, 1)

        outer.addWidget(scroll, 3)
        outer.addLayout(right, 2)
        self.source_changed()

    # ------------------------------------------------------------------ source / target
    def pick_input(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("コピー元イメージ"), os.path.dirname(self.ed_input.text()), FILTER)
        if p:
            self.ed_input.setText(os.path.normpath(p))
            self.rb_image.setChecked(True)
            self.inspect_input()

    def pick_log(self):
        d = QFileDialog.getExistingDirectory(self, tr("ログ保存先"), self.ed_log.text())
        if d:
            self.ed_log.setText(os.path.normpath(d))
            self.fill_targets()

    def _volumes_added(self) -> None:
        self.inspect_input()

    def inspect_input(self):
        path = self.ed_input.text().strip()
        self.src_size = self.src_sector = None
        self.src_files = []
        if os.path.normcase(path) != os.path.normcase(self._inspected):
            self.btn_vol.reset()
        self._inspected = path
        if not path:
            self.lbl_src.setText(tr("未選択"))
            self.lbl_src.setStyleSheet("")
        else:
            try:
                with open_input(path, extra=self.btn_vol.volumes) as inp:
                    self.src_size, self.src_sector, self.src_files = inp.size, inp.sector_size, list(inp.files)
                    fmt, warns = inp.format_name, list(inp.warnings)
                self.btn_vol.hide()
            except (InputError, OSError, ValueError) as e:
                self.btn_vol.show_for(e, path)
                self.lbl_src.setText(tr("読み取れません: {err}", err=e))
                self.lbl_src.setStyleSheet("color:#b00000")
            else:
                txt = tr("形式: {fmt} / 媒体サイズ {h} ({size} bytes) / セクタ {ss}", fmt=fmt, h=human(self.src_size),
                         size=self.src_size, ss=self.src_sector)
                txt += "".join("\n" + tr("注意: {w}", w=w) for w in warns)
                self.lbl_src.setText(txt)
                self.lbl_src.setStyleSheet("color:#8a5a00" if warns else "")
        self.fill_targets()

    def source_disk(self):
        if not self.rb_disk.isChecked():
            return None
        n = self.cb_source.currentData()
        return next((d for d in self.disks if d.number == n), None)

    def source_changed(self):
        img = self.rb_image.isChecked()
        self.ed_input.setEnabled(img)
        self.btn_pick.setEnabled(img)
        self.cb_source.setEnabled(not img)
        if img:
            self.inspect_input()
            return
        d = self.source_disk()
        self.src_files = []
        if d is None:
            self.src_size = self.src_sector = None
            self.lbl_src.setText(tr("コピー元のディスクを選んでください"))
        else:
            self.src_size, self.src_sector = d.size, d.logical_sector_size
            self.lbl_src.setText(tr("{label} / セクタ {ss}。読み取り専用で開きます。読めないセクタがあると中止します"
                                    "（傷んだ媒体は先にレスキュー保全でイメージにしてください）", label=disk_label(d),
                                    ss=d.logical_sector_size))
        self.lbl_src.setStyleSheet("")
        self.fill_targets()

    def set_disks(self, disks, vols):
        self.disks = list(disks)
        try:
            self.app_disks = checks.app_disk_numbers()
        except Exception:
            self.app_disks = set()
        cur = self.cb_source.currentData()
        self.cb_source.blockSignals(True)
        self.cb_source.clear()
        for d in self.disks:
            self.cb_source.addItem(disk_label(d) + (tr("  （Windows）") if d.is_system else ""), d.number)
        i = self.cb_source.findData(cur)
        self.cb_source.setCurrentIndex(i if i >= 0 else -1)
        self.cb_source.blockSignals(False)
        self.source_changed()

    def _disks_of(self, paths) -> set[int]:
        from ..safety.paths import resolve_location
        out: set[int] = set()
        for p in paths:
            if p:
                try:
                    out.update(checks.location_disks(resolve_location(p)))
                except Exception:
                    pass
        return out

    def why_not(self, d, busy: set[int], src) -> str:
        if d.is_system:
            return tr("Windows のディスク")
        if d.number in getattr(self, "app_disks", set()):
            return tr("S-Imager を起動したディスク")
        if src is not None and d.number == src.number:
            return tr("コピー元")
        if d.os_read_only or d.writable is False:
            return tr("書き込み禁止")
        if d.number in busy:
            return tr("イメージ・ログと同じディスク")
        if self.src_size and (not d.size or d.size < self.src_size):
            return tr("容量不足")
        if self.src_sector and d.logical_sector_size and d.logical_sector_size != self.src_sector:
            return tr("セクタサイズが違う")
        return ""

    def fill_targets(self):
        keep = self.selected_target()
        src = self.source_disk()
        busy = self._disks_of(self.src_files + [self.ed_log.text().strip(), self.mw.ed_work.text().strip()])
        if src is not None:
            busy.discard(src.number)
        self.usable = {}
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.setRowCount(len(self.disks))
        for r, d in enumerate(self.disks):
            why = self.why_not(d, busy, src)
            self.usable[d.number] = why
            vals = [f"PhysicalDrive{d.number}", why or tr("選択できます"), human(d.size), d.bus_type, d.model, d.serial]
            for c, x in enumerate(vals):
                it = QTableWidgetItem(str(x or ""))
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | (Qt.ItemFlag.NoItemFlags if why else Qt.ItemFlag.ItemIsSelectable))
                if why:
                    it.setBackground(QBrush(QColor(GREY)))
                    it.setForeground(QBrush(QColor("#6b7280")))
                self.table.setItem(r, c, it)
            if keep is not None and d.number == keep.number and not why:
                self.table.selectRow(r)
        self.table.blockSignals(False)
        self.target_changed()

    def selected_target(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows or rows[0].row() >= len(self.disks):
            return None
        d = self.disks[rows[0].row()]
        return None if self.usable.get(d.number) else d

    def target_changed(self):
        d = self.selected_target()
        if d is None:
            self.lbl_target.setText(tr("未選択"))
            self.lbl_target.setStyleSheet("")
        else:
            self.lbl_target.setText(tr("復元先: {label}（内容はすべて消えます）", label=disk_label(d)))
            self.lbl_target.setStyleSheet("color:#8a0000;font-weight:bold")

    # ------------------------------------------------------------------ start
    def build_spec(self, target) -> dict:
        from ..device.identity import DiskFingerprint
        src = self.source_disk()
        s = {"mode": "restore", "target": {"fingerprint": DiskFingerprint.from_disk(target).to_dict()},
             "source": target_spec(target, src), "zero_fill": self.ck_zero.isChecked(), "verify": self.ck_verify.isChecked(),
             "pre_verify": self.ck_pre.isChecked(),
             "case": {"case_number": self.ed_case.text(), "evidence_number": self.ed_evid.text(),
                      "examiner": self.ed_exam.text(), "notes": self.ed_notes.text()},
             "work_dir": self.mw.ed_work.text().strip(), "log_dir": self.ed_log.text().strip()}
        if src is not None:
            s["source_disk"] = {"fingerprint": DiskFingerprint.from_disk(src).to_dict()}
        else:
            s["input"] = self.ed_input.text().strip()
            s["input_extra"] = list(self.btn_vol.volumes)
        return s

    def validate(self, target) -> str:
        if not k.is_admin():
            return tr("ディスクへ書き込むには、S-Imager を管理者として起動してください")
        if self.rb_image.isChecked() and not self.src_size:
            return tr("コピー元のイメージを指定してください")
        if self.rb_disk.isChecked() and self.source_disk() is None:
            return tr("コピー元のディスクを選んでください")
        if target is None:
            return tr("復元先ディスクを選んでください")
        if not self.ed_log.text().strip() or not self.mw.ed_work.text().strip():
            return tr("ログ保存先と作業フォルダ（物理保全タブ）を指定してください")
        return ""

    def start(self):
        mw = self.mw
        if mw.proc is not None:
            QMessageBox.warning(self, APP_NAME, tr("取得・変換・ベンチマーク・検証のいずれかを実行中です"))
            return
        target = self.selected_target()
        err = self.validate(target)
        if err:
            QMessageBox.warning(self, APP_NAME, err)
            return
        src = self.source_disk()
        what = disk_label(src) if src is not None else self.ed_input.text().strip()
        if src is None and self.src_files:
            what += "\n" + tr("{n} ファイル / 媒体サイズ {h} ({size} bytes)", n=len(self.src_files), h=human(self.src_size),
                              size=self.src_size)
        text, ok = QInputDialog.getText(
            self, APP_NAME,
            tr("復元先 {target} の内容はすべて消え、次の内容で上書きされます。元に戻せません。\n\nコピー元: {src}\n\n"
               "続けるには、復元先のディスク番号（{n}）を入力してください。", target=disk_label(target), src=what,
               n=target.number))
        if not ok:
            return
        if text.strip() != str(target.number):
            QMessageBox.warning(self, APP_NAME, tr("ディスク番号が一致しないため、書き込みません"))
            return
        spec = self.build_spec(target)
        bad = write_place_problems(spec, target.number, src.number if src is not None else None, mw.resolver)
        if bad:
            QMessageBox.warning(self, APP_NAME, tr("ログ保存先・作業フォルダが安全な場所であることを確かめられないため、"
                                                   "始めません（フォルダの作成・設定の保存もしていません）。") + "\n\n" + "\n".join(bad))
            return
        mw.settings.update({"restore_log_dir": spec["log_dir"]})
        mw.save_settings(dict(mw.settings))
        self.result = None
        self.engine_error = ""
        self.log_view.clear()
        self.result_view.clear()
        self.bar.setValue(0)
        self.banner.setText(tr("書き込み中です。復元先ディスクを抜かないでください"))
        self.banner.setStyleSheet("padding:8px;font-size:12pt;font-weight:bold")
        self.lbl_stage.setText(tr("開始しています…"))
        self.right_tabs.setCurrentIndex(0)
        self.btn_start.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        mw.launch_engine(spec, self.on_event, self.on_finished)
        mw._update_start()

    def cancel(self):
        if self.mw.proc is None:
            return
        if QMessageBox.question(self, APP_NAME, tr("中止しますか？（復元先は途中までの状態になります）")
                                ) == QMessageBox.StandardButton.Yes and self.mw.proc is not None:
            self.mw.proc.write(b"cancel\n")
            self.btn_cancel.setEnabled(False)
            self.lbl_stage.setText(tr("中止しています…"))

    # ------------------------------------------------------------------ events
    def on_event(self, ev: dict):
        t = ev.get("type")
        if t == "stage":
            self.lbl_stage.setText(ev.get("text", ""))
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} {ev.get('text')}")
        elif t == "log":
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} {ev.get('message')}")
        elif t in ("restore_progress", "zero_progress", "verify_progress", "preverify_progress"):
            tot = ev.get("total") or 1
            done, el = ev.get("bytes", 0), ev.get("elapsed") or 0
            self.bar.setValue(min(1000, int(done / tot * 1000)))
            speed = done / el if el else 0
            pct = min(100.0, done / tot * 100)
            label = {"restore_progress": tr("書き込み中"), "zero_progress": tr("ゼロ埋め中"),
                     "verify_progress": tr("照合中"), "preverify_progress": tr("書き込み前の確認中")}[t]
            txt = tr("{what} {pct:.1f}%  {mbps:,.1f} MB/s  経過 {el}", what=label, pct=pct, mbps=speed / 1e6, el=fmt_hms(el))
            if speed:
                txt += tr("  残り {rem}", rem=fmt_hms((tot - done) / speed))
            self.lbl_stage.setText(txt)
        elif t == "result":
            self.result = ev.get("result")
        elif t == "engine_error":
            self.engine_error = ev.get("message", "")
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} " + tr("エンジン内部エラー: {err}", err=self.engine_error))

    def on_finished(self, code):
        self.mw.proc = None
        self.btn_start.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.mw._update_start()
        r = self.result
        if not r:
            msg = tr("エンジンが異常終了しました（終了コード {code}）", code=code) + (f": {self.engine_error}" if self.engine_error else "")
            self.lbl_stage.setText(msg)
            self.banner.setText(msg)
            self.banner.setStyleSheet(f"padding:8px;font-size:12pt;font-weight:bold;background:{RED}")
            self.result_view.setPlainText(tr("エンジンから結果が返りませんでした。復元先は途中までの状態として扱ってください。"))
            self.right_tabs.setCurrentIndex(1)
            return
        st = r.get("status")
        vr = r.get("verification_result", "NOT_VERIFIED")
        bad_src = r.get("input_check_result") == "FAIL"
        color = RED if bad_src or st != "COMPLETE" or vr == "FAIL" else GREEN if vr == "PASS" else YELLOW
        self.lbl_stage.setText(tr("{s} / 照合 {vr}", s=outcome_text(r), vr=vr))
        self.banner.setText(tr("結果: {s}　／　照合: {v}", s=outcome_text(r), v=VERIFY_JA.get(vr, vr))
                            + ("\n" + tr("入力イメージ内に記録されたハッシュが、読み出したデータと一致しません") if bad_src else ""))
        self.banner.setStyleSheet(f"padding:8px;font-size:14pt;font-weight:bold;background:{color}")
        self.result_view.setPlainText(result_text(r))
        self.right_tabs.setCurrentIndex(1)
        if r.get("target_written"):
            self.mw.refresh_inventory()
