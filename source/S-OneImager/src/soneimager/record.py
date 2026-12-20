"""操作記録.txt: who pressed the button, when, what was copied and how it ended (written as it happens)."""
from __future__ import annotations

import getpass
import os
import socket
import time

from simager import __version__ as engine_version
from simager.acqlog.report import STATUS_JA, VERIFY_JA, container_problems, human
from simager.device import bitlocker_plan as bp

from . import __version__
from .i18n import tr
from .plan import Plan, gb, may_omit

RECORD_NAME = tr("操作記録.txt")
OK, CAUTION, FAILED, NOT_RUN = "OK", "CAUTION", "FAILED", "NOT_RUN"
OUTCOME_JA = {OK: tr("正常終了"), CAUTION: tr("注意付きで終了"), FAILED: tr("最後まで作成できなかった"), NOT_RUN: tr("未実施")}


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def disk_line(d) -> str:
    return tr("PhysicalDrive{n}  {model}  シリアル {serial}  {size}  接続 {bus}", n=d.number, model=d.model or "-",
              serial=d.serial or "-", size=gb(d.size), bus=d.bus_type or "-")


def org_lines(org) -> list[str]:
    if org.state == "none":
        out = [tr("組織設定: なし（{path} がありません）", path=org.path)]
    else:
        out = [tr("組織設定: {path}（SHA-256 {sha}）", path=org.path, sha=org.sha256 or "-")]
        out.append("  " + (tr("読み込み: 正常") if org.state == "ok"
                           else tr("読み込み: 問題あり（{problem}）。既定の取り方にしました", problem=org.problem)))
    out.append("  " + tr("BitLocker の暗号化されたままの部分: {title}（{source}）", title=bp.mode_title(org.mode, org.size_gb),
                         source=tr("組織設定の値") if org.from_file else tr("既定")))
    return out


def header(plan: Plan, app_root: str, started: str) -> list[str]:
    try:
        user = getpass.getuser()
    except Exception:
        user = tr("不明")
    lines = [tr("S-One Imager 操作記録（版 {ver}、取得エンジン S-Imager {engine}）", ver=__version__, engine=engine_version), "",
             tr("起動: {t}", t=started),
             tr("コンピューター名: {name}", name=socket.gethostname()),
             tr("Windows のユーザー: {user}", user=user),
             tr("プログラムの場所: {path}", path=app_root),
             tr("保存先: {path}", path=plan.out_dir)]
    lines += org_lines(plan.org) + ["", tr("コピーするディスク（E01 に保存し、読み直して照合）:")]
    for t in plan.targets:
        bl = t.spec.get("bitlocker_plan")
        lines.append("  " + disk_line(t.disk))
        if bl:
            vols = ", ".join(", ".join(v.get("mount_points") or []) or v.get("suffix", "") for v in bl["volumes"])
            lines.append("    " + tr("BitLocker: {vols}。どのボリュームも復号した状態でも保存します。回復キーは Disk{n}.bitlocker.txt に保存。"
                                    "ディスクを開く鍵は、このパソコンで開けることを確かめてから Disk{n}.<ドライブ>.fvek に保存",
                                    vols=vols, n=t.disk.number))
            lines.append("    " + bp.mode_title(bl.get("mode"), bl.get("size_gb")))
        lines.append("    " + (tr("予定: 鍵を確かめられないボリュームがあると、その暗号化されたままの部分は読まず、"
                                 "ディスク全体のイメージは作りません") if bl and may_omit(bl)
                                else tr("予定: ディスク全体をセクタ単位で保存します")))
        for note in plan.notes.get(t.disk.number, []):
            lines.append("    " + tr("BitLocker の事前確認: {note}", note=note))
    lines.append(tr("コピーしないディスク:"))
    lines += ["  " + disk_line(d) + f"  … {why}" for d, why in plan.excluded] or ["  " + tr("なし")]
    lines += [tr("注意: {text}", text=c) for c in plan.cautions]
    lines += [tr("必要な空き（圧縮前の大きさ）: {need}　USB の空き: {free}　ファイルシステム: {fs}",
                 need=gb(plan.need), free=gb(plan.free), fs=plan.filesystem or tr("不明")), ""]
    return lines


