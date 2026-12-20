"""USB write blocker tab: switch the Windows USB storage write-protect policy and automount, show each USB disk's state."""
from __future__ import annotations

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                             QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME
from ..acqlog.report import human
from ..device import automount as am
from ..device import removable_read as rr
from ..device import usb_writeblock as wb
from ..i18n import tr
from ..winapi import kernel as k
from .threads import keep_until_finished

GREEN, YELLOW, RED = "#dcf5dc", "#fff3c4", "#ffd6d6"
NOTE = tr("有効にすると、この PC に初めて接続したディスクは「オフライン・読み取り専用」になり（マウントされず、書き込みもできません）、"
          "USB メモリへの書き込みも拒否されます。取得元は接続する前に有効にしてください。\n"
          "以前この PC に接続したことのある機器は対象外になることがあります。下の一覧で「書き込み」が「禁止」になっていなければ、"
          "その機器を選んで「選んだ機器を読み取り専用にする」を押してください。\n"
          "有効の間は、後から接続した保存先のディスクもオフラインになり、ドライブ文字が付きません。保存先は有効にする前に接続してください。\n"
          "設定は Windows に保存され、ディスクには何も書き込みません。解除すると、S-Imager が変えた設定を元に戻します。\n"
          "ソフトウェアによる書き込み防止です。ハードウェアライトブロッカーと同等ではありません。")
AM_NOTE = tr("無効にすると、新しく接続した機器のボリュームを Windows が自動でマウントせず、ドライブ文字も付けません"
             "（mountvol /N と同じ設定。再起動後も残ります）。エクスプローラー・検索の索引作成・ウイルス対策などが取得元を開く機会を減らせます。\n"
             "以前この PC に接続したことのある機器には、前と同じドライブ文字が付きます。"
             "取得元を接続する前に「接続していない機器のドライブ文字の記録を消す」を押すと、付かなくなります。"
             "保存先にする機器は無効にする前に接続してください（後から接続するとドライブ文字が付かず、保存先に選べません）。\n"
             "USB メモリなどのリムーバブル媒体は対象外です。無効にしても、記録を消しても、Windows がマウントしてドライブ文字を付けます。防ぐには下の読み取り拒否を使ってください。\n"
             "書き込み防止ではありません。書き込みを防ぐには上の USB ライトブロッカーを使ってください。")
RR_NOTE = tr("USB メモリ・SD カードなどのリムーバブル媒体は、自動マウントを無効にしてもマウントされます。"
            "防ぐには読み取り拒否を有効にします（グループ ポリシー「リムーバブル ディスク: 読み取りアクセスの拒否」と同じ設定。"
            "再起動後も残ります）。\n"
            "有効にした後で取得元を接続してください。接続済みの機器には、抜き差しするまで効きません。"
            "ドライブ文字は付かず、エクスプローラーでも開けません。取得は物理ディスク（PhysicalDrive）を選んでください"
            "（読み取り専用ハンドルで読めることを実機で確認済み）。\n"
            "有効の間は、保存先や回復キーの読み込みに USB メモリを使えません。終了時に元に戻すか確認します。\n"
            "書き込みを防ぐ設定ではありません。")
BLOCKED = tr("禁止")


def usb_disks():
    """USB disks, plus any other non-system disk that is offline or read-only (the new-disk policy covers every bus)."""
    from ..device import enumerate as en
    system = en.system_disk_numbers()
    return [d for d in en.list_disks() if d.number not in system and (d.bus_type == "USB" or d.offline or d.os_read_only)]


def state_text(d, managed_ids: set) -> str:
    if d.offline and d.os_read_only:
        text = tr("オフライン・読み取り専用")
    elif d.offline:
        text = tr("オフライン")
    elif d.os_read_only:
        text = tr("読み取り専用")
    elif d.offline is None:
        text = tr("不明")
    else:
        text = tr("オンライン")
    return text + (tr("（S-Imager が設定）") if d.instance_id in managed_ids else "")


def writable_text(d) -> tuple[str, str]:
    if d.writable is False:
        return BLOCKED, GREEN
    if d.writable is True:
        return tr("可（書き込める）"), RED
    return tr("不明"), YELLOW


