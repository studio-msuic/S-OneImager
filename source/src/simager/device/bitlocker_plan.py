"""Pre-start BitLocker evaluation, notices, and how each unlocked BitLocker volume of a disk is acquired.

Everything here only reads.  Notices are informational (``checks.NOTICE``): they never block the start.

How a volume is taken is decided during the job, after its key has been checked against the disk
(``decide``): as it is on the disk (inside the whole-disk image), decrypted through Windows, or both.
"""
from __future__ import annotations

import os

from ..i18n import tr
from ..safety import checks
from . import bitlocker_keys as bk

MSG_LOCKED = tr("ロックされているため、中身は取得できません（物理イメージは暗号化されたままになります）。"
                "回復パスワードを別途入手してください")
MSG_CONVERTING = tr("暗号化（または復号）の途中です（進捗 {pct}）。"
                    "ディスクの取得では、このボリュームを Windows が復号した状態で取得します")
MSG_NO_RECOVERY = tr("回復パスワードが設定されていません。ディスクの取得では、メモリから鍵を探し、"
                     "見つからないときはこのボリュームを Windows が復号した状態で取得します")
MSG_NO_RECOVERY_NO_MEMORY = tr("回復パスワードが設定されていません。ディスクの取得では、ディスクを開く鍵を確かめられないとき、"
                               "このボリュームを Windows が復号した状態で取得します")
MSG_UNDETERMINED = tr("BitLocker の状態を確認できません（{reason}）。管理者として起動して確認してください")
MSG_CLEAR_KEY = tr("保護がオフです（一時停止、または有効化待ち）。暗号化キーが保護されていない状態です")
MSG_CLEAR_NO_RECOVERY = tr("暗号化されていますが、保護がオフ（一時停止、または有効化待ち）で回復パスワードがありません"
                           "（コマンドで回復キーを表示しても出ません）。保護オフの間は鍵が保護されずにディスク上にあるため、"
                           "ディスクの取得ではその鍵で開けることを確かめ、確かめられないときは Windows が復号した状態で取得します")

AUTO = "AUTO"
MODES = ("auto", "both", "size")
DEFAULT_MODE, DEFAULT_SIZE_GB = "auto", 1000
GB = 1_000_000_000
FULLY_ENCRYPTED = 1
DISK_TAIL, DECRYPTED_TAIL = "disk", "decrypted"
SPEED_NOTE = tr("目安：媒体種別の一般的な速度から計算")
UNKNOWN_MEDIUM = tr("NAS・不明")


def mode_title(mode: str, size_gb: int = DEFAULT_SIZE_GB) -> str:
    """The setting for volumes whose key could not be confirmed.  Such a volume is always taken decrypted; the setting
    only decides whether its encrypted form is also read.  A volume with a confirmed key is taken as it is on the disk,
    with the key saved to a file."""
    if mode == "both":
        return tr("鍵を確かめられないとき: 復号済みボリューム＋暗号化されたままのディスク全体")
    if mode == "size":
        return tr("鍵を確かめられないとき: {gb} GB 未満は復号済みボリューム＋暗号化されたままのディスク全体、"
                  "{gb} GB 以上は復号済みボリューム＋ディスクの残りの部分", gb=size_gb)
    return tr("鍵を確かめられないとき: 復号済みボリューム＋ディスクの残りの部分")


def mode_label(mode: str, size_gb: int = DEFAULT_SIZE_GB) -> str:
    if mode == "size":
        return tr("容量で切り替え（{gb} GB 未満は暗号化されたままの部分も取得）", gb=size_gb)
    return MODE_LABELS.get(mode, MODE_LABELS[DEFAULT_MODE])


MODE_LABELS = {"auto": tr("復号済みボリューム＋ディスクの残りの部分（おすすめ）"),
               "both": tr("復号済みボリューム＋暗号化されたままのディスク全体（時間がかかります）"),
               "size": tr("容量で切り替え（指定の容量未満は暗号化されたままの部分も取得）")}


