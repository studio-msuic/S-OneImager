"""Writes LICENSE.txt, NOTICE.txt, THIRD_PARTY_NOTICES.txt and licenses/ into a PyInstaller onedir distribution.

Called at the end of a spec with the Analysis object, so only the packages that were bundled are listed.
"""
from __future__ import annotations

import importlib.metadata as md
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXTS = os.path.join(ROOT, "third_party", "licenses")

BUILD_ONLY = {"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "pefile", "pip", "pytest", "pluggy", "iniconfig",
              "pygments", "colorama", "packaging"}
LICENSE_FILE = re.compile(r"(^|/)(licen[cs]e|copying|notice|authors)[^/]*$", re.I)

QT_SOURCES = [
    "PySide6 / shiboken6 6.11.2: https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.2-src/"
    "pyside-setup-everywhere-src-6.11.2.tar.xz",
    "Qt 6.11.2: https://download.qt.io/official_releases/qt/6.11/6.11.2/single/qt-everywhere-src-6.11.2.tar.xz",
    "Third-party code inside Qt (licenses and copyright notices): https://doc.qt.io/qt-6/licenses-used-in-qt.html",
]
SOURCES = {
    "pyside6-essentials": QT_SOURCES,
    "pyside6-addons": QT_SOURCES,
    "shiboken6": QT_SOURCES[:1],
    "pytsk3": ["pytsk3 20260715 (includes The Sleuth Kit 4.15.0 and talloc): https://files.pythonhosted.org/packages/74/c2/"
               "3e8a2f00ffbe7024c5fd706694f85f8cc2eaaade9de2d8f220b13cb5971e/pytsk3-20260715.tar.gz",
               "The Sleuth Kit 4.15.0: https://github.com/sleuthkit/sleuthkit/releases/tag/sleuthkit-4.15.0"],
    "libewf-python": ["libewf-python 20240506: https://files.pythonhosted.org/packages/3e/ff/"
                      "b66e4b9dcaabf9c0a02aeaaea74d4649b34f2a89e456b531b6e40ea2a8fb/libewf-python-20240506.tar.gz"],
}
LGPL3 = ["LGPL-3.0.txt", "GPL-3.0.txt"]
QT_LICENSE = "LGPL-3.0-only (Qt for Python is also offered under GPL and commercial terms; this distribution uses LGPL-3.0)"
OVERRIDE_LICENSE = {"pyside6-essentials": QT_LICENSE, "pyside6-addons": QT_LICENSE, "shiboken6": QT_LICENSE,
                    "pytsk3": "Apache-2.0 (bindings); The Sleuth Kit: IBM Public License 1.0 or Common Public License 1.0; "
                              "talloc: LGPL-3.0",
                    "pycryptoplus": "MIT"}
STANDARD_TEXTS = {"pyside6-essentials": LGPL3, "pyside6-addons": LGPL3, "shiboken6": LGPL3, "libewf-python": LGPL3}
SKIP_FILES = {"LicenseRef-Qt-Commercial.txt"}

# LGPL 3 section 4(c): the about dialogs show copyright notices, so these must be shown there too (about.py LGPL_PARTS).
QT_COPYRIGHT = "Copyright (C) The Qt Company Ltd. and other contributors."
FFMPEG_COPYRIGHT = "Copyright (C) 2000-2026 FFmpeg Project"
LIBEWF_COPYRIGHT = "Copyright (C) 2006-2024, Joachim Metz"
TALLOC_COPYRIGHT = "Copyright (C) Andrew Tridgell 2004-2005, Stefan Metzmacher 2006"
COPYRIGHTS = {"pyside6-essentials": QT_COPYRIGHT, "pyside6-addons": QT_COPYRIGHT, "shiboken6": QT_COPYRIGHT,
              "libewf-python": LIBEWF_COPYRIGHT, "pytsk3": "talloc: " + TALLOC_COPYRIGHT}