class DiskWorker(QObject):
    done = Signal(object, object)

    def run(self):
        try:
            self.done.emit(usb_disks(), None)
        except Exception as e:
            self.done.emit([], e)


class WriteBlockTab(QWidget):
    def __init__(self, mw, backend=None, lister=None, am_backend=None, storage=None, rr_backend=None):
        super().__init__()
        self.mw = mw
        self.backend = backend
        self.storage = storage
        self.disks: list = []
        self.am_backend = am_backend
        self.am_before = None
        self.rr_backend = rr_backend
        self.lister = lister
        self.admin = k.is_admin() if backend is None else True
        self._thread = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        lay = QVBoxLayout(body)

        self.banner = QLabel()
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        lay.addWidget(self.banner)

        row = QHBoxLayout()
        self.btn_on = QPushButton(tr("USB ライトブロッカーを有効にする"))
        self.btn_on.setProperty("primary", True)
        self.btn_off = QPushButton(tr("解除する"))
        self.btn_on.clicked.connect(self.turn_on)
        self.btn_off.clicked.connect(self.turn_off)
        row.addWidget(self.btn_on)
        row.addWidget(self.btn_off)
        row.addStretch()
        lay.addLayout(row)
        note = QLabel(NOTE + ("" if self.admin else tr("\n\n管理者として起動していないため、切り替えできません。")))
        note.setWordWrap(True)
        lay.addWidget(note)

        ga = QGroupBox(tr("自動マウント"))
        va = QVBoxLayout(ga)
        self.am_label = QLabel()
        self.am_label.setWordWrap(True)
        va.addWidget(self.am_label)
        ra = QHBoxLayout()
        self.btn_am_off = QPushButton(tr("自動マウントを無効にする"))
        self.btn_am_on = QPushButton(tr("自動マウントを有効に戻す"))
        self.btn_am_off.clicked.connect(self.automount_off)
        self.btn_am_on.clicked.connect(self.automount_on)
        ra.addWidget(self.btn_am_off)
        ra.addWidget(self.btn_am_on)
        self.btn_forget = QPushButton(tr("接続していない機器のドライブ文字の記録を消す"))
        self.btn_forget.clicked.connect(self.forget_absent)
        ra.addWidget(self.btn_forget)
        ra.addStretch()
        va.addLayout(ra)
        am_note = QLabel(AM_NOTE)
        am_note.setWordWrap(True)
        va.addWidget(am_note)
        self.rr_label = QLabel()
        self.rr_label.setWordWrap(True)
        va.addWidget(self.rr_label)
        rr_row = QHBoxLayout()
        self.btn_rr_on = QPushButton(tr("USB メモリの読み取り拒否を有効にする"))
        self.btn_rr_off = QPushButton(tr("読み取り拒否を元に戻す"))
        self.btn_rr_on.clicked.connect(self.deny_read_on)
        self.btn_rr_off.clicked.connect(self.deny_read_off)
        rr_row.addWidget(self.btn_rr_on)
        rr_row.addWidget(self.btn_rr_off)
        rr_row.addStretch()
        va.addLayout(rr_row)
        rr_note = QLabel(RR_NOTE)
        rr_note.setWordWrap(True)
        va.addWidget(rr_note)
        lay.addWidget(ga)

        g = QGroupBox(tr("接続中の USB 記憶装置"))
        v = QVBoxLayout(g)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([tr("ディスク"), tr("モデル"), tr("シリアル"), tr("容量"), tr("書き込み"),
                                              tr("状態"), tr("USB 機器のインスタンスID")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self._update_disk_buttons)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(160)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        v.addWidget(self.table)
        r = QHBoxLayout()
        self.lbl_list = QLabel("")
        self.lbl_list.setWordWrap(True)
        self.btn_protect = QPushButton(tr("選んだ機器を読み取り専用にする"))
        self.btn_release = QPushButton(tr("選んだ機器の読み取り専用を解除する"))
        self.btn_protect.clicked.connect(self.protect_selected)
        self.btn_release.clicked.connect(self.release_selected)
        self.btn_refresh = QPushButton(tr("一覧を更新"))
        self.btn_refresh.clicked.connect(self.refresh_disks)
        r.addWidget(self.lbl_list, 1)
        r.addWidget(self.btn_protect)
        r.addWidget(self.btn_release)
        r.addWidget(self.btn_refresh)
        v.addLayout(r)
        lay.addWidget(g, 1)

        self.timer = QTimer(self)
        self.timer.setInterval(4000)
        self.timer.timeout.connect(self.refresh_disks)
        self.update_status()

    def status(self) -> dict:
        return wb.status(self.backend, self.storage)

    def update_status(self) -> dict:
        st = self.status()
        on = st["enabled"]
        color = GREEN if on else (YELLOW if on is None else "#e2e8f0")
        self.banner.setText(tr("USB ライトブロッカー: {state}", state=wb.describe(st)))
        self.banner.setStyleSheet(f"background:{color}; color:#000; padding:10px; font-size:12pt; font-weight:700;"
                                  "border-radius:6px;")
        self.btn_on.setEnabled(self.admin and on is False)
        self.btn_off.setEnabled(self.admin and on is True)
        self.update_automount()
        self._update_disk_buttons()
        return st

    def update_automount(self) -> dict:
        st = am.status(self.am_backend)
        on = st["enabled"]
        color = YELLOW if on is None else ("#e2e8f0" if on else GREEN)
        self.am_label.setText(tr("自動マウント: {state}", state=am.describe(st)))
        self.am_label.setStyleSheet(f"background:{color}; color:#000; padding:6px; font-weight:700; border-radius:6px;")
        self.btn_am_off.setEnabled(self.admin and on is True)
        self.btn_am_on.setEnabled(self.admin and on is False)
        self.btn_forget.setEnabled(self.admin)
        self.update_deny_read()
        return st

    def update_deny_read(self) -> dict:
        st = rr.status(self.rr_backend)
        on = st["enabled"]
        color = YELLOW if on is None else (GREEN if on else "#e2e8f0")
        self.rr_label.setText(tr("USB メモリの読み取り拒否: {state}", state=rr.describe(st)))
        self.rr_label.setStyleSheet(f"background:{color}; color:#000; padding:6px; font-weight:700; border-radius:6px;")
        self.btn_rr_on.setEnabled(self.admin and on is False)
        self.btn_rr_off.setEnabled(self.admin and on is True)
        return st

    def deny_read_on(self):
        if QMessageBox.question(self, APP_NAME, tr(
                "USB メモリなどのリムーバブル媒体の読み取り拒否を有効にします。\n"
                "これから接続する USB メモリ・SD カードは、ドライブ文字が付かず、エクスプローラーでも開けなくなります"
                "（接続済みのものは、抜き差しするまでそのまま使えます）。\n"
                "保存先や回復キーの読み込みに USB メモリを使う場合は、有効にしないでください。\n\n有効にしますか？")
                                ) != QMessageBox.StandardButton.Yes:
            return
        try:
            rr.enable(self.rr_backend)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("読み取り拒否を有効にできませんでした。\n\n{err}", err=e))
        else:
            QMessageBox.information(self, APP_NAME, tr("有効にしました。取得元の USB メモリは、これから接続してください"
                                                       "（接続済みなら一度抜いて挿し直してください）。"))
        self.update_deny_read()

    def deny_read_off(self):
        try:
            rr.disable(self.rr_backend)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("読み取り拒否を元に戻せませんでした。\n\n{err}", err=e))
        else:
            QMessageBox.information(self, APP_NAME, tr("元に戻しました。USB メモリは抜き差しすると、元どおり使えます。"))
        self.update_deny_read()

    def _set_automount(self, fn, what: str):
        before = am.status(self.am_backend)["enabled"]
        try:
            fn(self.am_backend)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("自動マウントを{what}できませんでした。\n\n{err}", what=what, err=e))
        else:
            if self.am_before is None:
                self.am_before = before
        self.update_automount()

    def automount_off(self):
        self._set_automount(am.disable, tr("無効に"))

    def automount_on(self):
        self._set_automount(am.enable, tr("有効に"))

    def forget_absent(self):
        if QMessageBox.question(self, APP_NAME, tr(
                "今接続していない機器について、Windows が覚えているドライブ文字の記録を消します（mountvol /R と同じ）。\n"
                "消した機器は次に接続したとき初めての機器として扱われ、自動マウントが無効ならドライブ文字が付きません"
                "（USB メモリなどのリムーバブル媒体を除く）。\n"
                "接続中の機器の記録は消えません。取得元を接続している場合は、取り外してから押してください。\n"
                "ふだん使う外付けディスクも、次に接続したときは前と違うドライブ文字になることがあります。"
                "ディスクには何も書き込みません。\n\n消しますか？")) != QMessageBox.StandardButton.Yes:
            return
        try:
            res = am.forget_absent(self.am_backend)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("記録を消せませんでした。\n\n{err}", err=e))
            return
        if res["letters"]:
            msg = tr("記録を消しました。消したドライブ文字: {letters}（ボリュームの記録 {n} 件）",
                     letters=", ".join(res["letters"]), n=res["entries"])
        elif res["entries"]:
            msg = tr("ドライブ文字の記録はありませんでした。ボリュームの記録 {n} 件を消しました。", n=res["entries"])
        else:
            msg = tr("接続していない機器の記録はありませんでした。")
        QMessageBox.information(self, APP_NAME, msg)

    def _apply(self, fn, what: str):
        res = None
        try:
            res = fn(self.backend, self.storage)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("USB ライトブロッカーを{what}できませんでした。\n\n{err}", what=what, err=e))
        self.update_status()
        self.refresh_disks()
        return res

    def turn_on(self):
        self._apply(wb.enable, tr("有効に"))
        if self.status()["enabled"] and any(self.table.item(r, 4).text() != BLOCKED for r in range(self.table.rowCount())):
            QMessageBox.information(self, APP_NAME, tr("有効にしました。接続済みの USB 機器は一度取り外して接続し直し、"
                                                       "一覧で「禁止」になったことを確認してください。"
                                                       "接続し直しても「可」のままの機器は、一覧で選んで"
                                                       "「選んだ機器を読み取り専用にする」を押してください。"))

    def turn_off(self):
        res = self._apply(lambda b, s: wb.disable(b, s, lister=self.lister), tr("解除"))
        if (res or {}).get("not_managed"):
            QMessageBox.information(self, APP_NAME, tr("USB の書き込み禁止は S-Imager が有効にしたものではないため、変更していません"
                                                       "（パソコンの設定やポリシーで有効になっている可能性があります）。"))
        self._report_pending((res or {}).get("pending"), (res or {}).get("errors"))

    def _report_pending(self, pending, errors=None) -> None:
        if errors:
            QMessageBox.warning(self, APP_NAME, tr("元に戻せなかったものがあります。\n\n{err}", err="\n".join(errors)))
        pending = [x for x in pending or [] if not x.get("error")]
        if pending:
            names = "\n".join(f"  {x.get('model') or '-'}  {x.get('serial') or '-'}  {x.get('usb_instance_id') or x['instance_id']}"
                              for x in pending)
            QMessageBox.information(self, APP_NAME, tr("次の機器は接続されていないため、読み取り専用のままです。"
                                                       "接続して、このタブの一覧で選び「選んだ機器の読み取り専用を解除する」を押してください。\n\n{names}",
                                                       names=names))

    def selected_disk(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self.disks[rows[0].row()] if rows and rows[0].row() < len(self.disks) else None

    def _update_disk_buttons(self):
        d = self.selected_disk()
        self.btn_protect.setEnabled(self.admin and d is not None and d.writable is not False)
        self.btn_release.setEnabled(self.admin and d is not None and bool(d.offline or d.os_read_only))

    def protect_selected(self):
        d = self.selected_disk()
        if d is None:
            return
        try:
            wb.protect_disk(d, self.backend, self.storage)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("読み取り専用にできませんでした。\n\n{err}", err=e))
        self.refresh_disks()

    def release_selected(self):
        d = self.selected_disk()
        if d is None:
            return
        if QMessageBox.question(self, APP_NAME, tr("PhysicalDrive{n}（{model}）の読み取り専用を解除します。"
                                                   "解除すると Windows がボリュームをマウントし、書き込める状態になります。"
                                                   "証拠の機器ではありませんか？", n=d.number, model=d.model or "-")
                                ) != QMessageBox.StandardButton.Yes:
            return
        try:
            wb.release_disk(d, self.backend, self.storage)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("解除できませんでした。\n\n{err}", err=e))
        self.refresh_disks()

    def refresh_disks(self):
        if self.lister is not None:
            self._show(self.lister(), None)
            return
        if self._thread is not None and self._thread.isRunning():
            return
        self.btn_refresh.setEnabled(False)
        self._thread = QThread()
        self._worker = DiskWorker()
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._show)
        self._worker.done.connect(self._thread.quit)
        self._thread.worker = self._worker
        keep_until_finished(self._thread)
        self._thread.start()

    def _show(self, disks, err):
        self.btn_refresh.setEnabled(True)
        if err:
            self.lbl_list.setText(tr("一覧を取得できませんでした: {err}", err=err))
            return
        self.disks = list(disks)
        managed = {x["instance_id"] for x in wb.managed_disks(self.backend)}
        self.table.setRowCount(len(disks))
        for r, d in enumerate(disks):
            text, color = writable_text(d)
            usb = getattr(d, "usb", None) or {}
            vals = [f"PhysicalDrive{d.number}", d.model or "-", d.serial or "-", human(d.size) if d.size else "-", text,
                    state_text(d, managed), usb.get("instance_id") or "-"]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if c == 4:
                    it.setBackground(QBrush(QColor(color)))
                    it.setForeground(QBrush(QColor("#000000")))
                self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        here = {getattr(d, "instance_id", None) for d in disks}
        pending = [x for x in wb.managed_disks(self.backend) if x["instance_id"] not in here]
        text = tr("{n} 台", n=len(disks)) if disks else tr("USB 記憶装置は接続されていません")
        if pending:
            text += tr("　／ S-Imager が読み取り専用にした未接続の機器: {names}",
                       names=", ".join(f"{x.get('model') or '-'} {x.get('serial') or ''}".strip() for x in pending))
        self.lbl_list.setText(text)
        self.update_status()

    def showEvent(self, e):
        super().showEvent(e)
        self.update_status()
        self.refresh_disks()
        if self.lister is None:
            self.timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def ask_disable_on_exit(self):
        self._ask_disable_blocker_on_exit()
        self._ask_restore_automount_on_exit()
        self._ask_restore_deny_read_on_exit()

    def _ask_restore_deny_read_on_exit(self):
        st = rr.status(self.rr_backend)
        if not (self.admin and st["enabled"] and st["managed"]):
            return
        if QMessageBox.question(self, APP_NAME, tr("USB メモリの読み取り拒否が有効のままです。元に戻して終了しますか？\n\n"
                                          "「いいえ」を選ぶと有効のまま終了します（再起動後も、元に戻すまで USB メモリに"
                                          "ドライブ文字が付かず、開けません）。")) == QMessageBox.StandardButton.Yes:
            try:
                rr.disable(self.rr_backend)
            except OSError as e:
                QMessageBox.warning(self, APP_NAME, tr("元に戻せませんでした。\n\n{err}", err=e))

    def _ask_restore_automount_on_exit(self):
        if not (self.admin and self.am_before is True and am.status(self.am_backend)["enabled"] is False):
            return
        if QMessageBox.question(self, APP_NAME, tr("自動マウントが無効のままです。有効に戻して終了しますか？\n\n"
                                          "「いいえ」を選ぶと無効のまま終了します（再起動後も、有効に戻すまで新しいボリュームに"
                                          "ドライブ文字が付きません）。")) == QMessageBox.StandardButton.Yes:
            try:
                am.enable(self.am_backend)
            except OSError as e:
                QMessageBox.warning(self, APP_NAME, tr("有効に戻せませんでした。\n\n{err}", err=e))

    def _ask_disable_blocker_on_exit(self):
        st = self.status()
        if not (self.admin and st["enabled"] and st["managed"]):
            return
        if QMessageBox.question(self, APP_NAME, tr("USB ライトブロッカーが有効のままです。解除して終了しますか？\n\n"
                                          "「いいえ」を選ぶと有効のまま終了します（解除するまで USB 記憶装置に書き込めません）。")
                                ) == QMessageBox.StandardButton.Yes:
            try:
                res = wb.disable(self.backend, self.storage, lister=self.lister)
                self._report_pending(res.get("pending"), res.get("errors"))
            except OSError as e:
                QMessageBox.warning(self, APP_NAME, tr("解除できませんでした。\n\n{err}", err=e))

    def shutdown(self):
        self.timer.stop()
        if self._thread is not None and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(10000)
