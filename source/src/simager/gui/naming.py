"""File-name / evidence-name checks and the widgets that every acquisition tab shares."""
from __future__ import annotations

import datetime
import re

from PySide6.QtCore import QObject
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
                             QWidget)

from .. import APP_NAME
from ..config import DEFAULTS
from ..i18n import tr

INVALID = set('\\/:*?"<>|') | {chr(c) for c in range(0x20)} | {"\x7f"}
FULLWIDTH_FIRST, FULLWIDTH_LAST, IDEOGRAPHIC_SPACE = 0xFF01, 0xFF5E, "　"

GUIDE = tr("半角英数字・ハイフン（-）・アンダースコア（_）で付けてください。日本語・全角文字・空白は、受け取った側の解析ツールで"
           "開けない・名前が「?」になる・照合に失敗する原因になることがあります。例: 20261003_Tokyo_01_PC-A")
CONFIRM = tr("ファイル名または証拠名に、日本語・全角文字・空白が含まれています。受け取った側の解析ツールで、イメージを開けない・"
             "名前が「?」になる・照合に失敗する原因になることがあります。半角英数字・ハイフン（-）・アンダースコア（_）に"
             "することをお勧めします。このまま開始しますか？")
CASE_NOTE = tr("事件番号・担当者・備考は日本語も入力できます（E01 の古い形式のヘッダーでは日本語が「?」になります）。")
INVALID_STYLE = "color:#b00000"
WARN_STYLE = "background:#fff3c4;color:#000000;padding:2px"


def classify(name: str) -> tuple[list[str], bool]:
    invalid: list[str] = []
    for c in name:
        if c in INVALID and c not in invalid:
            invalid.append(c)
    return invalid, any(ord(c) > 127 or c == " " for c in name)


def to_halfwidth(name: str) -> str:
    out = []
    for c in name:
        o = ord(c)
        if FULLWIDTH_FIRST <= o <= FULLWIDTH_LAST:
            out.append(chr(o - 0xFEE0))
        elif c == IDEOGRAPHIC_SPACE:
            out.append("_")
        else:
            out.append(c)
    return "".join(out)


def date_prefixed(name: str, today: datetime.date) -> str:
    rest = name[9:] if re.match(r"\d{8}_", name) else name
    return f"{today:%Y%m%d}_{rest}"


def model_part(model: str) -> str:
    s = re.sub(r"[^A-Za-z0-9.\-]+", "_", to_halfwidth(model or ""))
    return s.strip("_.-")


def with_model(name: str, model: str) -> str:
    m = model_part(model)
    if not m or name.endswith(m):
        return name
    if name and not name.endswith(("_", "-")):
        name += "_"
    return name + m


def show_chars(chars: list[str]) -> str:
    return " ".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in chars)


def apply_hash_defaults(ck_md5: QCheckBox, ck_sha1: QCheckBox, ck_sha256: QCheckBox, org: list[str] | None = None) -> None:
    """All hashes unless the organization (org_settings.json) chose otherwise."""
    on = org or DEFAULTS["hashes"]
    for ck, n in ((ck_md5, "md5"), (ck_sha1, "sha1"), (ck_sha256, "sha256")):
        ck.setChecked(n in on)


def org_or_default(settings: dict, key: str) -> list[str]:
    return list((settings.get("org_applied") or {}).get(key) or DEFAULTS[key])


class NameStatus(QLabel):
    def __init__(self, edit: QLineEdit):
        super().__init__()
        self.edit = edit
        self.setWordWrap(True)
        edit.textChanged.connect(self.refresh)
        self.refresh()

    def refresh(self, *_) -> None:
        bad, warn = classify(self.edit.text())
        if bad:
            self.setText(tr("使えない文字があります: ") + show_chars(bad))
            self.setStyleSheet(INVALID_STYLE)
        elif warn:
            self.setText(tr("日本語・全角文字・空白が含まれています（推奨しません）"))
            self.setStyleSheet(WARN_STYLE)
        else:
            self.setText("")
            self.setStyleSheet("")
        if self.parent() is not None:
            self.setVisible(bool(self.text()))


