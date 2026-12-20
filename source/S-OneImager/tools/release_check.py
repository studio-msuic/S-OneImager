"""Checks build\\dist\\S-OneImager against the current source without starting the EXE.

  ..\\.venv\\Scripts\\python tools\\release_check.py [build\\dist\\S-OneImager]

Same comparison as S-Imager's tools\\release_check.py (compiled code, line numbers not compared),
over src\\soneimager, S-Imager's src\\simager (the engine) and app.py; plus the administrator
manifest and the bundled assets.  Exit code 0 only when all match.
"""
from __future__ import annotations

import ast
import filecmp
import marshal
import os
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGER = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(IMAGER, "tools"))
from release_check import compiled, files_with_home_path, fingerprint  # noqa: E402

PACKAGES = (("soneimager", os.path.join(HERE, "src")), ("simager", os.path.join(IMAGER, "src")))
ENTRY = os.path.join(HERE, "app.py")


def source_modules() -> dict[str, str]:
    mods = {}
    for pkg, src in PACKAGES:
        for d, _dirs, files in os.walk(os.path.join(src, pkg)):
            if "__pycache__" in d or "aff4_shim" in d:
                continue
            for f in files:
                if f.endswith(".py"):
                    rel = os.path.relpath(os.path.join(d, f), src)[:-3].split(os.sep)
                    if rel[-1] == "__init__":
                        rel = rel[:-1]
                    mods[".".join(rel)] = os.path.join(d, f)
    return mods


def imported_modules(mods: dict[str, str]) -> set[str]:
    found = set()
    for name, path in list(mods.items()) + [("app", ENTRY)]:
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


def check(dist: str) -> list[str]:
    from PyInstaller.archive.readers import CArchiveReader

    exe = os.path.join(dist, "S-OneImager.exe")
    if not os.path.isfile(exe):
        return [f"EXE がありません: {exe}"]
    problems = []
    if not os.path.isfile(os.path.join(dist, "_internal", f"python{sys.version_info[0]}{sys.version_info[1]}.dll")):
        problems.append(f"この Python ({sys.version.split()[0]}) とビルドの Python の版が違う可能性があります。ビルドに使った ..\\.venv で実行してください")
    pkg = CArchiveReader(exe)
    pyz = pkg.open_embedded_archive("PYZ.pyz")
    names = tuple(p for p, _ in PACKAGES)
    built = {k for k in pyz.toc if k in names or k.startswith(tuple(n + "." for n in names))}
    src = source_modules()
    used = imported_modules(src)
    same = 0
    for name in sorted(src):
        if name not in built:
            if name in used:
                problems.append(f"EXE に入っていないモジュール: {name}")
            continue
        if fingerprint(pyz.extract(name)) == fingerprint(compiled(src[name])):
            same += 1
        else:
            problems.append(f"ソースと EXE の中身が違うモジュール: {name}（{src[name]}）")
    for name in sorted(built - set(src)):
        problems.append(f"ソースにないモジュールが EXE に残っています: {name}")
    if fingerprint(marshal.loads(pkg.extract("app"))) == fingerprint(compiled(ENTRY)):
        same += 1
    else:
        problems.append("ソースと EXE の中身が違う: app.py")
    print(f"モジュール: {same} 件一致（ソース {len(src) + 1} 件）")

    with open(exe, "rb") as f:
        if b'level="requireAdministrator"' not in f.read():
            problems.append("EXE のマニフェストに requireAdministrator がありません")

    n = 0
    for src_dir, dst in ((os.path.join(IMAGER, "assets"), "assets"),
                         (os.path.join(IMAGER, "src", "simager", "verification", "aff4_shim"), "aff4_shim")):
        for d, dirs, files in os.walk(src_dir):
            dirs[:] = [x for x in dirs if x != "__pycache__"]
            for f in files:
                a = os.path.join(d, f)
                b = os.path.join(dist, "_internal", dst, os.path.relpath(a, src_dir))
                n += 1
                if not os.path.isfile(b):
                    problems.append(f"配布フォルダにない同梱ファイル: {a}")
                elif not filecmp.cmp(a, b, shallow=False):
                    problems.append(f"同梱ファイルの中身が違う: {a}")
    print(f"同梱ファイル: {n} 件を照合")

    lic = os.path.join(dist, "LICENSE.txt")
    if not os.path.isfile(lic) or not filecmp.cmp(lic, os.path.join(IMAGER, "LICENSE"), shallow=False):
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


def main() -> int:
    dist = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "build", "dist", "S-OneImager")
    exe = os.path.join(dist, "S-OneImager.exe")
    if os.path.isfile(exe):
        print(f"対象: {exe}（更新 {time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(exe)))}）")
    problems = check(dist)
    for p in problems:
        print("NG: " + p)
    print("結果: " + ("一致（配布フォルダは現在のソースから作られています）" if not problems else f"不一致 {len(problems)} 件。EXE を作り直してください"))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
