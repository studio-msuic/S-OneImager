"""Files whose data lies in ranges a rescue did not read, found with The Sleuth Kit on the zero-filled image.

Only allocated names are listed (a deleted entry may point to clusters reused since). A file whose own metadata
record was not read cannot be found at all, so unread parts of the NTFS $MFT are also given as a record count.
"""
from __future__ import annotations

import bisect
import csv
import io
import os
import struct

import pytsk3

from ..device import rawfs
from ..i18n import tr

SKIP_NAMES = {"$OrphanFiles"}
RUN_SKIP = pytsk3.TSK_FS_ATTR_RUN_FLAG_SPARSE | pytsk3.TSK_FS_ATTR_RUN_FLAG_FILLER
NTFS_ATTR_NAMES = {0x20: "$ATTRIBUTE_LIST", 0x90: "$INDEX_ROOT", 0xA0: "$INDEX_ALLOCATION", 0xB0: "$BITMAP",
                   0xC0: "$REPARSE_POINT", 0x100: "$LOGGED_UTILITY_STREAM"}
DATA_TYPES = (pytsk3.TSK_FS_ATTR_TYPE_DEFAULT, pytsk3.TSK_FS_ATTR_TYPE_NTFS_DATA)


class _Ranges:
    def __init__(self, ranges):
        self.r = sorted((b["offset"], b["offset"] + b["length"], b["state"]) for b in ranges)
        self.starts = [s for s, _, _ in self.r]

    def hits(self, a: int, b: int) -> list[tuple[int, int, str]]:
        i = max(0, bisect.bisect_right(self.starts, a) - 1)
        out = []
        while i < len(self.r) and self.r[i][0] < b:
            s, e, st = self.r[i]
            lo, hi = max(a, s), min(b, e)
            if lo < hi:
                out.append((lo, hi, st))
            i += 1
        return out

    def inside(self, a: int, b: int) -> int:
        return sum(hi - lo for lo, hi, _ in self.hits(a, b))


def _merged_len(spans: list[tuple[int, int]]) -> int:
    total, end = 0, -1
    for s, e in sorted(spans):
        if e <= end:
            continue
        total += e - max(s, end)
        end = e
    return total


def _name(raw) -> str:
    return raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw or "")


def _stream(ai) -> str:
    name = _name(ai.name)
    if ai.type in DATA_TYPES:
        return "" if name in ("", "$Data") else ":" + name
    return NTFS_ATTR_NAMES.get(int(ai.type), f"type 0x{int(ai.type):x}")


def _mft_record_size(reader, off: int) -> int:
    boot = reader.read(off, 512)
    if len(boot) < 0x41:
        return 1024
    bps, spc, cpr = struct.unpack_from("<H", boot, 0x0B)[0], boot[0x0D], struct.unpack_from("b", boot, 0x40)[0]
    return cpr * bps * spc if cpr > 0 else 1 << -cpr if cpr < 0 else 1024


