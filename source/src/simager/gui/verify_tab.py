"""Stand-alone verification tab: re-verify an existing E01 / AFF4 / RAW image."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                             QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                             QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..timefmt import fmt_finish, fmt_hms
from ..acqlog.report import VERIFY_JA
from ..i18n import tr
from .aff4_volumes import AddVolumesButton
from .theme import note
from ..engine.reader import SegmentError
from ..verification import batch, standalone
from .threads import keep_until_finished

BATCH_COLS = [tr("結果"), tr("イメージ"), tr("形式"), tr("取得ログ")]
RESULT_COLOR = {"PASS": "#dcf5dc", "FAIL": "#ffd6d6", batch.MISSING: "#ffd6d6"}


class _Find(QThread):
    done = Signal(object)

    def __init__(self, root: str):
        super().__init__()
        self.root, self._stop = root, False

    def cancel(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            r = batch.find_items(self.root, lambda: self._stop)
        except Exception as e:
            r = e
        if not self._stop:
            self.done.emit(r)


class VerifyTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.result = None
        self.files: list[str] = []
        self.fmt = ""
        self.image_notes: list[str] = []
        self.log_hashes: dict = {}
        self.log_note = ""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        lay.addWidget(note(tr("保存済みのイメージを読み直してハッシュを照合します。イメージは読み取り専用で開き、変更しません。"
                                "検証ログは「取得設定」のログ保存先に出力します。")))

        g = QGroupBox(tr("対象イメージ"))
        f = QFormLayout(g)
        row = QHBoxLayout()
        self.ed_image = QLineEdit()
        self.ed_image.setReadOnly(True)
        b = QPushButton(tr("参照…"))
        b.clicked.connect(self.choose_image)
        self.btn_view = QPushButton(tr("中身を確認"))
        self.btn_view.setToolTip(tr("イメージの中のファイルを一覧で表示します（BitLocker は鍵で復号して表示）"))
        self.btn_view.setEnabled(False)
        self.btn_view.clicked.connect(self.show_contents)
        self._viewers: list = []
        self.btn_vol = AddVolumesButton()
        self.btn_vol.added.connect(self._volumes_added)
        row.addWidget(self.ed_image)
        row.addWidget(b)
        row.addWidget(self.btn_vol)
        row.addWidget(self.btn_view)
        f.addRow(tr("イメージ（E01 / AFF4 / AFF4-L / RAW）"), row)
        self.lbl_files = QLabel("-")
        self.lbl_files.setWordWrap(True)
        f.addRow(tr("構成ファイル"), self.lbl_files)
        lay.addWidget(g)

        g2 = QGroupBox(tr("照合の基準（取得ログを選ぶと自動入力。E01 / AFF4 に格納されたハッシュも自動で照合します）"))
        f2 = QFormLayout(g2)
        row2 = QHBoxLayout()
        self.ed_log = QLineEdit()
        self.ed_log.setReadOnly(True)
        b2 = QPushButton(tr("取得ログ（.log.json）を選択…"))
        b2.clicked.connect(self.choose_log)
        b3 = QPushButton(tr("クリア"))
        b3.clicked.connect(self.clear_reference)
        row2.addWidget(self.ed_log)
        row2.addWidget(b2)
        row2.addWidget(b3)
        f2.addRow(tr("取得ログ"), row2)
        self.ed_md5, self.ed_sha1, self.ed_sha256 = QLineEdit(), QLineEdit(), QLineEdit()
        for ed, lab in ((self.ed_md5, "MD5"), (self.ed_sha1, "SHA-1"), (self.ed_sha256, "SHA-256")):
            ed.setPlaceholderText(tr("任意（手入力も可）"))
            f2.addRow(lab, ed)
        self.lbl_ref_note = QLabel("")
        self.lbl_ref_note.setWordWrap(True)
        self.lbl_ref_note.setStyleSheet("color:#b00000")
        self.lbl_ref_note.hide()
        f2.addRow(self.lbl_ref_note)
        self.expected_size = None
        lay.addWidget(g2)

        gb = QGroupBox(tr("一括検証（フォルダの中の取得ログに記録されたイメージをすべて検証）"))
        vb = QVBoxLayout(gb)
        rowb = QHBoxLayout()
        self.ed_batch = QLineEdit()
        self.ed_batch.setReadOnly(True)
        self.ed_batch.setPlaceholderText(tr("フォルダを選ぶか、この画面へドラッグ"))
        bb = QPushButton(tr("フォルダを選ぶ…"))
        bb.clicked.connect(self.choose_batch_folder)
        self.btn_batch = QPushButton(tr("一括検証開始"))
        self.btn_batch.setEnabled(False)
        self.btn_batch.clicked.connect(self.start_batch)
        rowb.addWidget(self.ed_batch, 1)
        rowb.addWidget(bb)
        rowb.addWidget(self.btn_batch)
        vb.addLayout(rowb)
        self.lbl_batch = QLabel("")
        self.lbl_batch.setWordWrap(True)
        vb.addWidget(self.lbl_batch)
        self.batch_table = QTableWidget(0, len(BATCH_COLS))
        self.batch_table.setHorizontalHeaderLabels(BATCH_COLS)
        self.batch_table.verticalHeader().setVisible(False)
        self.batch_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.batch_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hh = self.batch_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.batch_table.setMinimumHeight(110)
        vb.addWidget(self.batch_table)
        lay.addWidget(gb)
        self.batch_items: list[dict] = []
        self.batch_mode = False
        self.batch_result = None
        self._find: _Find | None = None
        self._batch_cur = ""
        self.engine_error = ""

        row3 = QHBoxLayout()
        self.ck_indep = QCheckBox(tr("独立リーダー（E01: libewf / AFF4: pyaff4）で検証する"))
        self.ck_indep.setChecked(True)
        self.sp_workers = QSpinBox()
        self.sp_workers.setRange(1, 64)
        self.sp_workers.setValue(min(8, os.cpu_count() or 4))
        self.btn = QPushButton(tr("検証開始"))
        self.btn.setMinimumHeight(34)
        self.btn.clicked.connect(self.start)
        self.btn_cancel = QPushButton(tr("中止"))
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel)
        for w in (self.ck_indep, QLabel(tr("並列数")), self.sp_workers):
            row3.addWidget(w)
        row3.addStretch()
        row3.addWidget(self.btn)
        row3.addWidget(self.btn_cancel)
        lay.addLayout(row3)

        self.lbl_status = QLabel(tr("待機中"))
        font = QFont()
        font.setPointSize(12)
        font.setBold(True)
        self.lbl_status.setFont(font)
        lay.addWidget(self.lbl_status)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        lay.addWidget(self.bar)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        mono = QFont("MS Gothic")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.view.setFont(mono)
        lay.addWidget(self.view, 1)
        self.setAcceptDrops(True)

    # ------------------------------------------------------------------
    def set_image(self, path: str, keep_reference: bool = False, extra=()) -> bool:
        """Choose the image to verify.  A different image drops the reference taken for the previous one.
        ``extra``: the other files of the same acquisition (AFF4 volumes kept in other folders)."""
        old = self.ed_image.text()
        other = bool(old) and os.path.normcase(os.path.abspath(old)) != os.path.normcase(os.path.abspath(path))
        if other:
            self.btn_vol.reset()
        if str(path).lower().endswith(".aff4"):
            self.btn_vol.preset(f for f in extra if f.lower().endswith(".aff4") and os.path.isfile(f)
                                and os.path.normcase(f) != os.path.normcase(path))
        if not keep_reference and other:
            self.clear_reference()
        self.ed_image.setText(path)
        try:
            self.fmt, self.files, self.image_notes = standalone.detect_with_notes(path, self.btn_vol.volumes)
            self.btn_vol.hide()
        except (SegmentError, OSError) as e:
            self.btn_vol.show_for(e, path)
            self.fmt, self.files, self.image_notes = "", [], []
            self.lbl_files.setText(tr("このイメージは検証できません: {err}", err=e))
            self.lbl_files.setStyleSheet("color:#b00000")
            self.btn_view.setEnabled(False)
            return False
        total = sum(os.path.getsize(p) for p in self.files if os.path.exists(p))
        self.lbl_files.setText(tr("{fmt} / {n} ファイル / 合計 {total:,} bytes", fmt=self.fmt, n=len(self.files), total=total) + "\n" +
                               "\n".join(self.files[:6]) + ("\n…" if len(self.files) > 6 else "")
                               + ("\n" + tr("論理保全（AFF4-L）: 中の各ファイルを manifest と照合し、"
                                            "下の MD5 / SHA-1 / SHA-256 はコンテナ全体のハッシュと照合します")
                                  if self.fmt == "AFF4-L" else "")
                               + "".join("\n" + tr("注意: {note}", note=n) for n in self.image_notes))
        self.lbl_files.setStyleSheet("color:#8a5a00" if self.image_notes else "")
        self.btn_view.setEnabled(True)
        if self.ed_log.text():
            self._check_log_lists_image()
        return True

    def _container(self) -> bool:
        ck = getattr(self.mw, "ck_container", None)
        return ck.isChecked() if ck is not None else True

    def _volumes_added(self) -> None:
        self.set_image(self.ed_image.text(), keep_reference=True)

    def prefill(self, path: str, log: str | None = None, files=()) -> bool:
        """取得結果から開くとき: イメージと、取得ログにあるそのイメージの照合値を入れる。照合値を入れたら True。
        ``files``: the acquisition's files for this image (every volume of an AFF4 kept in several folders)."""
        self.clear_reference()
        items = []
        if log and os.path.isfile(log):
            try:
                items = batch.items_from_log(log)
            except (OSError, ValueError):
                items = []
        key = os.path.normcase(os.path.abspath(path))
        it = next((i for i in items if key in {os.path.normcase(os.path.abspath(p)) for p in (i.get("files") or [])}
                   or os.path.normcase(os.path.abspath(i.get("recorded") or "")) == key), None)
        self.set_image(path, extra=list(files) + list((it or {}).get("files") or []))
        if it is None:
            return False
        self.ed_log.setText(log)
        self._fill_from_log(it["expected"], it.get("expected_size"), it.get("files") or [])
        return True

    def _fill_from_log(self, hashes: dict, size, files: list[str]):
        self.log_hashes = {k: (hashes.get(k) or "").lower() for k in ("md5", "sha1", "sha256") if hashes.get(k)}
        self.ed_md5.setText(hashes.get("md5", ""))
        self.ed_sha1.setText(hashes.get("sha1", ""))
        self.ed_sha256.setText(hashes.get("sha256", ""))
        self.expected_size = size
        self.log_files = list(files)
        self._check_log_lists_image()

    def _check_log_lists_image(self) -> None:
        """The log must be about the chosen image: compared by file name, as images are often moved after acquisition."""
        self.log_note = ""
        self.lbl_ref_note.hide()
        files = getattr(self, "log_files", [])
        if not self.files or not files:
            return
        names = {os.path.normcase(os.path.basename(p)) for p in files}
        if not any(os.path.normcase(os.path.basename(p)) in names for p in self.files):
            self.log_note = tr("この取得ログには、選んだイメージ（{name}）が記録されていません。別のイメージの取得ログではないか確かめてください",
                               name=os.path.basename(self.files[0]))
        self.lbl_ref_note.setText(self.log_note)
        self.lbl_ref_note.setVisible(bool(self.log_note))

    def _typed(self) -> dict:
        return {"md5": self.ed_md5.text(), "sha1": self.ed_sha1.text(), "sha256": self.ed_sha256.text()}

    def show_contents(self, path: str | None = None):
        from .aff4l_content import Aff4LContentDialog
        from .image_content import ImageContentDialog
        path = path or self.ed_image.text().strip()
        if not path:
            return None
        self._viewers = [d for d in self._viewers if d.isVisible()]
        same = os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.ed_image.text() or path))
        if same and self.fmt == "AFF4-L":
            dlg = Aff4LContentDialog(path, self)
        else:
            dlg = ImageContentDialog(path, self, extra=self.files if same and self.fmt == "AFF4" else ())
        self._viewers.append(dlg)
        dlg.show()
        return dlg

    def add_dropped(self, paths: list[str]):
        dirs = [p for p in paths if os.path.isdir(p)]
        if dirs:
            self.set_batch_folder(os.path.normpath(dirs[0]))
            return
        files = [p for p in paths if os.path.isfile(p)]
        if files:
            self.set_image(os.path.normpath(files[0]))

    # ------------------------------------------------------------------ batch
    def choose_batch_folder(self):
        d = QFileDialog.getExistingDirectory(self, tr("取得ログのあるフォルダ"), self.ed_batch.text())
        if d:
            self.set_batch_folder(os.path.normpath(d))

    def set_batch_folder(self, folder: str):
        if self._find is not None:
            self._find.cancel()
        self.ed_batch.setText(folder)
        self.batch_items = []
        self.batch_table.setRowCount(0)
        self.btn_batch.setEnabled(False)
        self.lbl_batch.setText(tr("取得ログを探しています…"))
        self._find = _Find(folder)
        self._find.done.connect(self._on_found)
        keep_until_finished(self._find)
        self._find.start()

    def _on_found(self, res):
        self._find = None
        if isinstance(res, Exception):
            self.lbl_batch.setText(tr("フォルダを読めません: {err}", err=res))
            return
        items, problems = res
        self.batch_items = items
        self.batch_problems = problems
        self.batch_table.setRowCount(len(items))
        for r, it in enumerate(items):
            vals = [batch.status_text(batch.MISSING) if not it["files"] else "", batch.item_name(it), it.get("format", ""),
                    it["log"]]
            for c, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                cell.setToolTip(v if c != 1 else "\n".join(it["files"] or it.get("missing") or []))
                self.batch_table.setItem(r, c, cell)
            if not it["files"]:
                self._color_row(r, batch.MISSING)
        ready = sum(1 for it in items if it["files"])
        text = tr("取得ログから {n} 個のイメージが見つかりました（検証できるもの {ready} 個）", n=len(items), ready=ready)
        if not items:
            text = tr("このフォルダには S-Imager の取得ログ（.log.json）がありません")
        if problems:
            text += "\n" + tr("検証しない取得ログ・注意: {n} 件（一括検証の一覧にも書きます）", n=len(problems)) + "\n" + \
                "\n".join(problems[:5]) + ("\n…" if len(problems) > 5 else "")
        self.lbl_batch.setText(text)
        self.btn_batch.setEnabled(ready > 0 and self.mw.proc is None)

    def _color_row(self, r: int, status: str):
        col = RESULT_COLOR.get(status)
        for c in range(self.batch_table.columnCount()):
            cell = self.batch_table.item(r, c)
            if cell is not None:
                cell.setBackground(QColor(col) if col else QColor(0, 0, 0, 0))

    def start_batch(self):
        mw = self.mw
        if mw.proc is not None:
            QMessageBox.warning(self, tr("検証"), tr("取得・ベンチマーク・検証のいずれかを実行中です"))
            return
        if not any(it["files"] for it in self.batch_items):
            return
        root = self.ed_batch.text().strip()
        spec = {"verify_batch": True, "items": self.batch_items, "hashes": ["md5", "sha256"],
                "problems": list(getattr(self, "batch_problems", [])),
                "independent": self.ck_indep.isChecked(), "workers": self.sp_workers.value(),
                "verify_container_hashes": self._container(),
                "log_dirs": [mw.log_dir_for(os.path.dirname(it["files"][0]) if it["files"] else root)
                             for it in self.batch_items],
                "summary_dir": mw.log_dir_for(root), "log_dir": mw.log_dir_for(root),
                "work_dir": mw.ed_work.text().strip()}
        for r in range(self.batch_table.rowCount()):
            if self.batch_items[r]["files"]:
                self.batch_table.item(r, 0).setText("")
                self._color_row(r, "")
        self.batch_mode = True
        self.batch_result = None
        self.result = None
        self.engine_error = ""
        self.view.clear()
        self.bar.setValue(0)
        self.lbl_status.setText(tr("一括検証を開始しています…"))
        self.lbl_status.setStyleSheet("")
        self.btn.setEnabled(False)
        self.btn_batch.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self._batch_cur = ""
        mw.launch_engine(spec, self.on_event, self.on_finished)

    def _batch_finished(self, code):
        out = self.batch_result
        self.btn_batch.setEnabled(any(it["files"] for it in self.batch_items))
        if not out:
            self.lbl_status.setText(tr("検証エンジンが異常終了しました（終了コード {code}）", code=code)
                                    + (f": {self.engine_error}" if self.engine_error else ""))
            self.lbl_status.setStyleSheet("color:#b00000")
            return
        res = out["results"]
        counts: dict = {}
        for x in res:
            counts[x["status"]] = counts.get(x["status"], 0) + 1
        all_ok = bool(res) and all(x["status"] == "PASS" for x in res) and len(res) == out["total"] \
            and not out.get("problems")
        detail = tr("、").join(f"{batch.status_text(k)} {v}" for k, v in counts.items())
        if out.get("problems"):
            detail += tr("、検証しなかった取得ログ・注意 {n}", n=len(out["problems"]))
        if out["stopped"]:
            self.lbl_status.setText(tr("一括検証を止めました（{n} 個まで: {detail}）", n=len(res), detail=detail) if res
                                    else tr("一括検証を止めました"))
            self.lbl_status.setStyleSheet("")
        else:
            self.bar.setValue(1000)
            self.lbl_status.setText(tr("一括検証が終わりました: {n} 個（{detail}）", n=len(res), detail=detail))
            self.lbl_status.setStyleSheet("color:#006000" if all_ok else "color:#b00000")
            self.mw.announcer.play("batch_ok" if all_ok else "batch_ng", "")
        lines = [f"{batch.status_text(x['status'])}  {batch.item_name(x['item'])}" for x in res]
        if out.get("problems"):
            lines += ["", tr("検証しなかった取得ログ・注意:")] + ["  " + p for p in out["problems"]]
        if out.get("summary_files"):
            lines += ["", tr("一覧: {files}", files=", ".join(out["summary_files"]))]
        if out.get("summary_error"):
            lines += ["", out["summary_error"]]
        self.view.setPlainText("\n".join(lines))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_dropped([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def shutdown_viewers(self):
        for d in self._viewers:
            d.close()
        self._viewers = []

    def choose_image(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("検証するイメージ"), "",
                                              tr("イメージ (*.E01 *.aff4 *.dd *.raw *.img *.001);;すべて (*)"))
        if path:
            self.set_image(os.path.normpath(path))

    def load_log(self, path: str):
        ref = standalone.reference_from_log(path)
        self.log_files = []
        self.ed_log.setText(path)
        if not self.files and ref["files"]:
            first = next((p for p in ref["files"] if os.path.exists(p)), None)
            if first:
                self.set_image(first, keep_reference=True, extra=ref["files"])
        self._fill_from_log(ref["hashes"], ref.get("size"), ref["files"])

    def choose_log(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("取得ログ"), self.mw.ed_log.text(), tr("取得ログ (*.log.json)"))
        if not path:
            return
        try:
            self.load_log(os.path.normpath(path))
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, tr("検証"), tr("取得ログを読み込めません: {err}", err=e))

    def clear_reference(self):
        self.ed_log.clear()
        for ed in (self.ed_md5, self.ed_sha1, self.ed_sha256):
            ed.clear()
        self.expected_size = None
        self.log_hashes = {}
        self.log_files = []
        self.log_note = ""
        self.lbl_ref_note.hide()

    def start(self):
        mw = self.mw
        if mw.proc is not None:
            QMessageBox.warning(self, tr("検証"), tr("取得・ベンチマーク・検証のいずれかを実行中です"))
            return
        if not self.files:
            QMessageBox.warning(self, tr("検証"), tr("検証するイメージを選択してください")
                                if not self.ed_image.text() else self.lbl_files.text())
            return
        missing = [p for p in self.files if not os.path.exists(p)]
        if missing:
            QMessageBox.critical(self, tr("検証"), tr("イメージファイルがありません: {files}", files=missing[:3]))
            return
        try:
            expected = standalone.validate_hashes(self._typed())
        except ValueError as e:
            QMessageBox.critical(self, tr("検証"), str(e))
            return
        from_log = bool(self.ed_log.text())
        edited = from_log and expected != self.log_hashes
        if edited:
            source = tr("手入力（取得ログの値から変更）")
        else:
            source = tr("取得ログ") if from_log else (tr("手入力") if expected else tr("イメージ内格納値のみ"))
        notes = [self.log_note] if self.log_note else []
        spec = {"verify_only": True, "format": self.fmt, "files": self.files, "expected": expected,
                "expected_size": self.expected_size if from_log and not edited else None,
                "reference_source": source, "reference_log": self.ed_log.text() or None,
                "reference_log_hashes": self.log_hashes if edited else None, "reference_notes": notes,
                "image_notes": list(self.image_notes),
                "hashes": ["md5", "sha256"], "independent": self.ck_indep.isChecked(),
                "verify_container_hashes": self._container(),
                "workers": self.sp_workers.value(), "log_dir": mw.log_dir_for(os.path.dirname(self.files[0])),
                "work_dir": mw.ed_work.text().strip()}
        self.result = None
        self.engine_error = ""
        self.view.clear()
        self.bar.setValue(0)
        self.lbl_status.setText(tr("検証を開始しています…"))
        self.lbl_status.setStyleSheet("")
        self.btn.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.t0 = time.time()
        mw.launch_engine(spec, self.on_event, self.on_finished)

    def cancel(self):
        if self.mw.proc is not None:
            self.mw.proc.write(b"cancel\n")
            self.btn_cancel.setEnabled(False)
            self.lbl_status.setText(tr("検証を中止しています…"))

    def on_event(self, ev):
        t = ev.get("type")
        if t == "batch_item":
            self._batch_cur = tr("{i} / {n}: {name}", i=ev["index"] + 1, n=ev["total"], name=ev.get("name", ""))
            self.batch_table.item(ev["index"], 0).setText(tr("検証中"))
            self.batch_table.scrollToItem(self.batch_table.item(ev["index"], 0))
            self.lbl_status.setText(self._batch_cur)
        elif t == "batch_item_result":
            self.batch_table.item(ev["index"], 0).setText(batch.status_text(ev.get("status")))
            self._color_row(ev["index"], ev.get("status"))
        elif t == "batch_result":
            self.batch_result = ev["result"]
        elif t == "verify_progress":
            tot = ev.get("total") or 1
            done, el = ev["bytes"], ev.get("elapsed") or 0
            self.bar.setValue(min(1000, int(done / tot * 1000)))
            speed = done / el if el else 0
            txt = tr("検証中 {pct:.1f}%  {mbps:,.1f} MB/s  経過 {el}", pct=min(100.0, done / tot * 100), mbps=speed / 1e6,
                     el=fmt_hms(el))
            if speed and done < tot:
                eta = (tot - done) / speed
                txt += tr("  残り {rem}  完了予定 {eta}", rem=fmt_hms(eta),
                          eta=fmt_finish(eta))
            self.lbl_status.setText((self._batch_cur + "\n" if self.batch_mode else "") + txt)
        elif t == "verify_result":
            self.result = ev["result"]
        elif t == "engine_error":
            self.engine_error = ev.get("message", "")

    def on_finished(self, code):
        self.mw.proc = None
        self.btn.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        if self.batch_mode:
            self.batch_mode = False
            self._batch_finished(code)
            return
        r = self.result
        if not r:
            self.lbl_status.setText(tr("検証エンジンが異常終了しました（終了コード {code}）", code=code)
                                    + (f": {self.engine_error}" if getattr(self, "engine_error", "") else ""))
            self.lbl_status.setStyleSheet("color:#b00000")
            return
        ver = r["verification"]
        st = ver.get("status")
        el = ver.get("elapsed") or 0
        self.bar.setValue(1000 if st in ("PASS", "FAIL", "NOT_VERIFIED") else self.bar.value())
        self.lbl_status.setText(tr("検証結果: {v}　所要時間 {el}（完了 {fin}）", v=VERIFY_JA.get(st, st),
                                   el=fmt_hms(el), fin=r.get('finished', '')[-8:]))
        warn = ver.get("container_error")
        if warn and st == "PASS":
            self.lbl_status.setText(self.lbl_status.text() + "\n"
                                    + tr("注意: コンテナ（ファイルごと）のハッシュを計算できませんでした: {err}", err=warn))
        if r.get("log_error"):
            self.lbl_status.setText(self.lbl_status.text() + "\n" + r["log_error"])
            warn = warn or r["log_error"]
        self.lbl_status.setStyleSheet("color:#006000" if st == "PASS" and not warn else "color:#b00000" if st == "FAIL"
                                      else "color:#8a5a00")
        self.view.setPlainText(standalone.text_report(r) + "\n" + (r.get("log_error") if r.get("log_error") and not r.get("log_files")
                                                                   else tr("ログ: {files}", files=", ".join(r.get("log_files", [])))))