def mode_text(mode: str, size_gb: int = DEFAULT_SIZE_GB) -> str:
    """What the setting does, for the panel before the start."""
    head = tr("鍵（回復パスワードなど）で開けることを確かめられたボリュームは、暗号化されたままディスクのイメージに含め、"
              "鍵を別ファイルに保存します。鍵を確かめられないボリュームは、どの設定でも Windows が復号した状態で先に取得します。")
    rest = tr("暗号化されたままのその部分は鍵がないと開けないため読まず、ディスクの残りの部分を元のまま取得します。")
    whole = tr("そのあと、暗号化されたままのディスク全体も取得します。")
    fail = tr("復号した状態で取得できなかったとき、または検証に合格しなかったときは、暗号化されたままの部分も取得します。")
    if mode == "both":
        return head + whole + fail
    if mode == "size":
        return head + tr("{gb} GB 未満のボリュームがあるときは、そのあと暗号化されたままのディスク全体も取得します。"
                         "{gb} GB 以上のボリュームの暗号化されたままの部分は、鍵がないと開けないため読みません。", gb=size_gb) + fail
    return head + rest + tr("取得する量はディスク 1 台分です。") + fail


def _pct(s) -> str:
    return f"{s.encryption_percentage}%" if s.encryption_percentage is not None else tr("不明")


def assess(s) -> list[tuple[str, str]]:
    """(kind, message) pairs shown to the user before the start."""
    if s.status == "UNDETERMINED":
        return [] if s.hint_encrypted is False else [("undetermined", s.reason)]
    if not s.is_bitlocker:
        return []
    out = []
    if s.locked:
        out.append(("locked", MSG_LOCKED))
    if s.converting:
        out.append(("converting", MSG_CONVERTING.format(pct=_pct(s))))
    if not s.locked and s.protection_status == 1 and not s.has_numerical:
        out.append(("no_recovery", MSG_NO_RECOVERY))
    if _clear_no_recovery(s) and not s.converting:
        out.append(("clear_key", MSG_CLEAR_NO_RECOVERY))
    return out


def _clear_no_recovery(s) -> bool:
    """Encrypted, protection off (suspended / waiting for activation) and no recovery password: the whole-disk image
    stays encrypted and no recovery key can be shown or captured."""
    return s.is_bitlocker and s.encrypted and s.protection_status == 0 and not s.locked and not s.has_numerical


def describe(s) -> list[str]:
    """Messages recorded in the logs: the notices plus the states that are log-only."""
    msgs = [m if k_ != "undetermined" else MSG_UNDETERMINED.format(reason=m) for k_, m in assess(s)]
    if s.is_bitlocker and s.encrypted and s.protection_status == 0 and not s.locked and s.has_numerical:
        msgs.append(MSG_CLEAR_KEY)
    return msgs


def _summary(s) -> str:
    return tr("保護: {prot} / {lock} / {conv} / 暗号化方式: {method} / プロテクター: {protectors}",
              prot=bk.PROTECTION_JA.get(s.protection_status, tr("不明")), lock=bk.LOCK_JA.get(s.lock_status, tr("不明")),
              conv=bk.CONVERSION_JA.get(s.conversion_status, tr("不明")),
              method=bk.method_text(s.encryption_method),
              protectors=", ".join(p.type_text for p in s.protectors) or tr("なし"))


def safety_items(states) -> list[checks.CheckItem]:
    items: list[checks.CheckItem] = []
    und: dict[str, list] = {}
    for s in states:
        for kind, msg in assess(s):
            if kind == "undetermined":
                und.setdefault(msg, []).append(s)
            else:
                items.append(checks.CheckItem("BitLocker", s.display, checks.NOTICE, msg, notes=[
                    tr("ボリューム: {name}  {guid}", name=s.display, guid=s.guid_path), _summary(s)]))
    for reason, vs in und.items():
        items.append(checks.CheckItem("BitLocker", ", ".join(v.display for v in vs), checks.NOTICE,
                                      MSG_UNDETERMINED.format(reason=reason),
                                      notes=[tr("確認できなかったボリューム: {name}  {guid}", name=v.display, guid=v.guid_path) for v in vs]))
    return items


def evaluate(targets, provider=None):
    """(states, safety items) for ``targets`` (None = every BitLocker volume of this PC).  Never raises."""
    try:
        provider = provider or bk.default_provider()
        states, meta = bk.read_states(targets, provider, secrets=False)
    except Exception as e:
        reason = f"{type(e).__name__}: {e}"
        states = [bk.VolumeState(guid_path=t.get("guid_path", ""), mount_points=list(t.get("mount_points") or []),
                                 status="UNDETERMINED", reason=reason, hint_encrypted=t.get("hint_encrypted"),
                                 hint_locked=t.get("hint_locked"))
                  for t in (targets or [])]
        meta = {"error": reason if targets is None else ""}
    for s in states:
        s.notices = describe(s)
    items = safety_items(states)
    if targets is None and meta.get("error"):
        items.append(checks.CheckItem("BitLocker", tr("この PC のボリューム"), checks.NOTICE,
                                      MSG_UNDETERMINED.format(reason=meta["error"])))
    return states, items


