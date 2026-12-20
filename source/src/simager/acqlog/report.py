"""Acquisition logs (chapter 19): TXT and JSON, written to the checked log folder.

Never contains key material: the job spec has no field for recovery keys or
passwords, and ``_scrub`` drops any key whose name suggests a secret.
"""
from __future__ import annotations

import json
import os
import time

from .. import i18n
from ..i18n import tr
from ..winapi.fileinfo import long_path as L

SECRET_WORDS = ("password", "recovery", "key", "secret", "passphrase", "fvek")
# key_checks holds only the result of checking the keys (sources tried, sectors compared, the .fvek file name and its
# SHA-256); the key itself never goes in it, and anything secret-named inside it is still dropped
SAFE_KEYS = ("unique_id_digest", "bitlocker_keys", "key_checks", "fvek_file", "fvek_file_sha256")

STATUS_JA = {
    "COMPLETE": tr("取得完了"),
    "COMPLETE_WITH_ERRORS": tr("取得完了（読み取りエラーあり・元媒体の完全取得ではない）"),
    "PARTIAL_PARTS": tr("一部のみ完了（完了していない取得部分あり・「取得部分」参照）"),
    "PENDING": tr("未実施"),
    "NOT_RUN": tr("未実施（前の部分の失敗または中止のため）"),
    "INCOMPLETE": tr("取得未完了（不完全なイメージ）"),
    "CANCELLED": tr("取得中止（不完全なイメージ）"),
    "BLOCKED": tr("安全確認により取得せず"),
    "FAILED": tr("異常終了"),
}
VERIFY_JA = {"PASS": tr("PASS（一致）"), "FAIL": tr("FAIL（不一致または破損）"), "INCOMPLETE": tr("INCOMPLETE（未完了）"),
             "NOT_VERIFIED": tr("NOT_VERIFIED（検証未実施）"), "SKIPPED": tr("SKIPPED（検証を止めた）")}


def verify_shown(status) -> bool:
    return status in ("PASS", "FAIL")


def part_line(name, status, verification) -> str:
    st = STATUS_JA.get(status, status)
    if verify_shown(verification):
        return tr("{name}: {status} / 検証 {verification}", name=name, status=st,
                  verification=VERIFY_JA.get(verification, verification))
    return tr("{name}: {status}", name=name, status=st)


CASE_LABELS = (("case_number", tr("事件番号")), ("evidence_number", tr("証拠番号")), ("examiner", tr("担当者")),
               ("description", tr("証拠名（Description）")), ("notes", tr("備考")))


def case_lines(case: dict | None) -> list[str]:
    """A [ケース情報] section for the text reports; empty when no case value was entered."""
    rows = [f"  {lab}: {case[k_]}" for k_, lab in CASE_LABELS if (case or {}).get(k_)]
    return [tr("[ケース情報]")] + rows + [""] if rows else []


def _scrub(o):
    if isinstance(o, dict):
        return {k: _scrub(v) for k, v in o.items()
                if not any(w in str(k).lower() for w in SECRET_WORDS) or k in SAFE_KEYS}
    if isinstance(o, (list, tuple)):
        return [_scrub(v) for v in o]
    return o


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [jsonable(v) for v in o]
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    if hasattr(o, "to_dict"):
        return jsonable(o.to_dict())
    if hasattr(o, "__dict__"):
        return jsonable(o.__dict__)
    return str(o)


IMAGE_LABELS = {
    "format": tr("形式"), "compression": tr("圧縮方式"), "compression_uri": tr("圧縮方式 URI"), "level": tr("圧縮レベル"),
    "chunk_size": tr("チャンクサイズ"), "chunks_per_segment": tr("チャンク数/セグメント"),
    "bytes_per_sector": tr("セクタサイズ"), "segment_size": tr("分割サイズ"), "segments": tr("ファイル数"),
    "set_identifier": tr("セット ID"), "image_urn": tr("イメージ URN"), "volumes": tr("ボリューム"),
    "volume_urns": tr("ボリューム URN"), "volume_write_busy_s": tr("書き込み稼働秒"),
}


