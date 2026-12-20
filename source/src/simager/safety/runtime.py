"""Locations of the running program: EXE, interpreter, scripts and every loaded module.

``app`` paths are the program itself (EXE, bundled libraries, interpreter,
scripts).  ``os`` paths are modules loaded from elsewhere (Windows DLLs,
injected third-party DLLs); they are reported but are not "the EXE".
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass

from ..i18n import tr
from ..winapi import kernel as k


@dataclass
class RuntimePath:
    role: str
    path: str
    group: str  # app | os


def app_roots() -> list[str]:
    roots = []
    if getattr(sys, "frozen", False):
        roots.append(os.path.dirname(os.path.abspath(sys.executable)))
        if getattr(sys, "_MEIPASS", None):
            roots.append(os.path.abspath(sys._MEIPASS))
    else:
        roots += [os.path.abspath(sys.base_prefix), os.path.abspath(sys.prefix),
                  os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))]
        main = sys.modules.get("__main__")
        if getattr(main, "__file__", None):
            roots.append(os.path.dirname(os.path.abspath(main.__file__)))
    return roots


def _under(path: str, roots: list[str]) -> bool:
    p = os.path.normcase(os.path.abspath(path))
    for r in roots:
        r = os.path.normcase(r)
        if p == r or p.startswith(r.rstrip("\\") + "\\"):
            return True
    return False


def runtime_paths() -> list[RuntimePath]:
    out: list[RuntimePath] = []
    seen: set[str] = set()
    roots = app_roots()

    def add(role: str, p: str | None, group: str = "app") -> None:
        if not p:
            return
        ap = os.path.abspath(p)
        key = os.path.normcase(ap)
        if key in seen:
            return
        seen.add(key)
        out.append(RuntimePath(role, ap, group))

    add(tr("実行中プロセス本体 (GetModuleFileNameW)"), k.main_module_path())
    add("sys.executable", sys.executable)
    if getattr(sys, "frozen", False):
        add(tr("配布フォルダ (onedir)"), os.path.dirname(sys.executable))
        add(tr("同梱ライブラリ (_MEIPASS)"), getattr(sys, "_MEIPASS", None))
    else:
        add(tr("Python インストール (base_prefix)"), sys.base_prefix)
        add(tr("仮想環境 (prefix)"), sys.prefix)
        main = sys.modules.get("__main__")
        add(tr("起動スクリプト"), getattr(main, "__file__", None))
        add(tr("アプリケーションパッケージ"), os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        for m in k.module_paths():
            if _under(m, roots):
                add(tr("同梱/インタープリターのモジュール"), m, "app")
            else:
                add(tr("OS・外部モジュール"), m, "os")
    except OSError:
        pass
    return out