def result_line(t, r: dict | None) -> str:
    if not r:
        return tr("PhysicalDrive{n}: 結果が返りませんでした（コピーは完成していません）", n=t.disk.number)
    st = r.get("status", "FAILED")
    vs = (r.get("verification") or {}).get("status", "NOT_VERIFIED")
    files = ", ".join(os.path.basename(f) for f in r.get("output_files") or [])
    return tr("PhysicalDrive{n}: {status} ／ 照合 {ver} ／ ファイル: {files}", n=t.disk.number,
              status=STATUS_JA.get(st, st), ver=VERIFY_JA.get(vs, vs), files=files or "-")


def key_lines(r: dict | None) -> list[str]:
    """One line per BitLocker volume: was the key that opens it found and checked on this PC."""
    from simager.device.bitlocker_check import SOURCE_JA, STATUS_JA as KEY_JA
    out = []
    for c in ((r or {}).get("bitlocker") or {}).get("key_checks") or []:
        st = KEY_JA.get(c.get("status"), c.get("status"))
        if c.get("fvek_file"):
            out.append(tr("BitLocker {vol}: ディスクを開く鍵 {status}（{source}）→ {file}", vol=c.get("volume"), status=st,
                          source=SOURCE_JA.get(c.get("source"), c.get("source")), file=os.path.basename(c["fvek_file"])))
        else:
            out.append(tr("BitLocker {vol}: ディスクを開く鍵 {status}", vol=c.get("volume"), status=st))
    out += [bp.decision_line(d) for d in (r or {}).get("bitlocker_decisions") or []]
    return out


def outcome(r: dict | None) -> str:
    """OK: copied and verified.  CAUTION: copied and verified, but some places could not be read (zero-filled), a
    per-file hash could not be computed, or a decrypted volume is not a complete copy.  FAILED: anything else."""
    if not r or (r.get("verification") or {}).get("status") != "PASS":
        return FAILED
    st = r.get("status")
    if st == "COMPLETE" and not r.get("bitlocker_decrypted_at_risk") and not container_problems(r):
        return OK
    if st in ("COMPLETE", "COMPLETE_WITH_ERRORS"):
        return CAUTION
    return FAILED


def succeeded(r: dict | None) -> bool:
    """The copy of the disk was made and verified (it may still carry a caution)."""
    return outcome(r) in (OK, CAUTION)


def read_errors(r: dict) -> list[dict]:
    errs = list(r.get("read_errors") or [])
    for p in (r.get("volume_parts") or []) + (r.get("range_parts") or []):
        errs += p.get("read_errors") or []
    return errs


def whole_disk_line(r: dict) -> str:
    if r.get("bitlocker_ranges"):
        omitted = bp.omitted_bytes(r)
        return tr("物理ディスク全体のイメージ: 作成なし（暗号化されたまま読まなかった部分 合計 {size}。その中身は復号済みボリュームにあります）",
                  size=human(omitted)) if omitted else tr("物理ディスク全体のイメージ: 作成なし")
    disk = next((p for p in r.get("parts") or [] if p.get("kind") == "disk"), None)
    st = disk.get("status") if disk else r.get("status")
    files = disk.get("output_files") if disk else r.get("output_files")
    if st in ("COMPLETE", "COMPLETE_WITH_ERRORS"):
        names = [os.path.basename(f) for f in files or []]
        return tr("物理ディスク全体のイメージ: 作成（{files}）", files=(names[0] + (" …" if len(names) > 1 else "")) if names else "-")
    return tr("物理ディスク全体のイメージ: 完成していません（{status}）", status=STATUS_JA.get(st, st or "-"))