def image_lines(img: dict | None) -> list[str]:
    """[イメージ] rows with Japanese labels; segment sizes of 0 or 2**62 mean "not split"."""
    from ..device.smart import _pad
    out = []
    for k_, v in (img or {}).items():
        if k_ == "segment_size" and isinstance(v, int):
            v = tr("分割なし") if v <= 0 or v >= 1 << 62 else f"{human(v)} ({v} bytes)"
        out.append(f"  {_pad(IMAGE_LABELS.get(k_, k_), 15)}: {v}")
    return out


def human(n) -> str:
    if n is None:
        return "-"
    n = float(n)
    for u in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(n) < 1024 or u == "TiB":
            return f"{n:,.2f} {u}" if u != "B" else f"{int(n):,} B"
        n /= 1024


def library_versions() -> dict:
    v = {}
    import sys
    import zlib
    v["python"] = sys.version.split()[0]
    v["zlib"] = zlib.ZLIB_RUNTIME_VERSION
    try:
        import pyewf
        v[tr("libewf (検証用リーダー)")] = pyewf.get_version()
    except Exception:
        v[tr("libewf (検証用リーダー)")] = tr("未導入")
    try:
        import lz4
        v["lz4"] = lz4.__version__
    except Exception:
        pass
    try:
        import cramjam
        v["cramjam (snappy)"] = getattr(cramjam, "__version__", "?")
    except Exception:
        pass
    try:
        from importlib.metadata import version
        v[tr("pyaff4 (検証用リーダー)")] = version("pyaff4")
    except Exception:
        v[tr("pyaff4 (検証用リーダー)")] = tr("未導入")
    v[tr("E01 ライター")] = tr("S-Imager 内蔵（libyal EWF 仕様準拠, EnCase 6 互換セクション）")
    v[tr("AFF4 ライター")] = tr("S-Imager 内蔵（AFF4 Standard v1.0 ImageStream/Map）")
    return v


def memory_scan_lines(ms: dict | None) -> list[str]:
    if not ms:
        return []
    L = [tr("[メモリからの鍵の探索（メモリのイメージは保存していません）]")]
    drv, tool = ms.get("driver") or {}, ms.get("tool") or {}
    if tool:
        L.append(tr("  ドライバ       : {name} {ver}（サービス名 {svc}、SHA-256 {sha}）", name=tool.get("name"),
                    ver=drv.get("version"), svc=drv.get("service_name"), sha=drv.get("sha256") or "-"))
    if ms.get("read_mode"):
        L.append(tr("  読み取り方式   : {mode}", mode=ms["read_mode"]))
    if ms.get("scanned_bytes") is not None:
        L.append(tr("  読んだ範囲     : {size}（読めなかった部分 {bad}）", size=human(ms["scanned_bytes"]),
                    bad=human(ms.get("unreadable_bytes") or 0)))
    L.append(tr("  鍵の候補       : {n} 個（{sec:.0f} 秒）", n=ms.get("candidates", 0), sec=ms.get("elapsed") or 0))
    if ms.get("error"):
        L.append(tr("  探せなかった理由: {err}", err=ms["error"]))
    for c in ms.get("system_changes") or []:
        L.append(tr("  システムの変更 : {time} {action}", time=c.get("time"), action=c.get("action")))
    L.append("")
    return L


