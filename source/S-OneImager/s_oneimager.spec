# PyInstaller spec: S-One Imager (onedir). Built with S-Imager's pinned environment (..\.venv) and its dependency checks,
# because the acquisition engine is S-Imager's (..\src\simager).
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_submodules

IMAGER = os.path.dirname(SPECPATH)
SRC = [os.path.join(SPECPATH, "src"), os.path.join(IMAGER, "src")]
sys.path[:0] = SRC + [os.path.join(IMAGER, "tools")]
import build_deps  # noqa: E402

build_deps.check_lock()
datas, binaries, hiddenimports = build_deps.collect(collect_all)
hiddenimports += collect_submodules("simager") + collect_submodules("soneimager")
datas += [(os.path.join(IMAGER, "src", "simager", "verification", "aff4_shim", "fastchunking.py"), "aff4_shim"),
          (os.path.join(IMAGER, "assets"), "assets")]

a = Analysis(["app.py"], pathex=SRC, binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             excludes=["tkinter", "matplotlib", "numpy", "pytest", "IPython"], noarchive=False)
a.binaries = build_deps.prune_qt(build_deps.filter_binaries(a.binaries, [sys.prefix, sys.base_prefix, IMAGER,
                                                                         os.environ.get("SystemRoot")]))
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="S-OneImager", console=False, uac_admin=True,
          icon=os.path.join(IMAGER, "assets", "s_imager.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="S-OneImager")

import third_party_notices  # noqa: E402

_missing = third_party_notices.write(os.path.join(DISTPATH, "S-OneImager"), a, "S-One Imager")
if _missing:
    raise SystemExit("ライセンス文が見つからない同梱部品があります: " + ", ".join(_missing))