def without_memory(items: list) -> list:
    """The notices of a disk acquisition that does not search the memory for keys."""
    for it in items:
        if it.message == MSG_NO_RECOVERY:
            it.message = MSG_NO_RECOVERY_NO_MEMORY
    return items


def undetermined_item(e: Exception) -> checks.CheckItem:
    return checks.CheckItem("BitLocker", tr("状態確認"), checks.NOTICE,
                            MSG_UNDETERMINED.format(reason=f"{type(e).__name__}: {e}"))


def notice_items(targets, provider=None) -> list[checks.CheckItem]:
    """NOTICE rows for the safety result of a job (``targets`` None = every BitLocker volume of this PC)."""
    try:
        return [] if targets is not None and not targets else evaluate(targets, provider)[1]
    except Exception as e:
        return [undetermined_item(e)]


def notice_items_for_paths(paths, resolver=None, provider=None) -> list[checks.CheckItem]:
    """NOTICE rows for the volumes that hold the logical sources."""
    if not paths:
        return []
    try:
        targets = targets_for_paths(paths, resolver)
    except Exception as e:
        return [undetermined_item(e)]
    return notice_items(targets, provider)


def readable(states) -> list:
    """Unlocked BitLocker volumes: each is taken as it is on the disk, decrypted, or both (``decide``).  A volume whose
    state Windows did not report is included when its on-disk signature is BitLocker and it reads decrypted; its key
    cannot be confirmed then, so it is always taken decrypted."""
    return [s for s in states if (s.is_bitlocker and not s.locked) or s.unlocked_by_signature]


# ---------------------------------------------------------------- targets
def volume_target(v) -> dict:
    return {"guid_path": v.guid_path, "mount_points": list(v.mount_points), "label": v.label,
            "filesystem": v.filesystem, "size": v.size, "disk_numbers": list(v.disk_numbers),
            "hint_encrypted": (v.bitlocker or {}).get("encrypted"), "hint_locked": (v.bitlocker or {}).get("locked")}


def targets_for_source(source: dict | None, volumes) -> list[dict]:
    """Volumes that belong to the acquisition source: every volume of the disk, or the selected volume."""
    s = source or {}
    if s.get("kind") == "disk":
        num = (s.get("fingerprint") or {}).get("number")
        return [volume_target(v) for v in volumes if num in v.disk_numbers]
    if s.get("kind") == "volume":
        g = bk._norm_guid((s.get("volume_fingerprint") or {}).get("guid_path"))
        return [volume_target(v) for v in volumes if bk._norm_guid(v.guid_path) == g]
    return []


def targets_for_paths(paths, resolver=None, lookup=None) -> list[dict]:
    """Volumes that hold the logical sources (network paths have no local volume)."""
    resolver = resolver or checks.Resolver()
    if lookup is None:
        from . import enumerate as en
        lookup = en.query_volume
    out, seen = [], set()
    for p in paths:
        try:
            loc = resolver.resolve(p)
        except Exception:
            continue
        g = getattr(loc, "volume_guid", "")
        if loc.kind != "local" or not g or bk._norm_guid(g) in seen:
            continue
        seen.add(bk._norm_guid(g))
        try:
            out.append(volume_target(lookup(g)))
        except Exception:
            out.append({"guid_path": g, "mount_points": [], "label": "", "size": None, "hint_encrypted": None,
                        "hint_locked": None})
    return out


