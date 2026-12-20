"""選択した媒体の中身を確認するビュー（「中身を表示」を押すまで何も読まない）。

ディスクのセクタを読み取り専用で直接読み、ファイルシステムを自前で解析して 1 階層ずつ表示する（Windows のファイル機能は使わない）。
"""
from __future__ import annotations

import codecs
import threading

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QImage, QPixmap, QTextCursor
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSizePolicy, QSplitter,
                             QStackedWidget, QVBoxLayout, QWidget)

from ..acqlog.report import human
from ..device import rawfs
from ..i18n import tr
from . import file_preview as fp
from .hex_view import HexView
from .lazy_tree import LazyTree, NodeSpec
from .source_tree import KIND_TEXT, _join, _Task, disp, fmt_time
from .threads import keep_until_finished

WARN_TEXT = tr("ディスクのセクタを読み取り専用で直接読み、ファイルシステムを解析して表示します。"
               "Windows のファイル機能を使わないため、表示してもアクセス日時は更新されません。"
               "媒体を接続した時点の Windows 自体による書き込みは防げないため、"
               "証拠媒体は書き込み防止装置（ライトブロッカー）経由で接続してください。")
WARN_STYLE = "color:#8a5a00;background:#fff3c4;padding:4px"
PLACEHOLDER = tr("ファイルを選択すると、中身をここに表示します。")
HEADERS = [tr("名前"), tr("種類"), tr("サイズ"), tr("更新日時"), tr("状態")]
MULTI_DISK_MSG = tr("複数のディスクにまたがるボリュームは表示できません（物理ディスクを選択してください）")
DELETED_TIP = tr("削除済みのエントリです（内容が残っているとは限りません）")
LINK_TIP = tr("リンク/リパースポイントです。リンク先はたどりません。")


from ..device.sources import volumes_of_disk  # noqa: E402,F401  (re-exported for the tabs)


def entry_spec(e) -> NodeSpec:
    status = [t for t, on in ((tr("削除済み"), e.deleted), (tr("リンク"), e.is_link)) if on]
    tip = " ".join(t for t, on in ((DELETED_TIP, e.deleted), (LINK_TIP, e.is_link)) if on)
    return NodeSpec([e.name, KIND_TEXT[e.kind], human(e.size) if e.kind == "file" and e.size is not None else "",
                     e.mtime_str, " / ".join(status)], payload=e, expandable=e.expandable,
                    entry=e if e.kind == "file" else None, tooltip=tip, muted=e.deleted, right_cols=(2,))


