"""Initial settings tab: make org_settings.json (the organization's defaults) on screen."""
from __future__ import annotations

import json
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                             QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from .. import APP_NAME, config, i18n
from ..device import bitlocker_plan as bp
from ..i18n import tr
from .theme import note

MEMOS = ("_メモ", "_note")  # i18n-keep
SHOWN = ("format", "compression", "level", "segment_mb", "hashes", "memory_hashes", "logical_hashes", "verify",
         "verify_independent", "verify_container_hashes", "dest_dir",
         "log_to_dest", "examiner", "language", "prevent_sleep", "announce", "announce_language",
         "bitlocker_unconfirmed", "bitlocker_size_gb")


def _yes_no(yes: str, no: str) -> QComboBox:
    cb = QComboBox()
    cb.addItem(yes, True)
    cb.addItem(no, False)
    return cb


class OrgTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.rows: dict[str, QCheckBox] = {}
        self.fields: dict[str, QWidget] = {}
        self.kept: dict = {}
        self.bad: list[str] = []
        self.load_problem = ""
        self.memo_key = MEMOS[0]
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        lay = QVBoxLayout(body)

        lay.addWidget(note(tr("組織の既定値（{file}）を画面で作ります。左のチェックを入れた項目だけを組織で決め、"
                              "S-Imager.exe と同じフォルダのファイルに書きます。", file=config.ORG_FILE)))
        lay.addWidget(note(tr("保存すると、このフォルダの S-Imager を次に起動したときから、使う人全員の初期値になります。"
                              "各自が画面で変えた値は次回もそのまま使われますが、組織が新しく決めた項目・値を変えた項目は、"
                              "組織の値に切り替わります。")))
        self.lbl_file = QLabel()
        self.lbl_file.setWordWrap(True)
        self.lbl_file.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.lbl_file)

        cols = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        lay.addLayout(cols)

        g, grid = self._group(tr("イメージの形式"))
        self.cb_format = QComboBox()
        self.cb_format.addItems(["E01", "RAW", "AFF4"])
        self.cb_comp = QComboBox()
        self.sp_level = QSpinBox()
        self.sp_level.setRange(1, 9)
        self.sp_level.setValue(1)
        seg = QWidget()
        sl = QHBoxLayout(seg)
        sl.setContentsMargins(0, 0, 0, 0)
        self.sp_seg = QSpinBox()
        self.sp_seg.setRange(0, 1 << 20)
        self.sp_seg.setSuffix(tr(" MiB (0=分割なし)"))
        self.sp_seg.setValue(config.DEFAULTS["segment_mb"])
        sl.addWidget(self.sp_seg, 1)
        presets = QHBoxLayout()
        presets.setContentsMargins(0, 0, 0, 0)
        for mb, lab in ((51200, tr("50 GiB（標準）")), (4095, tr("4095 MiB（FAT32 の保存先）")), (0, tr("分割なし"))):
            b = QPushButton(lab)
            b.clicked.connect(lambda _=False, v=mb: self.sp_seg.setValue(v))
            presets.addWidget(b)
        presets.addStretch()
        self.seg_presets = QWidget()
        self.seg_presets.setLayout(presets)
        self._row(grid, "format", tr("イメージ形式"), self.cb_format)
        self._row(grid, "compression", tr("圧縮方式"), self.cb_comp)
        self._row(grid, "level", tr("圧縮レベル（1=高速 〜 9=高圧縮）"), self.sp_level)
        self._row(grid, "segment_mb", tr("分割サイズ"), seg, extra=self.seg_presets)
        self.cb_format.currentTextChanged.connect(self._fill_compressions)
        self._fill_compressions(self.cb_format.currentText())
        left.addWidget(g)

        g, grid = self._group(tr("ハッシュ・検証"))
        hw = QWidget()
        hl = QHBoxLayout(hw)
        hl.setContentsMargins(0, 0, 0, 0)
        self.ck_md5, self.ck_sha1, self.ck_sha256 = QCheckBox("MD5"), QCheckBox("SHA-1"), QCheckBox("SHA-256")
        for ck in (self.ck_md5, self.ck_sha1, self.ck_sha256):
            hl.addWidget(ck)
        hl.addStretch()
        for ck in (self.ck_md5, self.ck_sha1, self.ck_sha256):
            ck.setChecked(True)
        self.ck_sha1_sub = {}
        sub = {}
        for key in ("memory_hashes", "logical_hashes"):
            w = QWidget()
            wl = QHBoxLayout(w)
            wl.setContentsMargins(0, 0, 0, 0)
            wl.addWidget(QLabel(tr("MD5・SHA-256（必ず取得）＋")))
            ck = QCheckBox("SHA-1")
            ck.setChecked(True)
            ck.toggled.connect(self._refresh)
            wl.addWidget(ck)
            wl.addStretch()
            self.ck_sha1_sub[key], sub[key] = ck, w
        self.cb_verify = _yes_no(tr("する"), tr("しない"))
        self.cb_indep = _yes_no(tr("する"), tr("しない"))
        self.cb_container = _yes_no(tr("計算する"), tr("計算しない"))
        self._row(grid, "hashes", tr("ハッシュ（物理保全。どの形式でもこの組み合わせ）"), hw)
        self._row(grid, "memory_hashes", tr("ハッシュ（メモリ保全）"), sub["memory_hashes"])
        self._row(grid, "logical_hashes", tr("ハッシュ（論理保全）"), sub["logical_hashes"])
        self._row(grid, "verify", tr("取得後にイメージを再読込して検証"), self.cb_verify)
        self._row(grid, "verify_independent", tr("独立リーダー（libewf / pyaff4）で検証"), self.cb_indep)
        self._row(grid, "verify_container_hashes", tr("検証のとき、イメージファイルごとのハッシュも計算"), self.cb_container)
        left.addWidget(g)

        g, grid = self._group(tr("BitLocker の鍵を確かめられないとき（物理ディスクの取得）"))
        self.cb_bl_mode = QComboBox()
        for key in bp.MODES:
            self.cb_bl_mode.addItem(bp.MODE_LABELS[key], key)
        self.sp_bl_gb = QSpinBox()
        self.sp_bl_gb.setRange(*config._ORG_RANGES["bitlocker_size_gb"])
        self.sp_bl_gb.setSuffix(" GB")
        self.sp_bl_gb.setValue(config.DEFAULTS["bitlocker_size_gb"])
        self._row(grid, "bitlocker_unconfirmed", tr("取り方"), self.cb_bl_mode)
        self._row(grid, "bitlocker_size_gb", tr("容量で切り替えるときの境目"), self.sp_bl_gb)
        grid.addWidget(note(tr("鍵を確かめられないボリュームは、どの設定でも Windows が復号した状態で取得します。"
                               "設定で決まるのは、暗号化されたままの部分も取得するかどうかです。")), grid.rowCount(), 0, 1, 2)
        left.addWidget(g)

        g, grid = self._group(tr("保存先・担当者"))
        dw = QWidget()
        dl = QHBoxLayout(dw)
        dl.setContentsMargins(0, 0, 0, 0)
        self.ed_dest = QLineEdit()
        bd = QPushButton(tr("参照…"))
        bd.clicked.connect(self._pick_dest)
        dl.addWidget(self.ed_dest, 1)
        dl.addWidget(bd)
        self.cb_log_to_dest = _yes_no(tr("イメージの保存先フォルダ"), tr("取得設定で指定したログ保存先"))
        self.ed_exam = QLineEdit()
        self._row(grid, "dest_dir", tr("保存先フォルダ"), dw)
        self._row(grid, "log_to_dest", tr("ログの保存先"), self.cb_log_to_dest)
        self._row(grid, "examiner", tr("担当者"), self.ed_exam)
        right.addWidget(g)

        g, grid = self._group(tr("表示・電源・終了の知らせ"))
        self.cb_language = QComboBox()
        self.cb_language.setObjectName("language")
        for code, name in i18n.LANGUAGES:
            self.cb_language.addItem(name, code)
        self.cb_sleep = _yes_no(tr("させない"), tr("Windows の設定どおり"))
        self.cb_announce = _yes_no(tr("知らせる"), tr("知らせない"))
        self.cb_announce_lang = QComboBox()
        self.cb_announce_lang.addItem(tr("英語"), "en")
        self.cb_announce_lang.addItem(tr("日本語"), "ja")
        self._row(grid, "language", tr("表示言語"), self.cb_language)
        self._row(grid, "prevent_sleep", tr("起動中に PC をスリープさせない"), self.cb_sleep)
        self._row(grid, "announce", tr("保全が終わったら音で知らせる"), self.cb_announce)
        self._row(grid, "announce_language", tr("知らせる言語"), self.cb_announce_lang)
        right.addWidget(g)

        gm = QGroupBox(tr("メモ（動作には影響しません）"))
        ml = QVBoxLayout(gm)
        self.ed_memo = QLineEdit()
        self.ed_memo.setPlaceholderText(tr("例: ○○課の既定値（2026年11月決定）"))
        self.ed_memo.textChanged.connect(self._refresh)
        ml.addWidget(self.ed_memo)
        right.addWidget(gm)
        right.addStretch()

        gp = QGroupBox(tr("保存される内容"))
        pl = QVBoxLayout(gp)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(QFont("Consolas", 10))
        self.preview.setMinimumHeight(150)
        pl.addWidget(self.preview)
        self.lbl_kept = QLabel()
        self.lbl_kept.setWordWrap(True)
        pl.addWidget(self.lbl_kept)
        lay.addWidget(gp)

        bar = QHBoxLayout()
        self.btn_take = QPushButton(tr("取得設定の今の値を入れる"))
        self.btn_take.setToolTip(tr("物理保全の「取得設定」とメモリ保全・論理保全のハッシュの値を各欄に入れます。チェックは変えません"))
        self.btn_take.clicked.connect(self.take_current)
        self.btn_reload = QPushButton(tr("ファイルを読み直す"))
        self.btn_reload.clicked.connect(self.load)
        self.btn_delete = QPushButton(tr("組織の既定値をやめる（ファイルを削除）"))
        self.btn_delete.setProperty("danger", True)
        self.btn_delete.clicked.connect(self.delete)
        self.btn = QPushButton(tr("保存する"))
        self.btn.setMinimumHeight(34)
        self.btn.clicked.connect(self.save)
        for b in (self.btn_take, self.btn_reload, self.btn_delete):
            bar.addWidget(b)
        bar.addStretch()
        bar.addWidget(self.btn)
        lay.addLayout(bar)

        for w in (self.cb_format, self.cb_comp, self.cb_verify, self.cb_indep, self.cb_container, self.cb_log_to_dest,
                  self.cb_language,
                  self.cb_sleep, self.cb_announce, self.cb_announce_lang, self.cb_bl_mode):
            w.currentIndexChanged.connect(self._refresh)
        for w in (self.sp_level, self.sp_seg, self.sp_bl_gb):
            w.valueChanged.connect(self._refresh)
        for w in (self.ck_md5, self.ck_sha1, self.ck_sha256):
            w.toggled.connect(self._refresh)
        for w in (self.ed_dest, self.ed_exam):
            w.textChanged.connect(self._refresh)
        self.rows["compression"].toggled.connect(lambda on: on and self.rows["format"].setChecked(True))
        self.rows["format"].toggled.connect(lambda on: on or self.rows["compression"].setChecked(False))
        self.load()

    # ------------------------------------------------------------------ building
    def _group(self, title: str) -> tuple[QGroupBox, QGridLayout]:
        g = QGroupBox(title)
        grid = QGridLayout(g)
        grid.setColumnStretch(1, 1)
        return g, grid

    def _row(self, grid: QGridLayout, key: str, label: str, widget: QWidget, extra: QWidget | None = None):
        ck = QCheckBox(label)
        ck.setToolTip(tr("チェックを入れると、この項目を組織で決めます"))
        r = grid.rowCount()
        grid.addWidget(ck, r, 0)
        grid.addWidget(widget, r, 1)
        widgets = [widget]
        if extra is not None:
            grid.addWidget(extra, r + 1, 1)
            widgets.append(extra)
        for w in widgets:
            w.setEnabled(False)
        ck.toggled.connect(lambda on: [w.setEnabled(on) for w in widgets])
        ck.toggled.connect(self._refresh)
        self.rows[key] = ck
        self.fields[key] = widget

    def _fill_compressions(self, fmt: str):
        from .main_window import COMPRESSIONS
        cur = self.cb_comp.currentData()
        self.cb_comp.blockSignals(True)
        self.cb_comp.clear()
        for key, lab in COMPRESSIONS[fmt]:
            self.cb_comp.addItem(lab, key)
        self.cb_comp.setCurrentIndex(max(0, self.cb_comp.findData(cur)))
        self.cb_comp.blockSignals(False)
        self.sp_level.setToolTip(tr("RAW は圧縮しないため使いません") if fmt == "RAW" else "")
        self._refresh()

    def _pick_dest(self):
        d = QFileDialog.getExistingDirectory(self, tr("フォルダを選択"), self.ed_dest.text())
        if d:
            self.ed_dest.setText(os.path.normpath(d))

    # ------------------------------------------------------------------ values
    def _set(self, key: str, v):
        w = self.fields[key]
        if key == "format":
            self.cb_format.setCurrentText(v)
        elif key == "compression":
            self.cb_comp.setCurrentIndex(max(0, self.cb_comp.findData(v)))
        elif key == "level":
            self.sp_level.setValue(v)
        elif key == "segment_mb":
            self.sp_seg.setValue(v)
        elif isinstance(w, QSpinBox):
            w.setValue(v)
        elif key == "hashes":
            for ck, n in ((self.ck_md5, "md5"), (self.ck_sha1, "sha1"), (self.ck_sha256, "sha256")):
                ck.setChecked(n in v)
        elif key in self.ck_sha1_sub:
            self.ck_sha1_sub[key].setChecked("sha1" in v)
        elif isinstance(w, QComboBox):
            w.setCurrentIndex(max(0, w.findData(v)))
        elif isinstance(w, QLineEdit):
            w.setText(v)
        elif key == "dest_dir":
            self.ed_dest.setText(v)

    def _get(self, key: str):
        w = self.fields[key]
        if key == "format":
            return self.cb_format.currentText()
        if key == "compression":
            return self.cb_comp.currentData()
        if key == "level":
            return self.sp_level.value()
        if key == "segment_mb":
            return self.sp_seg.value()
        if isinstance(w, QSpinBox):
            return w.value()
        if key == "hashes":
            return [n for ck, n in ((self.ck_md5, "md5"), (self.ck_sha1, "sha1"), (self.ck_sha256, "sha256"))
                    if ck.isChecked()]
        if key in self.ck_sha1_sub:
            return ["md5"] + (["sha1"] if self.ck_sha1_sub[key].isChecked() else []) + ["sha256"]
        if key == "dest_dir":
            return self.ed_dest.text().strip()
        if isinstance(w, QComboBox):
            return w.currentData()
        return w.text().strip()

    def collect(self) -> dict:
        items: dict = {}
        if self.ed_memo.text().strip():
            items[self.memo_key] = self.ed_memo.text().strip()
        for k in SHOWN:
            if self.rows[k].isChecked():
                items[k] = self._get(k)
        for k, v in self.kept.items():
            items.setdefault(k, v)
        return items

    def _refresh(self, *_):
        if not hasattr(self, "preview"):
            return
        self.preview.setPlainText(json.dumps(self.collect(), ensure_ascii=False, indent=2))

    # ------------------------------------------------------------------ file
    def load(self):
        raw, self.load_problem = config.read_org_file()
        self.kept, self.bad = {}, []
        for ck in self.rows.values():
            ck.setChecked(False)
        self.ed_memo.clear()
        self.memo_key = MEMOS[1] if i18n.is_en() else MEMOS[0]
        from .main_window import COMPRESSIONS
        for k, v in sorted((raw or {}).items(), key=lambda kv: kv[0] != "format"):
            if k in MEMOS and not self.ed_memo.text():
                self.memo_key = k
                self.ed_memo.setText(str(v))
            elif k.startswith("_"):
                self.kept[k] = v
            elif not config.org_value_ok(k, v) or (k == "compression" and not any(
                    v in dict(COMPRESSIONS[f]) for f in ([raw["format"]] if self.rows["format"].isChecked() else COMPRESSIONS))):
                self.bad.append(k)
            elif k in self.rows:
                if k == "compression" and v not in dict(COMPRESSIONS[self.cb_format.currentText()]):
                    self.cb_format.setCurrentText(next(f for f in COMPRESSIONS if v in dict(COMPRESSIONS[f])))
                self._set(k, v)
                self.rows[k].setChecked(True)
            else:
                self.kept[k] = v
        path = config.org_settings_path()
        if self.load_problem:
            state = tr("読めませんでした: {p}", p=self.load_problem)
        elif raw is None:
            state = tr("まだありません（標準の既定値で動いています）")
        else:
            n = len([k for k in raw if not k.startswith("_")])
            state = tr("あります（{n} 項目）", n=n)
        self.lbl_file.setText(tr("ファイル: {path}\n状態: {state}", path=path, state=state))
        notes = []
        if self.kept:
            notes.append(tr("この画面にない項目（そのまま残します）: {items}",
                            items=", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in self.kept.items())))
        if self.bad:
            notes.append(tr("使えない項目（起動時に無視されています。保存すると消えます）: {items}", items=", ".join(self.bad)))
        self.lbl_kept.setText("\n".join(notes))
        self.lbl_kept.setVisible(bool(notes))
        self.btn_delete.setEnabled(raw is not None or bool(self.load_problem))
        self._refresh()

    def take_current(self):
        mw = self.mw
        vals = {"format": mw.cb_format.currentText(), "level": mw.sp_level.value(), "segment_mb": mw.sp_seg.value(),
                "hashes": mw._hashes(), "memory_hashes": mw.memory_tab.hashes(),
                "logical_hashes": mw.logical_tab.hashes(), "verify": mw.ck_verify.isChecked(), "verify_independent": mw.ck_indep.isChecked(),
                "verify_container_hashes": mw.ck_container.isChecked(),
                "dest_dir": mw.ed_dest.text().strip(), "log_to_dest": mw.ck_log_to_dest.isChecked(),
                "examiner": mw.ed_exam.text().strip(), "language": mw.cmb_lang.currentData(),
                "prevent_sleep": mw.ck_awake.isChecked(), "announce": mw.ck_announce.isChecked(),
                "announce_language": mw.cb_announce_lang.currentData(),
                "bitlocker_unconfirmed": mw.settings.get("bitlocker_unconfirmed", bp.DEFAULT_MODE),
                "bitlocker_size_gb": int(mw.settings.get("bitlocker_size_gb") or bp.DEFAULT_SIZE_GB)}
        for k, v in vals.items():
            self._set(k, v)
        self._set("compression", mw.cb_comp.currentData())
        self._refresh()

    def save(self):
        items = self.collect()
        if not [k for k in items if not k.startswith("_")]:
            QMessageBox.warning(self, APP_NAME, tr("組織で決める項目がありません。決めたい項目の左のチェックを入れてください。"))
            return
        if "hashes" in items and not items["hashes"]:
            QMessageBox.warning(self, APP_NAME, tr("ハッシュを 1 つ以上選んでください。"))
            return
        if self.load_problem and os.path.exists(config.org_settings_path()):
            if QMessageBox.question(self, APP_NAME, tr("今のファイルは読めませんでした（{p}）。この画面の内容で置き換えますか？",
                                                       p=self.load_problem)) != QMessageBox.StandardButton.Yes:
                return
        try:
            path = config.save_org_file(items)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("保存できませんでした（{e}）", e=e))
            return
        self.load()
        QMessageBox.information(self, APP_NAME, tr(
            "保存しました。\n{path}\n\nこのフォルダの S-Imager を次に起動したときから、使う人全員の初期値になります。"
            "今開いている画面の値は変わりません。", path=path))

    def delete(self):
        if QMessageBox.question(self, APP_NAME, tr(
                "{file} を削除して、組織の既定値をやめますか？\n\n次回の起動から組織の既定値は使われません。"
                "各自がこれまでに使っていた値はそのまま残り、まだ使ったことのない人は標準の既定値になります。", file=config.ORG_FILE)) != QMessageBox.StandardButton.Yes:
            return
        try:
            config.delete_org_file()
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("削除できませんでした（{e}）", e=e))
            return
        self.load()
