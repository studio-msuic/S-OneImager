"""Dependency handling for s_imager.spec (kept here so it can be tested without PyInstaller).

- the installed versions must equal requirements.lock.txt (the set the release was tested with)
- a required package that is missing or cannot be collected stops the build with its name and cause
- an optional package that is missing is skipped, and the feature that is lost is printed
"""
from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = os.path.join(ROOT, "requirements.lock.txt")

# (import name, what needs it).  collect_all() is run on each.
REQUIRED_PACKAGES = [
    ("pyaff4", "AFF4 / AFF4-L の独立検証リーダー"),
    ("rdflib", "pyaff4 のメタデータ解析"),
    ("intervaltree", "pyaff4"),
    ("sortedcontainers", "pyaff4（intervaltree）"),
    ("expiringdict", "pyaff4"),
    ("future", "pyaff4"),
    ("six", "pyaff4"),
    ("yaml", "pyaff4"),
    ("Crypto", "pyaff4（読み込み時に必要）"),
    ("CryptoPlus", "pyaff4（読み込み時に必要）"),
    ("nacl", "pyaff4（読み込み時に必要）"),
    ("passlib", "pyaff4（読み込み時に必要）"),
    ("pyewf", "E01/Ex01 の独立検証・変換の入力"),
    ("lz4", "AFF4 の LZ4 圧縮"),
    ("cramjam", "AFF4 の Snappy 圧縮"),
    ("snappy", "pyaff4 の Snappy 展開"),
    ("pytsk3", "「中身を表示」・VSS 情報のファイルシステム解析"),
]
# Imported by name only (PyInstaller cannot see them through static analysis).
REQUIRED_HIDDEN = [
    ("win32com.client", "BitLocker の状態・回復キーの取得（WMI）"),
    ("pythoncom", "BitLocker の状態・回復キーの取得（COM 初期化）"),
    ("pywintypes", "pywin32"),
]
# Not imported on any path S-Imager uses; bundled when present for pyaff4's other code paths.
OPTIONAL_PACKAGES = [
    ("dateutil", "pyaff4 の日時解析の一部（S-Imager の読み取り経路では未使用）"),
    ("pytz", "pyaff4 の日時解析の一部（S-Imager の読み取り経路では未使用）"),
    ("tzlocal", "pyaff4 の日時解析の一部（S-Imager の読み取り経路では未使用）"),
    ("html5lib", "rdflib の HTML 系形式（AFF4 は Turtle のみで未使用）"),
    ("aes_keywrap", "pyaff4 の暗号化コンテナ（S-Imager は非対応）"),
    ("hexdump", "pyaff4 のデバッグ出力"),
]


# OpenSSL for Qt's optional TLS backend.  PyInstaller's QtNetwork hook takes it from whatever program has it on
# the build PC's PATH (seen: Poppler and Git, of different versions).  Nothing in the bundle links to it and the
# text-to-speech path does not load it (measured 2026-11-11); S-Imager never uses the network.
# opengl32sw.dll: Qt's software OpenGL fallback (Mesa); the widgets UI never asks for OpenGL.
UNUSED_BINARIES = ("libcrypto-3-x64.dll", "libssl-3-x64.dll", "opengl32sw.dll")
# The Universal C Runtime, which PyInstaller bundles from the PATH for Windows versions that lack it
# (Windows 10 and later always use their own copy).
UCRT_NAMES = ("api-ms-win-", "ucrtbase.dll")
# Qt modules offered only under the GPL v3 or a commercial license (https://doc.qt.io/qt-6/licensing.html, read
# 2026-12-20; Charts and Data Visualization were on that list in earlier Qt 6 releases).  None may ship: the
# bundle is Apache-2.0 next to The Sleuth Kit (CPL/IPL), which the GPL does not allow.
GPL_ONLY_QT = ("bodymovin", "canvaspainter", "charts", "coap", "datavisualization", "graphs", "grpc", "httpserver",
               "lottie", "mqtt", "networkauth", "qmlcompiler", "quick3d", "quicktimeline", "virtualkeyboard",
               "waylandcompositor")
