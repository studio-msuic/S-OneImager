"""What S-One Imager copies, and the engine jobs that copy it (no GUI).

Every internal disk is copied whole (E01, verified by re-reading).  Unlocked BitLocker
volumes are also copied in their decrypted form and their recovery keys are saved, so
the copy can be read without this PC.  Nothing here asks the user anything.
"""
from __future__ import annotations

import hashlib
import os
import re
import socket
import time
from dataclasses import dataclass, field

from simager import config
from simager.device import bitlocker_plan as bp
from simager.device import enumerate as en
from simager.device.sources import disk_source, scan  # noqa: F401
from simager.engine import job as jobmod
from simager.safety import checks
from simager.winapi import kernel as k

import soneimager

from . import work_dir
from .i18n import tr

CARD_BUSES = {"SD", "MMC"}
NOT_LOCAL_BUSES = {"iSCSI", "FibreChannel", "Virtual", "FileBackedVirtual", "Spaces", "NVMeoF"}
FAT_SEGMENT = 4095 << 20
DEFAULT_WAY = "both"


@dataclass
class Target:
    disk: object
    spec: dict
    size: int


@dataclass
class OrgSetting:
    """How the BitLocker way was decided, for the record."""
    path: str = ""
    state: str = "none"            # none | ok | broken | invalid | unreadable
    problem: str = ""
    sha256: str = ""
    mode: str = DEFAULT_WAY
    size_gb: int = 1000
    from_file: bool = False
    container_hashes: bool = True


@dataclass
class Plan:
    targets: list[Target] = field(default_factory=list)
    excluded: list[tuple[object, str]] = field(default_factory=list)
    out_dir: str = ""
    need: int = 0
    free: int | None = None
    filesystem: str | None = None
    problem: str = ""
    details: list[str] = field(default_factory=list)
    org: OrgSetting = field(default_factory=OrgSetting)
    notes: dict = field(default_factory=dict)          # disk number -> BitLocker notes found before the start
    cautions: list[str] = field(default_factory=list)  # for the person in charge; the end is shown with a caution
    app_disks: dict = field(default_factory=dict)      # disk number -> identity of the USB drive at the scan

    @property
    def may_omit(self) -> bool:
        """With this setting, the encrypted form of a BitLocker volume may be left out (no whole-disk image)."""
        return any(t.spec.get("bitlocker_plan") and may_omit(t.spec["bitlocker_plan"]) for t in self.targets)


def external(d) -> bool:
    """A disk that is not part of the PC: USB, a card in a reader, removable media.  The disk Windows runs from never
    is; an SD / MMC disk that is not removable is built-in storage (eMMC)."""
    if getattr(d, "is_system", False):
        return False
    if d.bus_type == "USB" or d.removable:
        return True
    return d.bus_type in CARD_BUSES and d.removable is not False


def started_from_usb(app_root: str, resolver=None, query=None) -> bool:
    """The program runs from a USB drive (or other disk that is not part of the PC).  False when it cannot be told:
    nothing is then written next to the program before the plan is made."""
    try:
        loc = (resolver or checks.Resolver()).resolve(app_root)
        nums = sorted(loc.disk_numbers or []) if loc.kind == "local" else []
        if not nums:
            return False
        q = query or en.query_disk
        return all(external(q(n)) for n in nums)
    except Exception:
        return False


def exclusion(d, app_disks: set[int]) -> str:
    """Why a disk is not copied ('' = it is copied)."""
    if d.number in app_disks:
        return tr("このプログラムと保存先の USB")
    if d.bus_type in NOT_LOCAL_BUSES:
        return tr("仮想・ネットワークのディスク（{bus}）", bus=d.bus_type)
    if external(d):
        return tr("取り外しできる媒体") if d.removable and d.bus_type not in ("USB", *CARD_BUSES) else \
            tr("外付け（{bus}）", bus=d.bus_type)
    if not d.size:
        return tr("媒体が入っていない")
    return ""


def identity(d) -> tuple:
    return (d.serial or "", int(d.size or 0), getattr(d, "unique_id_digest", "") or "")


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "", text or "")[:24]


def out_dir_for(app_root: str, when: float | None = None) -> str:
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(when))
    host = safe_name(socket.gethostname())
    return os.path.join(os.path.dirname(os.path.normpath(app_root)), f"OneImager_{host + '_' if host else ''}{stamp}")


