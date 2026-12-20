"""Image conversion tab: RAW / E01 / AFF4 / VHD / VHDX -> RAW / E01 / AFF4 (Derived Evidence)."""
from __future__ import annotations

import os
import time

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                             QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                             QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ..timefmt import fmt_finish, fmt_hms
from .. import APP_NAME, config
from ..acqlog.report import VERIFY_JA, human
from ..convert.converter import EVIDENCE_TYPE, STATUS_JA
from ..convert.inputs import InputError, detect
from .aff4_volumes import AddVolumesButton
from ..i18n import tr
from .naming import EvidenceRow, NameRow, apply_hash_defaults, case_note_label, check_names

NOTE = tr("入力イメージは読み取り専用で開き、変更しません。変換後のイメージは Derived Evidence（派生証拠）として記録します。")
HASH_NOTE = tr("コンテナハッシュ = イメージファイルそのもののハッシュ。証拠データストリームハッシュ = イメージから復元した媒体データのハッシュ。"
               "両者は別物です。形式が違えばコンテナハッシュは変わりますが、証拠データストリームハッシュは一致するはずです。")
FILTER = tr("イメージ (*.dd *.raw *.img *.bin *.001 *.E01 *.e01 *.Ex01 *.aff4 *.vhd *.vhdx);;すべて (*.*)")
GREEN, YELLOW, RED = "#dcf5dc", "#fff3c4", "#ffd6d6"
KNOWN_EXTS = {".dd", ".raw", ".img", ".bin", ".001", ".e01", ".ex01", ".aff4", ".vhd", ".vhdx"}




def default_base(path: str) -> str:
    stem, ext = os.path.splitext(os.path.basename(path))
    if ext.lower() == ".001":
        s2, e2 = os.path.splitext(stem)
        if e2.lower() in KNOWN_EXTS:
            stem = s2
    return (stem or "image") + "_converted"


def container_lines(d: dict | None) -> list[str]:
    out = []
    for name, v in (d or {}).items():
        v = v if isinstance(v, dict) else {"sha256": v}
        size = f"  ({v['size']} bytes)" if v.get("size") is not None else ""
        out.append(f"    {os.path.basename(str(name))}: SHA-256 {v.get('sha256', '-')}{size}")
    return out or [tr("    （なし）")]


def stream_lines(d: dict | None) -> list[str]:
    return [f"    {n.upper()}: {v}" for n, v in (d or {}).items()] or [tr("    （なし）")]


def list_lines(items) -> list[str]:
    return [f"    - {x}" for x in items] or [tr("    なし")]


def result_text(r: dict) -> str:
    st = r.get("status")
    vr = r.get("verification_result") or (r.get("verification") or {}).get("status", "NOT_VERIFIED")
    L = [tr("状態: {s} ({code})", s=STATUS_JA.get(st, st), code=st),
         tr("検証: {v}", v=VERIFY_JA.get(vr, vr)),
         f"Evidence Type: {r.get('evidence_type') or EVIDENCE_TYPE}",
         "",
         tr("※ コンテナハッシュと証拠データストリームハッシュは別のものです。"), "  " + HASH_NOTE, "",
         tr("Source Image（{fmt}）:", fmt=r.get('source_format', '-'))]
    L += [f"    {p}" for p in r.get("source_image") or ["-"]]
    L += [tr("Source Container Hash(es)（イメージファイル自体）:")] + container_lines(r.get("source_container_hashes"))
    L += [tr("Source Evidence Stream Hash(es)（媒体データ）:")] + stream_lines(r.get("source_evidence_stream_hashes"))
    L += ["", tr("Converted Image（{fmt}）:", fmt=r.get('converted_format', '-'))]
    L += [f"    {p}" for p in r.get("converted_image") or [tr("（作成されませんでした）")]]
    L += [tr("Converted Container Hash(es)（イメージファイル自体）:")] + container_lines(r.get("converted_container_hashes"))
    L += [tr("Converted Evidence Stream Hash(es)（媒体データ・再読込で計算）:")] + stream_lines(r.get("converted_evidence_stream_hashes"))
    L += ["", tr("引き継いだ情報:")] + list_lines(r.get("carried_over") or [])
    L += [tr("引き継げなかった情報（警告）:")] + list_lines((r.get("not_carried") or []) + (r.get("warnings") or []))
    if r.get("derived_note"):
        L += ["", tr("派生証拠の注記: {note}", note=r['derived_note'])]
    L += ["", tr("ログファイル:")] + list_lines(r.get("log_files") or [])
    return "\n".join(L) + "\n"


class ConvertTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.result = None
        self.engine_error = ""
        self.detected = None
        s = mw.settings
        outer = QHBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        left_w = QWidget()
        left = QVBoxLayout(left_w)
        scroll.setWidget(left_w)

        g = QGroupBox(tr("入力イメージ"))
        v = QVBoxLayout(g)
        row = QHBoxLayout()
        self.ed_input = QLineEdit()
        self.ed_input.editingFinished.connect(self.inspect_input)
        b = QPushButton(tr("参照…"))
        b.clicked.connect(self.pick_input)
        self.btn_vol = AddVolumesButton()
        self.btn_vol.added.connect(self._volumes_added)
        self._inspected = ""
        row.addWidget(self.ed_input)
        row.addWidget(b)
        row.addWidget(self.btn_vol)
        v.addLayout(row)
        self.lbl_detect = QLabel(tr("未選択"))
        self.lbl_detect.setWordWrap(True)
        v.addWidget(self.lbl_detect)
        note = QLabel(NOTE)
        note.setWordWrap(True)
        v.addWidget(note)
        left.addWidget(g)

        g = QGroupBox(tr("出力"))
        f = QFormLayout(g)
        self.cb_format = QComboBox()
        self.cb_format.addItems(["RAW", "E01", "AFF4"])
        self.cb_comp = QComboBox()
        self.sp_level = QSpinBox()
        self.sp_level.setRange(1, 9)
        self.sp_level.setValue(int(s.get("level", 1)))
        self.sp_seg = QSpinBox()
        self.sp_seg.setRange(0, 1 << 20)
        self.sp_seg.setSuffix(tr(" MiB (0=分割なし)"))
        self.sp_seg.setValue(int(s.get("segment_mb", config.DEFAULTS["segment_mb"])))
        self.ed_dest = QLineEdit(s.get("convert_dest_dir", ""))
        bd = QPushButton(tr("参照…"))
        bd.clicked.connect(self.pick_dest)
        r = QHBoxLayout()
        r.addWidget(self.ed_dest)
        r.addWidget(bd)
        self.ed_base = QLineEdit()
        self.name_row = NameRow(self.ed_base)
        f.addRow(tr("形式"), self.cb_format)
        f.addRow(tr("圧縮"), self.cb_comp)
        f.addRow(tr("圧縮レベル"), self.sp_level)
        f.addRow(tr("分割サイズ"), self.sp_seg)
        f.addRow(tr("保存先フォルダ"), r)
        f.addRow(tr("ファイル名（拡張子なし）"), self.name_row)
        self.cb_format.currentTextChanged.connect(self.format_changed)
        self.cb_format.setCurrentText(s.get("convert_format", "E01") if s.get("convert_format") in ("RAW", "E01", "AFF4") else "E01")
        self.format_changed(self.cb_format.currentText())
        left.addWidget(g)

        g = QGroupBox(tr("ハッシュ・検証"))
        v = QVBoxLayout(g)
        self.ck_md5, self.ck_sha1, self.ck_sha256 = QCheckBox("MD5"), QCheckBox("SHA-1"), QCheckBox("SHA-256")
        apply_hash_defaults(self.ck_md5, self.ck_sha1, self.ck_sha256)
        self.ck_verify = QCheckBox(tr("変換後に独立リーダーで再読込して照合する"))
        self.ck_verify.setChecked(True)
        for w in (self.ck_md5, self.ck_sha1, self.ck_sha256, self.ck_verify):
            v.addWidget(w)
        left.addWidget(g)

        g = QGroupBox(tr("ケース情報（任意）"))
        f = QFormLayout(g)
        self.ed_case, self.ed_evid, self.ed_exam, self.ed_desc, self.ed_notes = (QLineEdit() for _ in range(5))
        self.ed_exam.setText(s.get("examiner", ""))
        self.evid_row = EvidenceRow(self.ed_desc, self.ed_base)
        for lab, ed in ((tr("事件番号"), self.ed_case), (tr("証拠番号"), self.ed_evid), (tr("担当者"), self.ed_exam),
                        (tr("証拠名（Description）"), self.evid_row), (tr("備考"), self.ed_notes)):
            f.addRow(lab, ed)
        f.addRow(case_note_label())
        left.addWidget(g)

        row = QHBoxLayout()
        self.btn_start = QPushButton(tr("変換開始"))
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
        self.banner = QLabel(tr("まだ変換していません"))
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

    # ------------------------------------------------------------------ input / output settings
    def pick_input(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("入力イメージ"), os.path.dirname(self.ed_input.text()), FILTER)
        if p:
            self.ed_input.setText(os.path.normpath(p))
            self.inspect_input(reset_name=True)

    def pick_dest(self):
        d = QFileDialog.getExistingDirectory(self, tr("保存先フォルダ"), self.ed_dest.text())
        if d:
            self.ed_dest.setText(os.path.normpath(d))

    def _volumes_added(self) -> None:
        self.inspect_input()

    def inspect_input(self, reset_name: bool = False):
        path = self.ed_input.text().strip()
        self.detected = None
        if os.path.normcase(path) != os.path.normcase(self._inspected):
            self.btn_vol.reset()
        self._inspected = path
        if not path:
            self.lbl_detect.setText(tr("未選択"))
            self.lbl_detect.setStyleSheet("")
            return None
        try:
            det = detect(path, self.btn_vol.volumes)
            size = sum(os.path.getsize(p) for p in det.files)
            self.btn_vol.hide()
        except (InputError, OSError) as e:
            self.btn_vol.show_for(e, path)
            self.lbl_detect.setText(tr("読み取れません: {err}", err=e))
            self.lbl_detect.setStyleSheet("color:#b00000")
            return None
        self.detected = det
        what = tr("媒体サイズ") if det.format == "RAW" else tr("ファイルサイズ合計")
        txt = tr("検出形式: {fmt}（{basis}） / {n} ファイル / {what} {h} ({size} bytes)", fmt=det.format, basis=det.basis,
                 n=len(det.files), what=what, h=human(size), size=size)
        if det.warnings:
            txt += "".join("\n" + tr("注意: {w}", w=w) for w in det.warnings)
        self.lbl_detect.setText(txt)
        self.lbl_detect.setStyleSheet("color:#8a5a00" if det.warnings else "")
        if reset_name or not self.ed_base.text().strip():
            self.ed_base.setText(default_base(path))
        return det

    def format_changed(self, fmt: str):
        from .main_window import COMPRESSIONS
        self.cb_comp.clear()
        for key, lab in COMPRESSIONS[fmt]:
            self.cb_comp.addItem(lab, key)
        self.sp_level.setEnabled(fmt != "RAW")
        self.sp_seg.setEnabled(fmt != "AFF4")

    # ------------------------------------------------------------------ spec / start
    def hashes(self) -> list[str]:
        return [n for ck, n in ((self.ck_md5, "md5"), (self.ck_sha1, "sha1"), (self.ck_sha256, "sha256")) if ck.isChecked()]

    def build_spec(self) -> dict:
        fmt = self.cb_format.currentText()
        return {
            "mode": "convert",
            "input": self.ed_input.text().strip(),
            "input_extra": list(self.btn_vol.volumes),
            "output": {"format": fmt, "dest_dir": self.ed_dest.text().strip(), "base_name": self.ed_base.text().strip(),
                       "compression": self.cb_comp.currentData(), "level": self.sp_level.value(),
                       "segment_size": self.sp_seg.value() << 20 if fmt != "AFF4" else 0},
            "hashes": self.hashes(),
            "verify": self.ck_verify.isChecked(),
            "verify_container_hashes": self.mw.ck_container.isChecked() if hasattr(self.mw, "ck_container") else True,
            "case": {"case_number": self.ed_case.text(), "evidence_number": self.ed_evid.text(),
                     "examiner": self.ed_exam.text(), "description": self.ed_desc.text(), "notes": self.ed_notes.text()},
            "work_dir": self.mw.ed_work.text().strip(),
            "log_dir": self.mw.log_dir_for(self.ed_dest.text()),
        }

    def validate(self, spec: dict) -> str:
        o = spec["output"]
        if not spec["input"]:
            return tr("入力イメージを指定してください")
        if self.inspect_input() is None:
            return tr("入力イメージを読み取れません。ファイルを確認してください")
        if not o["dest_dir"] or not o["base_name"]:
            return tr("保存先フォルダとファイル名を指定してください")
        if any(c in o["base_name"] for c in '\\/:*?"<>|'):
            return tr("ファイル名に使用できない文字が含まれています")
        if not spec["hashes"]:
            return tr("ハッシュ方式を 1 つ以上選択してください")
        if not spec["work_dir"] or not spec["log_dir"]:
            return tr("作業フォルダとログ保存先を物理保全タブで指定してください")
        return ""

    def start(self):
        mw = self.mw
        if mw.proc is not None:
            QMessageBox.warning(self, APP_NAME, tr("取得・変換・ベンチマーク・検証のいずれかを実行中です"))
            return
        spec = self.build_spec()
        err = self.validate(spec)
        if err:
            QMessageBox.warning(self, APP_NAME, err)
            return
        o = spec["output"]
        det = self.detected
        if not check_names(self, o["base_name"], spec["case"]["description"]):
            return
        if QMessageBox.question(
                self, APP_NAME,
                tr("次のイメージを変換します。\n\n入力: {inp}（{fmt}）\n"
                   "出力形式: {ofmt}\n保存先: {dest}\nファイル名: {name}\n\n"
                   "入力イメージは変更しません。出力は派生証拠（Derived Evidence）として記録します。\n\nよろしいですか？",
                   inp=spec['input'], fmt=det.format, ofmt=o['format'], dest=o['dest_dir'], name=o['base_name'])
        ) != QMessageBox.StandardButton.Yes:
            return
        work = spec["work_dir"]
        for sub in ("tmp", "engine"):
            os.makedirs(os.path.join(work, sub), exist_ok=True)
        mw.settings.update({"convert_dest_dir": o["dest_dir"], "convert_format": o["format"], **mw.log_settings()})
        mw.save_settings(dict(mw.settings))
        self.result = None
        self.engine_error = ""
        self.log_view.clear()
        self.result_view.clear()
        self.bar.setValue(0)
        self.banner.setText(tr("変換を実行中です"))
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
        if QMessageBox.question(self, APP_NAME, tr("変換を中止しますか？（不完全な出力は削除されます）")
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
        elif t in ("convert_progress", "verify_progress"):
            tot = ev.get("total") or 1
            done, el = ev.get("bytes", 0), ev.get("elapsed") or 0
            self.bar.setValue(min(1000, int(done / tot * 1000)))
            speed = done / el if el else 0
            pct = min(100.0, done / tot * 100)
            if t == "convert_progress":
                txt = tr("変換中 {pct:.1f}%  {mbps:,.1f} MB/s  経過 {el}", pct=pct, mbps=speed / 1e6, el=fmt_hms(el))
            else:
                txt = tr("検証中 {pct:.1f}%  {mbps:,.1f} MB/s  経過 {el}", pct=pct, mbps=speed / 1e6, el=fmt_hms(el))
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
            msg = tr("変換エンジンが異常終了しました（終了コード {code}）", code=code) + (f": {self.engine_error}" if self.engine_error else "")
            self.lbl_stage.setText(msg)
            self.banner.setText(msg)
            self.banner.setStyleSheet(f"padding:8px;font-size:12pt;font-weight:bold;background:{RED}")
            self.result_view.setPlainText(tr("変換エンジンから結果が返りませんでした。出力は不完全として扱ってください。"))
            self.right_tabs.setCurrentIndex(1)
            return
        st = r.get("status")
        vr = r.get("verification_result") or (r.get("verification") or {}).get("status", "NOT_VERIFIED")
        if vr == "FAIL":
            color = RED
        elif st == "COMPLETE" and vr == "PASS" and not r.get("source_stored_hash_mismatch"):
            color = GREEN
        elif st in ("COMPLETE", "COMPLETE_WITH_ERRORS"):
            color = YELLOW
        else:
            color = RED
        self.lbl_stage.setText(tr("{s} / 検証 {vr}", s=STATUS_JA.get(st, st), vr=vr))
        self.banner.setText(tr("結果: {s}　／　検証: {v}", s=STATUS_JA.get(st, st), v=VERIFY_JA.get(vr, vr))
                            + ("\n" + tr("注意: 変換元イメージ内に記録されたハッシュが、読み出したデータと一致しません")
                               if r.get("source_stored_hash_mismatch") else ""))
        self.banner.setStyleSheet(f"padding:8px;font-size:14pt;font-weight:bold;background:{color}")
        self.result_view.setPlainText(result_text(r))
        self.right_tabs.setCurrentIndex(1)
