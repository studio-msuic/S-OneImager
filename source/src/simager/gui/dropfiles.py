"""WM_DROPFILES によるファイルのドロップ受け付け。

管理者として動作するウィンドウには、権限の低い Explorer からの OLE ドラッグ＆ドロップが UIPI で遮断される。
DragAcceptFiles とメッセージフィルターの許可で WM_DROPFILES を受け取り、Qt の OLE 経路と併用する。
"""
from __future__ import annotations

import ctypes
import sys
import weakref
from ctypes import wintypes as wt

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QObject, QPoint, QRect, QTimer

WM_DROPFILES = 0x0233
WM_COPYDATA = 0x004A
WM_COPYGLOBALDATA = 0x0049
MSGFLT_ALLOW = 1
DROP_MESSAGES = (WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA)
NATIVE_EVENT_TYPES = (b"windows_generic_MSG", b"windows_dispatcher_MSG")

_dlls: dict | None = None


def _win():
    global _dlls
    if _dlls is None:
        if sys.platform != "win32":
            _dlls = {}
        else:
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            ole32 = ctypes.WinDLL("ole32", use_last_error=True)
            shell32.DragAcceptFiles.argtypes = [wt.HWND, wt.BOOL]
            shell32.DragAcceptFiles.restype = None
            shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wt.UINT, wt.LPWSTR, wt.UINT]
            shell32.DragQueryFileW.restype = wt.UINT
            shell32.DragQueryPoint.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.POINT)]
            shell32.DragQueryPoint.restype = wt.BOOL
            shell32.DragFinish.argtypes = [ctypes.c_void_p]
            shell32.DragFinish.restype = None
            user32.ChangeWindowMessageFilterEx.argtypes = [wt.HWND, wt.UINT, wt.DWORD, ctypes.c_void_p]
            user32.ChangeWindowMessageFilterEx.restype = wt.BOOL
            ole32.RevokeDragDrop.argtypes = [wt.HWND]
            ole32.RevokeDragDrop.restype = ctypes.c_long
            _dlls = {"shell32": shell32, "user32": user32, "ole32": ole32}
    return _dlls


def register_window(hwnd: int, revoke_ole: bool = False) -> dict:
    """ドロップ受け付けの登録。各呼び出しの成否を返す（例外は投げない）。"""
    res: dict = {"accept": False, "filters": {}, "revoke": None}
    dlls = _win()
    if not dlls or not hwnd:
        return res
    try:
        dlls["shell32"].DragAcceptFiles(hwnd, True)
        res["accept"] = True
    except Exception:
        pass
    for msg in DROP_MESSAGES:
        try:
            res["filters"][msg] = bool(dlls["user32"].ChangeWindowMessageFilterEx(hwnd, msg, MSGFLT_ALLOW, None))
        except Exception:
            res["filters"][msg] = False
    if revoke_ole:
        try:
            res["revoke"] = dlls["ole32"].RevokeDragDrop(hwnd) == 0
        except Exception:
            res["revoke"] = False
    return res


def unregister_window(hwnd: int) -> bool:
    dlls = _win()
    if not dlls or not hwnd:
        return False
    try:
        dlls["shell32"].DragAcceptFiles(hwnd, False)
        return True
    except Exception:
        return False


def read_hdrop(hdrop, query=None) -> list[str]:
    q = query or _win()["shell32"].DragQueryFileW
    out = []
    for i in range(q(hdrop, 0xFFFFFFFF, None, 0)):
        n = q(hdrop, i, None, 0)
        if not n:
            continue
        buf = ctypes.create_unicode_buffer(n + 1)
        q(hdrop, i, buf, n + 1)
        out.append(buf.value)
    return out


class DropRouter:
    """hwnd ごとの (ウィンドウ, 対象ウィジェット, コールバック) の登録。GUI スレッドでのみ dispatch する。"""

    def __init__(self):
        self._regs: dict[int, list] = {}

    def add(self, hwnd: int, window, target, callback) -> None:
        self._regs.setdefault(hwnd, []).append((weakref.ref(window), weakref.ref(target), callback))

    def remove(self, hwnd: int, window) -> None:
        keep = [r for r in self._regs.get(hwnd, []) if r[0]() is not window]
        if keep:
            self._regs[hwnd] = keep
        else:
            self._regs.pop(hwnd, None)

    def has(self, hwnd: int) -> bool:
        return hwnd in self._regs

    def dispatch(self, hwnd: int, paths: list[str], x: int, y: int) -> int:
        """クライアント座標 (x, y)（物理ピクセル）が対象ウィジェット内なら paths を渡す。受け取った件数を返す。"""
        taken = 0
        for wref, tref, cb in list(self._regs.get(hwnd, [])):
            window, target = wref(), tref()
            if window is None or target is None or not target.isVisible():
                continue
            ratio = window.devicePixelRatioF() or 1.0
            pt = QPoint(int(x / ratio), int(y / ratio))
            if QRect(target.mapTo(window, QPoint(0, 0)), target.size()).contains(pt):
                cb(list(paths))
                taken += 1
        return taken


