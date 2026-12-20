"""Memory acquisition tab: physical memory of this running PC -> <name>.mem (WinPmem driver)."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                             QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                             QTabWidget, QVBoxLayout, QWidget)

from ..timefmt import fmt_finish, fmt_hms
from .. import APP_NAME, config
from ..acqlog.report import VERIFY_JA, human
from ..i18n import tr
from ..memory import job as memjob
from ..memory import sysinfo
from ..safety import checks
from .announce import headline
from .clock_check import ClockCheck
from .naming import EvidenceRow, NameRow, case_note_label, check_names, org_or_default
from .safety_view import CheckThread, SafetyPanel
from .threads import keep_until_finished
from .verify_stop import VerifyStop, end_texts

NOTE = (tr("稼働中の PC の物理メモリを取得します。管理者として起動している必要があります。"
        "保存先は Windows が入っているディスク以外（外付けディスク等）を指定してください。"))
GREEN, YELLOW, RED = "#dcf5dc", "#fff3c4", "#ffd6d6"
PHASE_JA = {"acquire": tr("メモリを取得中"), "hash": tr("ハッシュを計算中"), "verify": tr("検証中"),
            "keyscan": tr("BitLocker の鍵を探索中")}


def safety_text(d: dict) -> str:
    lines = [tr("総合判定: {v}", v=d.get('overall'))]
    for i in d.get("items", []):
        lines.append(f"[{i.get('status')}] {i.get('category')} / {i.get('label')}: {i.get('message')}"
                     + (f"  path={i['path']}" if i.get("path") else ""))
        lines += [f"      - {n}" for n in i.get("notes", [])]
    return "\n".join(lines)


def memory_report(spec: dict, resolver=None, bl_provider=None) -> checks.SafetyReport:
    """The same inputs MemoryJob passes to its safety check, plus input problems."""
    n = lambda p: os.path.normpath(os.path.abspath(p)) if p else p
    o = spec["output"]
    sp = dict(spec, output=dict(o, dest_dir=n(o["dest_dir"])), work_dir=n(spec["work_dir"]), log_dir=n(spec["log_dir"]))
    rep = memjob.full_safety_report(sp, resolver, bl_provider)
    if not o["dest_dir"]:
        rep.add(tr("設定"), tr("入力"), checks.UNSAFE, tr("保存先フォルダを指定してください"))
    if not o["base_name"] or any(c in o["base_name"] for c in '\\/:*?"<>|'):
        rep.add(tr("設定"), tr("入力"), checks.UNSAFE, tr("ファイル名が不正です"))
    return rep


class MemoryTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.result = None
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

        g = QGroupBox(tr("出力"))
        f = QFormLayout(g)
        self.ed_dest = QLineEdit(s.get("memory_dest_dir", ""))
        bd = QPushButton(tr("参照…"))
        bd.clicked.connect(self.pick_dest)
        r = QHBoxLayout()
        r.addWidget(self.ed_dest)
        r.addWidget(bd)
        self.ed_base = QLineEdit(time.strftime("%Y%m%d_") + "RAM")
        self.name_row = NameRow(self.ed_base)
        f.addRow(tr("保存先フォルダ"), r)
        f.addRow(tr("ファイル名（拡張子なし）"), self.name_row)
        ext = QLabel(tr("保存先に <ファイル名>.mem（RAW 形式のメモリイメージ）を作ります。"))
        ext.setWordWrap(True)
        f.addRow(ext)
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
        g6 = QGroupBox(tr("時刻の照合（PC の時計のずれ）"))
        v6 = QVBoxLayout(g6)
        self.clock_check = ClockCheck(ntp=True)
        v6.addWidget(self.clock_check)
        left.addWidget(g6)
        left.addStretch()

        g = QGroupBox(tr("この PC"))
        v = QVBoxLayout(g)
        facts = sysinfo.facts()
        total = facts.get("total_physical")
        self.lbl_pc = QLabel(tr("コンピューター名: {name}\nOS: {osname}\n搭載メモリ: {mem}", name=facts['computer_name'],
                                osname=facts['os'], mem=human(total) if total else tr("不明")))
        self.lbl_pc.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.lbl_pc)
        right.addWidget(g)

        g = QGroupBox(tr("ハッシュ・検証"))
        v = QVBoxLayout(g)
        self.ck_md5, self.ck_sha1, self.ck_sha256 = QCheckBox(tr("MD5（必須）")), QCheckBox("SHA-1"), QCheckBox(tr("SHA-256（必須）"))
        for ck in (self.ck_md5, self.ck_sha256):
            ck.setChecked(True)
            ck.setEnabled(False)
        self.ck_sha1.setChecked("sha1" in org_or_default(s, "memory_hashes"))
        self.ck_verify = QCheckBox(tr("取得後にメモリイメージを再読込して検証"))
        self.ck_verify.setChecked(True)
        for w in (self.ck_md5, self.ck_sha1, self.ck_sha256, self.ck_verify):
            v.addWidget(w)
        right.addWidget(g)

        g = QGroupBox("BitLocker")
        v = QVBoxLayout(g)
        self.ck_bitlocker = QCheckBox(tr("BitLocker の回復キーを取得する"))
        self.ck_bitlocker.setChecked(True)
        v.addWidget(self.ck_bitlocker)
        bn = QLabel(tr("この PC のすべての BitLocker ボリュームの回復パスワード・外部キーを、メモリイメージの後に読み取りのみで取得し、"
                    "保存先に別ファイル（<ファイル名>.bitlocker.txt）として保存します。通常のログには記録しません。"))
        bn.setWordWrap(True)
        v.addWidget(bn)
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
        right.addStretch()

        note = QLabel(NOTE)
        note.setWordWrap(True)
        page_lay.addWidget(note)
        self.tabs.addTab(scroll, tr("1. 保存先・設定"))

        self.safety = SafetyPanel(tr("保存先が Windows の入っているディスク以外であることを確認しました"))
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
        grid = QGridLayout()
        self.pv = {}
        for i, (key, lab) in enumerate((("phase", tr("処理")), ("done", tr("処理済み容量")), ("total", tr("想定容量")),
                                        ("speed", tr("速度")), ("elapsed", tr("経過時間")), ("eta", tr("推定残り時間")))):
            grid.addWidget(QLabel(lab + ":"), i // 2, (i % 2) * 2)
            val = QLabel("-")
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(val, i // 2, (i % 2) * 2 + 1)
            self.pv[key] = val
        pv_lay.addLayout(grid)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        pv_lay.addWidget(self.log_view, 1)
        row = QHBoxLayout()
        self.btn_cancel = QPushButton(tr("中止"))
        self.btn_cancel.setMinimumHeight(40)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel)
        self.vstop = VerifyStop(self)
        row.addStretch()
        row.addWidget(self.btn_cancel)
        pv_lay.addLayout(row)
        self.progress_page = pg
        self.tabs.addTab(pg, tr("3. 取得進捗"))

        rp = QWidget()
        rv = QVBoxLayout(rp)
        self.banner = QLabel(tr("まだ取得していません"))
        self.banner.setWordWrap(True)
        rv.addWidget(self.banner)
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

    # ------------------------------------------------------------------ inputs
    def sync_log_display(self, *_):
        self.ro_log.setText(self.mw.log_dir_for(self.ed_dest.text()))

    def pick_dest(self):
        d = QFileDialog.getExistingDirectory(self, tr("保存先フォルダ"), self.ed_dest.text())
        if d:
            self.ed_dest.setText(os.path.normpath(d))

    def watch_inputs(self):
        mw = self.mw
        sigs = [self.ed_dest.textChanged, self.ed_base.textChanged, self.ck_verify.toggled, self.ck_sha1.toggled,
                self.ck_bitlocker.toggled,
                mw.ed_work.textChanged, mw.ed_log.textChanged, mw.ck_log_to_dest.toggled]
        sigs += [ed.textChanged for ed in (self.ed_case, self.ed_evid, self.ed_exam, self.ed_desc, self.ed_notes)]
        for sg in sigs:
            sg.connect(self.on_inputs_changed)

    # ------------------------------------------------------------------ safety check
    def can_start(self, report) -> bool:
        return bool(report is not None and report.can_start)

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
        t = CheckThread(token, lambda: memory_report(spec, resolver, bl_provider))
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
    def hashes(self) -> list[str]:
        return ["md5"] + (["sha1"] if self.ck_sha1.isChecked() else []) + ["sha256"]

    def build_spec(self) -> dict:
        return {
            "mode": "memory",
            "output": {"dest_dir": self.ed_dest.text().strip(), "base_name": self.ed_base.text().strip()},
            "hashes": self.hashes(),
            "verify": self.ck_verify.isChecked(),
            "bitlocker_keys": self.ck_bitlocker.isChecked(),
            "case": {"case_number": self.ed_case.text(), "evidence_number": self.ed_evid.text(),
                     "examiner": self.ed_exam.text(), "description": self.ed_desc.text(), "notes": self.ed_notes.text()},
            "clock_check": self.clock_check.value(),
            "ntp": self.clock_check.ntp_enabled(),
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
        if QMessageBox.question(self, APP_NAME, tr("この PC の物理メモリの取得を開始します。\n\n"
                                                "保存先: {dest}\nファイル名: {name}.mem\n"
                                                "検証: {verify}\n\nよろしいですか？", dest=o['dest_dir'],
                                                name=o['base_name'], verify=tr("する") if spec['verify'] else tr("しない"))
                                ) != QMessageBox.StandardButton.Yes:
            return
        work = spec["work_dir"]
        for sub in ("tmp", "engine"):
            os.makedirs(os.path.join(work, sub), exist_ok=True)
        mw.settings.update({"memory_dest_dir": o["dest_dir"]})
        mw.settings.update(mw.log_settings())
        mw.save_settings(dict(mw.settings))
        self.result = None
        self.engine_error = ""
        self.log_view.clear()
        self.result_view.clear()
        self.bar.setValue(0)
        for lab in self.pv.values():
            lab.setText("-")
        self.banner.setText(tr("メモリ保全を実行中です"))
        self.banner.setStyleSheet("padding:8px;font-size:12pt;font-weight:bold")
        self.lbl_stage.setText(tr("開始しています…"))
        self.tabs.setCurrentWidget(self.progress_page)
        self.spec_checked = None
        self.refresh_start()
        self.vstop.reset()
        self.btn_cancel.setEnabled(True)
        mw.launch_engine(spec, self.on_event, self.on_finished)
        mw._update_start()

    def cancel(self):
        if self.mw.proc is None or self.vstop.skip():
            return
        if QMessageBox.question(self, APP_NAME, tr("メモリ保全を中止しますか？（読み取りを止めてドライバを解放し、イメージは不完全として残ります）")
                                ) == QMessageBox.StandardButton.Yes and self.mw.proc is not None:
            self.vstop.cancelled()
            self.mw.proc.write(b"cancel\n")
            self.btn_cancel.setEnabled(False)
            self.lbl_stage.setText(tr("中止しています…"))

    # ------------------------------------------------------------------ events
    def on_event(self, ev: dict):
        t = ev.get("type")
        if t == "stage":
            self.vstop.on_stage(ev.get("stage", ""))
            self.lbl_stage.setText(ev.get("text", ""))
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} {ev.get('text')}")
        elif t == "log":
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} {ev.get('message')}")
        elif t == "memory_progress":
            self.show_progress(ev)
        elif t == "verify_skipped":
            self.lbl_stage.setText(tr("検証を止めました"))
        elif t == "result":
            self.result = ev.get("result")
        elif t == "engine_error":
            self.engine_error = ev.get("message", "")
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} "
                                          + tr("エンジン内部エラー: {err}", err=self.engine_error))

    def show_progress(self, s: dict):
        done, total, el = s.get("bytes", 0) or 0, s.get("total") or 0, s.get("elapsed") or 0
        phase = PHASE_JA.get(s.get("phase"), "")
        self.bar.setValue(min(1000, int(done / total * 1000)) if total else 0)
        speed = done / el if el else 0
        self.pv["phase"].setText(phase)
        self.pv["done"].setText(human(done))
        self.pv["total"].setText(human(total))
        self.pv["speed"].setText(f"{speed / 1e6:,.1f} MB/s")
        self.pv["elapsed"].setText(fmt_hms(el))
        self.pv["eta"].setText(fmt_hms(max(0, total - done) / speed) if speed and total else "-")
        pct = f"{min(100.0, done / total * 100):.1f}%" if total else ""
        self.lbl_stage.setText(f"{phase} {pct}  {speed / 1e6:,.1f} MB/s")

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
            self.result_view.setPlainText(tr("取得エンジンから結果が返りませんでした。メモリイメージは不完全として扱ってください。"))
            self.tabs.setCurrentWidget(self.result_page)
            self.mw.announcer.notify(None)
            return
        st = r.get("status")
        partial = bool(r.get("read_error_bytes"))
        stage_text, res_text, color = end_texts(r, memjob.STATUS_JA)
        self.lbl_stage.setText(stage_text)
        head = headline(r)
        self.banner.setText((head + "\n" if head else "") + res_text
                            + (tr("　／　読めなかった範囲 {size}（0 で埋めて記録）", size=human(r['read_error_bytes']))
                               if partial else ""))
        self.banner.setStyleSheet(f"padding:8px;font-size:14pt;font-weight:bold;background:{color}")
        text = memjob.text_report(r)
        if st == "BLOCKED" and r.get("safety"):
            text = tr("安全確認により取得を開始しませんでした。\n\n") + safety_text(r["safety"]) + "\n\n" + text
        self.result_view.setPlainText(text)
        self.tabs.setCurrentWidget(self.result_page)
        self.mw.announcer.notify(r)