def volume_source(v, disks, force_bitlocker: bool = False) -> dict:
    """The ``source`` dict of a volume acquisition (what the volume tab of the physical GUI builds)."""
    from .identity import DiskFingerprint, VolumeFingerprint
    from ..acqlog.report import human
    from ..engine.job import ACQ_MODE_TEXT
    vf = VolumeFingerprint.from_volume(v)
    members, buses, usb_devices = [], [], []
    for n in v.disk_numbers:
        d = next((x for x in disks if x.number == n), None)
        if d:
            members.append(DiskFingerprint.from_disk(d).to_dict())
            buses.append(d.bus_type)
            if getattr(d, "usb", None):
                usb_devices.append(d.usb)
    bl = v.bitlocker or {}
    enc = bool(bl.get("encrypted")) or force_bitlocker
    locked = bool(enc and bl.get("locked"))
    return {
        "kind": "volume", "mode": "volume_bitlocker" if enc else "volume", "device_path": v.device_path,
        "volume_fingerprint": vf.to_dict(), "member_fingerprints": members, "size": v.size, "buses": buses,
        "usb_devices": usb_devices,
        "model": ", ".join(m["model"] for m in members), "serial": ", ".join(m["serial"] for m in members),
        "label": v.display_name, "bitlocker_text": bl.get("text", tr("不明")) if not force_bitlocker else
        tr("BitLocker 暗号化（Windows による復号済みの論理ボリュームとして取得）"), "locked": locked,
    }


# ---------------------------------------------------------------- speed / time estimates
MB = 1_000_000
SPEEDS = {"NVMe SSD": 1500, "SATA SSD": 450, "HDD": 150, "USB HDD": 120, "USB SSD": 350, UNKNOWN_MEDIUM: 100}


def medium_speed(bus_type: str | None, seek_penalty: bool | None) -> tuple[str, int]:
    """Typical sequential speed (MB/s) from the bus type and the seek-penalty flag; nothing is read."""
    bus = (bus_type or "").upper()
    if bus == "NVME":
        return "NVMe SSD", SPEEDS["NVMe SSD"]
    if bus == "USB":
        return ("USB SSD", SPEEDS["USB SSD"]) if seek_penalty is False else ("USB HDD", SPEEDS["USB HDD"])
    if bus in ("SATA", "ATA", "SAS", "SCSI", "RAID", "ATAPI"):
        if seek_penalty is True:
            return "HDD", SPEEDS["HDD"]
        if seek_penalty is False:
            return "SATA SSD", SPEEDS["SATA SSD"]
    return UNKNOWN_MEDIUM, SPEEDS[UNKNOWN_MEDIUM]


def disk_speed(d) -> tuple[str, int]:
    return medium_speed(getattr(d, "bus_type", None), getattr(d, "seek_penalty", None)) if d is not None \
        else (UNKNOWN_MEDIUM, SPEEDS[UNKNOWN_MEDIUM])


def location_speed(loc, disks) -> tuple[str, int]:
    """Speed of the medium holding a path (Location); network shares and unresolved paths use the unknown value."""
    if loc is None or getattr(loc, "kind", "") != "local" or not loc.disk_numbers:
        return UNKNOWN_MEDIUM, SPEEDS[UNKNOWN_MEDIUM]
    found = [disk_speed(d) for n in loc.disk_numbers for d in disks if d.number == n]
    return min(found, key=lambda x: x[1]) if found else (UNKNOWN_MEDIUM, SPEEDS[UNKNOWN_MEDIUM])


def duration_text(seconds: float) -> str:
    m = max(1, round(seconds / 60))
    h, m = divmod(m, 60)
    return tr("約 {h} 時間 {m} 分", h=h, m=m) if h else tr("約 {m} 分", m=m)


def estimate_text(seconds: float) -> str:
    return tr("{duration}（{note}）", duration=duration_text(seconds), note=SPEED_NOTE)


def part_suffix(mount_points, index: int, used: set[str]) -> str:
    letters = bk._letters(mount_points or [])
    suffix = sorted(letters)[0][0] if letters else f"vol{index}"
    while suffix in used:
        suffix += f"_{index}"
    used.add(suffix)
    return suffix


def _extent_on(v, disk_number) -> dict | None:
    """The volume's one extent on the disk; None when it spans several or lies elsewhere."""
    ext = list(getattr(v, "extents", None) or [])
    if len(ext) != 1 or (disk_number is not None and ext[0].get("disk_number") != disk_number):
        return None
    return ext[0]