class DropFilter(QAbstractNativeEventFilter):
    def __init__(self, router: DropRouter, reader=None):
        super().__init__()
        self.router = router
        self.reader = reader

    def nativeEventFilter(self, event_type, message):
        try:
            if bytes(event_type) not in NATIVE_EVENT_TYPES:
                return False, 0
            msg = wt.MSG.from_address(int(message))
            if msg.message != WM_DROPFILES or not self.router.has(int(msg.hWnd or 0)):
                return False, 0
            hwnd, hdrop = int(msg.hWnd), msg.wParam
            if self.reader is not None:
                paths, x, y = self.reader(hdrop)
            else:
                paths, x, y = self._read(hdrop)
            QTimer.singleShot(0, lambda: self.router.dispatch(hwnd, paths, x, y))
            return True, 0
        except Exception:
            return False, 0

    @staticmethod
    def _read(hdrop) -> tuple[list[str], int, int]:
        sh = _win()["shell32"]
        try:
            paths = read_hdrop(hdrop)
            pt = wt.POINT()
            sh.DragQueryPoint(hdrop, ctypes.byref(pt))
            return paths, pt.x, pt.y
        finally:
            sh.DragFinish(hdrop)


_router = DropRouter()
_filter: DropFilter | None = None


def router() -> DropRouter:
    return _router


def _ensure_filter() -> None:
    global _filter
    if _filter is None:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            return
        _filter = DropFilter(_router)
        app.installNativeEventFilter(_filter)


class FileDrop:
    """window のネイティブウィンドウでファイルのドロップを受け、target 上に落とされたものを callback(paths) へ渡す。"""

    def __init__(self, window, target, callback, elevated: bool | None = None):
        self.window, self.target, self.callback = window, target, callback
        if elevated is None:
            try:
                from ..winapi import kernel as k
                elevated = bool(k.is_admin())
            except Exception:
                elevated = False
        self.elevated = elevated
        self.hwnd = 0
        self.result: dict = {}
        _ensure_filter()

    def refresh(self) -> dict:
        try:
            hwnd = int(self.window.winId())
        except Exception:
            hwnd = 0
        if hwnd != self.hwnd:
            if self.hwnd:
                _router.remove(self.hwnd, self.window)
            self.hwnd = hwnd
            if hwnd:
                _router.add(hwnd, self.window, self.target, self.callback)
        self.result = register_window(hwnd, revoke_ole=self.elevated) if hwnd else {}
        return self.result

    def close(self) -> None:
        if self.hwnd:
            _router.remove(self.hwnd, self.window)
            self.hwnd = 0


def folder_of(paths) -> str | None:
    """ドロップされたものから保存先フォルダを決める。フォルダはそのまま、ファイルはそのファイルのあるフォルダ。"""
    import os
    for p in paths:
        p = os.path.normpath(p)
        if os.path.isdir(p):
            return p
        if os.path.isfile(p):
            return os.path.dirname(p)
    return None


class _UrlDrop(QObject):
    def __init__(self, widget, callback):
        super().__init__(widget)
        self.callback = callback
        widget.setAcceptDrops(True)
        widget.installEventFilter(self)

    def eventFilter(self, obj, e):
        t = e.type()
        if t in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if e.mimeData().hasUrls():
                e.acceptProposedAction()
                return True
        elif t == QEvent.Type.Drop and e.mimeData().hasUrls():
            self.callback([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
            e.acceptProposedAction()
            return True
        return False


class FolderDrop:
    """入力欄・一覧へのフォルダのドロップ。管理者として動作中は WM_DROPFILES、それ以外は Qt の経路で受ける。"""

    def __init__(self, window, target, on_folder, native: bool = True):
        self.on_folder = on_folder
        self.url = _UrlDrop(target, self._take)
        self.native = FileDrop(window, target, self._take) if native else None

    def _take(self, paths) -> None:
        d = folder_of(paths)
        if d:
            self.on_folder(d)

    def refresh(self) -> None:
        if self.native is not None:
            self.native.refresh()

    def close(self) -> None:
        if self.native is not None:
            self.native.close()