def bitlocker_sections(r: dict) -> list[str]:
    """[BitLocker ...] sections shared by the text logs; ``r`` is the scrubbed record."""
    from ..device import bitlocker_keys
    L = bitlocker_keys.report_lines(r.get("bitlocker"))
    from ..device import bitlocker_check
    L += bitlocker_check.report_lines((r.get("bitlocker") or {}).get("key_checks"))
    L += memory_scan_lines(r.get("memory_scan"))
    plan = r.get("bitlocker_plan")
    if plan:
        from ..device import bitlocker_plan as bp
        L.append(tr("[BitLocker ボリュームの取り方]"))
        L.append(tr("  設定           : {title}", title=bp.mode_title(plan.get("mode"), plan.get("size_gb"))))
        for v in plan.get("volumes") or []:
            L.append(tr("  対象           : {volume}（{suffix}）  {size}  位置 {offset}  長さ {length}", volume=v.get('volume'),
                        suffix=v.get('suffix'), size=human(v.get('size')), offset=bp.position_text(v.get('offset')),
                        length=bp.position_text(v.get('length'))))
        for d in r.get("bitlocker_decisions") or []:
            L.append("  " + bp.decision_line(d))
        rng = r.get("bitlocker_ranges")
        if rng:
            L.append(tr("  ディスク全体のイメージは作っていません。ディスクを分けて取得しました（ファイルの番号とディスク上の位置は下の一覧）"))
            omitted = bp.omitted_bytes(r)
            if omitted:
                L.append(tr("  暗号化されたまま読まなかった部分: 合計 {size}（その中身は復号済みボリュームのイメージにあります）",
                            size=human(omitted)))
        L += bp.coverage_lines(r)
        for v in r.get("bitlocker_decrypted_at_risk") or []:
            L.append(tr("  【重要】{volume}: 鍵を確かめられず、復号した状態のイメージが検証に合格していません", volume=v))
        L.append("")
    lay = r.get("disk_layout")
    if lay:
        L.append(tr("[ディスク構成（記録）]"))
        L.append(tr("  PhysicalDrive{disk}  {model}  シリアル {serial}  容量 {size}", disk=lay.get('disk'),
                    model=lay.get('model'), serial=lay.get('serial'), size=human(lay.get('size'))))
        L.append(tr("  パーティション形式: {style}  ID: {id}  論理セクタ: {sector}", style=lay.get('partition_style'),
                    id=lay.get('disk_id'), sector=lay.get('logical_sector_size')))
        for i, p in enumerate(lay.get("partitions") or [], 1):
            L.append(f"  #{i} offset={p.get('offset')} length={p.get('length')} ({human(p.get('length'))}) type={p.get('type')}")
        L.append("")
    return L


def history_lines(s: dict) -> list[str]:
    """Removable-disk read denial, VSS and last retrim of the source, as seen when it was selected."""
    out = []
    if (s.get("write_state") or {}).get("removable_deny_read"):
        out.append(tr("  USBメモリ読み取り拒否: {v}", v=s["write_state"]["removable_deny_read"]))
    if s.get("vss_text"):
        out.append(tr("  VSS            : {v}", v=s["vss_text"]))
    if s.get("trim_text"):
        out.append(tr("  前回のトリム   : {v}（この PC の記録）", v=s["trim_text"]))
    if s.get("delete_notify_text"):
        out.append(tr("  削除時のTRIM   : {v}（この PC の設定）", v=s["delete_notify_text"]))
    return out


def usb_source_lines(s: dict) -> list[str]:
    """USB device(s) the source disk is connected through, for the [取得元] section."""
    from ..device.enumerate import usb_rows
    L = []
    for usb in ([s["usb"]] if s.get("usb") else []) + list(s.get("usb_devices") or []):
        for label, value in usb_rows(usb):
            L.append(f"  {label}: {value}")
    return L


def smart_sections(r: dict) -> list[str]:
    from ..device import smart
    L = []
    for st in r.get("smart") or []:
        L += smart.report_lines(st)
    return L


def part_sections(r: dict) -> list[str]:
    parts = r.get("parts")
    if not parts:
        return []
    L = [tr("[取得部分]（1 回の実行で連続して取得した各部分。完了した部分は、後の部分が失敗しても有効です）")]
    for p in parts:
        L.append("  " + part_line(p.get('name'), p.get('status'), p.get('verification')))
        for f in p.get("output_files") or []:
            L.append(f"      {f}")
    L.append("")
    from ..device.bitlocker_plan import range_name, volume_name
    parts = [(None, d) for d in r.get("volume_parts") or []] + list(enumerate(r.get("range_parts") or [], 1))
    for i, d in parts:
        if i is not None:
            L.append(tr("[{name} の取得] 結果: {status}", name=range_name(d.get("number") or i, d["offset"], d["length"]),
                        status=STATUS_JA.get(d.get('status'), d.get('status'))))
            L.append(tr("  範囲           : ディスクの {offset} バイト目から {length} バイト（読み取りエラーの位置は、この範囲の先頭からの位置）",
                        offset=d["offset"], length=d["length"]))
        else:
            L.append(tr("[{name} の取得] 結果: {status}", name=volume_name(d.get('volume'), d.get('number')),
                        status=STATUS_JA.get(d.get('status'), d.get('status'))))
        if d.get("status") in ("PENDING", "NOT_RUN"):
            L.append("")
            continue
        L.append(tr("  容量           : {size} ({bytes} bytes)  セクタサイズ {sector}", size=human(d.get('source_size')),
                    bytes=d.get('source_size'), sector=d.get('sector_size')))
        for f in d.get("output_files") or []:
            L.append(tr("  出力ファイル   : {file}", file=f))
        pl = d.get("pipeline") or {}
        if pl.get("elapsed"):
            L.append(tr("  取得時間       : {sec:.1f} 秒  取得済み容量 {size}", sec=pl['elapsed'],
                        size=human(pl.get('bytes_read'))))
        for n, v in (d.get("acquisition_hashes") or {}).items():
            L.append(tr("  取得時 {algo:<7}: {value}", algo=n.upper(), value=v))
        ver = d.get("verification") or {}
        if verify_shown(ver.get("status")):
            for n, v in (ver.get("restored_hashes") or {}).items():
                L.append(tr("  検証時 {algo:<7}: {value}", algo=n.upper(), value=v))
            L.append(tr("  検証結果       : {result}", result=VERIFY_JA.get(ver.get('status'), ver.get('status'))))
            for m in ver.get("messages", []):
                L.append(tr("  検証メッセージ : {msg}", msg=m))
        errs = d.get("read_errors") or []
        L.append(tr("  読み取りエラー : {n} 件", n=len(errs)))
        for m in d.get("messages") or []:
            L.append(f"  {m}")
        L.append("")
    return L