def make_plan(states, volumes, disks, disk_size: int, disk_number=None, mode: str = DEFAULT_MODE,
              size_gb: int = DEFAULT_SIZE_GB, always_decrypted: bool = False) -> dict:
    """The unlocked BitLocker volumes of a disk source and the chosen way (``MODES``).  ``always_decrypted``: every
    encrypted volume is also taken decrypted, even with a confirmed key (S-One Imager: decrypted within the owner's run)."""
    by_guid = {bk._norm_guid(v.guid_path): v for v in volumes}
    out, used = [], set()
    for i, s in enumerate(states, 1):
        v = by_guid.get(bk._norm_guid(s.guid_path))
        if v is None:
            continue
        ext = _extent_on(v, disk_number)
        out.append({"guid_path": v.guid_path, "mount_points": list(v.mount_points), "label": v.label, "size": v.size,
                    "suffix": part_suffix(v.mount_points, i, used),
                    "offset": ext["offset"] if ext else None, "length": ext["length"] if ext else None,
                    "source": volume_source(v, disks, force_bitlocker=True)})
    return {"choice": AUTO, "mode": mode if mode in MODES else DEFAULT_MODE, "size_gb": int(size_gb or DEFAULT_SIZE_GB),
            "disk_size": int(disk_size or 0), "always_decrypted": bool(always_decrypted), "volumes": out}


def _both(plan: dict, v: dict) -> bool:
    """When its key cannot be confirmed, the encrypted form is read too (the decrypted volume is always taken)."""
    mode = plan.get("mode", DEFAULT_MODE)
    return mode == "both" or (mode == "size" and int(v.get("size") or 0) < int(plan.get("size_gb") or DEFAULT_SIZE_GB) * GB)


def _unconfirmed_reason(bl_record, ck, conv) -> str:
    from . import bitlocker_check as bc
    if conv in bk.CONVERTING:
        return tr("暗号化（復号）の途中のため、ディスク上のデータだけでは中身を開けません")
    if bl_record is None:
        return tr("回復キーを取得しない設定のため、ディスクを開く鍵を確かめていません")
    if conv != FULLY_ENCRYPTED:
        return tr("暗号化の状態を確認できないため、ディスク上のデータだけで中身を開けるか分かりません")
    return tr("ディスクを開く鍵を確かめられませんでした（{status}）",
              status=bc.STATUS_JA.get(ck.get("status"), ck.get("status")) if ck else tr("照合できず"))


def decide(plan: dict, bl_record: dict | None) -> list[dict]:
    """How each planned volume is taken, after its key was checked: ``raw`` (inside the disk image as it is on the
    disk) and/or ``decrypted`` (through Windows).  ``bl_record`` None: keys were not captured, nothing is checked.
    A volume whose key is not confirmed is always taken decrypted, whatever the setting."""
    from . import bitlocker_check as bc
    rec = bl_record or {}
    states = {bk._norm_guid(v.get("guid")): v for v in rec.get("volumes") or []}
    checked = {bk._norm_guid(c.get("guid")): c for c in rec.get("key_checks") or []}
    out = []
    for v in plan.get("volumes") or []:
        g = bk._norm_guid(v["guid_path"])
        conv = (states.get(g) or {}).get("conversion_status")
        ck = checked.get(g)
        confirmed = True
        if conv == 0:
            raw, dec, why = True, False, tr("暗号化されていないため、ディスクのイメージに含めるだけで中身が残ります")
        elif ck and ck.get("status") == "VERIFIED" and conv == FULLY_ENCRYPTED:
            raw, dec = True, bool(plan.get("always_decrypted"))
            why = tr("ディスクを開く鍵を確かめました（鍵の出どころ: {src}）", src=bc.SOURCE_JA.get(ck.get("source"), ck.get("source")))
            if dec:
                why += tr("。復号した状態でも取得します")
        else:
            confirmed = False
            dec, raw = True, _both(plan, v)
            why = _unconfirmed_reason(bl_record, ck, conv)
            if plan.get("mode") == "both":
                why += tr("。設定により、暗号化されたままの部分も取得します")
            elif plan.get("mode") == "size" and raw:
                why += tr("。{gb} GB 未満のため、暗号化されたままの部分も取得します", gb=plan.get("size_gb"))
            elif plan.get("mode") == "size":
                why += tr("。{gb} GB 以上のため、暗号化されたままの部分は読みません", gb=plan.get("size_gb"))
            else:
                why += tr("。暗号化されたままの部分は読みません")
        out.append({"volume": ", ".join(v.get("mount_points") or []) or v.get("suffix") or v["guid_path"],
                    "guid": v["guid_path"], "suffix": v.get("suffix"), "raw": raw, "decrypted": dec, "reason": why,
                    "confirmed": confirmed})
    return out


VERIFY_RETAKE = ("FAIL", "INCOMPLETE")


