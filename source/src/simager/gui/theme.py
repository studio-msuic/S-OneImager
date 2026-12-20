"""Look of the whole application: light theme, tool icons (inline SVG) and the header bar."""
from __future__ import annotations

import os

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QTabWidget, QVBoxLayout, QWidget

from ..i18n import tr

ACCENT = "#2563eb"
BG = "#f2f5fa"
SURFACE = "#ffffff"
BORDER = "#d9e0ea"
TEXT = "#1e293b"
MUTED = "#64748b"

_STROKE = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" '
           'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')

ICONS = {
    "disk": ("#2563eb", '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 14h18"/>'
                        '<circle cx="7.5" cy="17" r="0.9" fill="{c}"/><circle cx="11" cy="17" r="0.9" fill="{c}"/>'
                        '<path d="M8 8.5h8"/>'),
    "folder": ("#d97706", '<path d="M3 7.5a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
                          '<path d="M9 14.5l2 2 4-4"/>'),
    "chip": ("#7c3aed", '<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/>'
                        '<path d="M9 2.5v3M15 2.5v3M9 18.5v3M15 18.5v3M2.5 9h3M2.5 15h3M18.5 9h3M18.5 15h3"/>'),
    "rescue": ("#dc2626", '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/>'
                          '<path d="M5.6 5.6l3.6 3.6M14.8 14.8l3.6 3.6M18.4 5.6l-3.6 3.6M9.2 14.8l-3.6 3.6"/>'),
    "verify": ("#059669", '<path d="M12 2.8l7.5 3v5.6c0 4.6-3.2 8.2-7.5 9.8-4.3-1.6-7.5-5.2-7.5-9.8V5.8z"/>'
                          '<path d="M8.5 12.2l2.4 2.4 4.6-4.8"/>'),
    "convert": ("#0891b2", '<path d="M4 8h13l-3.5-3.5"/><path d="M20 16H7l3.5 3.5"/>'),
    "restore": ("#ea580c", '<rect x="3" y="13" width="18" height="8" rx="2"/><path d="M12 3v8"/>'
                           '<path d="M8.5 7.5L12 11l3.5-3.5"/><circle cx="7" cy="17" r="0.9" fill="{c}"/>'),
    "triage": ("#4f46e5", '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.3 15.3l5.2 5.2"/>'
                          '<path d="M7.5 9h6M7.5 12h4"/>'),
    "lock": ("#0f766e", '<rect x="4.5" y="10.5" width="15" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>'
                        '<circle cx="12" cy="15.5" r="1.3" fill="{c}"/>'),
    "gauge": ("#db2777", '<path d="M4.2 17.5a9 9 0 1 1 15.6 0"/><path d="M12 13.5l4.2-4.7"/>'
                         '<circle cx="12" cy="13.5" r="1.3" fill="{c}"/><path d="M7 17.5h10"/>'),
    "sliders": ("#475569", '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/>'
                           '<circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>'),
}

TOOL_ICONS = {tr("物理保全"): "disk", tr("論理保全"): "folder", tr("メモリ保全"): "chip",
              tr("Windows トリアージ"): "triage", tr("レスキュー保全"): "rescue",
              tr("イメージ検証"): "verify", tr("イメージ変換"): "convert", tr("復元・複製"): "restore", tr("ベンチマーク"): "gauge",
              tr("USBライトブロッカー"): "lock", tr("初期設定"): "sliders"}