# Qt's input-method plugins.  The only one PySide6 has for Windows is the virtual keyboard (GPL v3), which
# PyInstaller's QtGui hook takes in, with Qt Quick and Qt Qml behind it, although nothing here uses them.
UNUSED_PLUGIN_DIRS = ("platforminputcontexts",)


class BuildDependencyError(RuntimeError):
    pass


def gpl_only_qt(path: str) -> bool:
    p = path.replace("\\", "/").lower()
    return "pyside6/" in p and p.endswith((".dll", ".pyd")) and any(m in p.rsplit("/", 1)[-1] for m in GPL_ONLY_QT)


def gpl_qt_files(dist: str) -> list[str]:
    internal = os.path.join(dist, "_internal")
    return sorted(os.path.relpath(os.path.join(d, f), internal)
                  for d, _dirs, files in os.walk(os.path.join(internal, "PySide6")) for f in files
                  if gpl_only_qt(os.path.relpath(os.path.join(d, f), internal)))


def _unused_plugin(dest: str) -> bool:
    d = dest.replace("\\", "/").lower()
    return any(f"plugins/{p}/" in d for p in UNUSED_PLUGIN_DIRS)


def _top_qt_lib(dest: str) -> bool:
    d = dest.replace("\\", "/").lower()
    return d.startswith("pyside6/qt6") and d.endswith(".dll") and d.count("/") == 1


def pe_imports(path: str) -> set[str]:
    import pefile
    pe = pefile.PE(path, fast_load=True)
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                                               pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
        return {e.dll.decode().lower() for e in (getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])
                                                 + getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", []))}
    finally:
        pe.close()


def prune_qt(toc, imports=pe_imports, log=print) -> list:
    """Leave out Qt libraries (top of PySide6) that no bundled file links to any more, then stop the build when a
    GPL-only Qt module is still in.  Qt opens only plugins by name, never these libraries."""
    toc, cache = list(toc), {}

    def linked(src):
        if src not in cache:
            try:
                cache[src] = imports(src) if src.lower().endswith((".dll", ".pyd")) else set()
            except Exception as e:
                raise BuildDependencyError(f"DLL の依存関係を読めません。ビルドを中止します: {src}（{e}）") from e
        return cache[src]

    while True:
        needed = set().union(*(linked(e[1]) for e in toc))
        unused = [e for e in toc if _top_qt_lib(e[0]) and os.path.basename(e[0]).lower() not in needed]
        if not unused:
            break
        for e in unused:
            log(f"[S-Imager build] 同梱しません（どの部品からも使われない Qt の部品）: {e[0]}")
        toc = [e for e in toc if e not in unused]
    gpl = [e[0] for e in toc if gpl_only_qt(e[0])]
    if gpl:
        raise BuildDependencyError("Qt の GPL v3 だけで提供されている部品が入っています（The Sleuth Kit と一緒に配布"
                                   "できません）。ビルドを中止します:\n  " + "\n  ".join(gpl))
    return toc


def filter_binaries(toc, trusted_roots, log=print) -> list:
    """Leave UNUSED_BINARIES out and stop the build when any other file comes from outside ``trusted_roots``
    (the virtual environment, the Python it was made from, this project, Windows)."""
    roots = [os.path.normcase(os.path.abspath(r)).rstrip("\\/") + os.sep for r in trusted_roots if r]
    kept, strangers = [], []
    for entry in toc:
        dest, src = entry[0], entry[1]
        name = os.path.basename(dest).lower()
        if name in UNUSED_BINARIES or _unused_plugin(dest):
            log(f"[S-Imager build] 同梱しません（S-Imager は使わないため）: {dest} <- {src}")
            continue
        s = os.path.normcase(os.path.abspath(src))
        if not s.startswith(tuple(roots)) and not name.startswith(UCRT_NAMES):
            strangers.append(f"{dest} <- {src}")
        kept.append(entry)
    if strangers:
        raise BuildDependencyError("仮想環境・Python・このプロジェクト・Windows 以外の場所から拾われたファイルがあります"
                                   "（ビルド PC の PATH にある別のソフトのもの）。ビルドを中止します:\n  "
                                   + "\n  ".join(strangers)
                                   + "\n対処: 必要なファイルなら入手元を決めて同梱方法を spec に書く。不要なら UNUSED_BINARIES に足す")
    return kept