def container_problems(r: dict) -> list[str]:
    """Per-file (container) hashes that were asked for but could not be computed; the verification result stands."""
    out = []
    pv = [(None, r.get("verification") or {})] + [(p.get("volume") or p.get("name"), p.get("verification") or {})
                                                  for p in (r.get("volume_parts") or []) + (r.get("range_parts") or [])
                                                  if isinstance(p.get("verification"), dict)]
    for name, v in pv:
        if v.get("container_error"):
            out.append(tr("注意: コンテナ（ファイルごと）のハッシュを計算できませんでした: {err}", err=v["container_error"])
                       if name is None else
                       tr("注意: {name} のコンテナ（ファイルごと）のハッシュを計算できませんでした: {err}", name=name,
                          err=v["container_error"]))
    return out


def text_report(r: dict) -> str:
    spec = r.get("spec", {})
    s, o = spec.get("source", {}), spec.get("output", {})
    L = []
    add = L.append
    add(tr("{app} 取得ログ   バージョン {version}", app=r.get('app'), version=r.get('version')))
    add("=" * 72)
    add(tr("取得開始日時     : {v}", v=r.get('started', '-')))
    add(tr("取得終了日時     : {v}", v=r.get('acquisition_finished') or r.get('finished', '-')))
    if r.get("log_updated"):
        add(tr("ログ更新日時     : {v}", v=r['log_updated']))
    add(tr("結果             : {status}  {text}", status=r.get('status'), text=STATUS_JA.get(r.get('status'), '')))
    add("")
    add(tr("[取得元]"))
    add(tr("  種別           : {v}", v=r.get('acquisition_mode', s.get('kind'))))
    add(tr("  対象           : {v}", v=s.get('label', '')))
    add(tr("  デバイスパス   : {v}", v=s.get('device_path') or ', '.join(s.get('image_paths', []))))
    for k_, lab in (("model", tr("モデル")), ("serial", tr("シリアル")), ("bus_type", tr("接続方式"))):
        if s.get(k_):
            add(f"  {lab:<{15 if i18n.is_en() else 13}}: {s.get(k_)}")
    L += usb_source_lines(s)
    fp = s.get("fingerprint") or {}
    size = r.get('source_size') or s.get('size') or fp.get('size')
    add(tr("  容量           : {size} ({bytes} bytes)", size=human(size), bytes=size if size else "-"))
    add(tr("  セクタサイズ   : {v}", v=r.get('sector_size') or fp.get('logical_sector_size') or "-"))
    add(tr("  BitLocker      : {v}", v=s.get('bitlocker_text', '-')))
    if (s.get("write_state") or {}).get("usb_write_blocker"):
        add(tr("  USBライトブロッカー: {v}", v=s['write_state']['usb_write_blocker']))
    if (s.get("write_state") or {}).get("automount"):
        add(tr("  自動マウント   : {v}", v=s['write_state']['automount']))
    L += history_lines(s)
    add("")
    L += case_lines(spec.get("case"))
    from ..device.clock import report_lines as clock_lines
    L += clock_lines(spec.get("clock_check"), r.get("ntp"))
    add(tr("[実行環境・安全確認]"))
    for rp in r.get("runtime_paths", [])[:4]:
        add(tr("  実行ファイル   : {path} ({role})", path=rp.get('path'), role=rp.get('role')))
    saf = r.get("safety", {})
    add(tr("  総合判定       : {v}", v=saf.get('overall', '-')))
    for it in saf.get("items", []):
        add(f"  [{it['status']:<7}] {it['category']} / {it['label']}: {it['message']}"
            + (f"  ({it['path']})" if it.get("path") else ""))
    add("")
    if r.get("memory"):
        from ..memory.job import STATUS_JA as MEM_JA, report_lines
        m = r["memory"]
        add(tr("[メモリ保全（ディスクの取得の前に実施）] 結果: {status}", status=MEM_JA.get(m.get('status'), m.get('status'))))
        L += report_lines(m, with_safety=m.get("status") == "BLOCKED")
        for msg in m.get("messages", []):
            add(f"  {msg}")
        add("")
    L += smart_sections(r)
    L += bitlocker_sections(r)
    add(tr("[イメージ]"))
    if r.get("bitlocker_ranges"):
        from ..device import bitlocker_plan as bp
        add(tr("  ディスク全体のイメージは作成していません（[BitLocker ボリュームの取り方] と [取得部分] を参照）"))
        omitted = bp.omitted_bytes(r)
        if omitted:
            add(tr("  元のディスクをビット単位で再現できるイメージはありません（暗号化されたまま読まなかった部分: 合計 {size}）",
                   size=human(omitted)))
    L += image_lines(r.get("image"))
    add(tr("  保存先         : {v}", v=', '.join(o.get('destinations') or [o.get('dest_dir', '')])))
    for f in r.get("output_files", []):
        add(tr("  出力ファイル   : {file}", file=f))
    pc = r.get("pipeline_config", {})
    if pc:
        add(tr("  並列処理       : 読み込みキュー深度 {qd} / 圧縮ワーカー {workers} / ブロック {block} / バッファ上限 {buf} MiB",
               qd=pc.get('queue_depth'), workers=pc.get('workers'), block=human(pc.get('block_size')),
               buf=pc.get('buffer_mb')))
    pl = r.get("pipeline", {})
    if pl:
        el = pl.get("elapsed") or 0
        add(tr("  取得済み容量   : {v}", v=human(pl.get('bytes_read'))))
        add(tr("  取得時間       : {sec:.1f} 秒", sec=el))
        if el:
            add(tr("  平均取得速度   : {mbps:.1f} MB/s", mbps=pl.get('bytes_read', 0) / el / 1e6))
        if pl.get("bytes_read"):
            add(tr("  保存容量       : {size}  (圧縮率 {ratio:.3f})", size=human(pl.get('bytes_written')),
                   ratio=pl['bytes_written'] / pl['bytes_read']))
        add(tr("  工程別（パイプライン並行実行のため合計は取得時間になりません）:"))
        for n, st in (pl.get("stages") or {}).items():
            add(tr("    {stage:<12} 稼働 {busy} s  稼働率 {util}  稼働中速度 {mbps} MB/s", stage=n, busy=st.get('busy_s'),
                   util=st.get('utilization'), mbps=st.get('MBps_while_busy')))
    if r.get("unacquired_ranges"):
        add(tr("  未取得範囲     : {v}", v=r['unacquired_ranges']))
    add("")
    add(tr("[ハッシュ]"))
    for n, v in (r.get("acquisition_hashes") or {}).items():
        add(tr("  取得時 {algo:<7}: {value}", algo=n.upper(), value=v))
    ver = r.get("verification", {})
    if not verify_shown(ver.get("status")):
        ver = {}
    for n, v in (ver.get("restored_hashes") or {}).items():
        add(tr("  検証時 {algo:<7}: {value}", algo=n.upper(), value=v))
    if ver:
        add(tr("  検証結果       : {result}", result=VERIFY_JA.get(ver.get('status'), ver.get('status'))))
    if ver.get("started"):
        el = ver.get("elapsed") or 0
        add(tr("  検証開始/終了  : {start}  ～  {end}", start=ver['started'], end=ver.get('finished', '-')))
        add(tr("  検証所要時間   : {sec:.1f} 秒", sec=el)
            + (tr("（{mbps:.1f} MB/s、並列 {workers}）", mbps=r.get('source_size', 0) / el / 1e6, workers=ver.get('workers'))
               if el and r.get('source_size') else ""))
    if ver.get("reader"):
        add(tr("  検証リーダー   : {v}", v=ver['reader']))
    for n, v in (ver.get("container_hashes") or {}).items():
        add(tr("  コンテナ SHA256: {name}  {sha256}  ({size} bytes)", name=n, sha256=v.get('sha256'), size=v.get('size')))
    if ver.get("container_error"):
        add("  " + tr("注意: コンテナ（ファイルごと）のハッシュを計算できませんでした: {err}", err=ver["container_error"]))
    for m in ver.get("messages", []):
        add(tr("  検証メッセージ : {msg}", msg=m))
    add("")
    L += part_sections(r)
    errs = r.get("read_errors", [])
    add(tr("[読み取りエラー] {n} 件", n=len(errs)))
    for e in errs:
        add(f"  {e['time']} {e['device']} offset={e['offset']} sectors={e['sectors']} code={e['error_code']} "
            f"retries={e['retries']} -> {e['result']}")
    add("")
    add(tr("[ライブラリ]"))
    for k_, v in (r.get("libraries") or {}).items():
        add(f"  {k_}: {v}")
    if r.get("messages"):
        add("")
        add(tr("[メッセージ]"))
        for m in r["messages"]:
            add(f"  {m}")
    if r.get("pc_info"):
        from ..device.pcinfo import report_lines as pc_lines
        add("")
        L += pc_lines(r["pc_info"])
    return "\n".join(L) + "\n"