def after_decrypted(decisions: list[dict], statuses: dict[str, str],
                    verifications: dict[str, str] | None = None) -> list[dict]:
    """A volume whose decrypted part did not complete without errors, or whose image did not pass its verification
    (FAIL / INCOMPLETE), is read as it is on the disk too.  Verification switched off or stopped by the user does not
    add the read."""
    from ..acqlog.report import STATUS_JA, VERIFY_JA
    verifications = verifications or {}
    for d in decisions:
        st = statuses.get(d.get("suffix"))
        vs = verifications.get(d.get("suffix"))
        if not d["decrypted"] or d["raw"]:
            continue
        if st != "COMPLETE":
            d["raw"] = True
            d["reason"] += tr("。復号した状態で完全には取得できなかったため（{status}）、暗号化されたままの部分も取得します",
                              status=STATUS_JA.get(st, st or tr("未実施")))
        elif vs in VERIFY_RETAKE:
            d["raw"] = True
            d["reason"] += tr("。復号した状態のイメージが検証に合格しなかったため（{status}）、暗号化されたままの部分も取得します",
                              status=VERIFY_JA.get(vs, vs))
    return decisions


def decrypted_at_risk(decisions: list[dict], statuses: dict[str, str], verifications: dict[str, str]) -> list[str]:
    """Volumes whose key was not confirmed and whose decrypted image is not a complete, verified copy: once the PC is
    off or the volume is locked they may not be readable again."""
    out = []
    for d in decisions:
        if not d.get("decrypted") or d.get("confirmed", True):
            continue
        st, vs = statuses.get(d.get("suffix")), verifications.get(d.get("suffix"))
        if st != "COMPLETE" or vs in (*VERIFY_RETAKE, "SKIPPED"):
            out.append(d["volume"])
    return out