def _scan_fs(rfs, part: dict, rng: _Ranges, cancelled, progress, files: list) -> dict:
    fs, off = rfs._fs, part["offset"]
    bs = fs.info.block_size
    root = fs.info.root_inum
    stack, seen, counted = [(root, "")], {root}, set()
    spans, scanned, dir_errors, mft_hit = [], 0, 0, 0
    while stack:
        inode, path = stack.pop()
        try:
            entries = fs.open_dir(inode=inode)
        except (IOError, OSError, RuntimeError):
            dir_errors += 1
            continue
        for f in entries:
            if cancelled():
                return {"status": "cancelled", "scanned": scanned, "dir_errors": dir_errors, "spans": spans,
                        "mft_hit": mft_hit}
            info = f.info
            if info.name is None or info.name.name is None or info.meta is None:
                continue
            nm = _name(info.name.name)
            if nm in (".", "..") or nm in SKIP_NAMES or info.name.flags & pytsk3.TSK_FS_NAME_FLAG_UNALLOC:
                continue
            meta = info.meta
            p = path + "/" + nm
            scanned += 1
            if progress and scanned % 5000 == 0:
                progress(scanned)
            is_dir = meta.type in (pytsk3.TSK_FS_META_TYPE_DIR, pytsk3.TSK_FS_META_TYPE_VIRT_DIR)
            try:
                attrs = list(f)
            except (IOError, OSError, RuntimeError):
                attrs = []
            for attr in attrs:
                ai = attr.info
                if not ai.flags & pytsk3.TSK_FS_ATTR_NONRES:
                    continue
                hits, size = [], int(ai.size or 0)
                for run in attr:
                    if run.flags & RUN_SKIP or not run.len:
                        continue
                    a = off + run.addr * bs
                    used = min(run.len * bs, size - run.offset * bs)
                    if used > 0:
                        hits += rng.hits(a, a + used)
                if not hits:
                    continue
                n = sum(hi - lo for lo, hi, _ in hits)
                files.append({"partition": part["number"], "fs": rfs.fs_type, "path": p, "stream": _stream(ai),
                              "kind": "dir" if is_dir else "file", "size": int(meta.size or 0), "affected": n,
                              "first_offset": min(lo for lo, _, _ in hits),
                              "states": sorted({st for _, _, st in hits}), "inode": int(meta.addr)})
                key = (int(meta.addr), int(ai.type), int(ai.id))
                if key not in counted:
                    counted.add(key)
                    spans += [(lo, hi) for lo, hi, _ in hits]
                    if rfs.fs_type == "NTFS" and p == "/$MFT" and ai.type == pytsk3.TSK_FS_ATTR_TYPE_NTFS_DATA:
                        mft_hit += n
            if is_dir and meta.addr not in seen:
                seen.add(meta.addr)
                stack.append((meta.addr, p))
    return {"status": "ok", "scanned": scanned, "dir_errors": dir_errors, "spans": spans, "mft_hit": mft_hit}


def volume_ranges(rng: _Ranges, part_offset: int, length: int, md) -> tuple[list[dict], int]:
    """Unread ranges of a BitLocker partition in decrypted-volume positions, and the bytes of the BitLocker header
    among them.  The volume's first sectors are read from where BitLocker moved them (header_offset); the header
    itself at the start holds no file data."""
    from ..device.image_view import META_BYTES
    head = md.header_sectors * (md.sector_size or 512)
    managed = [(0, head)] + [(b, b + META_BYTES) for b in md.block_offsets if b]
    moved = (md.header_offset, md.header_offset + head)
    out, header_unread = [], 0
    for lo, hi, st in rng.hits(part_offset, part_offset + length):
        a, b = lo - part_offset, hi - part_offset
        for ma, mb in managed:
            header_unread += max(0, min(b, mb) - max(a, ma))
        ra, rb = max(a, moved[0]), min(b, moved[1])
        if ra < rb:
            out.append({"offset": ra - moved[0], "length": rb - ra, "state": st})
        for x, y in _minus((a, b), managed + [moved]):
            out.append({"offset": x, "length": y - x, "state": st})
    return out, header_unread


