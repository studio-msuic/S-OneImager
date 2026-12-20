"""再開時の媒体同一性・整合性確認。

* build_identity   : 取得元の識別情報（DiskFingerprint の主要項目 + MBR シグネチャ/GPT ディスク GUID）
* refresh_media_fingerprints : マップ保存時に FINISHED チャンク最大 3 件（先頭・中間・末尾）の sha256 を記録
* check_resume     : 識別情報・保存先ファイル・取得元の再読込 sha256 を照合し、
                     保存先の FINISHED チャンクを再読込して改変/破損したものを UNTRIED に戻す
取得元は読み取りだけ。不良領域は再読込しない（FINISHED だったチャンクだけを読む）。
"""
from __future__ import annotations

import hashlib
import os
import random
from dataclasses import dataclass, field

from ..i18n import tr
from ..winapi import kernel as k
from ..winapi.fileinfo import long_path as L
from . import rescue_map as rm
from .store import path_file_id

IDENTITY_KEYS = ("kind", "model", "vendor", "serial", "unique_id_digest", "size", "logical_sector_size",
                 "physical_sector_size", "partition_style", "disk_id", "sector_size", "images")
OPTIONAL_KEYS = ("mbr_signature", "gpt_disk_id")
LAYOUT_KEYS = ("partition_style", "disk_id", "mbr_signature", "gpt_disk_id")
SOURCE_CHUNK_MAX = 1 << 20
SOURCE_CHUNK_COUNT = 3
SAMPLE_COUNT = 64


@dataclass
class ResumeCheck:
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    reset: list[tuple[int, int]] = field(default_factory=list)
    source_checked: int = 0
    store_checked: int = 0

    @property
    def ok(self) -> bool:
        return not self.reasons


def build_identity(source_spec: dict, source=None) -> dict:
    kind = source_spec.get("kind")
    if kind == "disk":
        fp = source_spec["fingerprint"]
        d = {"kind": "disk"}
        for key in ("model", "vendor", "serial", "unique_id_digest", "logical_sector_size",
                    "physical_sector_size", "partition_style", "disk_id"):
            d[key] = fp.get(key)
        d["size"] = fp.get("size") or (source.size if source else None)
        if source is not None and getattr(source, "handles", None):
            try:
                from ..winapi import storage
                lay = storage.drive_layout(source.handles[0])
                if lay.get("mbr_signature"):
                    d["mbr_signature"] = lay["mbr_signature"]
                if lay.get("gpt_disk_id"):
                    d["gpt_disk_id"] = lay["gpt_disk_id"]
            except OSError:
                pass
        return d
    paths = source_spec.get("image_paths", [])
    images = []
    for p in paths:
        try:
            st = os.stat(L(p))
            images.append({"name": os.path.basename(p), "size": st.st_size, "mtime_ns": st.st_mtime_ns})
        except OSError:
            images.append({"name": os.path.basename(p), "size": None, "mtime_ns": None})
    return {"kind": "image", "size": source.size if source else None,
            "sector_size": source.sector_size if source else None, "images": images}


