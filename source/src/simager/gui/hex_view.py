"""16 進表示。ファイル全体をスクロールでたどれ、画面に見えている部分だけを読む。"""
from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPalette
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QMenu

from ..i18n import tr
from .threads import keep_until_finished

BLOCK = 64 << 10
ROW = 16
CACHE_BLOCKS = 64
SCROLL_MAX = (1 << 31) - 1


def hex_line(off: int, chunk: bytes, width: int = 8) -> str:
    hx = " ".join(f"{b:02X}" for b in chunk[:8]) + "  " + " ".join(f"{b:02X}" for b in chunk[8:])
    asc = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
    return f"{off:0{width}X}  {hx:<48}  |{asc}|"


class _Load(QThread):
    done = Signal(int, int, object)

    def __init__(self, token: int, block: int, read):
        super().__init__()
        self.token, self.block, self._read = token, block, read

    def run(self) -> None:
        try:
            r = self._read(self.block * BLOCK, BLOCK)
        except Exception as e:
            r = e
        self.done.emit(self.token, self.block, r)


class HexView(QAbstractScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        mono = QFont("MS Gothic")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.setFont(mono)
        self.viewport().setBackgroundRole(QPalette.ColorRole.Base)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._size = 0
        self._read = None
        self._token = 0
        self._cache: OrderedDict[int, bytes] = OrderedDict()
        self._failed: dict[int, str] = {}
        self._loading: int | None = None
        self._want: int | None = None
        self._threads: list[_Load] = []
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.viewport().update())

    # ------------------------------------------------------------------ source
    def set_source(self, size: int, read, first: bytes = b"") -> None:
        """read(offset, length) -> bytes は裏のスレッドで呼ぶ。first はすでに読んだ先頭部分。"""
        self._token += 1
        self._cache.clear()
        self._failed.clear()
        self._loading = self._want = None
        self._size, self._read = max(0, size or 0), read
        for i in range(0, min(len(first), self._size), BLOCK):
            part = first[i:i + BLOCK]
            if len(part) == BLOCK or i + len(part) >= self._size:
                self._cache[i // BLOCK] = part
        self._update_scroll()
        self.verticalScrollBar().setValue(0)
        self.viewport().update()

    def clear(self) -> None:
        self.set_source(0, None)

    def size_bytes(self) -> int:
        return self._size

    # ------------------------------------------------------------------ geometry
    def _line_h(self) -> int:
        return QFontMetrics(self.font()).height()

    def rows(self) -> int:
        return (self._size + ROW - 1) // ROW

    def visible_rows(self) -> int:
        return max(1, self.viewport().height() // max(1, self._line_h()))

    def _scale(self) -> int:
        return max(1, -(-self.rows() // SCROLL_MAX))

    def _update_scroll(self) -> None:
        sc, page = self._scale(), self.visible_rows()
        sb = self.verticalScrollBar()
        sb.setRange(0, max(0, -(-(self.rows() - page) // sc)))
        sb.setPageStep(max(1, page // sc))
        sb.setSingleStep(1)

    def first_row(self) -> int:
        return max(0, min(self.verticalScrollBar().value() * self._scale(), self.rows() - self.visible_rows()))

    def goto(self, offset: int) -> None:
        self.verticalScrollBar().setValue(max(0, min(offset, max(0, self._size - 1))) // ROW // self._scale())

    def _width(self) -> int:
        return max(8, len(f"{max(0, self._size - 1):X}"))

    # ------------------------------------------------------------------ data
    def line_text(self, row: int) -> str | None:
        off = row * ROW
        block = off // BLOCK
        data = self._cache.get(block)
        if data is None:
            self._request(block)
            return None
        self._cache.move_to_end(block)
        start = off - block * BLOCK
        return hex_line(off, data[start:start + ROW], self._width())

    def visible_text(self) -> str:
        first = self.first_row()
        lines = [self.line_text(r) for r in range(first, min(self.rows(), first + self.visible_rows()))]
        return "\n".join(t for t in lines if t is not None)

    def loading(self) -> bool:
        return self._loading is not None

    def _request(self, block: int) -> None:
        if self._read is None or block in self._cache or block in self._failed or block == self._loading:
            return
        if self._loading is not None:
            self._want = block
            return
        self._loading = block
        t = _Load(self._token, block, self._read)
        t.done.connect(self._on_done)
        t.finished.connect(lambda t=t: t in self._threads and self._threads.remove(t))
        self._threads.append(t)
        keep_until_finished(t)
        t.start()

    def _on_done(self, token: int, block: int, r) -> None:
        if token != self._token:
            return
        self._loading = None
        if isinstance(r, Exception):
            self._failed[block] = str(r)
        else:
            self._cache[block] = bytes(r)
            while len(self._cache) > CACHE_BLOCKS:
                self._cache.popitem(last=False)
        want, self._want = self._want, None
        self.viewport().update()
        if want is not None:
            self._request(want)

    def shutdown(self) -> None:
        self._token += 1
        for t in list(self._threads):
            t.wait(5000)

    # ------------------------------------------------------------------ painting / input
    def paintEvent(self, _e) -> None:
        p = QPainter(self.viewport())
        p.setFont(self.font())
        fm = QFontMetrics(self.font())
        h, x = fm.height(), 4 - self.horizontalScrollBar().value()
        first = self.first_row()
        w = self._width()
        for i in range(self.visible_rows() + 1):
            row = first + i
            if row >= self.rows():
                break
            txt = self.line_text(row)
            if txt is None:
                block = row * ROW // BLOCK
                txt = f"{row * ROW:0{w}X}  " + (tr("読み取れません: {err}", err=self._failed[block])
                                                if block in self._failed else tr("読み込み中…"))
            p.drawText(x, i * h + fm.ascent(), txt)
        p.end()
        width = fm.horizontalAdvance("0" * (w + 70)) + 8
        hb = self.horizontalScrollBar()
        hb.setRange(0, max(0, width - self.viewport().width()))
        hb.setPageStep(self.viewport().width())

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._update_scroll()

    def scrollContentsBy(self, _dx: int, _dy: int) -> None:
        self.viewport().update()

    def keyPressEvent(self, e) -> None:
        sb = self.verticalScrollBar()
        k = e.key()
        moves = {Qt.Key.Key_Up: -sb.singleStep(), Qt.Key.Key_Down: sb.singleStep(),
                 Qt.Key.Key_PageUp: -sb.pageStep(), Qt.Key.Key_PageDown: sb.pageStep()}
        if k in moves:
            sb.setValue(sb.value() + moves[k])
        elif k == Qt.Key.Key_Home:
            sb.setValue(0)
        elif k == Qt.Key.Key_End:
            sb.setValue(sb.maximum())
        else:
            super().keyPressEvent(e)

    def contextMenuEvent(self, e) -> None:
        menu = QMenu(self)
        menu.addAction(tr("表示中の行をコピー"), lambda: QApplication.clipboard().setText(self.visible_text()))
        menu.exec(e.globalPos())