def read_lock(path: str = LOCK) -> dict[str, str]:
    pins = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            m = re.fullmatch(r"([A-Za-z0-9_.\-]+)==([^\s;]+)", line)
            if not m:
                raise BuildDependencyError(f"requirements.lock.txt の行を読めません: {line}")
            pins[m.group(1)] = m.group(2)
    return pins


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def lock_mismatches(pins: dict[str, str], installed=importlib.metadata.version) -> list[str]:
    out = []
    for name, want in sorted(pins.items()):
        try:
            have = installed(name)
        except importlib.metadata.PackageNotFoundError:
            out.append(f"{name}: 未導入（固定版 {want}）")
            continue
        if _norm(have) != _norm(want):
            out.append(f"{name}: 導入済み {have} ≠ 固定版 {want}")
    return out


def collect(collect_all, find_spec=importlib.util.find_spec, log=print):
    """Return (datas, binaries, hiddenimports) or raise BuildDependencyError naming every failure."""
    datas, binaries, hidden = [], [], []
    errors = []
    for name, why in REQUIRED_PACKAGES:
        if find_spec(name) is None:
            errors.append(f"{name}（{why}）: 導入されていません")
            continue
        try:
            d, b, h = collect_all(name)
        except Exception as e:
            errors.append(f"{name}（{why}）: 収集に失敗 {type(e).__name__}: {e}")
            continue
        datas += d
        binaries += b
        hidden += h
    for name, why in REQUIRED_HIDDEN:
        try:
            ok = find_spec(name) is not None
        except (ImportError, ValueError) as e:
            ok, why = False, f"{why} / {type(e).__name__}: {e}"
        if not ok:
            errors.append(f"{name}（{why}）: 導入されていません")
        else:
            hidden.append(name)
    if errors:
        raise BuildDependencyError("必須の依存ライブラリを同梱できません。ビルドを中止します:\n  "
                                   + "\n  ".join(errors)
                                   + "\n対処: .venv\\Scripts\\python -m pip install --no-deps -r requirements.lock.txt")
    for name, why in OPTIONAL_PACKAGES:
        if find_spec(name) is None:
            log(f"[S-Imager build] 任意の依存 {name} は未導入のため同梱しません（影響: {why}）")
            continue
        try:
            d, b, h = collect_all(name)
        except Exception as e:
            log(f"[S-Imager build] 任意の依存 {name} の収集に失敗したため同梱しません（影響: {why}）: "
                f"{type(e).__name__}: {e}")
            continue
        datas += d
        binaries += b
        hidden += h
    return datas, binaries, hidden


def check_lock(path: str = LOCK, log=print) -> None:
    """Stop the build when the environment differs from requirements.lock.txt.

    Set SIMAGER_ALLOW_UNPINNED=1 only for an experimental build; the differences are printed.
    """
    diff = lock_mismatches(read_lock(path))
    if not diff:
        log("[S-Imager build] 依存ライブラリは requirements.lock.txt と一致")
        return
    msg = "依存ライブラリが requirements.lock.txt と一致しません:\n  " + "\n  ".join(diff)
    if os.environ.get("SIMAGER_ALLOW_UNPINNED") == "1":
        log("[S-Imager build] 警告（SIMAGER_ALLOW_UNPINNED=1 のため続行。配布用には使わないこと）: " + msg)
        return
    raise BuildDependencyError(msg + "\n対処: .venv\\Scripts\\python -m pip install --no-deps -r requirements.lock.txt")