MIT = """Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _tops(analysis) -> set[str]:
    tops = {name.split(".")[0] for name, *_ in analysis.pure}
    for dest, *_ in list(analysis.binaries) + list(analysis.datas):
        first = dest.replace("\\", "/").split("/")[0]
        tops.add(first.split(".")[0])
    return tops


def bundled_distributions(analysis) -> list[md.Distribution]:
    owners = md.packages_distributions()
    tops = _tops(analysis)
    names = set()
    for top in tops:
        names.update(owners.get(top, []))
    if any(top.startswith("pywin32") or top in ("win32", "pythoncom", "pywintypes") for top in tops):
        names.add("pywin32")
    out = {}
    for n in names:
        if _norm(n) in BUILD_ONLY:
            continue
        try:
            d = md.distribution(n)
        except md.PackageNotFoundError:
            continue
        out[_norm(d.metadata["Name"])] = d
    return [out[k] for k in sorted(out)]


def _license_name(d: md.Distribution) -> str:
    n = _norm(d.metadata["Name"])
    if n in OVERRIDE_LICENSE:
        return OVERRIDE_LICENSE[n]
    m = d.metadata
    lic = m.get("License-Expression") or (m.get("License") or "").split("\n")[0].strip()
    if not lic or lic.upper() == "UNKNOWN" or len(lic) > 80:
        cls = [c.split(" :: ")[-1] for c in (m.get_all("Classifier") or []) if c.startswith("License ::")]
        lic = ", ".join(cls) or ("" if lic.upper() == "UNKNOWN" else lic)
    return lic


def _first_line(dest: str, files: list[str]) -> str:
    for f in files:
        with open(os.path.join(dest, *f.split("/")), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.strip():
                    return line.strip()
    return ""


def _supplement(n: str, d: md.Distribution, dest: str) -> list[str]:
    written = []

    def put(name: str, text: str):
        with open(os.path.join(dest, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        written.append(name)
    if n == "aes-keywrap":
        put("LICENSE", f"MIT License\n\nCopyright (c) {d.metadata['Author']}\n\n{MIT}")
    elif n == "pycryptoplus":
        src = os.path.join(os.path.dirname(d.locate_file("CryptoPlus/__init__.py")), "Cipher", "blockcipher.py")
        head = []
        for line in open(src, encoding="utf-8", errors="replace"):
            if not line.startswith("#"):
                break
            body = line[1:].rstrip("\n")
            head.append("" if set(body.strip()) <= set("=") else body[1:] if body.startswith(" ") else body)
        put("LICENSE", "\n".join(head).strip("\n") + "\n")
    elif n == "hexdump":
        put("LICENSE", f"hexdump {d.version} by {d.metadata['Author']}\nPublic Domain (as declared by the author).\n")
    elif n == "libewf-python":
        put("COPYRIGHT", f"libewf / pyewf {d.version}\n{LIBEWF_COPYRIGHT}\n"
                         "Licensed under the GNU Lesser General Public License version 3 or later.\n")
    return written


def _copy_license_files(d: md.Distribution, dest: str) -> list[str]:
    written = []
    n = _norm(d.metadata["Name"])
    for f in d.files or []:
        s = str(f).replace("\\", "/")
        in_licenses = ".dist-info/licenses/" in s
        if not (in_licenses or LICENSE_FILE.search(s)) or os.path.basename(s) in SKIP_FILES or s.endswith((".py", ".pyc")):
            continue
        if ".dist-info/" not in s and n != "pywin32":
            continue
        src = d.locate_file(f)
        if not os.path.isfile(src):
            continue
        rel = s.split(".dist-info/", 1)[1] if ".dist-info/" in s else s
        rel = rel[len("licenses/"):] if rel.startswith("licenses/") else rel
        out = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copyfile(src, out)
        written.append(rel)
    for t in STANDARD_TEXTS.get(n, []):
        shutil.copyfile(os.path.join(TEXTS, t), os.path.join(dest, t))
        written.append(t)
    return written


def copyright_line() -> str:
    with open(os.path.join(ROOT, "NOTICE"), encoding="utf-8") as f:
        line = next((x.strip() for x in f if x.startswith("Copyright")), "")
    if not line:
        raise SystemExit("NOTICE に著作権表示（Copyright で始まる行）がありません")
    return line


def write(dist_dir: str, analysis, product: str) -> list[str]:
    """Returns problems (packages left without any license text)."""
    internal = os.path.join(dist_dir, "_internal")
    lic_root = os.path.join(dist_dir, "licenses")
    shutil.rmtree(lic_root, ignore_errors=True)
    os.makedirs(lic_root)
    shutil.copyfile(os.path.join(ROOT, "LICENSE"), os.path.join(dist_dir, "LICENSE.txt"))
    with open(os.path.join(ROOT, "NOTICE"), encoding="utf-8") as f:
        notice = f.read()
    with open(os.path.join(dist_dir, "NOTICE.txt"), "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(notice)
    owner = copyright_line()
    entries, problems = [], []
    for d in bundled_distributions(analysis):
        n = _norm(d.metadata["Name"])
        folder = f"{d.metadata['Name']}-{d.version}"
        dest = os.path.join(lic_root, folder)
        os.makedirs(dest)
        files = _copy_license_files(d, dest) + _supplement(n, d, dest)
        if not files:
            problems.append(folder)
        lic = _license_name(d) or _first_line(dest, files)
        entries.append((d.metadata["Name"], d.version, lic, folder, SOURCES.get(n, []), COPYRIGHTS.get(n, "")))

    py = os.path.join(lic_root, f"Python-{sys.version.split()[0]}")
    os.makedirs(py)
    shutil.copyfile(os.path.join(sys.base_prefix, "LICENSE.txt"), os.path.join(py, "LICENSE.txt"))
    entries.append(("Python", sys.version.split()[0], "PSF-2.0 (the file also covers OpenSSL, libffi, bzip2 and the other "
                    "libraries of the Windows build)", os.path.basename(py), [], ""))

    qt_dir = os.path.join(internal, "PySide6")
    names = set(os.listdir(qt_dir)) if os.path.isdir(qt_dir) else set()
    av = sorted(x for x in names if re.match(r"(avcodec|avformat|avutil|swresample|swscale)-\d+\.dll$", x, re.I))
    if av:
        ff = os.path.join(lic_root, "FFmpeg")
        os.makedirs(ff)
        shutil.copyfile(os.path.join(TEXTS, "LGPL-2.1.txt"), os.path.join(ff, "LGPL-2.1.txt"))
        entries.append(("FFmpeg (built by The Qt Company for Qt Multimedia)", ", ".join(av),
                        "LGPL-2.1-or-later", "FFmpeg", ["https://ffmpeg.org/releases/ (7.1 series; libavcodec 61.19)",
                                                        QT_SOURCES[2]], FFMPEG_COPYRIGHT))
    if os.path.isdir(os.path.join(internal, "assets", "winpmem")):
        entries.append(("WinPmem (driver read from winpmem_mini_x64_rc2.exe)", "v4.0.rc1", "Apache-2.0",
                        "_internal/assets/winpmem", ["https://github.com/Velocidex/WinPmem"], ""))
    entries.append(("Microsoft Visual C++ Redistributable / Universal C Runtime (VCRUNTIME140*.dll, MSVCP140*.dll, "
                    "ucrtbase.dll, api-ms-win-*.dll)", "", "Microsoft redistributable files (Visual Studio / Windows SDK "
                    "terms)", "", [], ""))
    entries.append(("PyInstaller bootloader", "", "GPL-2.0-or-later with the bootloader exception (no conditions on the "
                    "bundled program)", "", [], ""))

    lines = [f"{product} - third-party software notices",
             owner,
             "",
             f"{product} は Apache License 2.0（LICENSE.txt）で配布しています。同梱している第三者のソフトウェアと、その許諾文の場所は次のとおりです。",
             f"{product} is distributed under the Apache License 2.0 (LICENSE.txt). The third-party software it bundles "
             "is listed below; the license texts are in the licenses folder.",
             "",
             "Software under the LGPL (Qt / PySide6, FFmpeg, libewf, talloc) is used as separate replaceable files "
             "(DLL / .pyd). The complete source code of these components and of The Sleuth Kit is available at the "
             "addresses given for each entry.",
             ""]
    for name, ver, lic, folder, srcs, owner_line in entries:
        lines.append(f"* {name} {ver}".rstrip())
        lines.append(f"    License: {lic}")
        if owner_line:
            lines.append(f"    Copyright: {owner_line}")
        if folder:
            lines.append(f"    Texts:   {folder if folder.startswith('_internal') else 'licenses/' + folder}")
        for s in srcs:
            lines.append(f"    Source:  {s}")
        lines.append("")
    with open(os.path.join(dist_dir, "THIRD_PARTY_NOTICES.txt"), "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write("\n".join(lines))
    return problems