QSS = f"""
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; }}
QToolTip {{ background: {TEXT}; color: #ffffff; border: none; padding: 5px 8px; border-radius: 4px; }}

QWidget#header {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0f172a, stop:0.6 #1e3a8a, stop:1 #2563eb); }}
QLabel#appTitle {{ color: #ffffff; font-size: 17pt; font-weight: 700; }}
QLabel#appSub {{ color: #c7d2fe; font-size: 9.5pt; }}
QLabel#chipOk {{ color: #064e3b; background: #a7f3d0; border-radius: 11px; padding: 3px 12px; font-weight: 600; }}
QLabel#chipWarn {{ color: #78350f; background: #fde68a; border-radius: 11px; padding: 3px 12px; font-weight: 600; }}

QTabWidget#nav {{ background: {SURFACE}; }}
QTabWidget#nav::pane {{ border: none; border-top: 1px solid {BORDER}; background: {BG}; }}
QTabWidget#nav > QTabBar {{ background: {SURFACE}; }}
QTabWidget#nav > QTabBar::tab {{ background: {SURFACE}; color: #475569; border: none; border-bottom: 3px solid transparent;
    padding: 10px 11px 9px 9px; margin: 0px; font-size: 10pt; }}
QTabWidget#nav > QTabBar::tab:hover {{ color: {TEXT}; background: #f1f5f9; }}
QTabWidget#nav > QTabBar::tab:selected {{ color: {ACCENT}; border-bottom: 3px solid {ACCENT}; font-weight: 700; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 10px; background: {SURFACE}; top: -1px; }}
QTabBar::tab {{ background: #e6ebf3; color: #334155; border: none; border-radius: 13px; padding: 5px 14px;
    margin: 6px 3px 8px 3px; }}
QTabBar::tab:hover {{ background: #d7e0ee; }}
QTabBar::tab:selected {{ background: {ACCENT}; color: #ffffff; font-weight: 600; }}
QTabBar::tab:disabled {{ color: #a0aec0; }}

QGroupBox {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; margin-top: 16px;
    padding: 12px 10px 10px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 12px; padding: 0 6px;
    color: #1e40af; font-weight: 700; }}

QPushButton {{ background: {SURFACE}; border: 1px solid #c5cfdc; border-radius: 6px; padding: 5px 14px; min-height: 20px; }}
QPushButton:hover {{ background: #eef3fb; border-color: #9fb3cf; }}
QPushButton:pressed {{ background: #dfe7f3; }}
QPushButton:disabled {{ color: #a0aec0; background: #f4f6f9; border-color: #e2e8f0; }}
QPushButton[primary="true"] {{ background: {ACCENT}; color: #ffffff; border: 1px solid #1d4ed8; font-weight: 700;
    padding: 7px 22px; }}
QPushButton[primary="true"]:hover {{ background: #1d4ed8; }}
QPushButton[primary="true"]:pressed {{ background: #1e40af; }}
QPushButton[primary="true"]:disabled {{ background: #bfd0ee; color: #f8fafc; border-color: #bfd0ee; }}
QPushButton[danger="true"] {{ color: #b91c1c; border-color: #f0b4b4; }}
QPushButton[danger="true"]:hover {{ background: #fef2f2; border-color: #e58a8a; }}
QPushButton[danger="true"]:disabled {{ color: #d6a3a3; border-color: #f1dede; background: #fbf7f7; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateTimeEdit {{ background: {SURFACE}; border: 1px solid #c5cfdc;
    border-radius: 6px; padding: 4px 6px; min-height: 20px; selection-background-color: #bfdbfe; selection-color: {TEXT}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ background: #f4f6f9; color: #94a3b8; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {BORDER}; selection-background-color: #dbeafe;
    selection-color: {TEXT}; }}

QPlainTextEdit, QTextEdit, QTextBrowser, QListWidget, QTreeView, QTreeWidget, QTableView, QTableWidget {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; selection-background-color: #dbeafe;
    selection-color: {TEXT}; }}
QTableView, QTableWidget {{ gridline-color: #e8edf3; }}
QHeaderView::section {{ background: #f1f5f9; color: #334155; border: none; border-right: 1px solid #e2e8f0;
    border-bottom: 1px solid {BORDER}; padding: 5px 6px; font-weight: 600; }}
QTableCornerButton::section {{ background: #f1f5f9; border: none; }}

QProgressBar {{ background: #e6ebf3; border: none; border-radius: 8px; min-height: 16px; text-align: center;
    color: {TEXT}; font-weight: 600; }}
QProgressBar::chunk {{ border-radius: 8px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3b82f6, stop:1 #06b6d4); }}

QLabel#banner {{ border-radius: 8px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QSplitter::handle {{ background: {BG}; }}
QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #c3cddb; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: #94a3b8; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #c3cddb; border-radius: 4px; min-width: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QCheckBox, QRadioButton {{ spacing: 6px; }}
"""


def icon(name: str, color: str | None = None) -> QIcon:
    ic = QIcon()
    for s in (16, 24, 32, 48, 64):
        ic.addPixmap(_render(name, s, color))
    return ic


def _render(name: str, size: int, color: str | None) -> QPixmap:
    """SVG drawn at the target size (crisp strokes at every size)."""
    from PySide6.QtSvg import QSvgRenderer
    c, body = ICONS[name]
    c = color or c
    r = QSvgRenderer(QByteArray(_STROKE.format(c=c, body=body.replace("{c}", c)).encode()))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p)
    p.end()
    return pm


