"""About dialog (MSUIC logo, version, copyright holder, license) and the small button that opens it.

License texts are shown inside the dialog: opening them with another program would leave traces
(recent documents, prefetch) on the PC being acquired."""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QFontDatabase, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLayout, QPlainTextEdit, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

from .. import config
from ..i18n import tr
from ..winapi.fileinfo import long_path

COPYRIGHT = "Copyright (c) 2026 msuic"
CREDIT = COPYRIGHT.replace("Copyright (c)", "©")
LICENSE_FILES = ("LICENSE.txt", "LICENSE")
NOTICES_FILES = ("THIRD_PARTY_NOTICES.txt",)
LGPL_PARTS = (
    ("Qt / Qt for Python (PySide6, shiboken6)", "Copyright (C) The Qt Company Ltd. and other contributors."),
    ("FFmpeg", "Copyright (C) 2000-2026 FFmpeg Project"),
    ("libewf", "Copyright (C) 2006-2024, Joachim Metz"),
    ("talloc", "Copyright (C) Andrew Tridgell 2004-2005, Stefan Metzmacher 2006"),
)


def logo(name: str, width: int = 0, height: int = 0) -> QPixmap:
    r = QSvgRenderer(config.asset_path(os.path.join("logo", name + ".svg")))
    ds = r.defaultSize()
    if width:
        height = round(width * ds.height() / ds.width())
    else:
        width = round(height * ds.width() / ds.height())
    screen = QGuiApplication.primaryScreen()
    ratio = screen.devicePixelRatio() if screen else 1.0
    pm = QPixmap(round(width * ratio), round(height * ratio))
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p, QRectF(0, 0, pm.width(), pm.height()))
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def is_dark() -> bool:
    return QApplication.palette().window().color().lightness() < 128


def credit_button(on_dark: bool | None, height: int, app: str, slot) -> QToolButton:
    """on_dark: True on S-Imager's dark header, None = follow the window background (Windows dark mode)."""
    header = on_dark is True
    on_dark = is_dark() if on_dark is None else on_dark
    b = QToolButton()
    b.setObjectName("credit")
    pm = logo("msuic_mark_on_dark" if on_dark else "msuic_mark", height=height)
    b.setIcon(QIcon(pm))
    b.setIconSize(QSize(round(pm.width() / pm.devicePixelRatio()), height))
    b.setText(CREDIT)
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    b.setAutoRaise(True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setToolTip(tr("{app} について", app=app))
    color, hover = (("#f1f5f9" if header else "#aab4c3"), "#ffffff") if on_dark else ("#64748b", "#1b3969")
    b.setStyleSheet(f"QToolButton#credit {{ color: {color}; border: none; background: transparent; padding: 2px 4px; }}"
                    f"QToolButton#credit:hover {{ color: {hover}; text-decoration: underline; }}")
    b.clicked.connect(slot)
    return b


def find_file(folder: str, names: tuple[str, ...]) -> str:
    for n in names:
        p = os.path.join(folder, n)
        if os.path.isfile(long_path(p)):
            return p
    return ""


class TextDialog(QDialog):
    def __init__(self, parent: QWidget | None, title: str, path: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(780, 560)
        v = QVBoxLayout(self)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        with open(long_path(path), encoding="utf-8-sig", errors="replace") as f:
            self.text.setPlainText(f.read())
        v.addWidget(self.text)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton(tr("閉じる"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget | None, app: str, version: str, subtitle: str, folder: str = ""):
        super().__init__(parent)
        self.setWindowTitle(tr("{app} について", app=app))
        folder = folder or config.app_root()
        self.license_path = find_file(folder, LICENSE_FILES)
        self.notices_path = find_file(folder, NOTICES_FILES)
        v = QVBoxLayout(self)
        v.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)  # a resizable window is capped at 2/3 of the screen  # a resizable window is capped at 2/3 of the screen
        v.setContentsMargins(28, 24, 28, 20)
        v.setSpacing(10)
        self.logo = QLabel()
        self.logo.setPixmap(logo("msuic_full_on_dark" if is_dark() else "msuic_full", width=420))
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.logo)
        v.addSpacing(6)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color: palette(mid);")
        v.addWidget(line)
        title = QLabel(f"{app}  {version}")
        f = title.font()
        f.setPointSizeF(f.pointSizeF() + 3)
        f.setBold(True)
        title.setFont(f)
        v.addWidget(title)
        self.lines = [subtitle, COPYRIGHT,
                      tr("Apache License 2.0 で配布しています。同梱している第三者のソフトウェアは、それぞれの許諾条件に従います。")]
        for t in self.lines:
            lab = QLabel(t)
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v.addWidget(lab)
        self.lgpl_lines = ([tr("LGPL で使っている部品（差し替えできる別ファイルとして同梱）:")]
                           + [f"{name}  {owner}" for name, owner in LGPL_PARTS]
                           + [tr("GPL と LGPL の全文は licenses フォルダにあります（場所は「第三者のソフトウェア」の一覧）。")])
        self.lgpl = QWidget()
        box = QVBoxLayout(self.lgpl)
        box.setContentsMargins(0, 4, 0, 0)
        box.setSpacing(1)
        for i, t in enumerate(self.lgpl_lines):
            lab = QLabel(t)
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            f = lab.font()
            f.setPointSizeF(f.pointSizeF() - 1)
            lab.setFont(f)
            if 0 < i < len(self.lgpl_lines) - 1:
                lab.setContentsMargins(14, 0, 0, 0)
            box.addWidget(lab)
        v.addWidget(self.lgpl)
        row = QHBoxLayout()
        self.btn_license = QPushButton(tr("ライセンス（LICENSE）"))
        self.btn_license.clicked.connect(self.show_license)
        self.btn_notices = QPushButton(tr("第三者のソフトウェア"))
        self.btn_notices.clicked.connect(self.show_notices)
        for b, p in ((self.btn_license, self.license_path), (self.btn_notices, self.notices_path)):
            if p:
                row.addWidget(b)
            else:
                b.hide()
        row.addStretch(1)
        close = QPushButton(tr("閉じる"))
        close.setDefault(True)
        close.clicked.connect(self.accept)
        row.addWidget(close)
        v.addLayout(row)

    def show_license(self) -> None:
        TextDialog(self, self.btn_license.text(), self.license_path).exec()

    def show_notices(self) -> None:
        TextDialog(self, self.btn_notices.text(), self.notices_path).exec()
