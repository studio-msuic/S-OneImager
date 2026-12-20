"""フォルダの中の S-Imager の取得ログ（.log.json）から、記録されたイメージを集めて 1 つずつ検証する。"""
from __future__ import annotations

import csv
import json
import os
import time

from ..acqlog import csvsafe
from ..acqlog.report import VERIFY_JA, jsonable, unique_base
from ..device.bitlocker_plan import range_name, volume_name
from ..engine.reader import SegmentError
from ..i18n import tr
from ..winapi import fileinfo as fi
from . import standalone

IMAGE_EXTS = (".e01", ".aff4", ".dd", ".raw", ".img", ".001", ".mem", ".bin")
SKIP_MODES = ("convert", "restore")
MISSING = "MISSING"
STATUS_TEXT = {MISSING: tr("イメージが見つかりません")}


def _is_image(path: str) -> bool:
    low = path.lower()
    return low.endswith(IMAGE_EXTS) and not low.endswith(".partial")


def _locate(path: str, folders: list[str]) -> str | None:
    if os.path.isfile(fi.long_path(path)):
        return os.path.normpath(path)
    name = os.path.basename(path)
    for d in folders:
        p = os.path.join(d, name)
        if os.path.isfile(fi.long_path(p)):
            return os.path.normpath(p)
    return None