def rest_ranges(disk_size: int, skipped: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The parts of the disk outside ``skipped`` (offset, length), in order."""
    out, pos = [], 0
    for off, ln in sorted(skipped):
        if off > pos:
            out.append((pos, off - pos))
        pos = max(pos, off + ln)
    if pos < disk_size:
        out.append((pos, disk_size - pos))
    return out


def _vol_name(v: dict) -> str:
    return ", ".join(v.get("mount_points") or []) or v.get("suffix") or v.get("guid_path") or ""


def coverage_problems(disk_size: int, ranges: list[tuple[int, int]], skipped: list[tuple[int, int]]) -> list[str]:
    """The ranges read as they are plus the volume extents taken decrypted must cover the disk once: no gap, no
    overlap, nothing past its end."""
    out, pos = [], 0
    for off, ln in sorted(list(ranges) + list(skipped)):
        if ln <= 0:
            out.append(tr("長さが 0 以下の範囲があります（{offset} バイト目）", offset=off))
        if off > pos:
            out.append(tr("どの取得にも含まれない範囲があります（{start}〜{end} バイト目）", start=pos, end=off))
        elif off < pos:
            out.append(tr("2 回取得する範囲があります（{start}〜{end} バイト目）", start=off, end=min(pos, off + ln)))
        pos = max(pos, off + ln)
    if pos < disk_size:
        out.append(tr("どの取得にも含まれない範囲があります（{start}〜{end} バイト目）", start=pos, end=disk_size))
    elif pos > disk_size:
        out.append(tr("ディスクの終わりを超える範囲があります（{end} バイト目まで、ディスクは {size} バイト）", end=pos, size=disk_size))
    return out


def disk_layout(plan: dict, decisions: list[dict], disk_size: int) -> tuple[list[tuple[int, int]] | None, str]:
    """(ranges, note): None = the whole disk as one image; else the ranges taken as they are on the disk."""
    vols = plan.get("volumes") or []
    skip = [v for v, d in zip(vols, decisions) if not d["raw"]]
    if not skip:
        return None, ""

    def whole(note: str):
        for d in decisions:
            d["raw"] = True
        return None, note
    unknown = [v for v in skip if v.get("offset") is None or not v.get("length")]
    if unknown or not disk_size:
        return whole(tr("ディスク上の位置を 1 か所に決められないボリュームがあるため、ディスク全体を取得します: {vols}",
                        vols=", ".join(_vol_name(v) for v in unknown or skip)))
    extents = [(int(v["offset"]), int(v["length"])) for v in skip]
    ranges = rest_ranges(disk_size, extents)
    bad = coverage_problems(disk_size, ranges, extents)
    if bad:
        return whole(tr("取得する範囲がディスクを過不足なく覆わないため、ディスク全体を取得します: {why}", why="; ".join(bad)))
    return ranges, ""


def decision_line(d: dict) -> str:
    if d["raw"] and d["decrypted"]:
        how = tr("復号済みボリューム＋暗号化のままのディスク")
    elif d["decrypted"]:
        how = tr("復号済みボリューム（暗号化のままの部分は読まない）")
    else:
        how = tr("暗号化のまま（ディスクのイメージに含める）")
    return tr("BitLocker {volume}: {how}　{reason}", volume=d["volume"], how=how, reason=d["reason"])


def join_name(base: str, tail: str) -> str:
    return base + tail if not base or base.endswith(("_", "-")) else f"{base}_{tail}"


def file_numbers(plan: dict, decisions: list[dict], disk_size: int) -> dict:
    """Numbers for the file names in the order of the disk ({offset: n}, {volume suffix: n}); empty when the disk is
    taken whole.  A range that appears later (a decrypted volume failed) starts where a numbered piece starts."""
    import copy
    ds = copy.deepcopy(decisions)
    ranges, _ = disk_layout(plan, ds, disk_size)
    if ranges is None:
        return {}
    pieces = [(off, None) for off, _ in ranges]
    pieces += [(int(v["offset"]), v["suffix"]) for v, d in zip(plan.get("volumes") or [], ds) if not d["raw"]]
    out: dict = {"offsets": {}, "volumes": {}}
    for n, (off, suffix) in enumerate(sorted(pieces, key=lambda x: x[0]), 1):
        out["offsets"][off] = n
        if suffix is not None:
            out["volumes"][suffix] = n
    return out


def volume_tail(suffix: str, n: int | None) -> str:
    return f"{n}_{suffix}_{DECRYPTED_TAIL}" if n else f"{suffix}_{DECRYPTED_TAIL}"


def range_tail(n: int) -> str:
    return f"{n}_{DISK_TAIL}"


def range_name(n: int, offset: int, length: int) -> str:
    from ..acqlog.report import human
    return tr("番号 {n} ディスクの残りの部分（{offset} バイト目から {size}）", n=n, offset=offset, size=human(length))


def volume_name(label: str, n: int | None) -> str:
    return tr("番号 {n} 復号済みボリューム {label}", n=n, label=label) if n else tr("復号済みボリューム {label}", label=label)


def sector_size(r: dict) -> int | None:
    s = (r.get("spec") or {}).get("source") or {}
    v = (r.get("disk_layout") or {}).get("logical_sector_size") or (s.get("fingerprint") or {}).get("logical_sector_size") \
        or next((p.get("sector_size") for p in r.get("range_parts") or [] if p.get("sector_size")), None)
    return int(v) if v else None


def sector_text(offset: int, length: int, ss: int | None) -> str:
    if not ss:
        return tr("セクタ 不明")
    if offset % ss or length % ss:
        return tr("セクタの境目に揃っていません")
    first = offset // ss
    return tr("セクタ {first}〜{last}（{count} セクタ）", first=first, last=first + length // ss - 1, count=length // ss)


def position_text(value) -> str:
    """Offset or length for the text logs: 0 stays 0, unknown is a dash (the JSON keeps null)."""
    return "-" if value is None else str(value)


def omitted_bytes(r: dict) -> int | None:
    """Bytes of the disk not read as they are (the encrypted form of volumes taken only decrypted)."""
    rng = r.get("bitlocker_ranges")
    size = ((r.get("bitlocker_plan") or {}).get("disk_size") or ((r.get("spec") or {}).get("source") or {}).get("size"))
    if not rng or not size:
        return None
    return max(0, int(size) - sum(int(x["length"]) for x in rng))


def coverage_lines(r: dict) -> list[str]:
    """Which part of the disk went where: the ranges read as they are, the volumes taken decrypted, each with its
    files and result.  Volumes whose position is not known are listed apart, never at a guessed place."""
    from ..acqlog.report import STATUS_JA, VERIFY_JA, human
    plan = r.get("bitlocker_plan") or {}
    rows = []
    for i, x in enumerate(r.get("bitlocker_ranges") or [], 1):
        part = next((p for p in r.get("range_parts") or [] if p.get("offset") == x["offset"]), {})
        rows.append((int(x["offset"]), int(x["length"]), x.get("number") or i, tr("元のまま（暗号化のまま）"), part))
    decisions = {d.get("suffix"): d for d in r.get("bitlocker_decisions") or []}
    unknown = []
    for v in plan.get("volumes") or []:
        d = decisions.get(v.get("suffix")) or {}
        part = next((p for p in r.get("volume_parts") or [] if p.get("suffix") == v.get("suffix")), {})
        how = tr("復号済み＋元のまま") if d.get("raw") and d.get("decrypted") else \
            tr("復号済み") if d.get("decrypted") else tr("元のまま（ディスクのイメージに含む）")
        if v.get("offset") is None or not v.get("length"):
            unknown.append((v, how, part))
        elif d.get("decrypted"):
            rows.append((int(v["offset"]), int(v["length"]), part.get("number"),
                         how + f"  {v.get('volume') or _vol_name(v)}", part))
    if not rows and not unknown:
        return []
    ss = sector_size(r)
    out = [tr("  ファイルの番号とディスク上の位置（ディスク上の順。1 セクタ {ss} バイト、終わりのセクタも含む）:",
              ss=ss or tr("不明"))]
    for off, ln, n, how, part in sorted(rows, key=lambda x: x[0]):
        files = ", ".join(os.path.basename(f) for f in part.get("output_files") or []) or "-"
        st, vs = part.get("status"), (part.get("verification") or {}).get("status")
        out.append(tr("    {num}  {sectors}  {size}  {how}  → {files}  {status} / 検証 {ver}",
                      num=tr("番号 {n}", n=n) if n else tr("番号なし"), sectors=sector_text(off, ln, ss),
                      size=human(ln), how=how, files=files, status=STATUS_JA.get(st, st or "-"),
                      ver=VERIFY_JA.get(vs, vs or "-")))
    for v, how, part in unknown:
        files = ", ".join(os.path.basename(f) for f in part.get("output_files") or []) or "-"
        out.append(tr("    位置不明  {volume}（{size}）  {how}  → {files}", volume=v.get("volume") or _vol_name(v),
                      size=human(v.get("size")), how=how, files=files))
    return out


def plan_summary(plan: dict) -> dict:
    """Plan without the per-volume fingerprints (for the result record)."""
    return {"mode": plan.get("mode", DEFAULT_MODE), "size_gb": plan.get("size_gb"), "disk_size": plan.get("disk_size"),
            "volumes": [{"volume": ", ".join(v.get("mount_points") or []) or v.get("guid_path"), "suffix": v.get("suffix"),
                         "size": v.get("size"), "offset": v.get("offset"), "length": v.get("length")}
                        for v in plan.get("volumes", [])]}


def _disk(plan: dict, disk_size: int | None) -> int:
    return int(disk_size if disk_size is not None else plan.get("disk_size") or 0)


def normal_total(plan: dict, disk_size: int | None = None) -> int:
    """Uncompressed bytes when nothing fails and no key can be confirmed: the disk once, plus the volumes read both
    ways.  A volume whose encrypted form may be left out but whose place on the disk is not known makes the whole disk
    be read besides every decrypted volume."""
    disk = _disk(plan, disk_size)
    vols = plan.get("volumes") or []
    both = [v for v in vols if plan.get("always_decrypted") or _both(plan, v)]
    if any(v.get("offset") is None or not v.get("length") for v in vols if v not in both):
        both = vols
    return disk + sum(int(v.get("size") or 0) for v in both)


def max_total(plan: dict, disk_size: int | None = None) -> int:
    """Uncompressed bytes at most, whatever happens during the job (a decrypted volume that fails or does not pass its
    verification makes its encrypted form be read too): the disk once plus every volume decrypted."""
    return _disk(plan, disk_size) + sum(int(v.get("size") or 0) for v in plan.get("volumes") or [])


def _spec_plan(spec: dict):
    plan = spec.get("bitlocker_plan")
    if not plan or plan.get("choice") != AUTO:
        return None, 0
    return plan, int((spec.get("source") or {}).get("size") or plan.get("disk_size") or 0)


def plan_total_size(spec: dict) -> int | None:
    """Uncompressed bytes the plan writes when nothing fails (None without a plan)."""
    plan, disk = _spec_plan(spec)
    return None if plan is None else normal_total(plan, disk)


def plan_max_size(spec: dict) -> int | None:
    """Uncompressed bytes the plan writes at most (None without a plan)."""
    plan, disk = _spec_plan(spec)
    return None if plan is None else max_total(plan, disk)


def estimate_seconds(total: int, read_mb: int, write_mb: int) -> float:
    return total / (max(1, min(read_mb, write_mb)) * MB)
