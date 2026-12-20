"""論理取得の取得元をフォルダ単位で確認するための読み取り専用ツリー。

フォルダの中身は展開された時にだけ別スレッドで os.scandir する。リンク/ジャンクションはたどらない。
"""
from __future__ import annotations

import datetime
import heapq
import os
import time
from dataclasses import dataclass

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..acqlog.report import human
from ..i18n import tr
from ..winapi import fileinfo as fi
from .threads import keep_until_finished

NOTE_TEXT = tr("確認用の表示です。フォルダの一覧を読み取るだけで書き込みはしません。"
               "稼働中の Windows でアクセス日時の更新が有効な場合、表示したフォルダのアクセス日時が更新されることがあります。")
FILE_REPARSE_AS_FILE = (0x80000017, 0x80000013)   # WOF / 重複除去は通常ファイルとして読まれる
HIDDEN, SYSTEM, READONLY = 0x2, 0x4, 0x1

KIND_TEXT = {"dir": tr("フォルダ"), "file": tr("ファイル"), "link": tr("リンク")}


@dataclass
class Entry:
    name: str
    path: str
    kind: str          # dir / file / link
    size: int | None
    mtime: float | None
    attrs: int
    expandable: bool


def classify(attrs: int, tag: int = 0) -> str:
    if attrs & fi.FILE_ATTRIBUTE_REPARSE_POINT:
        if attrs & fi.FILE_ATTRIBUTE_DIRECTORY or tag not in FILE_REPARSE_AS_FILE:
            return "link"
    return "dir" if attrs & fi.FILE_ATTRIBUTE_DIRECTORY else "file"


def entry_from_stat(name: str, path: str, st: os.stat_result | None) -> Entry:
    if st is None:
        return Entry(name, path, "file", None, None, 0, False)
    attrs = getattr(st, "st_file_attributes", 0)
    kind = classify(attrs, getattr(st, "st_reparse_tag", 0))
    return Entry(name, path, kind, st.st_size if kind == "file" else None, st.st_mtime, attrs, kind == "dir")


def stat_entry(path: str, name: str | None = None) -> Entry:
    st = os.lstat(fi.long_path(path))
    return entry_from_stat(name or path, path, st)


def list_directory(path: str, cap: int | None = None, cancelled=lambda: False) -> tuple[list[Entry], int]:
    """(表示するエントリ, 総件数)。フォルダ優先・名前順。cap を渡したときだけ先頭 cap 件に絞る。"""
    total = 0

    def keyed():
        nonlocal total
        with os.scandir(fi.long_path(path)) as it:
            for e in it:
                if cancelled():
                    return
                total += 1
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    st = None
                attrs = getattr(st, "st_file_attributes", 0)
                yield (not attrs & fi.FILE_ATTRIBUTE_DIRECTORY, e.name.lower(), e.name), e.name, st

    picked = sorted(keyed(), key=lambda t: t[0]) if cap is None else heapq.nsmallest(cap, keyed(), key=lambda t: t[0])
    return [entry_from_stat(n, os.path.join(path, n), st) for _, n, st in picked], total


def disp(text: str) -> str:
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", "replace").decode("utf-8")


def fmt_time(ts: float | None) -> str:
    if ts is None:
        return ""
    try:
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, ValueError, OverflowError):
        return ""


def attr_text(e: Entry) -> str:
    out = [c for flag, c in ((HIDDEN, "H"), (SYSTEM, "S"), (READONLY, "R")) if e.attrs & flag]
    if e.attrs & fi.FILE_ATTRIBUTE_REPARSE_POINT:
        out.append(tr("リンク"))
    return " ".join(out)


