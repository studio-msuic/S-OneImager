"""Taskbar icon of an elevated window: Explorer (not elevated) cannot ask the window for its icon, so it reads the
window class icon, which Qt leaves as the plain application icon."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt

GCLP_HICON, GCLP_HICONSM = -14, -34
SM_CXICON, SM_CYICON, SM_CXSMICON, SM_CYSMICON = 11, 12, 49, 50
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10


def set_class_icon(widget, ico_path: str) -> bool:
    try:
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.LoadImageW.restype = wt.HANDLE
        u.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
        u.SetClassLongPtrW.restype = ctypes.c_void_p
        u.SetClassLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_void_p]
        u.GetClassLongPtrW.restype = ctypes.c_void_p
        u.GetClassLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
        hwnd = wt.HWND(int(widget.winId()))
        done = 0
        for index, (mx, my) in ((GCLP_HICON, (SM_CXICON, SM_CYICON)), (GCLP_HICONSM, (SM_CXSMICON, SM_CYSMICON))):
            icon = u.LoadImageW(None, ico_path, IMAGE_ICON, u.GetSystemMetrics(mx), u.GetSystemMetrics(my), LR_LOADFROMFILE)
            if icon:
                u.SetClassLongPtrW(hwnd, index, icon)
                done += u.GetClassLongPtrW(hwnd, index) == icon
        return done == 2
    except (AttributeError, OSError, ValueError):
        return False


def class_icon(widget, small: bool = False) -> int:
    u = ctypes.WinDLL("user32")
    u.GetClassLongPtrW.restype = ctypes.c_void_p
    u.GetClassLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
    return u.GetClassLongPtrW(wt.HWND(int(widget.winId())), GCLP_HICONSM if small else GCLP_HICON) or 0
