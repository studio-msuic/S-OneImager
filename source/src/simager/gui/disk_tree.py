"""選択ディスクの物理構成（パーティション・ボリューム・未割り当て領域）を示す読み取り専用ツリー。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from ..acqlog.report import human
from ..device import layout
from ..i18n import tr
from .threads import keep_until_finished

NOTE_TEXT = tr("確認用の表示です。ディスクの構成情報を問い合わせるだけで、中身は読み取りません。")
HEADERS = [tr("名前"), tr("開始オフセット"), tr("サイズ"), tr("種類・詳細")]
SYSTEM_HEADER = tr("システムディスク（Windows が入っています）")
SYSTEM_COLOR = QColor("#fff3c4")


def size_text(n: int | None) -> str:
    return "-" if n is None else f"{human(n)} ({n:,} bytes)"


def _join(threads: list) -> None:
    for t in list(threads):
        t.wait(5000)


class _LayoutThread(QThread):
    done = Signal(int, object)

    def __init__(self, gen: int, number: int):
        super().__init__()
        self.gen, self.number = gen, number

    def run(self) -> None:
        try:
            r = layout.query_layout(self.number)
        except Exception as e:
            r = e
        self.done.emit(self.gen, r)


class DiskTree(QWidget):
    """set_disk(disk, volumes=None)。disk は device.enumerate.DiskInfo、volumes は VolumeInfo のリスト。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._gen = 0
        self._threads: list[QThread] = []
        self._disk = None
        self._volumes: list | None = None
        self._root: QTreeWidgetItem | None = None

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(HEADERS)
        self.tree.setColumnWidth(0, 200)
        self.tree.setColumnWidth(1, 150)
        self.tree.setColumnWidth(2, 190)
        self.lbl_note = QLabel(NOTE_TEXT)
        self.lbl_note.setWordWrap(True)
        self.lbl_note.setStyleSheet("color:#666")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.lbl_note)

    # ---- 公開API
    def set_disk(self, disk, volumes: list | None = None) -> None:
        self._gen += 1
        self.tree.clear()
        self._disk, self._volumes, self._root = disk, volumes, None
        self.tree.setHeaderLabels(HEADERS)
        self.tree.headerItem().setData(0, Qt.ItemDataRole.BackgroundRole, None)
        if disk is None:
            self.tree.addTopLevelItem(self._info(tr("ディスクが選択されていません")))
            return
        self._root = self._make_root(disk)
        self.tree.addTopLevelItem(self._root)
        if disk.is_system:
            self._mark_system()
        self._root.addChild(self._info(tr("パーティション情報を取得中…")))
        self._root.setExpanded(True)
        t = _LayoutThread(self._gen, disk.number)
        t.done.connect(self._on_layout)
        t.finished.connect(self._thread_finished)
        self._threads.append(t)
        keep_until_finished(t)
        t.start()

    def _mark_system(self) -> None:
        head = self.tree.headerItem()
        head.setText(0, SYSTEM_HEADER)
        head.setBackground(0, QBrush(SYSTEM_COLOR))
        head.setForeground(0, QBrush(QColor("#000000")))
        for c in range(4):
            self._root.setBackground(c, QBrush(SYSTEM_COLOR))
            self._root.setForeground(c, QBrush(QColor("#000000")))

    def busy(self) -> bool:
        return bool(self._threads)

    def shutdown(self) -> None:
        self._gen += 1
        _join(self._threads)

    # ---- 内部
    def _thread_finished(self) -> None:
        t = self.sender()
        if t is not None:
            self._forget(t)

    def _forget(self, t: QThread) -> None:
        if t in self._threads:
            self._threads.remove(t)
        t.deleteLater()

    def _info(self, text: str, error: bool = False) -> QTreeWidgetItem:
        it = QTreeWidgetItem([text, "", "", ""])
        it.setFlags(Qt.ItemFlag.ItemIsEnabled)
        if error:
            it.setForeground(0, QBrush(QColor("#a00000")))
        return it

    @staticmethod
    def _style_text(style: str, disk_id: str) -> str:
        if style == "MBR":
            return tr("MBR（署名 {id}）", id=disk_id) if disk_id else "MBR"
        if style == "GPT":
            return tr("GPT（ディスクGUID {id}）", id=disk_id) if disk_id else "GPT"
        return style or tr("パーティション形式不明")

    def _make_root(self, d, style: str | None = None, disk_id: str | None = None) -> QTreeWidgetItem:
        sec = f"{d.logical_sector_size or '-'} / {d.physical_sector_size or '-'}"
        detail = " / ".join(x for x in (
            tr("シリアル {serial}", serial=d.serial) if d.serial else "", d.bus_type,
            tr("論理/物理セクタ {sec} B", sec=sec),
            self._style_text(style if style is not None else d.partition_style,
                             disk_id if disk_id is not None else d.disk_id)) if x)
        it = QTreeWidgetItem([f"PhysicalDrive{d.number}  {d.model or tr('(モデル不明)')}", "0", size_text(d.size), detail])
        it.setToolTip(3, detail.replace(" / ", "\n"))
        return it

    def _on_layout(self, gen: int, res) -> None:
        if gen != self._gen or self._disk is None or self._root is None:
            return
        d = self._disk
        self._root.takeChildren()
        err = None
        if isinstance(res, Exception):
            err = res
            res = {"style": d.partition_style, "partitions": list(d.partitions or [])}
            if not res["partitions"]:
                self._root.addChild(self._info(
                    tr("パーティション情報を取得できません: {err}（管理者権限が必要な場合があります）", err=err), True))
                return
        else:
            style = res.get("style", "")
            did = res.get("gpt_disk_id") or res.get("mbr_signature") or ""
            new_root = self._make_root(d, style, did)
            for c in range(4):
                self._root.setText(c, new_root.text(c))
            self._root.setToolTip(3, new_root.toolTip(3))
        size = d.size or res.get("disk_size")
        if d.size is None and size:
            self._root.setText(2, size_text(size))
        built = layout.build_layout(res, size, d.logical_sector_size or 512, self._volumes, d.number)
        if err is not None:
            self._root.addChild(self._info(
                tr("パーティション情報を再取得できません: {err}（管理者権限が必要な場合があります）。"
                   "デバイス一覧取得時の情報を表示しています", err=err), True))
        if not built["rows"]:
            self._root.addChild(self._info(tr("パーティションはありません")))
        for r in built["rows"]:
            self._root.addChild(self._partition_item(r) if r["kind"] == "partition" else self._gap_item(r))
        if built["unmapped_volumes"]:
            grp = QTreeWidgetItem([tr("ボリューム（対応するパーティションなし）"), "", "", ""])
            for v in built["unmapped_volumes"]:
                grp.addChild(self._volume_item(v))
            self._root.addChild(grp)
        if self._volumes is None:
            self._root.addChild(self._info(tr("ボリューム情報は未取得です")))
        self.tree.expandAll()

    def _partition_item(self, r: dict) -> QTreeWidgetItem:
        p = r["partition"]
        bits = [layout.partition_type_name(p)]
        if p.get("name"):
            bits.append(tr("名前: {name}", name=p['name']))
        if p.get("bootable"):
            bits.append(tr("起動可"))
        if layout.is_container(p):
            bits.append(tr("コンテナ（論理パーティションを含む）"))
        it = QTreeWidgetItem([tr("パーティション {n}", n=p.get('number', '?')), f"{p['offset']:,} B",
                              size_text(p["length"]), " / ".join(bits)])
        tip = {k: v for k, v in p.items() if k in ("gpt_type", "gpt_id", "mbr_type")}
        if tip:
            it.setToolTip(3, "\n".join(f"{k}: {v}" for k, v in tip.items()))
        for v in r["volumes"]:
            it.addChild(self._volume_item(v))
        return it

    def _gap_item(self, g: dict) -> QTreeWidgetItem:
        where = tr("ディスク末尾") if g["tail"] else tr("パーティション間・先頭")
        if g["length"] < layout.SMALL_GAP:
            where = tr("{where}（アライメント余白の可能性）", where=where)
        it = QTreeWidgetItem([tr("未割り当て領域"), f"{g['offset']:,} B", size_text(g["length"]), where])
        it.setForeground(0, QBrush(QColor("#666666")))
        return it

    def _volume_item(self, v) -> QTreeWidgetItem:
        mp = ", ".join(v.mount_points) if v.mount_points else tr("(ドライブレターなし)")
        bl = (v.bitlocker or {}).get("text")
        bits = [mp, v.filesystem or tr("FS不明")]
        if v.label:
            bits.append(tr("ラベル「{label}」", label=v.label))
        if bl:
            bits.append(f"BitLocker: {bl}")
        it = QTreeWidgetItem([tr("ボリューム"), "", size_text(v.size), " / ".join(bits)])
        it.setToolTip(3, v.guid_path)
        return it

    def closeEvent(self, ev) -> None:
        self.shutdown()
        super().closeEvent(ev)