class _Task(QThread):
    result = Signal(int, object)

    def __init__(self, token: int, fn):
        super().__init__()
        self.token, self._fn, self._stop = token, fn, False

    def cancel(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            r = self._fn(lambda: self._stop)
        except Exception as e:
            r = e
        if not self._stop:
            self.result.emit(self.token, r)


class _CountThread(QThread):
    progress = Signal(int, int, int, int, int)   # files, dirs, links, bytes, errors
    done = Signal(bool)                          # 中止されたか

    def __init__(self, roots: list[str]):
        super().__init__()
        self.roots, self._stop = list(roots), False

    def cancel(self) -> None:
        self._stop = True

    def run(self) -> None:
        files = dirs = links = size = errs = 0
        last = 0.0
        stack: list[str] = []

        def count(e: Entry) -> None:
            nonlocal files, dirs, links, size
            if e.kind == "file":
                files += 1
                size += e.size or 0
            elif e.kind == "link":
                links += 1
            else:
                dirs += 1
                stack.append(e.path)

        for r in self.roots:
            try:
                count(stat_entry(r))
            except OSError:
                errs += 1
        while stack and not self._stop:
            d = stack.pop()
            try:
                with os.scandir(fi.long_path(d)) as it:
                    for e in it:
                        if self._stop:
                            break
                        try:
                            st = e.stat(follow_symlinks=False)
                        except OSError:
                            errs += 1
                            continue
                        count(entry_from_stat(e.name, os.path.join(d, e.name), st))
                        now = time.monotonic()
                        if now - last > 0.2:
                            last = now
                            self.progress.emit(files, dirs, links, size, errs)
            except OSError:
                errs += 1
        self.progress.emit(files, dirs, links, size, errs)
        self.done.emit(self._stop)


def _join(threads: list) -> None:
    for t in list(threads):
        t.cancel()
    for t in list(threads):
        t.wait(5000)


class _Node(QTreeWidgetItem):
    def __init__(self, entry: Entry | None, texts: list[str], info: bool = False):
        super().__init__(texts)
        self.entry, self.state, self.info, self.token = entry, "idle", info, 0


class SourceTree(QWidget):
    """set_roots(paths) / set_volume_roots(items) / clear() / busy()。表示のみで取得設定には影響しない。
    compact=True は件数集計と注記を隠した埋め込み用。ファイル選択は entry_selected(Entry | None) で通知する。"""

    entry_selected = Signal(object)

    def __init__(self, parent=None, max_entries: int | None = None, compact: bool = False):
        super().__init__(parent)
        self.max_entries = max_entries
        self._gen = 0
        self._next_token = 1
        self._tasks: dict[int, _Task] = {}
        self._nodes: dict[int, tuple[int, _Node]] = {}
        self._threads: list[QThread] = []
        self._count_thread: _CountThread | None = None
        self._roots: list[str] = []
        self._listed = {"dirs": 0, "files": 0, "links": 0, "bytes": 0}

        self.lbl_summary = QLabel(tr("取得元が選択されていません"))
        self.lbl_summary.setWordWrap(True)
        self.btn_count = QPushButton(tr("件数・容量を集計"))
        self.btn_stop = QPushButton(tr("中止"))
        self.btn_stop.setEnabled(False)
        self.lbl_count = QLabel("")
        self.lbl_count.setWordWrap(True)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels([tr("名前"), tr("種類"), tr("サイズ"), tr("更新日時"), tr("属性")])
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnWidth(0, 320)
        self.tree.setColumnWidth(3, 150)
        self.lbl_note = QLabel(NOTE_TEXT)
        self.lbl_note.setWordWrap(True)
        self.lbl_note.setStyleSheet("color:#666")

        row = QHBoxLayout()
        row.addWidget(self.btn_count)
        row.addWidget(self.btn_stop)
        row.addWidget(self.lbl_count, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.lbl_summary)
        lay.addLayout(row)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.lbl_note)

        if compact:
            for wdg in (self.lbl_summary, self.btn_count, self.btn_stop, self.lbl_count, self.lbl_note):
                wdg.setVisible(False)
        self.tree.itemExpanded.connect(self._on_expanded)
        self.tree.currentItemChanged.connect(self._on_current)
        self.btn_count.clicked.connect(self.start_count)
        self.btn_stop.clicked.connect(self.stop_count)

    # ---- 公開API
    def set_roots(self, paths: list[str]) -> None:
        self._reset()
        self._roots = [os.path.normpath(p) for p in paths if p]
        for p in self._roots:
            node = _Node(None, [disp(p), tr("確認中…"), "", "", ""])
            node.state = "stat"
            self.tree.addTopLevelItem(node)
            self._spawn(node, lambda c, p=p: stat_entry(p), self._on_root)
        self._update_summary()

    def set_volume_roots(self, items: list[tuple[str, str | None, str]]) -> None:
        """(表示名, 一覧するパス, 一覧できない理由)。パスが None の項目には「中身は表示できません: 理由」を添える。"""
        self._reset()
        self._roots = []
        for caption, path, reason in items:
            if path is None:
                node = _Node(None, [disp(caption), "", "", "", ""])
                node.state = "error"
                node.addChild(self._info_node(tr("中身は表示できません: {reason}", reason=reason), True))
                self.tree.addTopLevelItem(node)
                node.setExpanded(True)
                continue
            path = os.path.normpath(path)
            self._roots.append(path)
            node = _Node(None, [disp(caption), tr("確認中…"), "", "", ""])
            node.state = "stat"
            self.tree.addTopLevelItem(node)
            self._spawn(node, lambda c, p=path: stat_entry(p), self._on_root)
        self._update_summary()

    def clear(self) -> None:
        self._reset()
        self._roots = []
        self._update_summary()

    def busy(self) -> bool:
        return bool(self._threads)

    def shutdown(self) -> None:
        self._reset()
        _join(self._threads)

    # ---- 内部
    def _reset(self) -> None:
        self._gen += 1
        ct, self._count_thread = self._count_thread, None
        if ct is not None:
            ct.cancel()
            ct.progress.disconnect()
            ct.done.disconnect()
            self.btn_count.setEnabled(True)
            self.btn_stop.setEnabled(False)
        for t in self._tasks.values():
            t.cancel()
        self._tasks.clear()
        self._nodes.clear()
        self.tree.clear()
        self._listed = {"dirs": 0, "files": 0, "links": 0, "bytes": 0}
        self.lbl_count.setText("")

    def _track(self, t: QThread) -> None:
        self._threads.append(t)
        t.finished.connect(self._thread_finished)

    def _thread_finished(self) -> None:
        t = self.sender()
        if t is not None:
            self._forget(t)

    def _forget(self, t: QThread) -> None:
        if t in self._threads:
            self._threads.remove(t)
        t.deleteLater()

    def _spawn(self, node: _Node, fn, slot) -> None:
        tok = self._next_token
        self._next_token += 1
        node.token = tok
        t = _Task(tok, fn)
        self._tasks[tok] = t
        self._nodes[tok] = (self._gen, node)
        t.result.connect(slot)
        self._track(t)
        keep_until_finished(t)
        t.start()

    def _take(self, token: int) -> _Node | None:
        self._tasks.pop(token, None)
        gen, node = self._nodes.pop(token, (None, None))
        return node if gen == self._gen else None

    def _apply_entry(self, node: _Node, e: Entry) -> None:
        node.entry = e
        node.setText(1, KIND_TEXT[e.kind])
        node.setText(2, human(e.size) if e.kind == "file" else "")
        node.setText(3, fmt_time(e.mtime))
        node.setText(4, attr_text(e))
        node.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if e.kind == "link":
            node.setToolTip(0, tr("リンク/ジャンクション等のリパースポイントです。リンク先はたどりません。"))

    def _info_node(self, text: str, error: bool = False) -> _Node:
        n = _Node(None, [text, "", "", "", ""], info=True)
        n.setFlags(Qt.ItemFlag.ItemIsEnabled)
        if error:
            n.setForeground(0, QBrush(QColor("#a00000")))
        return n

    def _make_dir_placeholder(self, node: _Node) -> None:
        node.takeChildren()
        node.addChild(self._info_node(tr("読み込み中…")))

    def _on_root(self, token: int, res) -> None:
        node = self._take(token)
        if node is None:
            return
        if isinstance(res, Exception):
            node.setText(1, "-")
            node.state = "error"
            node.addChild(self._info_node(tr("開けません: {err}", err=res), True))
            node.setExpanded(True)
        else:
            node.state = "idle"
            self._apply_entry(node, res)
            if res.expandable:
                self._make_dir_placeholder(node)
        self._update_summary()

    def _on_current(self, cur, _prev) -> None:
        e = cur.entry if isinstance(cur, _Node) else None
        self.entry_selected.emit(e if e is not None and e.kind == "file" else None)

    def _on_expanded(self, item: QTreeWidgetItem) -> None:
        if not isinstance(item, _Node) or item.entry is None or not item.entry.expandable:
            return
        if item.state not in ("idle", "error"):
            return
        item.state = "loading"
        self._make_dir_placeholder(item)
        path, cap = item.entry.path, self.max_entries
        self._spawn(item, lambda c: list_directory(path, cap, c), self._on_listed)

    def _on_listed(self, token: int, res) -> None:
        node = self._take(token)
        if node is None:
            return
        node.takeChildren()
        if isinstance(res, Exception):
            node.state = "error"
            node.addChild(self._info_node(tr("開けません: {err}", err=res), True))
            return
        entries, total = res
        node.state = "loaded"
        if not entries:
            node.addChild(self._info_node(tr("（空のフォルダ）")))
        children = []
        for e in entries:
            child = _Node(e, [disp(e.name), "", "", "", ""])
            self._apply_entry(child, e)
            if e.expandable:
                self._make_dir_placeholder(child)
            children.append(child)
            key = {"dir": "dirs", "file": "files", "link": "links"}[e.kind]
            self._listed[key] += 1
            self._listed["bytes"] += e.size or 0
        node.addChildren(children)
        if total > len(entries):
            node.addChild(self._info_node(tr("…ほか {n:,} 件（表示を省略）", n=total - len(entries))))
        self._update_summary()

    def _update_summary(self) -> None:
        if not self._roots:
            self.lbl_summary.setText(tr("取得元が選択されていません"))
            return
        kinds = {"dir": 0, "file": 0, "link": 0}
        for i in range(self.tree.topLevelItemCount()):
            n = self.tree.topLevelItem(i)
            if isinstance(n, _Node) and n.entry:
                kinds[n.entry.kind] += 1
        s = tr("選択: {n} 件（フォルダ {d}・ファイル {f}・リンク {l}）", n=len(self._roots), d=kinds['dir'], f=kinds['file'],
               l=kinds['link'])
        L = self._listed
        if L["dirs"] or L["files"] or L["links"]:
            s += tr(" ／ 展開して表示済み: フォルダ {d:,}・ファイル {f:,}・リンク {l:,}"
                    "・ファイル合計 {size}（展開したフォルダの直下のみ。全体の件数ではありません）",
                    d=L['dirs'], f=L['files'], l=L['links'], size=human(L['bytes']))
        self.lbl_summary.setText(s)

    # ---- 集計
    def start_count(self) -> None:
        if self._count_thread is not None or not self._roots:
            return
        t = _CountThread(self._roots)
        t.progress.connect(self._on_count_progress)
        t.done.connect(self._on_count_done)
        self._count_thread = t
        self._track(t)
        self.btn_count.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.lbl_count.setText(tr("集計中…"))
        keep_until_finished(t)
        t.start()

    def stop_count(self) -> None:
        if self._count_thread is not None:
            self._count_thread.cancel()

    def _count_text(self, files, dirs, links, size, errs) -> str:
        s = tr("ファイル {f:,}・フォルダ {d:,}・リンク {l:,}（リンク先は対象外）・合計 {size}", f=files, d=dirs, l=links,
               size=human(size))
        return s + (tr("・読めない項目 {n:,}", n=errs) if errs else "")

    def _on_count_progress(self, files, dirs, links, size, errs) -> None:
        if self.sender() is self._count_thread:
            self.lbl_count.setText(tr("集計中…") + " " + self._count_text(files, dirs, links, size, errs))

    def _on_count_done(self, cancelled: bool) -> None:
        if self.sender() is not self._count_thread:
            return
        self._count_thread = None
        busy = tr("集計中…")
        txt = self.lbl_count.text().removeprefix(busy + " ").removeprefix(busy)
        self.lbl_count.setText((tr("中止しました（途中経過）: ") if cancelled else tr("集計結果: ")) + txt)
        self.btn_count.setEnabled(True)
        self.btn_stop.setEnabled(False)

    def closeEvent(self, ev) -> None:
        self.shutdown()
        super().closeEvent(ev)