def _arrows() -> str:
    from .. import config
    u = lambda n: config.asset_path(os.path.join("ui", n)).replace("\\", "/")
    return f"""
QComboBox::down-arrow {{ image: url({u("arrow_down.svg")}); width: 12px; height: 12px; }}
QComboBox::down-arrow:disabled {{ image: url({u("arrow_down_disabled.svg")}); }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border; width: 20px; border: none; background: transparent; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-position: top right; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: #eef3fb; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({u("arrow_up.svg")}); width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({u("arrow_down.svg")}); width: 10px; height: 10px; }}
QSpinBox::up-arrow:disabled {{ image: url({u("arrow_up_disabled.svg")}); }}
QSpinBox::down-arrow:disabled {{ image: url({u("arrow_down_disabled.svg")}); }}
QSpinBox, QDoubleSpinBox {{ padding-right: 22px; }}
"""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    try:
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    except AttributeError:
        pass
    pal = QPalette()
    for role, col in ((QPalette.ColorRole.Window, BG), (QPalette.ColorRole.Base, SURFACE),
                      (QPalette.ColorRole.AlternateBase, "#f7f9fc"), (QPalette.ColorRole.Button, SURFACE),
                      (QPalette.ColorRole.Text, TEXT), (QPalette.ColorRole.WindowText, TEXT),
                      (QPalette.ColorRole.ButtonText, TEXT), (QPalette.ColorRole.Highlight, ACCENT),
                      (QPalette.ColorRole.HighlightedText, "#ffffff"), (QPalette.ColorRole.ToolTipBase, TEXT),
                      (QPalette.ColorRole.ToolTipText, "#ffffff"), (QPalette.ColorRole.PlaceholderText, "#94a3b8"),
                      (QPalette.ColorRole.Link, ACCENT)):
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#94a3b8"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor("#94a3b8"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#a0aec0"))
    app.setPalette(pal)
    f = QFont("Yu Gothic UI", 10)
    f.setStyleHint(QFont.StyleHint.SansSerif)
    app.setFont(f)
    app.setStyleSheet(QSS + _arrows())


def note(text: str) -> QLabel:
    """Description line; English sentences are longer, so they wrap instead of widening the window."""
    from ..i18n import is_en
    lbl = QLabel(text)
    lbl.setWordWrap(is_en())
    return lbl


def header(title: str, subtitle: str, logo: str, admin: bool, extra: QWidget | None = None,
           trailing: QWidget | None = None) -> QWidget:
    w = QWidget()
    w.setObjectName("header")
    w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(18, 10, 18, 10)
    lay.setSpacing(12)
    lg = QLabel()
    pm = QPixmap(logo)
    if not pm.isNull():
        lg.setPixmap(pm.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    lay.addWidget(lg)
    col = QVBoxLayout()
    col.setSpacing(0)
    t = QLabel(title)
    t.setObjectName("appTitle")
    s = QLabel(subtitle)
    s.setObjectName("appSub")
    col.addWidget(t)
    col.addWidget(s)
    lay.addLayout(col)
    lay.addStretch(1)
    if extra is not None:
        lay.addWidget(extra)
    chip = QLabel(tr("管理者として実行中") if admin else tr("管理者権限なし"))
    chip.setObjectName("chipOk" if admin else "chipWarn")
    chip.setToolTip("" if admin else tr("物理ディスク・ボリューム・メモリの取得には、管理者として起動する必要があります"))
    lay.addWidget(chip)
    if trailing is not None:
        lay.addWidget(trailing)
    return w


def decorate_tools(top: QTabWidget) -> None:
    top.setObjectName("nav")
    top.setDocumentMode(True)
    top.setIconSize(QSize(22, 22))
    top.tabBar().setDrawBase(False)
    top.tabBar().setExpanding(False)
    for i in range(top.count()):
        name = TOOL_ICONS.get(top.tabText(i))
        if name:
            top.setTabIcon(i, icon(name))


def polish(owners) -> None:
    """Start / cancel buttons and result banners of each tool."""
    for o in owners:
        for attr in ("btn_start", "btn"):
            b = getattr(o, attr, None)
            if isinstance(b, QPushButton):
                b.setProperty("primary", True)
                break
        b = getattr(o, "btn_cancel", None)
        if isinstance(b, QPushButton):
            b.setProperty("danger", True)
        for attr in ("banner", "result_banner"):
            lb = getattr(o, attr, None)
            if isinstance(lb, QLabel):
                lb.setObjectName("banner")


def free_window(w: QWidget, frac: float = 0.85) -> None:
    """A dialog with minimize/maximize buttons, sized to the screen it opens on."""
    w.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowMinMaxButtonsHint | Qt.WindowType.WindowCloseButtonHint)
    p = w.parentWidget()
    scr = (p.screen() if p is not None else None) or QApplication.primaryScreen()
    if scr is not None:
        g = scr.availableGeometry()
        w.resize(int(g.width() * frac), int(g.height() * frac))
