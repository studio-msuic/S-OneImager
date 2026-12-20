"""Checks a built onedir folder against the current source without starting the EXE.

  python tools\\release_check.py [build\\dist\\S-Imager]

- every src/simager module and app.py embedded in S-Imager.exe has the same compiled code
  as the source (line numbers are not compared), none is missing, none is left over
- the EXE manifest requests administrator rights
- the files under assets/ are byte-identical in _internal/assets

Run it with the same Python (.venv) that built the EXE.  Exit code 0 only when all match.
"""
from __future__ import annotations

import filecmp
import marshal
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")


def fingerprint(co: types.CodeType):
    consts = []
    for c in co.co_consts:
        if isinstance(c, types.CodeType):
            consts.append(fingerprint(c))
        elif isinstance(c, frozenset):
            consts.append(("frozenset", tuple(sorted(map(repr, c)))))
        else:
            consts.append(repr(c))
    return (co.co_qualname, co.co_code, co.co_names, co.co_varnames, co.co_freevars, co.co_cellvars,
            co.co_argcount, co.co_kwonlyargcount, co.co_flags, tuple(consts))


def source_modules() -> dict[str, str]:
    mods = {}
    for d, _dirs, files in os.walk(os.path.join(SRC, "simager")):
        if "__pycache__" in d:
            continue
        for f in files:
            if f.endswith(".py"):
                p = os.path.join(d, f)
                rel = os.path.relpath(p, SRC)[:-3].split(os.sep)
                if rel[-1] == "__init__":
                    rel = rel[:-1]
                mods[".".join(rel)] = p
    return mods


def imported_modules(mods: dict[str, str]) -> set[str]:
    """Module names that some source file (or app.py) imports."""
    import ast
    found = set()
    for name, path in list(mods.items()) + [("app", os.path.join(ROOT, "app.py"))]:
        pkg = name if path.endswith("__init__.py") else name.rpartition(".")[0]
        with open(path, "rb") as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = pkg.split(".")
                    parts = parts[:len(parts) - node.level + 1]
                    base = ".".join(parts + ([base] if base else []))
                found.add(base)
                found.update(f"{base}.{a.name}" for a in node.names)
    return found


def compiled(path: str) -> types.CodeType:
    with open(path, "rb") as f:
        return compile(f.read(), path, "exec", dont_inherit=True)


def check(dist: str) -> list[str]:
    from PyInstaller.archive.readers import CArchiveReader

    exe = os.path.join(dist, "S-Imager.exe")
    problems = []
    if not os.path.isfile(exe):
        return [f"EXE がありません: {exe}"]
    if not os.path.isfile(os.path.join(dist, "_internal", f"python{sys.version_info[0]}{sys.version_info[1]}.dll")):
        problems.append(f"この Python ({sys.version.split()[0]}) とビルドの Python の版が違う可能性があります。ビルドに使った .venv で実行してください")
    pkg = CArchiveReader(exe)
    pyz = pkg.open_embedded_archive("PYZ.pyz")
    built = {k for k in pyz.toc if k == "simager" or k.startswith("simager.")}
    src = {k: v for k, v in source_modules().items() if ".aff4_shim" not in k}
    used = imported_modules(src)
    same = 0
    for name in sorted(src):
        if name not in built:
            if name in used:
                problems.append(f"EXE に入っていないモジュール: {name}")
            else:
                print(f"参考: どこからも使われていないため EXE に入っていないモジュール: {name}")
            continue
        if fingerprint(pyz.extract(name)) == fingerprint(compiled(src[name])):
            same += 1
        else:
            problems.append(f"ソースと EXE の中身が違うモジュール: {name}（{os.path.relpath(src[name], ROOT)}）")
    for name in sorted(built - set(src)):
        problems.append(f"ソースにないモジュールが EXE に残っています: {name}")
    if fingerprint(marshal.loads(pkg.extract("app"))) == fingerprint(compiled(os.path.join(ROOT, "app.py"))):
        same += 1
    else:
        problems.append("ソースと EXE の中身が違う: app.py")
    print(f"モジュール: {same} 件一致（ソース {len(src) + 1} 件）")

    with open(exe, "rb") as f:
        if b'level="requireAdministrator"' not in f.read():
            problems.append("EXE のマニフェストに requireAdministrator がありません")

    n = 0
    for src_dir, dst in ((os.path.join(ROOT, "assets"), "assets"),
                         (os.path.join(SRC, "simager", "verification", "aff4_shim"), "aff4_shim")):
        for d, dirs, files in os.walk(src_dir):
            dirs[:] = [x for x in dirs if x != "__pycache__"]
            for f in files:
                a = os.path.join(d, f)
                b = os.path.join(dist, "_internal", dst, os.path.relpath(a, src_dir))
                n += 1
                if not os.path.isfile(b):
                    problems.append(f"配布フォルダにない同梱ファイル: {os.path.relpath(a, ROOT)}")
                elif not filecmp.cmp(a, b, shallow=False):
                    problems.append(f"同梱ファイルの中身が違う: {os.path.relpath(a, ROOT)}")
    print(f"同梱ファイル: {n} 件を照合")

    lic = os.path.join(dist, "LICENSE.txt")
    if not os.path.isfile(lic) or not filecmp.cmp(lic, os.path.join(ROOT, "LICENSE"), shallow=False):
        problems.append("LICENSE.txt がないか、リポジトリの LICENSE と違います")
    if not os.path.isfile(os.path.join(dist, "THIRD_PARTY_NOTICES.txt")) or not os.path.isdir(os.path.join(dist, "licenses")):
        problems.append("THIRD_PARTY_NOTICES.txt または licenses フォルダがありません")
    if os.path.isdir(os.path.join(dist, "_internal", "PyQt6")):
        problems.append("GPL の PyQt6 が同梱されています（The Sleuth Kit と一緒に配布できません）")
    from build_deps import gpl_qt_files
    for rel in gpl_qt_files(dist):
        problems.append(f"Qt の GPL v3 だけで提供されている部品が同梱されています: {rel}")
    from release_privacy import privacy_problems
    problems.extend(privacy_problems(dist))
    for rel in files_with_home_path(dist):
        problems.append(f"ビルドした PC のユーザーフォルダのパスが入っています: {rel}")
    return problems


def files_with_home_path(dist: str, home: str | None = None) -> list[str]:
    """Files in the distribution folder that contain the building user's profile path (e.g. a stray __pycache__)."""
    home = (home or os.path.expanduser("~")).lower()
    needles = {p.encode(enc) for p in {home, home.replace("\\", "/")} for enc in ("utf-8", "utf-16-le")}
    found = []
    for d, _dirs, files in os.walk(dist):
        for f in files:
            path = os.path.join(d, f)
            with open(path, "rb") as fh:
                data = fh.read().lower()
            if any(n in data for n in needles):
                found.append(os.path.relpath(path, dist))
    return found


def main() -> int:
    dist = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "build", "dist", "S-Imager")
    exe = os.path.join(dist, "S-Imager.exe")
    if os.path.isfile(exe):
        print(f"対象: {exe}（更新 {time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(exe)))}）")
    problems = check(dist)
    for p in problems:
        print("NG: " + p)
    print("結果: " + ("一致（配布フォルダは現在のソースから作られています）" if not problems else f"不一致 {len(problems)} 件。EXE を作り直してください"))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