def bitlocker_way(app_root: str | None = None) -> OrgSetting:
    """The way for volumes whose key cannot be confirmed, read once before the start: org_settings.json next to the
    program, else every part is taken (``DEFAULT_WAY``).  A file that cannot be read or holds a wrong value never makes
    less be taken: the default is used and the problem is recorded."""
    org = OrgSetting(path=soneimager.org_settings_path(app_root), size_gb=int(config.DEFAULTS["bitlocker_size_gb"]))
    try:
        with open(org.path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return org
    except OSError as e:
        org.state, org.problem = "unreadable", tr("{p} を読めません（{e}）", p=org.path, e=e)
        return org
    org.sha256 = hashlib.sha256(data).hexdigest()
    try:
        raw, problem = config.parse_org_bytes(data, org.path)
    except Exception as e:
        raw, problem = None, f"{type(e).__name__}: {e}"
    if raw is None:
        org.state, org.problem = ("broken" if problem else "none"), problem
        return org
    if "verify_container_hashes" in raw and config.org_value_ok("verify_container_hashes", raw["verify_container_hashes"]):
        org.container_hashes = raw["verify_container_hashes"]
    bad = [k for k in ("bitlocker_unconfirmed", "bitlocker_size_gb") if k in raw and not config.org_value_ok(k, raw[k])]
    if bad:
        org.state = "invalid"
        org.problem = tr("{p} の次の項目は使えないため、既定の取り方にしました: {items}", p=org.path, items=", ".join(bad))
        return org
    org.state = "ok"
    if "bitlocker_unconfirmed" in raw:
        org.mode, org.from_file = raw["bitlocker_unconfirmed"], True
    if "bitlocker_size_gb" in raw:
        org.size_gb = int(raw["bitlocker_size_gb"])
    return org


def may_omit(bl: dict) -> bool:
    """Some volume's encrypted form is left out when its key cannot be confirmed."""
    return bl.get("mode") != "both" and any(not bp._both(bl, v) for v in bl.get("volumes") or [])


def bitlocker_plan_for(src: dict, d, vols, disks, provider=None, org: OrgSetting | None = None) -> tuple[dict | None, list]:
    """Every unlocked BitLocker volume of the disk is also taken decrypted, so the decryption ends within the owner's
    run; whether its encrypted form is also read when its key cannot be confirmed follows ``org``."""
    targets = bp.targets_for_source(src, vols)
    if not targets:
        return None, []
    states, items = bp.evaluate(targets, provider)
    readable = bp.readable(states)
    if not readable:
        return None, items
    org = org or bitlocker_way()
    plan = bp.make_plan(readable, vols, disks, int(src.get("size") or 0), d.number, org.mode, org.size_gb,
                        always_decrypted=True)
    return plan, items


def make_spec(src: dict, out_dir: str, base: str, segment: int, work_dir: str) -> dict:
    s = config.DEFAULTS
    return {
        "source": src,
        "output": {"format": "E01", "dest_dir": out_dir, "base_name": base, "compression": "deflate", "level": 1,
                   "segment_size": segment},
        "perf": {"block_size": s["block_mb"] << 20, "queue_depth": s["queue_depth"], "workers": s["workers"],
                 "buffer_mb": s["buffer_mb"], "auto_tune": True},
        "hashes": list(config.DEFAULTS["hashes"]),
        "verify": True,
        "verify_independent": True,
        "memory_first": {"enabled": False},
        "bitlocker_keys": True,
        "case": {"case_number": "", "evidence_number": base, "examiner": "", "description": "Full disk copy",
                 "notes": f"PhysicalDrive{src['fingerprint']['number']}"},
        "work_dir": work_dir,
        "log_dir": out_dir,
    }


def build(disks, vols, app_root: str, resolver=None, provider=None, dest_info=None, when: float | None = None) -> Plan:
    res = resolver or checks.Resolver()
    dest_info = dest_info or jobmod._dest_volume_info
    plan = Plan(out_dir=out_dir_for(app_root, when))
    loc = res.resolve(app_root)
    app_disks = set(loc.disk_numbers or []) if loc.kind == "local" else set()
    plan.app_disks = {d.number: identity(d) for d in disks if d.number in app_disks}
    if not app_disks or not all(n in {d.number for d in disks if external(d)} for n in app_disks):
        plan.problem = tr("このプログラムは、パソコンに差した USB から起動してください。")
        plan.details.append(tr("起動場所: {path}（物理ディスク {disks}）", path=app_root,
                               disks=", ".join(map(str, sorted(app_disks))) or tr("不明")))
        return plan
    plan.filesystem, plan.free = dest_info(plan.out_dir)
    segment = FAT_SEGMENT if (plan.filesystem or "").upper() in jobmod.FAT_NAMES else config.DEFAULTS["segment_mb"] << 20
    work = work_dir(app_root)
    plan.org = bitlocker_way(app_root)
    for d in sorted(disks, key=lambda x: x.number):
        why = exclusion(d, app_disks)
        if why:
            plan.excluded.append((d, why))
            if getattr(d, "is_system", False) and d.number not in app_disks:
                plan.cautions.append(tr("Windows が入っているディスク（PhysicalDrive{n}）をコピーしていません（{why}）",
                                        n=d.number, why=why))
            continue
        src = disk_source(d, vols)
        spec = make_spec(src, plan.out_dir, f"Disk{d.number}", segment, work)
        spec["verify_container_hashes"] = plan.org.container_hashes
        spec["bitlocker_targets"] = bp.targets_for_source(src, vols)
        bl, items = bitlocker_plan_for(src, d, vols, disks, provider, plan.org)
        if bl:
            spec["bitlocker_plan"] = bl
        notes = [f"{it.label}: {it.message}" for it in items if it.status != checks.SAFE]
        if notes:
            plan.notes[d.number] = notes
        size = bp.plan_max_size(spec) or int(d.size or 0)
        plan.targets.append(Target(d, spec, size))
        plan.need += size
    if not plan.targets:
        plan.problem = tr("コピーするディスクが見つかりませんでした。")
        plan.details += [f"PhysicalDrive{d.number} {d.model}: {why}" for d, why in plan.excluded]
        return plan
    if plan.free is not None and plan.free < plan.need:
        plan.problem = tr("この USB では空きが足りません。{need} 以上空いている USB に替えてください（この USB の空き: {free}）。",
                          need=gb(plan.need), free=gb(plan.free))
    return plan


def gb(n: int | None) -> str:
    if n is None:
        return tr("不明")
    return f"{n / 1e9:,.0f} GB" if n >= 10e9 else f"{n / 1e9:,.1f} GB"


def recheck(plan: Plan, app_root: str, resolver=None, inventory=None, dest_info=None) -> tuple[list[str], bool]:
    """Just before anything is written: is it still the same USB drive with enough space, and are the disks to copy the
    same as when the program started?  (problems as text, empty = may go on; whether it is the same USB drive)."""
    res = resolver or checks.Resolver()
    dest_info = dest_info or jobmod._dest_volume_info
    inventory = inventory or en.inventory
    out: list[str] = []
    try:
        disks, _vols = inventory()
    except Exception as e:
        return [tr("ディスクの一覧を読み直せませんでした: {err}", err=f"{type(e).__name__}: {e}")], False
    by_num = {d.number: d for d in disks}
    loc = res.resolve(app_root)
    now = set(loc.disk_numbers or []) if loc.kind == "local" else set()
    if now != set(plan.app_disks) or any(n not in by_num or identity(by_num[n]) != ident
                                         for n, ident in plan.app_disks.items()):
        out.append(tr("保存先の USB が、起動したときと同じ USB であることを確かめられません（起動時: 物理ディスク {before}／今: {now}）",
                      before=", ".join(map(str, sorted(plan.app_disks))) or "-", now=", ".join(map(str, sorted(now))) or "-"))
        return out, False
    targets = {t.disk.number: identity(t.disk) for t in plan.targets}
    current = {d.number: identity(d) for d in disks if not exclusion(d, now)}
    if current != targets:
        out.append(tr("起動したときと、コピーするディスクが変わっています（起動時: {before}／今: {now}）",
                      before=", ".join(f"PhysicalDrive{n}" for n in sorted(targets)) or "-",
                      now=", ".join(f"PhysicalDrive{n}" for n in sorted(current)) or "-"))
    try:
        _fs, free = dest_info(plan.out_dir)
    except Exception:
        free = None
    if free is not None and free < plan.need:
        out.append(tr("USB の空きが足りなくなりました（必要 {need}／空き {free}）", need=gb(plan.need), free=gb(free)))
    return out, True


def dest_changed(plan: Plan, app_root: str, dest_id: dict | None, resolver=None, inventory=None, volume=None) -> str:
    """Before each disk and before the final record: is the destination still the same USB drive (its volume, and the
    physical disk the program runs from)?  The problem as text, '' when it is the same."""
    from simager.engine.dest_guard import same_volume, volume_id
    volume = volume or volume_id
    if not dest_id or not same_volume(dest_id, volume(plan.out_dir)):
        return tr("保存先の USB が、始めたときと同じ USB であることを確かめられません")
    res = resolver or checks.Resolver()
    inventory = inventory or en.inventory
    try:
        disks, _vols = inventory()
    except Exception as e:
        return tr("ディスクの一覧を読み直せませんでした: {err}", err=f"{type(e).__name__}: {e}")
    by_num = {d.number: d for d in disks}
    loc = res.resolve(app_root)
    now = set(loc.disk_numbers or []) if loc.kind == "local" else set()
    if now != set(plan.app_disks) or any(n not in by_num or identity(by_num[n]) != ident for n, ident in plan.app_disks.items()):
        return tr("保存先の USB が、始めたときと同じ USB であることを確かめられません")
    return ""


def preflight(plan: Plan, resolver=None) -> list[str]:
    """Every safety check of every job, before anything is written; the non-SAFE rows (empty = may start)."""
    bad: list[str] = []
    for t in plan.targets:
        spec = t.spec
        src_spec, _ = jobmod.build_source_spec(spec)
        rep = checks.run_checks(src_spec, [spec["output"]["dest_dir"]], jobmod.work_paths(spec), resolver,
                                jobmod.planned_outputs(spec))
        rep.items += jobmod.name_check_items(spec)
        for it in rep.items:
            if it.status in (checks.UNSAFE, checks.UNKNOWN):
                bad.append(f"PhysicalDrive{t.disk.number}: {it.category} / {it.label}: {it.message}")
    return bad


def job_units(spec: dict, size: int) -> int:
    """Bytes the job reads: the copy, and the same again when it is verified."""
    return size * (2 if spec.get("verify") else 1)


class Progress:
    """One bar over several jobs, each made of copy and verify passes over one or more parts."""

    def __init__(self, units: list[int], verify: list[bool] | None = None):
        self.units = list(units)
        self.verify = list(verify) if verify is not None else [True] * len(self.units)
        self.total = max(1, sum(self.units))
        self.job = 0
        self._before = 0
        self._seg = None
        self._seg_done = 0
        self._cur = 0
        self.phase = "copy"
        self.started = time.time()

    def start_job(self, i: int) -> None:
        self.job = i
        self._before = sum(self.units[:i])
        self._seg, self._seg_done, self._cur = None, 0, 0
        self.phase = "copy"

    def event(self, ev: dict) -> None:
        t = ev.get("type")
        if t == "parts_planned" and ev.get("bytes") and self.job < len(self.units):
            self.units[self.job] = int(ev["bytes"]) * (2 if self.verify[self.job] else 1)
            self.total = max(1, sum(self.units))
            return
        if t in ("progress", "verify_progress"):
            self.phase = "copy" if t == "progress" else "verify"
        if t == "progress":
            key, done, tot = ("copy", ev.get("total")), ev.get("bytes_done", 0), ev.get("total") or 0
        elif t == "verify_progress":
            key, done, tot = ("verify", ev.get("total")), ev.get("bytes", 0), ev.get("total") or 0
        else:
            return
        if key != self._seg or done < self._cur:
            if self._seg is not None:
                self._seg_done += self._seg[1] or 0
            self._seg = key
        self._cur = min(done, tot) if tot else done

    def finish_job(self) -> None:
        self._before = sum(self.units[:self.job + 1])
        self._seg, self._seg_done, self._cur = None, 0, 0

    @property
    def done(self) -> int:
        inside = min(self.units[self.job] if self.job < len(self.units) else 0, self._seg_done + self._cur)
        return min(self.total, self._before + inside)

    @property
    def fraction(self) -> float:
        return self.done / self.total

    def remaining(self, now: float | None = None) -> float | None:
        el = (now or time.time()) - self.started
        f = self.fraction
        if el < 20 or f < 0.005:
            return None
        return el * (1 - f) / f
