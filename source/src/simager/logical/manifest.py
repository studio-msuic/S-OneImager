"""manifest.json / manifest.csv for logical acquisition.

JSON keeps every string losslessly: names that are not valid UTF-16 (unpaired
surrogates, possible on NTFS) are written as JSON \\uXXXX escapes.  The CSV is
UTF-8 with BOM like the other CSV files of S-Imager; characters that cannot be
encoded appear as \\uXXXX there, and the JSON remains the complete record.
"""
from __future__ import annotations

import csv
import io
import json

from ..acqlog import csvsafe
from ..i18n import tr
from ..winapi.fileinfo import long_path as L

CSV_COLUMNS = [
    ("original_path", tr("元の絶対パス")), ("stored_path", tr("格納名(AFF4 メンバー)")), ("type", tr("種別")),
    ("size", tr("サイズ")), ("sha256", "SHA-256"), ("md5", "MD5"), ("sha1", "SHA-1"),
    ("created", tr("作成日時(UTC)")), ("modified", tr("更新日時(UTC)")), ("accessed", tr("アクセス日時(UTC)")),
    ("changed", tr("変更日時 ChangeTime(UTC)")),
    ("read_via", tr("読み取り経路")), ("read_note", tr("読み取り経路の理由・注記")), ("mft_record", tr("MFT レコード")),
    ("disk_created", tr("取得開始時のディスク上の作成日時(UTC)")), ("disk_modified", tr("取得開始時のディスク上の更新日時(UTC)")),
    ("disk_accessed", tr("取得開始時のディスク上のアクセス日時(UTC)")),
    ("disk_changed", tr("取得開始時のディスク上の変更日時 ChangeTime(UTC)")),
    ("fn_created", tr("$FILE_NAME 作成日時(UTC)")), ("fn_modified", tr("$FILE_NAME 更新日時(UTC)")),
    ("fn_accessed", tr("$FILE_NAME アクセス日時(UTC)")), ("fn_changed", tr("$FILE_NAME 変更日時 ChangeTime(UTC)")),
    ("disk_note", tr("取得開始時の記録の注記")),
    ("owner", tr("所有者")), ("owner_sid", tr("所有者SID")),
    ("sddl", "ACL(SDDL)"), ("ads", "ADS"), ("attributes", tr("属性")), ("reparse", tr("リパースポイント")),
    ("file_id", tr("ファイルID")), ("links", tr("リンク数")), ("status", tr("状態")), ("error", tr("エラー")),
    ("unavailable", tr("取得できなかった情報")), ("acquisition_method", tr("取得方法")), ("acquired_at", tr("取得日時")),
    ("source_index", tr("取得元番号")),
]

READ_VIA = {"raw": tr("セクタ直接読み"), "windows": tr("Windows 経由")}
STATUS_JA = {"OK": tr("取得済み"), "CHANGED_DURING_READ": tr("取得済み（取得中に変更あり）"), "FAILED": tr("取得失敗"),
             "NOT_READ": tr("内容は取得せず（理由はエラー欄）"), "METADATA_ONLY": tr("メタデータのみ（フォルダ）")}


def has_surrogate(s: str | None) -> bool:
    return bool(s) and any(0xD800 <= ord(c) <= 0xDFFF for c in s)


def dumps(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8", "backslashreplace")


def _cell(rec: dict, key: str) -> str:
    v = rec.get(key)
    if key in ("sha256", "md5", "sha1"):
        return (rec.get("hashes") or {}).get(key, "")
    if key == "ads":
        return "; ".join(f"{a['name']}({a['size']})" for a in v or [])
    if key == "attributes":
        return f"0x{v:08X} " + "|".join(rec.get("attribute_names") or []) if v is not None else ""
    if key == "reparse":
        return json.dumps(v, ensure_ascii=False) if v else ""
    if key == "unavailable":
        return "; ".join(f"{a}: {b}" for a, b in (v or {}).items())
    if key == "status":
        return STATUS_JA.get(v, v or "")
    if key == "read_via":
        return READ_VIA.get(v, v or "")
    return "" if v is None else str(v)


def write(entries: list[dict], json_path: str, csv_path: str, header: dict) -> None:
    data = dict(header, entries=entries)
    with open(L(json_path), "xb") as f:
        f.write(dumps(data))
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow([lab for _k, lab in CSV_COLUMNS])
    for rec in entries:
        w.writerow(csvsafe.row(_cell(rec, key) for key, _l in CSV_COLUMNS))
    with open(L(csv_path), "xb") as f:
        f.write(buf.getvalue().encode("utf-8-sig", "backslashreplace"))