class PreviewPane(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._token = 0
        self._tasks: list[_Task] = []
        self._pix: QPixmap | None = None
        self._res: fp.Preview | None = None
        self._read_at = None
        self._size = 0
        self._more = None
        self._load_all = False
        self.shown_kind = "empty"
        self.lbl_meta = QLabel("")
        self.lbl_meta.setWordWrap(True)
        self.lbl_meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.btn_hex = QPushButton(tr("16 進で表示"))
        self.btn_hex.setCheckable(True)
        self.btn_hex.toggled.connect(self._hex_toggled)
        self.btn_all = QPushButton(tr("最後まで読み込む"))
        self.btn_all.clicked.connect(self.load_all)
        self.ed_goto = QLineEdit()
        self.ed_goto.setPlaceholderText(tr("オフセット（16 進、例 1A2B）"))
        self.ed_goto.setMaximumWidth(220)
        self.ed_goto.returnPressed.connect(self._goto)
        self.btn_goto = QPushButton(tr("移動"))
        self.btn_goto.clicked.connect(self._goto)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        for w in (self.btn_hex, self.btn_all, self.ed_goto, self.btn_goto):
            bar.addWidget(w)
        bar.addStretch()
        self.bar = QWidget()
        self.bar.setLayout(bar)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QFont("MS Gothic")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.text.setFont(mono)
        self.text.verticalScrollBar().valueChanged.connect(self._maybe_more)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.image.setMinimumSize(1, 1)
        self.hexview = HexView()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.text)
        self.stack.addWidget(self.image)
        self.stack.addWidget(self.hexview)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.lbl_meta)
        lay.addWidget(self.bar)
        lay.addWidget(self.stack, 1)
        self.clear()

    def current_pixmap(self) -> QPixmap | None:
        return self._pix

    def clear(self) -> None:
        self._cancel()
        self._pix = None
        self._res = None
        self._more = None
        self.shown_kind = "empty"
        self.lbl_meta.setText("")
        self.hexview.clear()
        self.text.setPlainText(PLACEHOLDER)
        self.stack.setCurrentWidget(self.text)
        self._sync_bar()

    def show_entry(self, entry) -> None:
        self._cancel()
        if entry is None:
            self.clear()
            return
        self._token += 1
        tok, path, size = self._token, entry.path, entry.size
        self._res, self._more, self._pix = None, None, None
        self._size = size or 0
        read_at = getattr(entry, "read_at", None)
        self._read_at = read_at if read_at is not None else (lambda off, n: fp.read_range(path, off, n))
        mtime = getattr(entry, "mtime_str", None) or fmt_time(entry.mtime)
        self._meta_base = tr("{name}\nサイズ: {size}　更新日時: {mtime}", name=disp(entry.name),
                             size="-" if size is None else tr("{n:,} バイト ({h})", n=size, h=human(size)),
                             mtime=mtime or "-")
        self.lbl_meta.setText(self._meta_base + "\n" + tr("読み込み中…"))
        self.shown_kind = "loading"
        self.btn_hex.blockSignals(True)
        self.btn_hex.setChecked(False)
        self.btn_hex.blockSignals(False)
        self._sync_bar()
        head = getattr(entry, "read_head", None)
        read = (lambda _p, limit: head(limit)) if head is not None else None
        self._spawn(tok, lambda c: fp.make_preview(path, size, read=read), self._on_result)

    def _spawn(self, tok: int, fn, slot) -> None:
        t = _Task(tok, fn)
        t.result.connect(slot)
        self._tasks.append(t)
        t.finished.connect(self._task_finished)
        keep_until_finished(t)
        t.start()

    def _task_finished(self) -> None:
        t = self.sender()
        if t is not None:
            self._forget(t)

    def shutdown(self) -> None:
        self._token += 1
        self.hexview.shutdown()
        _join(self._tasks)

    def _cancel(self) -> None:
        self._token += 1
        self._load_all = False
        for t in self._tasks:
            t.cancel()

    def _forget(self, t) -> None:
        if t in self._tasks:
            self._tasks.remove(t)
        t.deleteLater()

    def _on_result(self, token: int, res) -> None:
        if token != self._token:
            return
        meta = [self._meta_base]
        if isinstance(res, Exception):
            self.shown_kind = "message"
            self.lbl_meta.setText("\n".join(meta))
            self.text.setPlainText(tr("読み取れません: {err}", err=res))
            self.stack.setCurrentWidget(self.text)
            self._sync_bar()
            return
        if res.kind == "image":
            img = QImage.fromData(res.data)
            if not img.isNull():
                self._res = res
                self._pix = QPixmap.fromImage(img)
                meta.append(tr("画像: {w} x {h} px", w=img.width(), h=img.height())
                            + (tr("　形式: {sig}", sig=res.signature) if res.signature else ""))
                self.shown_kind = "image"
                self.lbl_meta.setText("\n".join(meta))
                self.stack.setCurrentWidget(self.image)
                self._rescale()
                self._sync_bar()
                return
            res = fp.Preview("hex", note=tr("画像として読み込めないため 16 進で表示"), signature=res.signature, data=res.data)
        self._res = res
        self._pix = None
        self.shown_kind = res.kind
        if res.kind == "hex":
            self._show_hex()
            return
        self.text.setPlainText(res.text)
        self.stack.setCurrentWidget(self.text)
        if len(res.data) < self._size:
            dec = codecs.getincrementaldecoder(res.codec)("replace")
            dec.decode(res.data, final=False)
            self._more = {"offset": len(res.data), "decoder": dec, "busy": False}
        self._update_meta()
        self._sync_bar()
        self._maybe_more()

    def _update_meta(self) -> None:
        res = self._res
        if res is None:
            return
        meta = [self._meta_base]
        if res.encoding and self.shown_kind == "text":
            meta.append(tr("文字コード: {enc}", enc=res.encoding))
        if res.signature:
            meta.append(tr("判定した形式: {sig}", sig=res.signature))
        if res.note and self.shown_kind == "hex":
            meta.append(res.note)
        if self.shown_kind == "hex":
            meta.append(tr("全 {n:,} バイトを 16 進で表示（スクロールで最後まで見られます）", n=self.hexview.size_bytes()))
        elif self.shown_kind == "text" and self._more is not None:
            meta.append(tr("{a:,} / {b:,} バイトを表示中。下へスクロールすると続きを読み込みます",
                           a=self._more["offset"], b=self._size))
        self.lbl_meta.setText("\n".join(meta))

    def _show_hex(self) -> None:
        self.hexview.set_source(self._size or len(self._res.data), self._read_at, self._res.data)
        self.stack.setCurrentWidget(self.hexview)
        self._update_meta()
        self._sync_bar()

    def _hex_toggled(self, on: bool) -> None:
        if self._res is None:
            return
        if on:
            self._prev_kind = self.shown_kind
            self.shown_kind = "hex"
            self._show_hex()
            return
        self.shown_kind = getattr(self, "_prev_kind", self._res.kind)
        self.stack.setCurrentWidget(self.image if self.shown_kind == "image" else self.text)
        self._rescale()
        self._update_meta()
        self._sync_bar()

    def _sync_bar(self) -> None:
        default_hex = self._res is not None and self._res.kind == "hex"
        self.btn_hex.setVisible(self._res is not None and not default_hex)
        self.btn_all.setVisible(self.shown_kind == "text" and self._more is not None)
        for w in (self.ed_goto, self.btn_goto):
            w.setVisible(self.shown_kind == "hex")
        self.bar.setVisible(any(not w.isHidden() for w in (self.btn_hex, self.btn_all, self.ed_goto)))

    def _goto(self) -> None:
        try:
            off = int(self.ed_goto.text().strip().lower().removeprefix("0x") or "0", 16)
        except ValueError:
            return
        self.hexview.goto(off)

    def load_all(self) -> None:
        self._load_all = True
        self._maybe_more(force=True)

    def _maybe_more(self, *_a, force: bool = False) -> None:
        m = self._more
        if m is None or m["busy"] or self.shown_kind != "text":
            return
        sb = self.text.verticalScrollBar()
        if not (force or self._load_all or sb.value() >= sb.maximum() - sb.pageStep()):
            return
        m["busy"] = True
        off, read = m["offset"], self._read_at
        self._spawn(self._token, lambda c: read(off, fp.TEXT_CHUNK), self._on_more)

    def _on_more(self, token: int, data) -> None:
        m = self._more
        if token != self._token or m is None:
            return
        m["busy"] = False
        if isinstance(data, Exception) or not data:
            self._more = None
            self._load_all = False
            self._update_meta()
            if isinstance(data, Exception):
                self.lbl_meta.setText(self.lbl_meta.text() + "\n" + tr("続きを読み取れません: {err}", err=data))
            self._sync_bar()
            return
        m["offset"] += len(data)
        done = m["offset"] >= self._size
        cur = QTextCursor(self.text.document())
        cur.movePosition(QTextCursor.MoveOperation.End)
        cur.insertText(m["decoder"].decode(data, final=done))
        if done:
            self._more = None
            self._load_all = False
        self._update_meta()
        self._sync_bar()
        if self._more is not None:
            self._maybe_more()

    def _rescale(self) -> None:
        if self._pix is not None and self.stack.currentWidget() is self.image:
            self.image.setPixmap(self._pix.scaled(self.image.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                  Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._rescale()


class ContentView(QWidget):
    def __init__(self, parent=None, orientation=Qt.Orientation.Horizontal):
        super().__init__(parent)
        self._volumes: list | None = None
        self._disk = None
        self._session: rawfs.DiskSession | None = None
        self._gen = 0
        self._lock = threading.Lock()
        self.btn_show = QPushButton(tr("中身を表示"))
        self.btn_show.setEnabled(False)
        self.btn_vss = QPushButton(tr("VSS 情報"))
        self.btn_vss.setEnabled(False)
        self.btn_vss.setToolTip(tr("ボリュームシャドウコピー（VSS）の一覧を表示します（読み取り専用）"))
        self._vss_dialogs: list = []
        self.lbl_warn = QLabel(WARN_TEXT)
        self.lbl_warn.setWordWrap(True)
        self.lbl_warn.setStyleSheet(WARN_STYLE)
        self.tree = LazyTree(HEADERS)
        for col, w in ((0, 230), (1, 60), (2, 75), (3, 125), (4, 70)):
            self.tree.tree.setColumnWidth(col, w)
        self.tree.set_children_loader(self._list_children)
        self.preview = PreviewPane()
        self.split = QSplitter(orientation)
        self.split.addWidget(self.tree)
        self.split.addWidget(self.preview)
        self.split.setChildrenCollapsible(False)
        self.split.setSizes([420, 400])
        top = QHBoxLayout()
        buttons = QVBoxLayout()
        buttons.addWidget(self.btn_show)
        buttons.addWidget(self.btn_vss)
        buttons.addStretch()
        top.addLayout(buttons)
        top.addWidget(self.lbl_warn, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.split, 1)
        self.btn_show.clicked.connect(self.show_contents)
        self.btn_vss.clicked.connect(self.show_vss)
        self.tree.entry_selected.connect(self.preview.show_entry)

    def set_volumes(self, volumes: list | None, disk=None) -> None:
        """disk を渡すとそのディスクの全パーティション、disk=None なら volumes の 1 ボリュームだけを対象にする。"""
        self._close_session()
        self._volumes = None if volumes is None and disk is None else list(volumes or [])
        self._disk = disk
        self.tree.clear()
        self.preview.clear()
        self.btn_show.setEnabled(self._volumes is not None)
        self.btn_vss.setEnabled(self._volumes is not None)

    def show_contents(self) -> None:
        if self._volumes is None:
            return
        self._close_session()
        self.preview.clear()
        target = self._target()
        if isinstance(target, str):
            self.tree.show_message(target, True)
            return
        gen = self._gen
        self.tree.load_roots(lambda cancel: self._open_roots(target, gen, cancel))

    def show_vss(self):
        if self._volumes is None:
            return None
        target = self._target()
        if isinstance(target, str):
            self.tree.show_message(target, True)
            return None
        from .vss_view import VssDialog
        src = self._disk if self._disk is not None else self._volumes[0]
        disks = [self._disk.number] if self._disk is not None else sorted(
            {n for v in self._volumes for n in v.disk_numbers or []} |
            {e["disk_number"] for v in self._volumes for e in v.extents or []})
        dlg = VssDialog(target, getattr(src, "display_name", ""), disks, self)
        for d in self._vss_dialogs:
            if not d.isVisible():
                d.deleteLater()
        self._vss_dialogs = [d for d in self._vss_dialogs if d.isVisible()] + [dlg]
        dlg.show()
        return dlg

    def _target(self):
        if self._disk is not None:
            return {"disk_number": self._disk.number, "path": self._disk.path, "volumes": self._volumes}
        if len(self._volumes) == 1:
            bl = self._volumes[0].bitlocker or {}
            if bl.get("encrypted") and not bl.get("locked"):
                return {"volume_path": self._volumes[0].device_path, "volumes": self._volumes}
        exts = [e for v in self._volumes for e in v.extents or []]
        if len(self._volumes) != 1 or len(exts) != 1:
            return MULTI_DISK_MSG
        e = exts[0]
        return {"disk_number": e["disk_number"], "volumes": self._volumes, "region": (e["offset"], e["length"])}

    def _open_roots(self, target: dict, gen: int, cancel) -> list[NodeSpec]:
        session = rawfs.open_session(**target)
        with self._lock:
            if gen != self._gen or cancel():
                session.close()
                raise rawfs.RawFsError(rawfs.CLOSED_MSG, "closed")
            self._session = session
        return [self._root_spec(p) for p in session.partitions]

    def _root_spec(self, p: rawfs.PartInfo) -> NodeSpec:
        if p.fs == "BitLocker" and not p.volume_path:
            return NodeSpec([p.caption, "", "", "", ""],
                            error=rawfs.BITLOCKER_LOCKED_MSG if p.locked else rawfs.BITLOCKER_MSG)
        return NodeSpec([p.caption, "", "", "", ""], payload=p, expandable=True)

    def _list_children(self, payload, cancel):
        with self._lock:
            session = self._session
        if session is None:
            raise rawfs.RawFsError(rawfs.CLOSED_MSG, "closed")
        if isinstance(payload, rawfs.PartInfo):
            fs, target = session.fs_for(payload), None
        else:
            fs, target = payload.fs, payload
        entries, total = fs.list_dir(target, None, cancel)
        extra = tr("…ほか {n:,} 件（表示を省略）", n=total - len(entries)) if total > len(entries) else ""
        return [entry_spec(e) for e in entries], extra

    def _close_session(self) -> None:
        with self._lock:
            self._gen += 1
            session, self._session = self._session, None
        if session is not None:
            session.close()

    def busy(self) -> bool:
        return self.tree.busy() or bool(self.preview._tasks)

    def shutdown(self) -> None:
        for dlg in self._vss_dialogs:
            dlg.close()
        self._vss_dialogs = []
        self.tree.shutdown()
        self.preview.shutdown()
        self._close_session()