def diff_identity(saved: dict, current: dict) -> tuple[list[str], list[str]]:
    from ..device.identity import layout_lost
    reasons, warnings = [], []
    lost = saved.get("kind") == "disk" and layout_lost(saved, current)
    if lost:
        warnings.append(tr("パーティション表を読めないため（先頭セクタの劣化など）、パーティション形式・ディスク ID の照合を省き、"
                           "シリアル番号・固有識別情報と取得元の確認チャンクで同じ媒体か確かめます"))
    for key in IDENTITY_KEYS + OPTIONAL_KEYS:
        a, b = saved.get(key), current.get(key)
        if a == b:
            continue
        msg = tr("識別情報が一致しません（{key}）: 保存時={saved!r} / 現在={cur!r}", key=key, saved=a, cur=b)
        if (key in OPTIONAL_KEYS and (a is None or b is None)) or (lost and key in LAYOUT_KEYS):
            warnings.append(msg)
        else:
            reasons.append(msg)
    return reasons, warnings


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pick_chunks(fps: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    if not fps:
        return []
    idx = sorted({0, len(fps) // 2, len(fps) - 1})
    return [fps[i] for i in idx][:SOURCE_CHUNK_COUNT]


def refresh_media_fingerprints(rmap: rm.RescueMap, store) -> None:
    """保存時に呼ぶ: 先頭・中間・末尾の FINISHED チャンク（各 1 MiB まで）を保存先から読んで sha256 を記録する。"""
    chosen = pick_chunks(rmap.sorted_fingerprints())
    old = rmap.media.get("fingerprints", [])
    out = []
    for start, length, sha in chosen:
        n = min(length, SOURCE_CHUNK_MAX)
        if n == length:
            out.append([start, n, sha])
            continue
        prev = next((o for o in old if o[0] == start and o[1] == n), None)
        if prev:
            out.append(prev)
            continue
        data = store.read_at(start, n)
        if len(data) == n:
            out.append([start, n, _sha(data)])
    if out != old:
        rmap.media["fingerprints"] = out


def _read_source(source, offset: int, length: int) -> bytes | None:
    from ..engine.reader import _Slot
    buf = k.AlignedBuffer(max(length, 4096))
    slot = _Slot()
    try:
        err = source.read_sync(offset, buf.addr, length, slot)
        if err:
            return None
        return bytes(buf.view(length))
    finally:
        k.close(slot.event)
        buf.free()


def check_resume(rmap: rm.RescueMap, current_identity: dict, source, store, mode: str = "sample",
                 rng: random.Random | None = None, expected_store_path: str | None = None) -> ResumeCheck:
    """再開可否を調べる。reasons が空でなければ再開してはならない。

    mode: "full" は保存先の FINISHED チャンクを全件、"sample" は最大 64 件を保存先から再読込して照合する。
    """
    res = ResumeCheck()
    h = rmap.header
    saved = dict(h.get("media", {}))
    reasons, warnings = diff_identity(saved, current_identity)
    res.reasons += reasons
    res.warnings += warnings
    if h.get("size") != source.size:
        res.reasons.append(tr("媒体容量が保存時と異なります: {saved} != {cur}", saved=h.get('size'), cur=source.size))
    ss = h.get("logical_sector_size")
    if ss and ss != source.sector_size:
        res.reasons.append(tr("論理セクタサイズが保存時と異なります: {saved} != {cur}", saved=ss, cur=source.sector_size))

    path = expected_store_path or h.get("image_path")
    fid = path_file_id(path) if path else None
    if fid is None:
        res.reasons.append(tr("保存先の一時 RAW が見つかりません: {path}", path=path))
    else:
        want = h.get("image_file_id") or {}
        for key in ("ino", "dev", "size"):
            if want.get(key) != fid.get(key):
                res.reasons.append(tr("保存先の一時 RAW のファイル識別情報が変わっています（{key}）: "
                                      "保存時={saved} / 現在={cur}", key=key, saved=want.get(key), cur=fid.get(key)))
        if fid["size"] != h.get("size"):
            res.reasons.append(tr("保存先の一時 RAW のサイズが媒体容量と異なります: {a} != {b}", a=fid['size'], b=h.get('size')))
    if res.reasons:
        return res

    from ..device.identity import layout_lost
    lost = saved.get("kind") == "disk" and layout_lost(saved, current_identity)
    tried = matched = 0
    for start, length, sha in saved.get("fingerprints", []):
        if length > SOURCE_CHUNK_MAX or rmap.state_at(start) != rm.FINISHED:
            continue
        data = _read_source(source, start, length)
        res.source_checked += 1
        tried += 1
        matched += data is not None and _sha(data) == sha
        if data is None:
            res.warnings.append(tr("取得元の確認用チャンクを再読込できませんでした: offset={off} length={length}",
                                   off=start, length=length))
        elif _sha(data) != sha:
            res.reasons.append(tr("取得元の内容が保存時と異なります（offset={off} length={length}）。"
                                  "別の媒体、または内容が変化した媒体の可能性があります", off=start, length=length))
    if lost and tried and not matched:
        res.reasons.append(tr("パーティション表を読めず、取得元の確認チャンクも読めないため、同じ媒体であることを確かめられません"))
    if res.reasons:
        return res

    fps = rmap.sorted_fingerprints()
    if mode == "sample" and len(fps) > SAMPLE_COUNT:
        fps = (rng or random.Random()).sample(fps, SAMPLE_COUNT)
    for start, length, sha in fps:
        res.store_checked += 1
        data = store.read_at(start, length)
        if len(data) != length or _sha(data) != sha:
            res.reset.append((start, length))
    for start, length in res.reset:
        rmap.set_range(start, start + length, rm.UNTRIED, pass_name="resume-check")
    if res.reset:
        res.warnings.append(tr("保存先の取得済みチャンク {n} 件が記録と一致しないため、未試行に戻しました", n=len(res.reset)))
        rmap.commit(force_snapshot=True)
    return res