def _strs(v) -> list[str]:
    return [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _size(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def _groups(files: list[str]) -> list[list[str]]:
    """出力ファイルの一覧を、イメージ 1 つずつ（E01 の分割・RAW の .001 以降・AFF4 の分散ボリュームはまとめる）に分ける。"""
    out, seen = [], set()
    present = [f for f in files or [] if os.path.isfile(fi.long_path(f))]
    for f in files or []:
        if not _is_image(f) or os.path.normcase(f) in seen:
            continue
        try:
            _, members = standalone.detect(f, present) if os.path.isfile(fi.long_path(f)) else ("", [f])
        except Exception:
            members = [f]
        members = members or [f]
        seen.update(os.path.normcase(m) for m in members)
        seen.add(os.path.normcase(f))
        out.append(members)
    return out


def _parts(data: dict) -> list[dict]:
    """ログの中の、取得時ハッシュのあるイメージ（ディスク全体・復号済みボリューム・先に取ったメモリ）。"""
    fmt = _dict(_dict(data.get("spec")).get("output")).get("format")
    fmt = fmt if isinstance(fmt, str) else None
    if data.get("mode") == "logical":
        ch = {k: v for k, v in _dict(data.get("container_hashes")).items() if k in standalone.HASH_RE}
        files = [f for f in _strs(data.get("output_files")) if f.lower().endswith(".aff4")]
        return [{"label": tr("論理保全"), "files": files[:1], "hashes": ch, "size": None, "format": "AFF4-L"}] if ch and files else []
    out = []
    mem = _dict(data.get("memory"))
    if _dict(mem.get("acquisition_hashes")):
        out.append({"label": tr("メモリ"), "files": _strs(mem.get("output_files")), "hashes": mem["acquisition_hashes"],
                    "size": _size(mem.get("source_size")) or _size(mem.get("size")), "format": "RAW"})
    vols = [d for d in data.get("volume_parts") or [] if isinstance(d, dict)] if isinstance(data.get("volume_parts"), list) else []
    ranges = [d for d in data.get("range_parts") or [] if isinstance(d, dict)] if isinstance(data.get("range_parts"), list) else []
    vol_files = {os.path.normcase(f) for d in vols + ranges for f in _strs(d.get("output_files"))}
    mem_files = {os.path.normcase(f) for f in _strs(mem.get("output_files"))}
    if _dict(data.get("acquisition_hashes")):
        main = [f for f in _strs(data.get("output_files"))
                if os.path.normcase(f) not in vol_files and os.path.normcase(f) not in mem_files]
        out.append({"label": tr("ディスク全体") if vols else "", "files": main, "hashes": data["acquisition_hashes"],
                    "size": _size(data.get("source_size")), "format": fmt})
    for d in vols:
        if _dict(d.get("acquisition_hashes")):
            n = d.get("number") if isinstance(d.get("number"), int) else None
            out.append({"label": volume_name(str(d.get("volume") or d.get("suffix") or ""), n),
                        "files": _strs(d.get("output_files")), "hashes": d["acquisition_hashes"],
                        "size": _size(d.get("source_size")), "format": fmt})
    for i, d in enumerate(ranges, 1):
        if _dict(d.get("acquisition_hashes")):
            off, ln = d.get("offset", 0), d.get("length", 0)
            n = d.get("number") if isinstance(d.get("number"), int) else i
            out.append({"label": range_name(n, off if isinstance(off, int) else 0, ln if isinstance(ln, int) else 0),
                        "files": _strs(d.get("output_files")), "hashes": d["acquisition_hashes"],
                        "size": _size(d.get("source_size")), "format": fmt})
    return out


def items_from_log(log_path: str, root: str | None = None) -> list[dict]:
    return log_items(log_path, root)[0]


def log_items(log_path: str, root: str | None = None) -> tuple[list[dict], list[str]]:
    """The images recorded in one acquisition log, and why parts of it are not verified."""
    with open(fi.long_path(log_path), encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(tr("S-Imager の取得ログの形ではありません"))
    if data.get("type") == "verify_only" or data.get("mode") in SKIP_MODES or data.get("benchmark"):
        return [], []
    name = os.path.basename(log_path)
    log_dir = os.path.dirname(os.path.abspath(log_path))
    folders = [log_dir, os.path.dirname(log_dir)] + ([root] if root else [])
    items, problems = [], []
    parts = _parts(data)
    if not parts:
        problems.append(tr("{name}: 取得時ハッシュが記録されていないため検証しません（取得結果: {status}）", name=name,
                           status=data.get("status") or "-"))
    for part in parts:
        what = part["label"] or tr("イメージ")
        try:
            hashes = standalone.validate_hashes(part["hashes"])
        except ValueError as e:
            problems.append(tr("{name}: {what} の取得時ハッシュの形式が正しくないため検証しません（{err}）", name=name, what=what, err=e))
            continue
        if not hashes:
            problems.append(tr("{name}: {what} の取得時ハッシュが空のため検証しません", name=name, what=what))
            continue
        groups = _groups(part["files"]) if part["format"] != "AFF4-L" else [part["files"]]
        if not groups:
            problems.append(tr("{name}: {what} のイメージのファイル名が記録されていないため検証しません", name=name, what=what))
        for members in groups:
            found = [_locate(m, folders) for m in members]
            item = {"log": os.path.abspath(log_path), "label": part["label"], "recorded": members[0],
                    "expected": hashes, "expected_size": part["size"] if len(groups) == 1 else None}
            if all(found):
                try:
                    fmt, files = (part["format"], found) if part["format"] == "AFF4-L" else standalone.detect(found[0], found)
                    item.update(format=fmt, files=files, missing=[])
                except (SegmentError, OSError) as e:
                    item.update(format=part["format"] or "", files=[], missing=[str(e)])
                    problems.append(tr("{name}: {err}", name=name, err=e))
            else:
                item.update(format=part["format"] or "", files=[], missing=[m for m, p in zip(members, found) if not p])
            items.append(item)
    return items, problems


def find_items(root: str, cancelled=lambda: False) -> tuple[list[dict], list[str]]:
    """root の下の取得ログをすべて読む。戻り値は（検証する項目, 読めなかったログの説明）。"""
    items, problems, seen = [], [], {}
    for d, dirs, names in os.walk(fi.long_path(root)):
        dirs.sort()
        for name in sorted(names):
            if cancelled():
                return items, problems
            low = name.lower()
            if not low.endswith(".log.json") or "_verify_" in low:
                continue
            path = fi.display_path(os.path.join(d, name))
            try:
                found, why = log_items(path, root)
            except (OSError, ValueError) as e:
                problems.append(tr("{name}: 読めません（{err}）", name=name, err=e))
                continue
            except Exception as e:
                problems.append(tr("{name}: S-Imager の取得ログとして読めないため検証しません（{err}）", name=name,
                                   err=f"{type(e).__name__}: {e}"))
                continue
            problems += why
            for it in found:
                image = os.path.normcase(it["files"][0]) if it["files"] else os.path.normcase(it["log"] + "|" + it["recorded"])
                key = (image, tuple(sorted(it["expected"].items())), it.get("expected_size"))
                if key in seen:
                    problems.append(tr("{name}: {image} は {other} と同じイメージ・同じハッシュ・同じ大きさのため、1 回だけ検証します",
                                       name=name, image=item_name(it), other=os.path.basename(seen[key]["log"])))
                    continue
                other = next((x for (img, _h, _s), x in seen.items() if img == image and it["files"]), None)
                if other is not None:
                    problems.append(tr("{name}: {image} について、{other} と記録されたハッシュまたは大きさが違います。両方の値で検証します",
                                       name=name, image=item_name(it), other=os.path.basename(other["log"])))
                seen[key] = it
                items.append(it)
    return items, problems


def item_name(it: dict) -> str:
    base = os.path.basename(it["files"][0] if it.get("files") else it.get("recorded", ""))
    return tr("{name}（{label}）", name=base, label=it["label"]) if it.get("label") else base


def run_batch_job(spec: dict, emit, cancel) -> dict:
    """spec: items（find_items の結果）・hashes・independent・workers・log_dirs（項目ごと）・summary_dir。"""
    results = []
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    for i, it in enumerate(spec["items"]):
        if cancel.is_set():
            break
        emit({"type": "batch_item", "index": i, "total": len(spec["items"]), "name": item_name(it)})
        if not it.get("files"):
            results.append({"index": i, "status": MISSING, "item": it, "log_files": [], "elapsed": 0})
            emit({"type": "batch_item_result", "index": i, "status": MISSING})
            continue
        sub = {"verify_only": True, "format": it["format"], "files": it["files"], "expected": it["expected"],
               "expected_size": it.get("expected_size"), "reference_source": tr("取得ログ"), "reference_log": it["log"],
               "hashes": spec.get("hashes") or ["md5", "sha256"], "independent": spec.get("independent", True),
               "workers": spec.get("workers"), "log_dir": spec["log_dirs"][i], "keep_log_if_cancelled": False,
               "verify_container_hashes": spec.get("verify_container_hashes", True)}

        def sub_emit(ev, i=i):
            if ev.get("type") == "verify_progress":
                emit(dict(ev, index=i))
        r = standalone.run_verify_job(sub, sub_emit, cancel)
        ver = r.get("verification") or {}
        if cancel.is_set() and ver.get("status") not in ("PASS", "FAIL"):
            break
        results.append({"index": i, "status": ver.get("status"), "item": it, "log_files": r.get("log_files") or [],
                        "elapsed": ver.get("elapsed") or 0,
                        "algorithms": sorted(set(it["expected"]) & set(ver.get("restored_hashes") or it["expected"]))})
        emit({"type": "batch_item_result", "index": i, "status": ver.get("status"), "log_files": r.get("log_files")})
    out = {"started": started, "finished": time.strftime("%Y-%m-%d %H:%M:%S"), "results": results,
           "stopped": cancel.is_set(), "total": len(spec["items"]), "summary_files": [],
           "problems": list(spec.get("problems") or [])}
    if results:
        try:
            out["summary_files"] = write_summary(spec["summary_dir"], out)
        except OSError as e:
            out["summary_error"] = tr("一括検証の一覧を書けません: {err}", err=e)
            emit({"type": "log", "message": out["summary_error"]})
    emit({"type": "batch_result", "result": jsonable(out)})
    return out


def status_text(st: str | None) -> str:
    return STATUS_TEXT.get(st) or VERIFY_JA.get(st, st or "")


def write_summary(folder: str, out: dict) -> list[str]:
    os.makedirs(fi.long_path(folder), exist_ok=True)
    base = unique_base(os.path.join(folder, f"BatchVerify_{time.strftime('%Y%m%d_%H%M%S')}"))
    head = [tr("結果"), tr("イメージ"), tr("取得ログ"), tr("照合したハッシュ"), tr("所要時間（秒）"), tr("検証ログ")]
    rows = []
    for x in out["results"]:
        it = x["item"]
        img = it["files"][0] if it.get("files") else it.get("recorded", "")
        rows.append([status_text(x["status"]), tr("{name}（{label}）", name=img, label=it["label"]) if it.get("label") else img,
                     it["log"],
                     " ".join(a.upper() for a in x.get("algorithms") or []), f"{x.get('elapsed') or 0:.1f}",
                     next((f for f in x.get("log_files") or [] if f.endswith(".log.txt")), "")])
    with open(fi.long_path(base + ".csv"), "x", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(csvsafe.row(r) for r in rows)
    counts = {}
    for x in out["results"]:
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    problems = out.get("problems") or []
    L = [tr("S-Imager 一括検証"), "=" * 72, tr("開始: {v}", v=out["started"]), tr("終了: {v}", v=out["finished"]),
         tr("件数: {n}（{detail}）", n=len(out["results"]),
            detail=tr("、").join(f"{status_text(k)} {v}" for k, v in counts.items())),
         tr("検証しなかった取得ログ・注意: {n} 件", n=len(problems)), ""]
    for r in rows:
        L.append(f"{r[0]}  {r[1]}")
        L.append(tr("    取得ログ: {v}", v=r[2]))
        if r[5]:
            L.append(tr("    検証ログ: {v}", v=r[5]))
    if problems:
        L += ["", tr("[検証しなかった取得ログ・注意]")] + ["  " + p for p in problems]
    with open(fi.long_path(base + ".txt"), "x", encoding="utf-8-sig") as f:
        f.write("\n".join(L) + "\n")
    return [base + ".csv", base + ".txt"]
