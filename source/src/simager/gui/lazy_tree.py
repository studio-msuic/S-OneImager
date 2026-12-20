"""1 階層ずつ別スレッドで読み込む汎用ツリー（読み取り専用）。中身の取得方法は呼び出し側が関数で渡す。"""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from ..device.rawfs import RawFsError
from ..i18n import tr
from .source_tree import _join, _Task, disp
from .threads import keep_until_finished

MUTED = QColor("#888888")
ERROR = QColor("#a00000")


@dataclass
class NodeSpec:
    texts: list
    payload: object = None
    expandable: bool = False
    entry: object = None          # 選択されたとき entry_selected で通知する（ファイルのみ）
    tooltip: str = ""
    muted: bool = False
    error: str = ""               # 空でなければ、この行の下に赤字で表示する（展開不可）
    right_cols: tuple = field(default_factory=tuple)


class _Node(QTreeWidgetItem):
    def __init__(self, spec: NodeSpec | None, texts: list[str]):
        super().__init__([disp(t) for t in texts])
        self.spec, self.state = spec, "idle"


class LazyTree(QWidget):
    entry_selected = Signal(object)

    def __init__(self, headers: list[str], parent=None):
        super().__init__(parent)
        self._gen = 0
        self._next_token = 1
        self._tasks: dict[int, _Task] = {}
        self._nodes: dict[int, tuple[int, _Node]] = {}
        self._threads: list[QThread] = []
        self._children_fn = None
        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(headers))
        self.tree.setHeaderLabels(headers)
        self.tree.setUniformRowHeights(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tree, 1)
        self.tree.itemExpanded.connect(self._on_expanded)
        self.tree.currentItemChanged.connect(self._on_current)

    # ---- 公開API
    def set_children_loader(self, fn) -> None:
        """fn(payload, cancelled) -> (list[NodeSpec], 補足メッセージ)。例外は赤字で表示する。"""
        self._children_fn = fn

    def load_roots(self, fn) -> None:
        """fn(cancelled) -> list[NodeSpec] を別スレッドで実行して最上位に並べる。例外は赤字で表示する。"""
        self._reset()
        self.tree.addTopLevelItem(self._info(tr("読み込み中…")))
        tok = self._new_token()
        t = _Task(tok, fn)
        self._register(tok, t, None)
        t.result.connect(self._on_roots)
        keep_until_finished(t)
        t.start()

    def show_message(self, text: str, error: bool = False) -> None:
        self._reset()
        self.tree.addTopLevelItem(self._info(text, error))

    def clear(self) -> None:
        self._reset()

    def busy(self) -> bool:
        return bool(self._threads)

    def shutdown(self) -> None:
        self._reset()
        _join(self._threads)

    # ---- 内部
    def _reset(self) -> None:
        self._gen += 1
        for t in self._tasks.values():
            t.cancel()
        self._tasks.clear()
        self._nodes.clear()
        self.tree.clear()

    def _new_token(self) -> int:
        tok = self._next_token
        self._next_token += 1
        return tok

    def _register(self, tok: int, t: _Task, node: _Node | None) -> None:
        self._tasks[tok] = t
        self._nodes[tok] = (self._gen, node)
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

    def _take(self, token: int):
        self._tasks.pop(token, None)
        gen, node = self._nodes.pop(token, (None, None))
        return (gen == self._gen), node

    def _info(self, text: str, error: bool = False) -> _Node:
        n = _Node(None, [text])
        n.setFlags(Qt.ItemFlag.ItemIsEnabled)
        if error:
            n.setForeground(0, QBrush(ERROR))
        return n

    def _make(self, spec: NodeSpec) -> _Node:
        node = _Node(spec, spec.texts)
        for c in spec.right_cols:
            node.setTextAlignment(c, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if spec.tooltip:
            node.setToolTip(0, spec.tooltip)
        if spec.muted:
            for c in range(self.tree.columnCount()):
                node.setForeground(c, QBrush(MUTED))
        if spec.error:
            node.state = "error"
            node.addChild(self._info(spec.error, True))
        elif spec.expandable:
            node.addChild(self._info(tr("読み込み中…")))
        return node

    def _on_roots(self, token: int, res) -> None:
        ok, _ = self._take(token)
        if not ok:
            return
        self.tree.clear()
        if isinstance(res, Exception):
            self.tree.addTopLevelItem(self._info(str(res) if isinstance(res, RawFsError) else tr("開けません: {err}", err=res), True))
            return
        if not res:
            self.tree.addTopLevelItem(self._info(tr("表示できる項目がありません")))
        for spec in res:
            node = self._make(spec)
            self.tree.addTopLevelItem(node)
            if spec.error:
                node.setExpanded(True)

    def _on_current(self, cur, _prev) -> None:
        spec = cur.spec if isinstance(cur, _Node) else None
        self.entry_selected.emit(spec.entry if spec is not None else None)

    def _on_expanded(self, item: QTreeWidgetItem) -> None:
        if not isinstance(item, _Node) or item.spec is None or not item.spec.expandable or self._children_fn is None:
            return
        if item.state not in ("idle", "error"):
            return
        item.state = "loading"
        item.takeChildren()
        item.addChild(self._info(tr("読み込み中…")))
        payload, fn = item.spec.payload, self._children_fn
        tok = self._new_token()
        t = _Task(tok, lambda c: fn(payload, c))
        self._register(tok, t, item)
        t.result.connect(self._on_listed)
        keep_until_finished(t)
        t.start()

    def _on_listed(self, token: int, res) -> None:
        ok, node = self._take(token)
        if not ok or node is None:
            return
        node.takeChildren()
        if isinstance(res, Exception):
            node.state = "error"
            node.addChild(self._info(str(res) if isinstance(res, RawFsError) else tr("開けません: {err}", err=res), True))
            return
        specs, extra = res
        node.state = "loaded"
        if not specs:
            node.addChild(self._info(tr("（空のフォルダ）")))
        node.addChildren([self._make(s) for s in specs])
        if extra:
            node.addChild(self._info(extra))

    def closeEvent(self, ev) -> None:
        self.shutdown()
        super().closeEvent(ev)

