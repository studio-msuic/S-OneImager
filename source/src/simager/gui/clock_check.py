"""手元の正しい時計の表示がその時刻になった瞬間に押して、取得を実行している PC の時計とのずれを記録する。"""
from __future__ import annotations

import datetime
import weakref

from PySide6.QtCore import QTime, QTimer
from PySide6.QtWidgets import QCheckBox, QGridLayout, QLabel, QLineEdit, QPushButton, QTimeEdit, QWidget

from ..device.clock import measure, next_minute, offset_text
from ..i18n import tr


class ClockCheck(QWidget):
    _all: "weakref.WeakSet[ClockCheck]" = weakref.WeakSet()

    def __init__(self, parent=None, clock=None, note: str = "", ntp: bool = False):
        super().__init__(parent)
        ClockCheck._all.add(self)
        self.clock = clock or (lambda: datetime.datetime.now().astimezone())
        self.result: dict | None = None
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        self.ck_ntp = None
        if ntp:
            self.ck_ntp = QCheckBox(tr("ネットにつながっていれば時刻サーバー（ntp.nict.jp など）にも問い合わせる"))
            self.ck_ntp.setChecked(True)
            self.ck_ntp.setToolTip(tr("保全が終わってから問い合わせます（物理保全・メモリ保全では、PC の情報を記録した後）。"
                                      "問い合わせの跡が PC に残るのを避けたいときは外してください。"))
            g.addWidget(self.ck_ntp, 0, 0, 1, 2)
        self.lbl_pc = QLabel()
        self.ed_time = QTimeEdit()
        self.ed_time.setDisplayFormat("HH:mm:ss")
        self.ed_source = QLineEdit()
        self.ed_source.setPlaceholderText(tr("基準にした時計（例: 電波時計、スマートフォン）"))
        self.btn = QPushButton(tr("手元の時計がこの時刻になった瞬間に押す"))
        self.btn.clicked.connect(self.record)
        self.lbl_result = QLabel(tr("未記録"))
        self.lbl_result.setWordWrap(True)
        r = 1 if ntp else 0
        g.addWidget(QLabel(tr("PC の時計")), r + 0, 0)
        g.addWidget(self.lbl_pc, r + 0, 1)
        g.addWidget(QLabel(tr("基準の時刻")), r + 1, 0)
        g.addWidget(self.ed_time, r + 1, 1)
        g.addWidget(QLabel(tr("基準")), r + 2, 0)
        g.addWidget(self.ed_source, r + 2, 1)
        g.addWidget(self.btn, r + 3, 0, 1, 2)
        g.addWidget(self.lbl_result, r + 4, 0, 1, 2)
        if note:
            lbl = QLabel(note)
            lbl.setWordWrap(True)
            lbl.setStyleSheet("color: gray;")
            g.addWidget(lbl, r + 5, 0, 1, 2)
        g.setColumnStretch(1, 1)
        self.reset_target()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(200)
        self._tick()

    def reset_target(self) -> None:
        t = next_minute(self.clock())
        self.ed_time.setTime(QTime(t.hour, t.minute, t.second))

    def _tick(self) -> None:
        self.lbl_pc.setText(self.clock().strftime("%Y-%m-%d %H:%M:%S %z"))

    def record(self) -> None:
        pc = self.clock()
        q = self.ed_time.time()
        off = measure(pc, datetime.time(q.hour(), q.minute(), q.second()))
        ref = pc - datetime.timedelta(seconds=off)
        result = {"pc_time": pc.isoformat(timespec="milliseconds"), "reference_time": ref.isoformat(timespec="seconds"),
                  "offset_seconds": round(off, 1), "reference_source": self.ed_source.text().strip()}
        text = tr("{text}（基準 {ref} の瞬間に PC は {pc}）", text=offset_text(off),
                  ref=ref.strftime("%H:%M:%S"), pc=pc.strftime("%H:%M:%S.%f")[:-3])
        for w in list(ClockCheck._all):
            w.result = dict(result)
            w.lbl_result.setText(text)
            if w is not self:
                w.ed_source.setText(result["reference_source"])
            w.reset_target()

    def ntp_enabled(self) -> bool:
        return bool(self.ck_ntp and self.ck_ntp.isChecked())

    def value(self) -> dict | None:
        if self.result is None:
            return None
        return dict(self.result, reference_source=self.ed_source.text().strip())
