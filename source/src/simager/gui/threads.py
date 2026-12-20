"""Background threads of the GUI stay referenced until they have finished.

Qt ends the process ("QThread: Destroyed while thread is still running") when the object of a running thread
is destroyed, which happens as soon as the widget that started it is gone.  Threads are therefore also held
here, by an object that lives as long as the program, and released when they report that they have finished.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QThread


class _Keeper(QObject):
    def __init__(self):
        super().__init__()
        self.alive: set = set()

    def hold(self, t: QThread) -> None:
        self.alive.add(t)
        t.finished.connect(self._release)

    def _release(self) -> None:
        self.alive.discard(self.sender())


_keeper: _Keeper | None = None


def keep_until_finished(t: QThread) -> None:
    """Call before ``t.start()``."""
    global _keeper
    if _keeper is None:
        _keeper = _Keeper()
    _keeper.hold(t)


def running() -> int:
    return len(_keeper.alive) if _keeper is not None else 0
