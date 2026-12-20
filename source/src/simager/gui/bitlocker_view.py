"""Panel of the physical safety tab: the unlocked BitLocker volumes of a disk source and how they are taken."""
from __future__ import annotations

from PySide6.QtWidgets import QGroupBox, QLabel, QVBoxLayout

from ..acqlog.report import human
from ..i18n import tr


class BitLockerPlanPanel(QGroupBox):
    def __init__(self):
        super().__init__(tr("BitLocker ボリュームの取り方"))
        self.setVisible(False)
        lay = QVBoxLayout(self)
        self.lbl_vols, self.lbl_mode, self.lbl_text, self.lbl_foot, self.lbl_warn = (QLabel() for _ in range(5))
        for w in (self.lbl_vols, self.lbl_mode, self.lbl_text, self.lbl_foot, self.lbl_warn):
            w.setWordWrap(True)
            lay.addWidget(w)
        self.lbl_mode.setStyleSheet("font-weight:bold")
        self.lbl_warn.setStyleSheet("font-weight:bold;color:#c27a00")

    def clear(self) -> None:
        self.setVisible(False)

    def set_info(self, volumes: list[str], mode_label: str, mode_text: str, total: int, time_text: str,
                 free: int | None, speed_text: str, most: int | None = None) -> None:
        most = total if most is None else most
        self.lbl_vols.setText(tr("対象のボリューム: {vols}", vols=", ".join(volumes)))
        self.lbl_mode.setText(tr("鍵を確かめられないときの取り方: {mode}（初期設定で変えられます）", mode=mode_label))
        self.lbl_text.setText(mode_text)
        self.lbl_foot.setText(
            tr("取得する量: 通常 {size}・最大 {most}（失敗したとき。無圧縮） ／ {time} ／ 保存先の空き容量: {free} ／ {speed}"
               " ／ 時間は取得のみの目安です（検証の時間は含みません）", size=human(total), most=human(most), time=time_text,
               free=human(free) if free is not None else tr("不明"), speed=speed_text))
        if free is not None and free < total:
            warn = tr("保存先の空き容量が、取得する量より少なくなっています。")
        elif free is not None and free < most:
            warn = tr("復号した状態の取得が失敗したり検証に合格しなかったりすると、暗号化されたままの部分も取得するため、"
                      "最大 {most} まで増えます（空き容量が {short} 足りなくなります）。", most=human(most), short=human(most - free))
        else:
            warn = ""
        self.lbl_warn.setText(warn)
        self.lbl_warn.setVisible(bool(warn))
        self.setVisible(True)