def summary(plan: Plan, results: list[dict | None], cautions: list[str]) -> list[str]:
    """The block at the end of the record: per disk what was made, and what the person in charge should look at."""
    states = [outcome(r) for r in results] + [NOT_RUN] * (len(plan.targets) - len(results))
    count = {k: states.count(k) for k in (OK, CAUTION, FAILED, NOT_RUN)}
    notes = list(cautions)
    if count[FAILED] or count[NOT_RUN]:
        overall = tr("最後まで作成できなかったディスクがあります")
    elif count[CAUTION] or notes:
        overall = tr("注意事項あり")
    else:
        overall = tr("正常終了")
    out = ["", tr("[取得結果の一覧]"), tr("総合結果: {v}", v=overall),
           tr("コピーするディスク {n} 台: 正常終了 {ok}／注意付き {caution}／最後まで作成できなかった {failed}／未実施 {not_run}"
              "　コピーしないディスク {excluded} 台", n=len(plan.targets), ok=count[OK], caution=count[CAUTION],
              failed=count[FAILED], not_run=count[NOT_RUN], excluded=len(plan.excluded))]
    for i, (t, st) in enumerate(zip(plan.targets, states)):
        r = results[i] if i < len(results) else None
        out.append("  " + disk_line(t.disk))
        out.append("    " + tr("結果: {v}", v=OUTCOME_JA[st]))
        if st == NOT_RUN:
            continue
        if not r:
            out.append("    " + tr("取得エンジンから結果が返りませんでした"))
            continue
        out.append("    " + whole_disk_line(r))
        for p in r.get("volume_parts") or []:
            files = ", ".join(os.path.basename(f) for f in p.get("output_files") or []) or "-"
            pv = (p.get("verification") or {}).get("status", "NOT_VERIFIED")
            out.append("    " + tr("復号済みボリューム {vol}: {status} ／ 照合 {ver} → {files}", vol=p.get("volume"),
                                    status=STATUS_JA.get(p.get("status"), p.get("status")), ver=VERIFY_JA.get(pv, pv),
                                    files=files))
        errs = read_errors(r)
        if errs:
            sector = int(getattr(t.disk, "logical_sector_size", None) or 512)
            size = sum(int(e.get("sectors") or 0) for e in errs) * sector
            out.append("    " + tr("読み取りエラー: {n} か所・合計 {size}（その場所はゼロで埋めています）", n=len(errs), size=human(size)))
            notes.append(tr("PhysicalDrive{n} に読み取れなかった場所があります", n=t.disk.number))
        else:
            out.append("    " + tr("読み取りエラー: なし"))
        vs = (r.get("verification") or {}).get("status", "NOT_VERIFIED")
        out.append("    " + tr("照合: {ver}", ver=VERIFY_JA.get(vs, vs)))
        for c in container_problems(r):
            out.append("    " + c)
            notes.append(tr("PhysicalDrive{n}: {text}", n=t.disk.number, text=c))
        for v in r.get("bitlocker_decrypted_at_risk") or []:
            notes.append(tr("PhysicalDrive{n} {vol}: 鍵を確かめられず、復号した状態のイメージが検証に合格していません。"
                            "パソコンの電源を切る前に、復号済みボリュームの取り直しを検討してください", n=t.disk.number, vol=v))
        if r.get("bitlocker_ranges"):
            notes.append(tr("PhysicalDrive{n} は暗号化されたままの部分を一部読んでいません（設定による）", n=t.disk.number))
        if st == FAILED:
            notes.append(tr("PhysicalDrive{n} のコピーは最後まで作成できませんでした（{status}）", n=t.disk.number,
                            status=STATUS_JA.get(r.get("status"), r.get("status"))))
    for t, st in zip(plan.targets, states):
        if st == NOT_RUN:
            notes.append(tr("PhysicalDrive{n} はコピーしていません（未実施）", n=t.disk.number))
    if plan.excluded:
        out.append(tr("コピーしないディスク:"))
        out += ["  " + disk_line(d) + f"  … {why}" for d, why in plan.excluded]
    out.append(tr("担当者への注意事項:"))
    out += ["  " + tr("・{note}", note=n) for n in dict.fromkeys(notes)] or ["  " + tr("なし")]
    return out


class Record:
    """Appends to 操作記録.txt and never raises: when the USB drive goes away the first error is kept in ``error``."""

    def __init__(self, folder: str):
        self.path = os.path.join(folder, RECORD_NAME)
        self.error = ""

    @property
    def ok(self) -> bool:
        return not self.error

    def write(self, lines: list[str]) -> bool:
        try:
            with open(self.path, "a", encoding="utf-8-sig" if not os.path.exists(self.path) else "utf-8") as f:
                f.write("\n".join(lines) + "\n")
                f.flush()
                os.fsync(f.fileno())
            return True
        except (OSError, ValueError) as e:
            self.error = self.error or f"{type(e).__name__}: {e}"
            return False

    def event(self, text: str) -> bool:
        return self.write([f"[{now()}] {text}"])