class NameRow(QWidget):
    """File-name field + 日付 / モデル / 半角に直す buttons + status + naming guide."""

    def __init__(self, edit: QLineEdit | None = None, guide: bool = True, model=None):
        super().__init__()
        self.edit = edit if edit is not None else QLineEdit()
        self.model = model
        self.btn_date = QPushButton(tr("日付"))
        self.btn_model = QPushButton(tr("モデル"))
        self.btn_model.setToolTip(tr("選んだディスクのモデル名をファイル名の後ろに付けます"))
        self.btn_model.setVisible(model is not None)
        self.btn_half = QPushButton(tr("半角に直す"))
        self.btn_date.clicked.connect(lambda: self.edit.setText(date_prefixed(self.edit.text(), datetime.date.today())))
        self.btn_model.clicked.connect(self.add_model)
        self.btn_half.clicked.connect(lambda: self.edit.setText(to_halfwidth(self.edit.text())))
        self.status = NameStatus(self.edit)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(self.edit, 1)
        row.addWidget(self.btn_date)
        row.addWidget(self.btn_model)
        row.addWidget(self.btn_half)
        lay.addLayout(row)
        lay.addWidget(self.status)
        self.status.refresh()
        self.refresh_model()
        if guide:
            lab = QLabel(GUIDE)
            lab.setWordWrap(True)
            lab.setStyleSheet("color:#555555")
            lay.addWidget(lab)


    def current_model(self) -> str:
        return model_part(self.model() if self.model else "")

    def refresh_model(self) -> None:
        self.btn_model.setEnabled(bool(self.current_model()))

    def add_model(self) -> None:
        if self.model:
            self.edit.setText(with_model(self.edit.text(), self.model() or ""))


class EvidenceNameLink(QObject):
    """File name -> 証拠名, one way, while the check box is on; a manual edit of 証拠名 turns it off."""

    def __init__(self, base_edit: QLineEdit, desc_edit: QLineEdit, check: QCheckBox):
        super().__init__(check)
        self.base_edit, self.desc_edit, self.check = base_edit, desc_edit, check
        base_edit.textChanged.connect(self.mirror)
        desc_edit.textEdited.connect(lambda _t: check.setChecked(False))
        check.toggled.connect(lambda on: self.mirror() if on else None)
        self.mirror()

    def mirror(self, *_) -> None:
        if self.check.isChecked() and self.desc_edit.text() != self.base_edit.text():
            self.desc_edit.setText(self.base_edit.text())


class EvidenceRow(QWidget):
    def __init__(self, desc_edit: QLineEdit, base_edit: QLineEdit):
        super().__init__()
        self.edit = desc_edit
        self.check = QCheckBox(tr("ファイル名と同じにする"))
        self.check.setChecked(True)
        self.status = NameStatus(desc_edit)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(desc_edit, 1)
        row.addWidget(self.check)
        lay.addLayout(row)
        lay.addWidget(self.status)
        self.status.refresh()
        self.link = EvidenceNameLink(base_edit, desc_edit, self.check)


def case_note_label() -> QLabel:
    lab = QLabel(CASE_NOTE)
    lab.setWordWrap(True)
    lab.setStyleSheet("color:#555555")
    return lab


def invalid_names(base: str, desc: str) -> list[str]:
    bad = classify(base)[0]
    return bad + [c for c in classify(desc)[0] if c not in bad]


def check_names(parent, base: str, desc: str) -> bool:
    """False when the start must be stopped (invalid characters, or the user chose to go back)."""
    bad = invalid_names(base, desc)
    if bad:
        QMessageBox.warning(parent, APP_NAME, tr("ファイル名または証拠名に使用できない文字が含まれています: ") + show_chars(bad))
        return False
    if classify(base)[1] or classify(desc)[1]:
        box = QMessageBox(QMessageBox.Icon.Warning, APP_NAME, CONFIRM, parent=parent)
        go = box.addButton(tr("このまま開始"), QMessageBox.ButtonRole.AcceptRole)
        back = box.addButton(tr("戻って直す"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(back)
        box.exec()
        return box.clickedButton() is go
    return True
