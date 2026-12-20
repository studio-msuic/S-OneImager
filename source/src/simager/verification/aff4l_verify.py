"""Verification of an AFF4-L container against the acquisition manifest.

1. S-Imager reader  : Python's zipfile (checks every member's CRC-32) + own turtle parser
2. pyaff4 (independent): the AFF4-L reference implementation parses information.turtle
   with rdflib and reads every aff4:FileImage through its own ZIP/ImageStream code.

Both compare file count, original path, size and every hash with the manifest.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import zipfile
from contextlib import ExitStack

from ..engine.formats.aff4l import Aff4LReader
from ..i18n import tr
from ..winapi import fileinfo as fi
from ..winapi.fileinfo import long_path as L
from .aff4_verify import _import_pyaff4

HASHES = {"md5": hashlib.md5, "sha1": hashlib.sha1, "sha256": hashlib.sha256}
STORED = ("OK", "CHANGED_DURING_READ")


def _key(path: str) -> str:
    # names with unpaired surrogates are stored with U+FFFD in information.turtle
    return path.encode("utf-8", "replace").decode("utf-8")


def is_logical(path: str) -> bool:
    """True for an AFF4-L container (aff4:FileImage records), False for a physical AFF4 image."""
    try:
        with zipfile.ZipFile(L(path)) as z, z.open("information.turtle") as f:
            tail = b""
            while True:
                b = f.read(1 << 20)
                if not b:
                    return False
                if b"aff4:FileImage" in tail + b:
                    return True
                tail = b[-32:]
    except (OSError, KeyError, zipfile.BadZipFile):
        return False


def manifest_path(path: str) -> str:
    base = path[:-5] if path.lower().endswith(".aff4") else path
    return base + ".manifest.json"


def reference_entries(path: str) -> tuple[list[dict], str]:
    """Expected files: the manifest next to the container, else the hashes stored in the container."""
    mp = manifest_path(path)
    if os.path.isfile(L(mp)):
        with open(L(mp), encoding="utf-8") as f:
            return json.load(f)["entries"], mp
    r = Aff4LReader(path)
    try:
        return [{"type": "file", "status": "OK", "original_path": rec["original_path"], "size": rec["size"],
                 "hashes": rec["hashes"]} for rec in r.images.values()], ""
    finally:
        r.close()


def entry_hash_names(entries: list[dict]) -> tuple[str, ...]:
    found = {n for e in entries for n in (e.get("hashes") or {})}
    return tuple(n for n in HASHES if n in found) or ("md5", "sha256")


def container_hashes(path: str, algs, progress=None, cancel=None) -> dict | None:
    hs = {a: HASHES[a]() for a in algs}
    done = 0
    with open(L(path), "rb", buffering=0) as f:
        while True:
            if cancel is not None and cancel.is_set():
                return None
            b = f.read(4 << 20)
            if not b:
                break
            for h in hs.values():
                h.update(b)
            done += len(b)
            if progress:
                progress(done)
    return {a: h.hexdigest() for a, h in hs.items()}


def expected_entries(entries: list[dict]) -> dict[str, dict]:
    return {_key(e["original_path"]): e for e in entries if e["type"] in ("file", "ads") and e["status"] in STORED}


def _compare(label: str, found: dict[str, tuple[int, dict]], expected: dict[str, dict]) -> dict:
    problems = []
    missing = [p for p in expected if p not in found]
    extra = [p for p in found if p not in expected]
    for p, (size, hs) in found.items():
        e = expected.get(p)
        if not e:
            continue
        if size != e["size"]:
            problems.append(tr("サイズ不一致: {p}: {size} != {exp}", p=p, size=size, exp=e['size']))
        for n, v in hs.items():
            if e["hashes"].get(n) != v:
                problems.append(tr("{algo} 不一致: {p}", algo=n.upper(), p=p))
    problems += [tr("コンテナにありません: {p}", p=p) for p in missing[:50]]
    problems += [tr("manifest にない項目: {p}", p=p) for p in extra[:50]]
    ok = not problems and not missing and not extra
    return {"reader": label, "status": "PASS" if ok else "FAIL", "files_expected": len(expected),
            "files_found": len(found), "missing": len(missing), "extra": len(extra), "problems": problems[:200]}


def verify_own(path: str, entries: list[dict], hash_names, progress=None, cancel=None) -> dict:
    t0 = time.perf_counter()
    expected = expected_entries(entries)
    r = Aff4LReader(path)
    found, done = {}, 0
    try:
        for p, rec in r.images.items():
            if cancel is not None and cancel.is_set():
                return {"reader": tr("S-Imager 内蔵リーダー（zipfile）"), "status": "INCOMPLETE"}
            hs = {n: HASHES[n]() for n in hash_names}
            size = 0
            for b in r.iter_content(rec):
                size += len(b)
                for x in hs.values():
                    x.update(b)
            found[p] = (size, {n: x.hexdigest() for n, x in hs.items()})
            stored = rec.get("hashes") or {}
            if any(stored.get(n) and stored[n] != found[p][1][n] for n in hs):
                found[p] = (size, {**found[p][1], "_turtle": "mismatch"})
            done += size
            if progress:
                progress(done)
    finally:
        r.close()
    out = _compare(tr("S-Imager 内蔵リーダー（Python zipfile・CRC 検査込み）"), found, expected)
    out["elapsed"] = round(time.perf_counter() - t0, 2)
    return out


def _open_logical_once(path: str):
    """Open a version-1.1 logical container with pyaff4's own classes but a single turtle parse.

    openURNtoContainer parses information.turtle twice (identifyURN, then NewZipFile).
    Returns None when the fast path does not apply.
    """
    container, data_store, lexicon, rdfvalue, aff4zip = _import_pyaff4()
    try:
        with zipfile.ZipFile(L(path)) as z:
            props = container.parseProperties(z.read("version.txt").decode("utf-8"))
        version = container.Version.create(props)
    except Exception:
        return None
    if not version.is11():
        return None
    urn = rdfvalue.URN.FromFileName(path)
    resolver = data_store.MemoryDataStore(lexicon.standard)
    resolver.Set(lexicon.transient_graph, urn, lexicon.AFF4_FILE_NAME, rdfvalue.XSDString(L(path)))
    resolver.lexicon = lexicon.standard11
    with ExitStack() as stack:
        zip_file = stack.enter_context(aff4zip.ZipFile.NewZipFile(resolver, version, urn))
        backing = stack.enter_context(resolver.AFF4FactoryOpen(zip_file.backing_store_urn))
        vol = zip_file.urn
        lex = lexicon.standard11
        images = list(resolver.QueryPredicateObject(vol, lexicon.AFF4_TYPE, lex.Image))
        if images:
            if list(resolver.QuerySubjectPredicate(vol, images[0], lex.dataStream)):
                return None
        elif list(resolver.QueryPredicateObject(vol, lexicon.AFF4_TYPE, lex.EncryptedStream)):
            return None
        return container.LogicalImageContainer(backing, zip_file, version, vol, resolver, lex)


def verify_pyaff4(path: str, entries: list[dict], hash_names, progress=None, cancel=None) -> dict:
    t0 = time.perf_counter()
    container, _ds, _lex, rdfvalue, _z = _import_pyaff4()
    from importlib.metadata import version as v
    expected = expected_entries(entries)
    found, done = {}, 0
    c = _open_logical_once(path)
    fast = c is not None
    if not fast:
        c = container.Container.openURNtoContainer(rdfvalue.URN.FromFileName(path))
    with c:
        kind = type(c).__name__
        for img in c.images():
            if cancel is not None and cancel.is_set():
                return {"reader": f"pyaff4 {v('pyaff4')}", "status": "INCOMPLETE"}
            name = str(img.name())
            hs = {n: HASHES[n]() for n in hash_names}
            size = 0
            with c.resolver.AFF4FactoryOpen(img.urn) as s:
                total = s.Size()
                while size < total:
                    b = s.Read(min(4 << 20, total - size))
                    if not b:
                        break
                    size += len(b)
                    for x in hs.values():
                        x.update(b)
            found[name] = (size, {n: x.hexdigest() for n, x in hs.items()})
            done += size
            if progress:
                progress(done)
    out = _compare(tr("pyaff4 {ver}（独立実装・{kind}）{note}", ver=v('pyaff4'), kind=kind,
                      note=tr("（turtle 1 回読込）") if fast else ""), found, expected)
    out["elapsed"] = round(time.perf_counter() - t0, 2)
    return out


def verify(path: str, entries: list[dict], hash_names, independent=True, progress=None, cancel=None) -> dict:
    """No process can write, rename or delete the container while it is read."""
    try:
        hold = fi.HoldFiles([path]).open()
    except OSError as e:
        return {"status": "INCOMPLETE", "readers": [], "messages": [
            tr("検証中にイメージが書き換えられないよう固定できないため、検証しませんでした"
               "（他のプログラムが書き込み用に開いている可能性があります）: {e}", e=e)]}
    try:
        results = [verify_own(path, entries, hash_names, progress, cancel)]
        if independent:
            try:
                results.append(verify_pyaff4(path, entries, hash_names, progress, cancel))
            except Exception as e:
                results.append({"reader": "pyaff4", "status": "FAIL", "problems": [tr("pyaff4 で開けません: {e}", e=e)]})
    finally:
        hold.close()
    states = [r["status"] for r in results]
    status = "FAIL" if "FAIL" in states else "INCOMPLETE" if "INCOMPLETE" in states else "PASS"
    return {"status": status, "readers": results}
