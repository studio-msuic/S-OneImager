"""Manual reporting only. Never attach case data or query a service at startup."""
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QVBoxLayout, QWidget)

from ..i18n import tr

ISSUES = "https://github.com/studio-msuic/S-Imager/issues/new/choose"
FORM = ("https://docs.google.com/forms/d/e/"
        "1FAIpQLSd323rFCmwXDBKb54AxhF7VSpAK2-WLWXejBZGLqVEtgUNjNg/viewform")


class BugReportDialog(QDialog):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(tr("S-Imager のバグ報告"))
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        notice = QLabel(tr("選択した窓口を既定のブラウザーで開きます。ログや調査データは自動送信されません。"
                           "個人情報や機密情報は記載しないでください。"))
        notice.setWordWrap(True)
        layout.addWidget(notice)
        for title, note, url in (
            ("GitHub Issues", tr("公開されます。GitHub アカウントが必要です。"), ISSUES),
            (tr("Google フォーム"), tr("回答は一般公開されません。ログイン不要です。"), FORM),
        ):
            row = QHBoxLayout()
            button = QPushButton(title)
            button.setAutoDefault(False)
            button.clicked.connect(lambda checked=False, target=url: self.open_url(target))
            row.addWidget(button)
            description = QLabel(note)
            description.setWordWrap(True)
            row.addWidget(description, 1)
            layout.addLayout(row)
        self.error = QLabel(tr("ブラウザーを開けませんでした。次の URL をコピーして開いてください。"))
        self.error.setWordWrap(True)
        self.address = QLineEdit()
        self.address.setReadOnly(True)
        for widget in (self.error, self.address):
            widget.hide()
            layout.addWidget(widget)
        close = QDialogButtonBox()
        close.addButton(tr("閉じる"), QDialogButtonBox.ButtonRole.RejectRole).setDefault(True)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.resize(520, self.sizeHint().height())

    def open_url(self, url: str) -> None:
        if QDesktopServices.openUrl(QUrl(url)):
            self.accept()
            return
        self.error.show()
        self.address.setText(url)
        self.address.show()
        self.address.setFocus()
        self.address.selectAll()