def unique_base(base: str) -> str:
    """``base`` or ``base_2``, ``base_3`` ... so that no existing log is ever overwritten."""
    cand, n = base, 1
    while os.path.exists(L(cand + ".log.json")) or os.path.exists(L(cand + ".log.txt")):
        n += 1
        cand = f"{base}_{n}"
    return cand


def _write(path: str, text: str, encoding: str, overwrite: bool) -> None:
    if not overwrite:
        with open(L(path), "x", encoding=encoding) as f:
            f.write(text)
        return
    tmp = path + ".new"
    with open(L(tmp), "w", encoding=encoding) as f:
        f.write(text)
    os.replace(L(tmp), L(path))


def write_logs(r: dict, spec: dict, previous: dict | None = None, create_side: bool = True) -> dict:
    """Write (or, with ``previous``, update in place) the TXT/JSON log and the note next to the image.

    Returns {"base", "files", "side"}; pass it back as ``previous`` to update the same files.
    """
    r["libraries"] = library_versions()
    r.setdefault("language", i18n.LANG)
    log_dir = spec["log_dir"]
    os.makedirs(L(log_dir), exist_ok=True)
    if previous:
        base = previous["base"]
    else:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        from ..device.bitlocker_plan import join_name
        base = unique_base(os.path.join(log_dir, join_name(spec['output']['base_name'], stamp)))
    over = previous is not None
    data = _scrub(jsonable(r))
    txt = text_report(data)
    out = []
    _write(base + ".log.json", json.dumps(data, ensure_ascii=False, indent=2), "utf-8", over)
    out.append(base + ".log.json")
    _write(base + ".log.txt", txt, "utf-8-sig", over)
    out.append(base + ".log.txt")
    side = (previous or {}).get("side")
    if side:
        _write(side, txt, "utf-8-sig", True)
        out.append(side)
    elif create_side and r.get("status") in ("COMPLETE", "COMPLETE_WITH_ERRORS", "INCOMPLETE", "CANCELLED",
                                             "PARTIAL_PARTS"):
        dest = spec["output"]["dest_dir"]
        side = os.path.join(dest, f"{spec['output']['base_name']}.txt")
        if r.get("status") not in ("COMPLETE", "COMPLETE_WITH_ERRORS"):
            side = os.path.join(dest, f"{spec['output']['base_name']}.INCOMPLETE.txt")
        if not os.path.exists(L(side)):
            _write(side, txt, "utf-8-sig", False)
            out.append(side)
        else:
            side = None
    return {"base": base, "files": out, "side": side}