def _minus(span: tuple[int, int], cuts: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out, pos = [], span[0]
    for ca, cb in sorted(cuts):
        if cb <= pos or ca >= span[1]:
            continue
        if ca > pos:
            out.append((pos, ca))
        pos = max(pos, cb)
    if pos < span[1]:
        out.append((pos, span[1]))
    return out


def image_offset(v: int, part_offset: int, md) -> int:
    head = md.header_sectors * (md.sector_size or 512)
    return part_offset + (md.header_offset + v if v < head else v)


def _scan_bitlocker(reader, part: dict, pr: dict, rng: _Ranges, keys, cancelled, progress, files: list) -> str:
    from ..device import image_view as iv
    if keys is None:
        pr.update(status="bitlocker", message=tr("BitLocker で暗号化されています（鍵の指定なし）"))
        return "bitlocker"
    res, key = iv.open_with_keys(lambda o, n: reader.read(part["offset"] + o, n), keys)
    if key is None:
        pr.update(status="bitlocker", message=res["message"])
        return "bitlocker"
    md = key["md"]
    blr = iv.BitLockerReader(reader, part["offset"], part["length"], md, key["method"], key["fvek"])
    try:
        vr, header_unread = volume_ranges(rng, part["offset"], part["length"], md)
        try:
            rfs = rawfs.RawFs(blr, 0)
        except rawfs.RawFsError as e:
            pr.update(status="unsupported", message=str(e), bitlocker=iv.SOURCE_JA.get(key["source"], key["source"]))
            return "unsupported"
        before = len(files)
        res = _scan_fs(rfs, {"offset": 0, "number": part["number"]}, _Ranges(vr), cancelled, progress, files)
        for f in files[before:]:
            f["first_offset"] = image_offset(f["first_offset"], part["offset"], md)
        pr.update(fs=rfs.fs_type, status=res["status"], scanned=res["scanned"], dir_errors=res["dir_errors"],
                  in_files=_merged_len(res["spans"]), files=len(files) - before,
                  bitlocker=iv.SOURCE_JA.get(key["source"], key["source"]), header_unread=header_unread)
        if res["mft_hit"]:
            pr["mft_records_unread"] = -(-res["mft_hit"] // _mft_record_size(blr, 0))
        return res["status"]
    finally:
        blr.close()


def keys_from(near: list[str], files: list[str] = (), texts: list[str] = ()):
    """(KeySet, names of the key files used): .fvek / .BEK / recovery key files next to ``near`` paths (S-Imager
    saves them there when it acquires) and those given; ``texts`` are recovery passwords or passwords."""
    from ..device import image_view as iv
    keys = iv.KeySet()
    seen = set()
    for p in [f for n in near for f in iv.key_files_near(n)] + list(files):
        k = os.path.normcase(os.path.abspath(p))
        if k not in seen:
            seen.add(k)
            keys.add_file(p)
    for t in texts:
        keys.add_text(t)
    return keys, list(keys.sources)


def find_affected(image_path: str, sector_size: int, bad_ranges: list[dict], cancelled=lambda: False,
                  progress=None, keys=None, reader=None) -> dict:
    """``keys`` (image_view.KeySet) opens BitLocker partitions; ``reader`` reads an image that is not a plain RAW."""
    rng = _Ranges(bad_ranges)
    total = sum(e - s for s, e, _ in rng.r)
    reader = reader or rawfs.ImageReader(image_path, sector_size)
    try:
        parts = rawfs.partitions_from_tsk(reader) or [{"offset": 0, "length": reader.size, "number": None,
                                                       "type_name": ""}]
        files, out_parts, in_parts = [], [], 0
        for part in sorted(parts, key=lambda p: p["offset"]):
            unread = rng.inside(part["offset"], part["offset"] + part["length"])
            in_parts += unread
            pr = {"number": part["number"], "offset": part["offset"], "length": part["length"],
                  "type_name": part.get("type_name", ""), "unread": unread, "fs": "", "status": "skipped"}
            out_parts.append(pr)
            if not unread:
                continue
            head = reader.read(part["offset"], rawfs.HEAD_BYTES)
            pr["fs"] = rawfs.detect_fs(head)
            if pr["fs"] == "BitLocker":
                if _scan_bitlocker(reader, part, pr, rng, keys, cancelled, progress, files) == "cancelled":
                    break
                continue
            try:
                rfs = rawfs.RawFs(reader, part["offset"])
            except rawfs.RawFsError as e:
                pr.update(status="unsupported", message=str(e))
                continue
            pr["fs"] = rfs.fs_type
            res = _scan_fs(rfs, part, rng, cancelled, progress, files)
            pr.update(status=res["status"], scanned=res["scanned"], dir_errors=res["dir_errors"],
                      in_files=_merged_len(res["spans"]), files=sum(1 for f in files if f["partition"] == part["number"]))
            if res["mft_hit"]:
                pr["mft_records_unread"] = -(-res["mft_hit"] // _mft_record_size(reader, part["offset"]))
            if res["status"] == "cancelled":
                break
    finally:
        reader.close()
    files.sort(key=lambda f: (f["partition"] or 0, f["first_offset"]))
    return {"unread_total": total, "outside_partitions": total - in_parts, "partitions": out_parts, "files": files}


def to_csv(files: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([tr("パーティション"), tr("ファイルシステム"), tr("パス"), tr("ストリーム"), tr("種類"), tr("ファイルサイズ"),
                tr("影響バイト数"), tr("最初の位置（イメージ内のバイト位置）"), tr("状態"), "inode"])
    from ..acqlog import csvsafe
    for f in files:
        w.writerow(csvsafe.row([f["partition"] if f["partition"] is not None else "", f["fs"], f["path"], f["stream"],
                                tr("フォルダ") if f["kind"] == "dir" else tr("ファイル"), f["size"], f["affected"],
                                f["first_offset"], " ".join(f["states"]), f["inode"]]))
    return buf.getvalue()


def summary_lines(a: dict, human) -> list[str]:
    out = [tr("  読めていない範囲の合計 : {size}", size=human(a["unread_total"]))]
    if a.get("outside_partitions"):
        out.append(tr("  パーティションの外     : {size}", size=human(a["outside_partitions"])))
    for p in a["partitions"]:
        if not p["unread"]:
            continue
        head = tr("  パーティション {n}（{fs}、位置 {off:,}）: 読めていない {size}",
                  n=p["number"] if p["number"] is not None else "-", fs=p["fs"] or tr("不明"), off=p["offset"],
                  size=human(p["unread"]))
        out.append(head)
        st = p["status"]
        if st == "bitlocker":
            out.append(tr("    BitLocker で暗号化されているため、ファイルを特定できません"))
            if p.get("message"):
                out.append("    " + p["message"])
        elif st == "unsupported":
            out.append(tr("    ファイルシステムを認識できないため、ファイルを特定できません"))
        else:
            if p.get("bitlocker"):
                out.append(tr("    BitLocker を {source}で復号して調べました", source=p["bitlocker"]))
                if p.get("header_unread"):
                    out.append(tr("    うち {size} は BitLocker の管理領域（ヘッダー・メタデータ）で、ファイルのデータではありません",
                                  size=human(p["header_unread"])))
            out.append(tr("    ファイル・フォルダ {files:,} 件に当たる（{in_files}）／どのファイルにも当たらない {free}"
                          "（空き領域、または記録を読めなかったファイル）",
                          files=p.get("files", 0), in_files=human(p.get("in_files", 0)),
                          free=human(max(0, p["unread"] - p.get("header_unread", 0) - p.get("in_files", 0)))))
            if p.get("mft_records_unread"):
                out.append(tr("    $MFT のうち約 {n:,} 件分のファイル記録が読めていません。その記録のファイルは一覧に出ません",
                              n=p["mft_records_unread"]))
            if p.get("dir_errors"):
                out.append(tr("    開けなかったフォルダ {n:,} 件（その中のファイルは一覧に出ません）", n=p["dir_errors"]))
            if st == "cancelled":
                out.append(tr("    中止したため、途中までの結果です"))
    return out


ENCODED_FORMATS = (".e01", ".ex01", ".aff4", ".vhd", ".vhdx")


def needs_key(a: dict | None) -> bool:
    return any(p.get("status") == "bitlocker" for p in (a or {}).get("partitions", []))


def recheck(result: dict, log_json: str, key_files=(), texts=(), cancelled=lambda: False, progress=None) -> dict:
    """Looks again with BitLocker keys found after the rescue.  The rescue's own logs are not changed; the list goes
    to a new CSV next to them (``<name>.affected_files_recheck.csv``, ``_2`` ...), only in the folder where the
    rescue wrote that log and only when that folder is still confirmed off the source disk."""
    from ..device import image_view as iv
    from ..safety import checks
    from ..winapi.fileinfo import long_path
    image = next((f for f in result.get("output_files") or [] if os.path.isfile(long_path(f))), None)
    if image is None:
        raise FileNotFoundError(tr("救出したイメージが見つかりません: {files}",
                                   files=", ".join(result.get("output_files") or []) or "-"))
    keys, names = keys_from([image, log_json], key_files, texts)
    ss = int(result.get("sector_size") or 512)
    if image.lower().endswith(ENCODED_FORMATS):
        reader = iv.InputReader(image, extra=[f for f in result.get("output_files") or [] if f != image])
    else:
        reader = rawfs.ImageReader(long_path(image), ss)
    a = find_affected(image, ss, result.get("bad_ranges") or [], cancelled, progress, keys=keys, reader=reader)
    a["key_files"] = names
    base = log_json[:-len(".log.json")] if log_json.lower().endswith(".log.json") else os.path.splitext(log_json)[0]
    if a["files"]:
        folder = os.path.dirname(log_json)
        spec = dict(result.get("spec") or {}, log_dir=folder)
        if not (result.get("spec") and os.path.isfile(long_path(log_json)) and checks.safe_to_write_logs(spec)):
            a["csv_withheld"] = folder
            return a
        path, n = base + ".affected_files_recheck.csv", 1
        while os.path.exists(long_path(path)):
            n += 1
            path = f"{base}.affected_files_recheck_{n}.csv"
        with open(long_path(path), "x", encoding="utf-8-sig", newline="") as f:
            f.write(to_csv(a["files"]))
        a["csv"] = path
    return a
