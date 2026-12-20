"""S-One Imager: which disks are copied, the plan's checks, the record, the progress bar, and the window end to end."""
import os
import sys
import time
from types import SimpleNamespace

import pytest

from soneimager import plan as pl
from soneimager import record as rc
from simager.safety.paths import Location

GB = 10 ** 9


def disk(n, bus="NVMe", size=512 * GB, removable=False, model="M"):
    return SimpleNamespace(number=n, bus_type=bus, size=size, removable=removable, model=model, serial=f"S{n}",
                           path=f"\\\\.\\PhysicalDrive{n}")


class Res:
    def __init__(self, app_disks):
        self.app_disks = app_disks

    def resolve(self, path):
        return Location(path=path, kind="local", disk_numbers=list(self.app_disks))


@pytest.fixture(autouse=True)
def no_org_file(monkeypatch, tmp_path):
    import soneimager
    path = str(tmp_path / "org" / "org_settings.json")
    monkeypatch.setattr(soneimager, "org_settings_path", lambda root=None: path)
    return path


@pytest.fixture
def fake_sources(monkeypatch):
    def src(d, vols):
        return {"kind": "disk", "mode": "disk", "fingerprint": {"number": d.number}, "size": d.size,
                "label": f"PhysicalDrive{d.number}"}
    monkeypatch.setattr(pl, "disk_source", src)
    monkeypatch.setattr(pl, "bitlocker_plan_for", lambda *a, **k: (None, []))


def build(disks, app_disks=(9,), free=4000 * GB, fs="exFAT"):
    if 9 in app_disks and not any(d.number == 9 for d in disks):
        disks = disks + [disk(9, "USB", 64 * GB)]
    return pl.build(disks, [], "E:\\S-OneImager", resolver=Res(app_disks), dest_info=lambda p: (fs, free),
                    when=time.mktime((2026, 12, 5, 18, 30, 12, 0, 0, -1)))


def test_copies_internal_disks_only(fake_sources):
    p = build([disk(0), disk(1, "SATA"), disk(2, "USB"), disk(3, "FileBackedVirtual"), disk(4, "SD", removable=True),
               disk(5, "SATA", size=0), disk(9, "USB", 64 * GB)])
    assert [t.disk.number for t in p.targets] == [0, 1]
    why = {d.number: w for d, w in p.excluded}
    assert set(why) == {2, 3, 4, 5, 9}
    assert "USB" in why[9] and "このプログラム" in why[9]
    assert not p.problem
    assert p.need == 1024 * GB
    assert p.out_dir.startswith("E:\\OneImager_") and p.out_dir.endswith("_20261205_183012")
    spec = p.targets[0].spec
    assert spec["output"]["dest_dir"] == p.out_dir and spec["log_dir"] == p.out_dir
    assert spec["output"]["format"] == "E01" and spec["output"]["base_name"] == "Disk0"
    assert spec["verify"] and spec["bitlocker_keys"] and not spec["memory_first"]["enabled"]


def test_must_run_from_usb(fake_sources):
    p = build([disk(0), disk(1, "SATA")], app_disks=(0,))
    assert "USB から起動" in p.problem and not p.targets


def test_not_enough_space(fake_sources):
    p = build([disk(0)], free=256 * GB)
    assert "空きが足りません" in p.problem and "512 GB" in p.problem and "256 GB" in p.problem


def test_fat32_uses_4gib_segments(fake_sources):
    p = build([disk(0, size=8 * GB)], fs="FAT32")
    assert p.targets[0].spec["output"]["segment_size"] == 4095 << 20
    p = build([disk(0, size=8 * GB)], fs="NTFS")
    assert p.targets[0].spec["output"]["segment_size"] > 4095 << 20


def test_nothing_to_copy(fake_sources):
    p = build([disk(9, "USB")])
    assert "見つかりませんでした" in p.problem


@pytest.mark.parametrize("always, need", [(True, 912 * GB), (False, 912 * GB)])
def test_bitlocker_volumes_add_to_needed_space(monkeypatch, always, need):
    monkeypatch.setattr(pl, "disk_source", lambda d, v: {"kind": "disk", "fingerprint": {"number": d.number},
                                                          "size": d.size})
    bl = {"choice": "AUTO", "mode": "auto", "size_gb": 300, "always_decrypted": always,
          "volumes": [{"size": 400 * GB, "suffix": "C", "mount_points": ["C:\\"]}]}
    monkeypatch.setattr(pl, "bitlocker_plan_for", lambda *a, **k: (bl, []))
    p = build([disk(0)])
    assert p.targets[0].spec["bitlocker_plan"] is bl
    assert p.need == need
    lines = rc.header(p, "E:\\S-OneImager", "2026-12-05 18:30:12")
    assert any("BitLocker: C:\\。" in x and "Disk0.bitlocker.txt" in x for x in lines)
    assert any("Disk0.<ドライブ>.fvek" in x and "どのボリュームも復号した状態でも保存します" in x for x in lines)
    assert any(x.strip().startswith("鍵を確かめられないとき: ") for x in lines)
    assert any("予定: 鍵を確かめられないボリュームがあると" in x for x in lines) and p.may_omit
    assert not any("ディスク全体をセクタ単位で E01" in x for x in lines)


def test_record_has_one_line_per_bitlocker_key_check():
    r = {"bitlocker": {"key_checks": [
        {"volume": "C:\\", "status": "VERIFIED", "source": "ClearKey", "fvek_file": "E:\\out\\Disk0.C.fvek"},
        {"volume": "D:\\", "status": "NOT_FOUND", "source": None, "fvek_file": None}]},
         "bitlocker_decisions": [{"volume": "D:\\", "raw": False, "decrypted": True, "reason": "鍵なし"}]}
    lines = rc.key_lines(r)
    assert lines[0] == "BitLocker C:\\: ディスクを開く鍵 確認済み（クリアキー（保護オフ））→ Disk0.C.fvek"
    assert lines[1] == "BitLocker D:\\: ディスクを開く鍵 鍵が見つからない"
    assert lines[2] == "BitLocker D:\\: 復号済みボリューム（暗号化のままの部分は読まない）　鍵なし"
    assert rc.key_lines(None) == [] and rc.key_lines({"bitlocker": {}}) == []


def test_bitlocker_plan_uses_every_unlocked_volume_and_the_org_setting(monkeypatch):
    from simager import config
    from simager.device import bitlocker_plan as bp
    st = lambda g, locked, bl=True: SimpleNamespace(guid_path=g, is_bitlocker=bl, locked=locked, size=100 * GB,
                                                    converting=False, has_numerical=True, unlocked_by_signature=False)
    states = [st("\\\\?\\Volume{a}\\", False), st("\\\\?\\Volume{b}\\", True), st("\\\\?\\Volume{c}\\", False, False)]
    monkeypatch.setattr(bp, "targets_for_source", lambda s, v: [{"guid_path": "x"}])
    monkeypatch.setattr(bp, "evaluate", lambda t, p=None: (states, []))
    seen = {}

    def make_plan(chosen, vols, disks, disk_size, disk_number, mode, size_gb, always_decrypted=False):
        seen.update(chosen=[s.guid_path for s in chosen], size=disk_size, number=disk_number, mode=mode, gb=size_gb,
                    always=always_decrypted)
        return {"choice": "AUTO", "volumes": []}
    monkeypatch.setattr(bp, "make_plan", make_plan)
    plan, _ = pl.bitlocker_plan_for({"size": 500 * GB}, disk(3), [], [])
    assert plan["choice"] == "AUTO"
    assert seen == {"chosen": ["\\\\?\\Volume{a}\\"], "size": 500 * GB, "number": 3, "mode": "both", "gb": 1000,
                    "always": True}
    pl.bitlocker_plan_for({"size": 500 * GB}, disk(3), [], [], org=pl.OrgSetting(mode="size", size_gb=300))
    assert (seen["mode"], seen["gb"]) == ("size", 300)


def test_progress_over_jobs_and_passes():
    pr = pl.Progress([200, 100])
    pr.start_job(0)
    pr.event({"type": "progress", "bytes_done": 50, "total": 100})
    assert pr.done == 50
    pr.event({"type": "progress", "bytes_done": 100, "total": 100})
    pr.event({"type": "verify_progress", "bytes": 40, "total": 100})
    assert pr.done == 140
    pr.event({"type": "log", "message": "x"})
    assert pr.done == 140
    pr.finish_job()
    assert pr.done == 200
    pr.start_job(1)
    pr.event({"type": "progress", "bytes_done": 25, "total": 50})
    assert pr.done == 225 and abs(pr.fraction - 0.75) < 1e-9
    assert pr.remaining(now=pr.started + 5) is None
    assert pr.remaining(now=pr.started + 75) == pytest.approx(25.0)


def test_progress_bitlocker_parts():
    pr = pl.Progress([(500 + 400) * 2])
    pr.start_job(0)
    for kind, tot in (("progress", 500), ("verify_progress", 500), ("progress", 400)):
        key = "bytes_done" if kind == "progress" else "bytes"
        pr.event({"type": kind, key: tot, "total": tot})
    assert pr.done == 1400
    pr.event({"type": "verify_progress", "bytes": 400, "total": 400})
    assert pr.done == 1800 and pr.fraction == 1.0


def test_record_lines(fake_sources, tmp_path):
    p = build([disk(0), disk(9, "USB")])
    r = rc.Record(str(tmp_path))
    r.write(rc.header(p, "E:\\S-OneImager", "2026-12-05 18:30:12"))
    r.event("pressed")
    t = p.targets[0]
    r.event(rc.result_line(t, {"status": "COMPLETE", "verification": {"status": "PASS"},
                               "output_files": ["E:\\x\\Disk0.E01"]}))
    body = open(r.path, encoding="utf-8-sig").read()
    assert "PhysicalDrive0" in body and "Disk0.E01" in body and "PASS" in body
    assert "コピーしないディスク" in body and "このプログラムと保存先の USB" in body
    assert rc.succeeded({"status": "COMPLETE_WITH_ERRORS", "verification": {"status": "PASS"}})
    assert rc.outcome({"status": "COMPLETE_WITH_ERRORS", "verification": {"status": "PASS"}}) == rc.CAUTION
    assert rc.outcome({"status": "COMPLETE", "verification": {"status": "PASS"}}) == rc.OK
    assert not rc.succeeded({"status": "COMPLETE", "verification": {"status": "FAIL"}})
    assert not rc.succeeded(None)


# ---------------------------------------------------------------- window (offscreen) with the real engine
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qapp():
    QtW = pytest.importorskip("PySide6.QtWidgets")
    yield QtW.QApplication.instance() or QtW.QApplication([])


def wait(app, cond, timeout=180):
    t = time.time()
    while not cond():
        app.processEvents()
        time.sleep(0.02)
        if time.time() - t > timeout:
            raise TimeoutError
    app.processEvents()


def image_plan(images, tmp_path):
    out = str(tmp_path / "OneImager_test")
    p = pl.Plan(out_dir=out, need=sum(i["size"] for i in images), free=10 * GB, filesystem="NTFS")
    for n, img in enumerate(images):
        spec = pl.make_spec({"kind": "image", "mode": "image", "image_paths": [img["path"]], "label": f"img{n}",
                             "fingerprint": {"number": n}}, out, f"Disk{n}", 0, str(tmp_path / "work"))
        spec["perf"].update(block_size=1 << 20, buffer_mb=32, workers=2, auto_tune=False)
        spec["bitlocker_keys"] = False
        p.targets.append(pl.Target(SimpleNamespace(number=n, model="img", serial="-", size=img["size"], bus_type="NVMe"),
                                   spec, img["size"]))
    return p


def open_window(qapp, monkeypatch, plan):
    from soneimager import window as pw
    monkeypatch.setattr(pw.ProvisionWindow, "_scan", lambda self: self._scanned(plan, None))
    monkeypatch.setattr(pl, "preflight", lambda p, resolver=None: [])
    monkeypatch.setattr(pl, "recheck", lambda p, root, *a, **k: ([], True))
    monkeypatch.setattr(pl, "dest_changed", lambda *a, **k: "")
    monkeypatch.setattr(pw, "log_dir", lambda: os.path.join(os.path.dirname(plan.out_dir), "logs"))
    w = pw.ProvisionWindow(app_root="E:\\S-OneImager")
    w.show()
    return w


def test_window_copies_every_disk_and_records(qapp, image_file, tmp_path, monkeypatch):
    imgs = [image_file(6 << 20, seed=1, name="a.raw"), image_file(4 << 20, seed=2, name="b.raw")]
    plan = image_plan(imgs, tmp_path)
    w = open_window(qapp, monkeypatch, plan)
    assert w.btn.isEnabled() and w.btn.text() == "ディスクの完全コピーを作成します"
    assert "2 台" in w.lbl_info.text()
    w.btn.click()
    assert w.awake.active
    wait(qapp, lambda: w.proc is None and len(w.results) == 2 and w.lbl_msg.isVisible())
    assert not w.awake.active
    assert w.lbl_title.text() == "完全コピーを作成しました"
    assert "USB を抜いて提出" in w.lbl_msg.text()
    assert w.bar.value() == 1000
    for n in (0, 1):
        assert os.path.exists(os.path.join(plan.out_dir, f"Disk{n}.E01"))
    assert all(r["verification"]["status"] == "PASS" for r in w.results)
    body = open(os.path.join(plan.out_dir, rc.RECORD_NAME), encoding="utf-8-sig").read()
    assert "が押されました" in body and body.count("PASS") >= 2 and "すべて終了しました" in body
    w.close()


def test_window_credit_opens_about(qapp, monkeypatch, tmp_path):
    from simager.gui import about
    shown = []
    monkeypatch.setattr(about.AboutDialog, "exec", lambda self: shown.append(self) or 0)
    w = open_window(qapp, monkeypatch, pl.Plan(out_dir=str(tmp_path / "x"), problem="x"))
    assert w.btn_credit.text() == "© 2026 msuic" and not w.btn_credit.icon().isNull()
    w.btn_credit.click()
    d = shown[0]
    assert d.windowTitle() == "S-One Imager について" and about.COPYRIGHT in d.lines
    assert d.lines[0] == "ボタン 1 つでディスクの完全コピー" and not d.logo.pixmap().isNull()
    w.close()


def test_window_problem_disables_button(qapp, monkeypatch, tmp_path):
    p = pl.Plan(out_dir=str(tmp_path / "x"), problem="この USB では空きが足りません。")
    w = open_window(qapp, monkeypatch, p)
    assert not w.btn.isEnabled()
    assert w.lbl_msg.isVisible() and "空きが足りません" in w.lbl_msg.text()
    w.close()


def test_window_goes_on_after_a_failed_disk_while_the_usb_drive_is_fine(qapp, image_file, tmp_path, monkeypatch):
    imgs = [image_file(4 << 20, seed=1, name="a.raw"), image_file(4 << 20, seed=2, name="b.raw")]
    plan = image_plan(imgs, tmp_path)
    plan.targets[0].spec["output"]["format"] = "XYZ"                  # the engine ends with FAILED (not BLOCKED)
    w = open_window(qapp, monkeypatch, plan)
    w.btn.click()
    wait(qapp, lambda: w.proc is None and w.lbl_msg.isVisible())
    assert len(w.results) == 2 and rc.outcome(w.results[0]) == rc.FAILED and rc.outcome(w.results[1]) == rc.OK
    assert os.path.exists(os.path.join(plan.out_dir, "Disk1.E01"))
    assert w.lbl_title.text() == "最後まで作成できなかったディスクがあります"
    assert "担当者に連絡" in w.lbl_msg.text() and w.bar.isHidden()
    body = open(os.path.join(plan.out_dir, rc.RECORD_NAME), encoding="utf-8-sig").read()
    assert "次のディスクに進みます" in body and "途中で終了しました" in body
    assert "総合結果: 最後まで作成できなかったディスクがあります" in body
    assert "正常終了 1／注意付き 0／最後まで作成できなかった 1／未実施 0" in body
    w.close()


def test_window_stops_after_a_failed_disk_when_the_usb_drive_is_not_fine(qapp, image_file, tmp_path, monkeypatch):
    imgs = [image_file(4 << 20, seed=1, name="a.raw"), image_file(4 << 20, seed=2, name="b.raw")]
    plan = image_plan(imgs, tmp_path)
    plan.targets[0].spec["output"]["format"] = "XYZ"
    w = open_window(qapp, monkeypatch, plan)

    def not_fine():
        w._dest_problem = "保存先の USB に書き込めません"
        return False
    monkeypatch.setattr(w, "_dest_ok", not_fine)
    w.btn.click()
    wait(qapp, lambda: w.proc is None and w.lbl_msg.isVisible())
    assert len(w.results) == 1 and w.lbl_title.text() == "コピーを最後まで作成できませんでした"
    body = open(os.path.join(plan.out_dir, rc.RECORD_NAME), encoding="utf-8-sig").read()
    assert "残りのディスクには進みません: 保存先の USB に書き込めません" in body
    assert "未実施 1" in body and "PhysicalDrive1 はコピーしていません（未実施）" in body
    w.close()


def test_every_text_has_english():
    import ast
    import glob
    import os

    from soneimager.en import EN
    from simager import i18n
    known = set(EN) | set(i18n.english())
    missing = []
    for path in glob.glob(os.path.join(os.path.dirname(pl.__file__), "*.py")):
        for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "tr" and node.args                     and isinstance(node.args[0], ast.Constant) and node.args[0].value not in known:
                missing.append(f"{os.path.basename(path)}: {node.args[0].value}")
    assert not missing


# ---------------------------------------------------------------- 2026-12-18 review: which disks, settings, results
def sysdisk(n, bus, removable, system=True, size=64 * GB):
    d = disk(n, bus, size, removable)
    d.is_system = system
    return d


def test_built_in_emmc_and_the_windows_disk_are_copied_cards_and_usb_are_not(fake_sources):
    p = build([sysdisk(0, "MMC", False), sysdisk(1, "SD", False, system=False), sysdisk(2, "SD", True, system=False),
               sysdisk(3, "SD", None, system=False), sysdisk(4, "USB", False, system=False)])
    assert [t.disk.number for t in p.targets] == [0, 1]
    why = {d.number: w for d, w in p.excluded}
    assert why[2] == "外付け（SD）" and why[3] == "外付け（SD）" and why[4] == "外付け（USB）"
    assert not p.cautions


def test_program_on_built_in_emmc_is_not_a_usb_drive(fake_sources):
    p = build([sysdisk(0, "NVMe", False), sysdisk(5, "SD", False, system=False)], app_disks=(5,))
    assert "USB から起動" in p.problem
    p = build([sysdisk(0, "NVMe", False), sysdisk(5, "SD", True, system=False)], app_disks=(5,))
    assert not p.problem and [t.disk.number for t in p.targets] == [0]


def test_windows_disk_left_out_is_a_caution(fake_sources):
    p = build([sysdisk(0, "FileBackedVirtual", False), disk(1)])
    assert [t.disk.number for t in p.targets] == [1]
    assert p.cautions == ["Windows が入っているディスク（PhysicalDrive0）をコピーしていません（仮想・ネットワークのディスク（FileBackedVirtual））"]
    lines = rc.header(p, "E:\\S-OneImager", "2026-12-18 09:00:00")
    assert any(x.startswith("注意: Windows が入っているディスク") for x in lines)


@pytest.mark.parametrize("body, state, mode, size_gb", [
    (None, "none", "both", 1000),
    ('{"bitlocker_unconfirmed": "auto"}', "ok", "auto", 1000),
    ('{"bitlocker_unconfirmed": "size", "bitlocker_size_gb": 300}', "ok", "size", 300),
    ('{"language": "ja"}', "ok", "both", 1000),
    ('{"bitlocker_unconfirmed": "auto"', "broken", "both", 1000),
    ('{"bitlocker_unconfirmed": "AUTO"}', "invalid", "both", 1000),
    ('{"bitlocker_unconfirmed": "auto", "bitlocker_size_gb": "300"}', "invalid", "both", 1000),
    ('[1, 2]', "broken", "both", 1000),
])
def test_org_setting_problems_never_make_less_be_taken(no_org_file, body, state, mode, size_gb):
    import hashlib
    if body is not None:
        os.makedirs(os.path.dirname(no_org_file), exist_ok=True)
        open(no_org_file, "w", encoding="utf-8").write(body)
    org = pl.bitlocker_way()
    assert (org.state, org.mode, org.size_gb) == (state, mode, size_gb)
    assert bool(org.problem) == (state in ("broken", "invalid"))
    if body is not None:
        assert org.sha256 == hashlib.sha256(body.encode("utf-8")).hexdigest()
    text = "\n".join(rc.org_lines(org))
    if state == "none":
        assert "組織設定: なし" in text and "（既定）" in text
    elif state == "ok":
        assert "読み込み: 正常" in text and org.sha256 in text
    else:
        assert "読み込み: 問題あり" in text and "既定の取り方にしました" in text


def test_org_setting_is_read_once_for_every_disk(fake_sources, monkeypatch):
    calls = []
    real = pl.bitlocker_way
    monkeypatch.setattr(pl, "bitlocker_way", lambda root=None: calls.append(1) or real(root))
    build([disk(0), disk(1), disk(2)])
    assert len(calls) == 1


def test_wording_follows_whether_the_encrypted_form_may_be_left_out():
    vol = {"size": 400 * GB, "suffix": "C", "offset": 0, "length": 400 * GB}
    assert pl.may_omit({"mode": "auto", "size_gb": 1000, "volumes": [vol]})
    assert not pl.may_omit({"mode": "both", "size_gb": 1000, "volumes": [vol]})
    assert not pl.may_omit({"mode": "size", "size_gb": 500, "volumes": [vol]})
    assert pl.may_omit({"mode": "size", "size_gb": 400, "volumes": [vol]})


def ident_disk(n, bus="NVMe", serial=None, size=512 * GB, system=False):
    d = disk(n, bus, size)
    d.serial, d.unique_id_digest, d.is_system = serial or f"S{n}", f"U{n}", system
    return d


@pytest.fixture
def started_plan(fake_sources):
    disks = [ident_disk(0), ident_disk(1), ident_disk(9, "USB", size=2000 * GB)]
    return pl.build(disks, [], "E:\\S-OneImager", resolver=Res((9,)), dest_info=lambda p: ("exFAT", 1500 * GB)), disks


def test_recheck_before_anything_is_written(started_plan):
    plan, disks = started_plan
    inv = lambda ds: (lambda: (ds, []))
    free = lambda n: (lambda p: ("exFAT", n))
    assert pl.recheck(plan, "E:\\S-OneImager", Res((9,)), inv(disks), free(1500 * GB)) == ([], True)
    other_usb = disks[:2] + [ident_disk(9, "USB", serial="OTHER", size=2000 * GB)]
    problems, same = pl.recheck(plan, "E:\\S-OneImager", Res((9,)), inv(other_usb), free(1500 * GB))
    assert not same and "同じ USB であることを確かめられません" in problems[0]
    problems, same = pl.recheck(plan, "E:\\S-OneImager", Res((8,)), inv(disks + [ident_disk(8, "USB")]), free(1500 * GB))
    assert not same
    problems, same = pl.recheck(plan, "E:\\S-OneImager", Res((9,)), inv(disks + [ident_disk(2, "SATA")]), free(1500 * GB))
    assert same and "コピーするディスクが変わっています" in problems[0] and "PhysicalDrive2" in problems[0]
    problems, same = pl.recheck(plan, "E:\\S-OneImager", Res((9,)), inv(disks), free(100 * GB))
    assert same and "空きが足りなくなりました" in problems[0]


def test_progress_follows_the_parts_decided_during_the_job():
    pr = pl.Progress([2000, 1000], [True, True])
    pr.start_job(0)
    pr.event({"type": "parts_planned", "bytes": 600})                  # the encrypted form was left out
    assert pr.units == [1200, 1000] and pr.total == 2200
    pr.event({"type": "progress", "bytes_done": 300, "total": 300})
    assert pr.phase == "copy"
    pr.event({"type": "verify_progress", "bytes": 100, "total": 300})
    assert pr.phase == "verify" and pr.done == 400


def test_progress_counts_two_parts_of_the_same_size():
    pr = pl.Progress([1600])
    pr.start_job(0)
    for _ in range(2):
        for kind, key in (("progress", "bytes_done"), ("verify_progress", "bytes")):
            pr.event({"type": kind, key: 100, "total": 400})
            pr.event({"type": kind, key: 400, "total": 400})
    assert pr.done == 1600


def result(status="COMPLETE", ver="PASS", **kw):
    return dict({"status": status, "verification": {"status": ver}, "output_files": ["E:\\o\\Disk0.E01"]}, **kw)


def test_outcome_separates_caution_from_failure():
    assert rc.outcome(result()) == rc.OK
    assert rc.outcome(result("COMPLETE_WITH_ERRORS")) == rc.CAUTION
    assert rc.outcome(result(bitlocker_decrypted_at_risk=["C:\\"])) == rc.CAUTION
    for st, ver in (("COMPLETE", "FAIL"), ("COMPLETE", "INCOMPLETE"), ("COMPLETE", "NOT_VERIFIED"),
                    ("COMPLETE", "SKIPPED"), ("PARTIAL_PARTS", "PASS"), ("FAILED", "PASS"), ("CANCELLED", "INCOMPLETE")):
        assert rc.outcome(result(st, ver)) == rc.FAILED, (st, ver)
    assert rc.outcome(None) == rc.FAILED


def test_summary_tells_whole_disk_images_omitted_parts_and_read_errors(fake_sources):
    p = build([disk(0), disk(1), disk(2)])
    ranged = result(bitlocker_ranges=[{"offset": 0, "length": 100 * GB}, {"offset": 400 * GB, "length": 112 * GB}],
                    bitlocker_plan={"disk_size": 512 * GB},
                    volume_parts=[{"volume": "C:\\", "status": "COMPLETE", "verification": {"status": "PASS"},
                                   "output_files": ["E:\\o\\Disk0_C.E01"]}])
    errors = result("COMPLETE_WITH_ERRORS", read_errors=[{"sectors": 8}, {"sectors": 8}])
    text = "\n".join(rc.summary(p, [ranged, errors], []))
    assert "総合結果: 最後まで作成できなかったディスクがあります" in text
    assert "正常終了 1／注意付き 1／最後まで作成できなかった 0／未実施 1" in text
    assert "物理ディスク全体のイメージ: 作成なし（暗号化されたまま読まなかった部分 合計 279.40 GiB" in text
    assert "復号済みボリューム C:\\: 取得完了 ／ 照合 PASS（一致） → Disk0_C.E01" in text
    assert "物理ディスク全体のイメージ: 作成（Disk0.E01）" in text
    assert "読み取りエラー: 2 か所・合計 8.00 KiB" in text
    assert "PhysicalDrive1 に読み取れなかった場所があります" in text and "PhysicalDrive2 はコピーしていません（未実施）" in text
    text = "\n".join(rc.summary(p, [result(), result(), result()], []))
    assert "総合結果: 正常終了" in text and "担当者への注意事項:\n  なし" in text


def test_record_never_raises_when_the_usb_drive_is_gone(tmp_path):
    r = rc.Record(str(tmp_path / "gone"))
    assert r.event("x") is False and not r.ok and "Error" in r.error
    assert r.write(["y"]) is False


def done_window(qapp, monkeypatch, tmp_path, results, cautions=(), record_ok=True):
    imgs = [{"path": "x", "size": 1 << 20}] * len(results)
    plan = image_plan(imgs, tmp_path)
    plan.cautions = list(cautions)
    w = open_window(qapp, monkeypatch, plan)
    os.makedirs(plan.out_dir, exist_ok=True)
    w.record = rc.Record(plan.out_dir if record_ok else str(tmp_path / "gone"))
    w.results = list(results)
    w.progress = pl.Progress([1] * len(results))
    w._all_done()
    return w


def test_end_with_read_errors_is_a_caution_not_a_full_copy(qapp, monkeypatch, tmp_path):
    w = done_window(qapp, monkeypatch, tmp_path, [result(), result("COMPLETE_WITH_ERRORS", read_errors=[{"sectors": 1}])])
    assert w.lbl_title.text() == "コピーは終わりましたが、担当者の確認が必要です"
    assert "読み取れない場所がありました" in w.lbl_msg.text() and "担当者に連絡" in w.lbl_msg.text()
    assert "fff3c4" in w.lbl_msg.styleSheet() and "完全コピー" not in w.lbl_title.text()
    w.close()


def test_end_with_omitted_encrypted_form_is_not_called_a_full_copy(qapp, monkeypatch, tmp_path):
    w = done_window(qapp, monkeypatch, tmp_path, [result(bitlocker_ranges=[{"offset": 0, "length": 1}])])
    assert w.lbl_title.text() == "ディスクのコピーを作成しました" and "dcf5dc" in w.lbl_msg.styleSheet()
    w.close()


def test_end_with_a_decrypted_volume_at_risk_asks_to_keep_the_pc_on(qapp, monkeypatch, tmp_path):
    w = done_window(qapp, monkeypatch, tmp_path, [result("PARTIAL_PARTS", "FAIL", bitlocker_decrypted_at_risk=["C:\\"])])
    assert w.lbl_title.text() == "コピーを最後まで作成できませんでした"
    assert "パソコンの電源は切らないでください" in w.lbl_msg.text()
    w.close()


def test_end_when_the_record_cannot_be_written(qapp, monkeypatch, tmp_path):
    w = done_window(qapp, monkeypatch, tmp_path, [result()], record_ok=False)
    assert w.lbl_title.text() == "保存先の USB に書き込めなくなりました"
    assert "USB に残っています" not in w.lbl_msg.text() and "電源を切らず" in w.lbl_msg.text()
    w.close()


def test_end_with_the_windows_disk_left_out_is_a_caution(qapp, monkeypatch, tmp_path):
    w = done_window(qapp, monkeypatch, tmp_path, [result()], cautions=["Windows のディスク"])
    assert w.lbl_title.text() == "コピーは終わりましたが、担当者の確認が必要です"
    assert "コピーしていないディスクがあります" in w.lbl_msg.text()
    w.close()


def test_a_changed_pc_stops_before_anything_is_written(qapp, image_file, tmp_path, monkeypatch):
    plan = image_plan([image_file(1 << 20, name="a.raw")], tmp_path)
    w = open_window(qapp, monkeypatch, plan)
    monkeypatch.setattr(pl, "recheck", lambda p, root, *a, **k: (["USB が違う"], False))
    written = []
    monkeypatch.setattr(w, "_show_problem", lambda text, details, write_log=True: written.append(write_log))
    w.btn.click()
    assert not os.path.exists(plan.out_dir) and written == [False] and w.record is None
    w.close()


def test_closing_while_copying_waits_for_the_engine(qapp, image_file, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    plan = image_plan([image_file(96 << 20, name="big.raw")], tmp_path)
    w = open_window(qapp, monkeypatch, plan)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w.btn.click()
    wait(qapp, lambda: w.proc is not None and w.proc.state() != 0)
    w.close()
    assert w.isVisible() and w._closing and w.lbl_title.text() == "コピーを止めています"
    assert "安全に停止しています" in w.lbl_msg.text()
    w.close()                                                          # a second close does not ask or close
    assert w.isVisible()
    wait(qapp, lambda: not w.isVisible())
    body = open(os.path.join(plan.out_dir, rc.RECORD_NAME), encoding="utf-8-sig").read()
    assert "取得エンジンに中止を伝えました" in body and "取得エンジンの終了を確かめました" in body
    assert not w.awake.active


def test_windows_shutdown_is_asked_to_wait_while_copying(qapp, monkeypatch, tmp_path):
    w = open_window(qapp, monkeypatch, image_plan([], tmp_path))
    asked = []
    manager = SimpleNamespace(cancel=lambda: asked.append(1))
    w._on_session_end(manager)
    assert not asked
    w.proc = object()
    w._on_session_end(manager)
    assert asked == [1]
    w.proc = None
    w.close()


def test_started_from_usb_only_when_every_disk_of_the_program_is_external():
    q = {9: disk(9, "USB", 64 * GB), 0: disk(0), 5: disk(5, "SD", removable=True)}.get
    assert pl.started_from_usb("E:\\S-OneImager", resolver=Res([9]), query=q)
    assert pl.started_from_usb("E:\\S-OneImager", resolver=Res([5]), query=q)
    assert not pl.started_from_usb("C:\\Users\\x\\Desktop\\S-OneImager", resolver=Res([0]), query=q)
    assert not pl.started_from_usb("E:\\S-OneImager", resolver=Res([]), query=q)

    def broken(n):
        raise OSError(5, "denied")
    assert not pl.started_from_usb("E:\\S-OneImager", resolver=Res([9]), query=broken)


def test_a_problem_on_a_program_not_on_usb_writes_no_log(qapp, monkeypatch, tmp_path):
    p = pl.Plan(out_dir=str(tmp_path / "x"), problem="このプログラムは、パソコンに差した USB から起動してください。")
    monkeypatch.setattr(pl, "started_from_usb", lambda root, *a, **k: False)
    w = open_window(qapp, monkeypatch, p)
    assert not w.btn.isEnabled() and not os.path.exists(tmp_path / "logs")
    w.close()
    monkeypatch.setattr(pl, "started_from_usb", lambda root, *a, **k: True)
    w = open_window(qapp, monkeypatch, pl.Plan(out_dir=str(tmp_path / "x"), problem="この USB では空きが足りません。"))
    assert len(os.listdir(tmp_path / "logs")) == 1
    w.close()


def test_shutdown_block_reason_takes_a_64_bit_window_handle():
    import ctypes

    from soneimager import window as pw
    big = 0x1_0000_0002                     # not a window: the calls fail, but the handle must not overflow
    assert pw.shutdown_block(big, "x") is False and pw.shutdown_block(big, None) is False
    raw = ctypes.WinDLL("user32")
    with pytest.raises(ctypes.ArgumentError):
        raw.ShutdownBlockReasonDestroy(big)


def test_cancelled_elevation_ends_the_program(monkeypatch):
    import importlib.util
    import sys as _sys
    spec = importlib.util.spec_from_file_location("oneimager_app", os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "app.py"))
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    import ctypes
    monkeypatch.setattr(_sys, "frozen", False, raising=False)
    monkeypatch.setattr(_sys, "argv", ["app.py"])
    monkeypatch.setattr(ctypes.windll.shell32, "IsUserAnAdmin", lambda: 0)

    class Shell:
        class ShellExecuteW:
            restype = None

            def __new__(cls, *a):
                return 5                    # SE_ERR_ACCESSDENIED: the UAC prompt was cancelled
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, **k: Shell if name == "shell32" else ctypes.CDLL(name))
    assert app.elevate_if_needed() == "refused"


# ---------------------------------------------------------------- 2026-12-19: destination checked per disk, record, per-file hashes
def test_a_swapped_usb_before_the_next_disk_stops_without_writing(qapp, image_file, tmp_path, monkeypatch):
    imgs = [image_file(2 << 20, seed=1, name="a.raw"), image_file(2 << 20, seed=2, name="b.raw")]
    plan = image_plan(imgs, tmp_path)
    w = open_window(qapp, monkeypatch, plan)
    calls = []

    def changed(*a, **k):
        calls.append(1)
        return "" if len(calls) == 1 else "保存先の USB が、始めたときと同じ USB であることを確かめられません"
    monkeypatch.setattr(pl, "dest_changed", changed)
    w.btn.click()
    wait(qapp, lambda: w.proc is None and w.lbl_msg.isVisible())
    assert len(w.results) == 1 and w.lbl_title.text() == "保存先の USB を確かめられなくなりました"
    assert "ffe3e3" in w.lbl_msg.styleSheet()
    text = open(os.path.join(plan.out_dir, rc.RECORD_NAME), encoding="utf-8-sig").read()
    assert "PhysicalDrive" in text and "[取得結果の一覧]" not in text
    assert all(t.spec["dest_volumes"] == {plan.out_dir: w.dest_id} for t in plan.targets) and w.dest_id
    w.close()


def test_a_swapped_usb_before_the_final_record_is_not_a_success(qapp, monkeypatch, tmp_path):
    imgs = [{"path": "x", "size": 1 << 20}]
    plan = image_plan(imgs, tmp_path)
    w = open_window(qapp, monkeypatch, plan)
    monkeypatch.setattr(pl, "dest_changed", lambda *a, **k: "保存先の USB が、始めたときと同じ USB であることを確かめられません")
    os.makedirs(plan.out_dir, exist_ok=True)
    w.record = rc.Record(plan.out_dir)
    w.results = [result()]
    w.progress = pl.Progress([1])
    w._all_done()
    assert w.lbl_title.text() == "保存先の USB を確かめられなくなりました"
    assert not os.path.exists(os.path.join(plan.out_dir, rc.RECORD_NAME))
    w.close()


def test_the_last_line_is_part_of_the_record_write(qapp, monkeypatch, tmp_path):
    w = done_window(qapp, monkeypatch, tmp_path, [result()])
    text = open(w.record.path, encoding="utf-8-sig").read()
    assert text.rstrip().endswith("すべて終了しました") and "[取得結果の一覧]" in text
    w.close()


def test_a_per_file_hash_failure_is_a_caution(qapp, monkeypatch, tmp_path):
    r = result(verification={"status": "PASS", "container_error": "OSError: busy"})
    assert rc.outcome(r) == rc.CAUTION
    w = done_window(qapp, monkeypatch, tmp_path, [r])
    assert w.lbl_title.text() == "コピーは終わりましたが、担当者の確認が必要です"
    assert "ファイルごとのハッシュ" in w.lbl_msg.text()
    assert "OSError: busy" in open(w.record.path, encoding="utf-8-sig").read()
    w.close()


def test_org_file_is_read_once_and_sets_the_per_file_hash(tmp_path, monkeypatch):
    import hashlib
    import json
    from simager import config
    p = tmp_path / "org_settings.json"
    data = json.dumps({"verify_container_hashes": False, "bitlocker_unconfirmed": "size"}).encode("utf-8")
    p.write_bytes(data)
    import soneimager
    monkeypatch.setattr(soneimager, "org_settings_path", lambda root=None: str(p))
    monkeypatch.setattr(config, "read_org_file", lambda: (_ for _ in ()).throw(AssertionError("read twice")))
    org = pl.bitlocker_way()
    assert org.state == "ok" and org.sha256 == hashlib.sha256(data).hexdigest()
    assert org.container_hashes is False and org.mode == "size"


def test_dest_changed_compares_volume_and_usb_disk(tmp_path):
    from types import SimpleNamespace
    plan = pl.Plan(out_dir=str(tmp_path / "out"))
    plan.app_disks = {5: ("SER", 64, "u5")}
    same = {"root": "E:\\", "guid": "\\\\?\\Volume{1}\\", "serial": "1234ABCD"}
    usb = SimpleNamespace(number=5, serial="SER", size=64, unique_id_digest="u5")
    res = SimpleNamespace(resolve=lambda p: SimpleNamespace(kind="local", disk_numbers=[5]))
    inv = lambda: ([usb], [])  # noqa: E731
    assert pl.dest_changed(plan, "E:\\app", same, res, inv, volume=lambda p: dict(same)) == ""
    assert pl.dest_changed(plan, "E:\\app", same, res, inv, volume=lambda p: dict(same, serial="0000")) != ""
    assert pl.dest_changed(plan, "E:\\app", None, res, inv, volume=lambda p: dict(same)) != ""
    other = SimpleNamespace(number=5, serial="OTHER", size=64, unique_id_digest="u9")
    assert pl.dest_changed(plan, "E:\\app", same, res, lambda: ([other], []), volume=lambda p: dict(same)) != ""


# ---------------------------------------------------------------- 2026-12-19: a record that cannot be written stops the run
def failing_record(monkeypatch, when):
    orig = rc.Record.write

    def write(self, lines):
        if any(when(line) for line in lines):
            self.error = self.error or "OSError: [Errno 5] Input/output error"
            return False
        return orig(self, lines)
    monkeypatch.setattr(rc.Record, "write", write)


def count_launches(w):
    launched, orig = [], w._launch

    def launch(spec):
        launched.append(w.index)
        orig(spec)
    w._launch = launch
    return launched


def two_disk_window(qapp, image_file, tmp_path, monkeypatch):
    imgs = [image_file(2 << 20, seed=1, name="a.raw"), image_file(2 << 20, seed=2, name="b.raw")]
    plan = image_plan(imgs, tmp_path)
    w = open_window(qapp, monkeypatch, plan)
    return plan, w, count_launches(w)


def record_text(plan):
    return open(os.path.join(plan.out_dir, rc.RECORD_NAME), encoding="utf-8-sig").read()


def test_a_failed_result_record_does_not_start_the_next_disk(qapp, image_file, tmp_path, monkeypatch):
    plan, w, launched = two_disk_window(qapp, image_file, tmp_path, monkeypatch)
    failing_record(monkeypatch, lambda line: "PhysicalDrive0: " in line)
    w.btn.click()
    wait(qapp, lambda: w.proc is None and w.lbl_msg.isVisible())
    assert launched == [0] and len(w.results) == 1 and rc.succeeded(w.results[0])
    assert os.path.exists(os.path.join(plan.out_dir, "Disk0.E01"))
    assert not os.path.exists(os.path.join(plan.out_dir, "Disk1.E01"))
    assert w.lbl_title.text() == "保存先の USB に書き込めなくなりました" and "ffe3e3" in w.lbl_msg.styleSheet()
    text = record_text(plan)
    assert "残りのディスクには進みません: 操作記録を USB に書き込めません" in text
    assert "PhysicalDrive1 のコピーを開始" not in text and "すべて終了しました" not in text
    w.close()


def test_a_failed_start_record_does_not_launch_the_engine(qapp, image_file, tmp_path, monkeypatch):
    plan, w, launched = two_disk_window(qapp, image_file, tmp_path, monkeypatch)
    failing_record(monkeypatch, lambda line: "PhysicalDrive1 のコピーを開始" in line)
    w.btn.click()
    wait(qapp, lambda: w.proc is None and w.lbl_msg.isVisible())
    assert launched == [0] and len(w.results) == 1
    assert not os.path.exists(os.path.join(plan.out_dir, "Disk1.E01"))
    assert w.lbl_title.text() == "保存先の USB に書き込めなくなりました" and "ffe3e3" in w.lbl_msg.styleSheet()
    w.close()


def test_a_usb_swapped_before_the_result_record_gets_nothing_written(qapp, image_file, tmp_path, monkeypatch):
    plan, w, launched = two_disk_window(qapp, image_file, tmp_path, monkeypatch)
    seen = []

    def changed(*a, **k):
        seen.append(record_text(plan))
        return "" if len(seen) == 1 else "保存先の USB が、始めたときと同じ USB であることを確かめられません"
    monkeypatch.setattr(pl, "dest_changed", changed)
    w.btn.click()
    wait(qapp, lambda: w.proc is None and w.lbl_msg.isVisible())
    assert launched == [0] and len(w.results) == 1 and rc.succeeded(w.results[0])
    assert record_text(plan) == seen[1] and "PhysicalDrive0: " not in seen[1]
    assert os.path.exists(os.path.join(plan.out_dir, "Disk0.E01"))
    assert w.lbl_title.text() == "保存先の USB を確かめられなくなりました" and "ffe3e3" in w.lbl_msg.styleSheet()
    w.close()


def test_a_normal_run_still_copies_every_disk(qapp, image_file, tmp_path, monkeypatch):
    plan, w, launched = two_disk_window(qapp, image_file, tmp_path, monkeypatch)
    checks_done = []
    monkeypatch.setattr(pl, "dest_changed", lambda *a, **k: checks_done.append(1) or "")
    w.btn.click()
    wait(qapp, lambda: w.proc is None and len(w.results) == 2 and w.lbl_msg.isVisible())
    assert launched == [0, 1] and all(rc.succeeded(r) for r in w.results)
    assert len(checks_done) == 5                  # before each disk, before each result record, before the final record
    assert w.lbl_title.text() == "完全コピーを作成しました" and w.record.ok
    text = record_text(plan)
    assert "PhysicalDrive0: " in text and "PhysicalDrive1: " in text and "すべて終了しました" in text
    w.close()


def test_a_failed_final_record_stays_red(qapp, image_file, tmp_path, monkeypatch):
    plan, w, launched = two_disk_window(qapp, image_file, tmp_path, monkeypatch)
    failing_record(monkeypatch, lambda line: "すべて終了しました" in line)
    w.btn.click()
    wait(qapp, lambda: w.proc is None and len(w.results) == 2 and w.lbl_msg.isVisible())
    assert launched == [0, 1]
    assert w.lbl_title.text() == "保存先の USB に書き込めなくなりました"
    assert "ffe3e3" in w.lbl_msg.styleSheet() and w.bar.isHidden()
    w.close()


def swap_on_call(monkeypatch, plan, n):
    seen = []

    def changed(*a, **k):
        seen.append(record_text(plan))
        return "" if len(seen) < n else "保存先の USB が、始めたときと同じ USB であることを確かめられません"
    monkeypatch.setattr(pl, "dest_changed", changed)
    return seen


def test_a_usb_swapped_after_the_result_record_stops_before_the_next_disk(qapp, image_file, tmp_path, monkeypatch):
    plan, w, launched = two_disk_window(qapp, image_file, tmp_path, monkeypatch)
    seen = swap_on_call(monkeypatch, plan, 3)
    w.btn.click()
    wait(qapp, lambda: w.proc is None and w.lbl_msg.isVisible())
    assert len(seen) == 3 and launched == [0] and len(w.results) == 1 and rc.succeeded(w.results[0])
    text = record_text(plan)
    assert text == seen[2] and "PhysicalDrive0: " in text
    assert "PhysicalDrive1 のコピーを開始" not in text and "[取得結果の一覧]" not in text
    assert os.path.exists(os.path.join(plan.out_dir, "Disk0.E01"))
    assert not os.path.exists(os.path.join(plan.out_dir, "Disk1.E01"))
    assert w.lbl_title.text() == "保存先の USB を確かめられなくなりました" and "ffe3e3" in w.lbl_msg.styleSheet()
    w.close()


def test_a_usb_swapped_after_a_failed_disk_stops_before_the_next_disk(qapp, image_file, tmp_path, monkeypatch):
    plan, w, launched = two_disk_window(qapp, image_file, tmp_path, monkeypatch)
    plan.targets[0].spec["output"]["format"] = "XYZ"
    seen = swap_on_call(monkeypatch, plan, 3)
    w.btn.click()
    wait(qapp, lambda: w.proc is None and w.lbl_msg.isVisible())
    assert len(seen) == 3 and launched == [0] and len(w.results) == 1 and rc.outcome(w.results[0]) == rc.FAILED
    text = record_text(plan)
    assert text == seen[2] and "次のディスクに進みます" in text
    assert "PhysicalDrive1 のコピーを開始" not in text and "[取得結果の一覧]" not in text
    assert not os.path.exists(os.path.join(plan.out_dir, "Disk1.E01"))
    assert w.lbl_title.text() == "保存先の USB を確かめられなくなりました" and "ffe3e3" in w.lbl_msg.styleSheet()
    w.close()


# ---------------------------------------------------------------- 2026-12-19: settings read from the USB it runs from
def test_org_settings_and_work_folder_come_from_the_folder_it_runs_from(monkeypatch, tmp_path):
    import json
    import soneimager
    from simager import config
    monkeypatch.undo()
    usb = tmp_path / "usb" / "S-OneImager"
    usb.mkdir(parents=True)
    (usb / "org_settings.json").write_text(json.dumps({"bitlocker_unconfirmed": "size"}), encoding="utf-8")
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"bitlocker_unconfirmed": "both"}), encoding="utf-8")
    monkeypatch.setattr(config, "org_settings_path", lambda: str(other))
    monkeypatch.setattr(pl, "disk_source", lambda d, vols: {"kind": "disk", "mode": "disk", "size": d.size,
                                                           "fingerprint": {"number": d.number},
                                                           "label": f"PhysicalDrive{d.number}"})
    monkeypatch.setattr(pl, "bitlocker_plan_for", lambda *a, **k: (None, []))
    assert pl.bitlocker_way(str(usb)).mode == "size"
    p = pl.build([disk(0), disk(9, "USB", 64 * GB)], [], str(usb), resolver=Res((9,)),
                 dest_info=lambda path: ("exFAT", 4000 * GB))
    assert p.org.mode == "size" and p.org.path == str(usb / "org_settings.json")
    assert p.targets and all(t.spec["work_dir"] == str(usb / "work") for t in p.targets)
    assert soneimager.org_settings_path() == os.path.join(soneimager.app_root(), "org_settings.json")


@pytest.mark.parametrize("body,lang", [
    ('{"language": "en"}', "en"), ('{"language": "ja"}', "ja"), ('{"language": "auto"}', "auto"),
    ('{"language": "EN"}', "auto"), ('{"language": 1}', "auto"), ('{"format": "E01"}', "auto"),
    ('[1]', "auto"), ('{broken', "auto"), (None, "auto"),
])
def test_language_follows_the_org_settings_on_the_usb(monkeypatch, tmp_path, body, lang):
    import soneimager
    monkeypatch.undo()
    if body is not None:
        (tmp_path / "org_settings.json").write_text(body, encoding="utf-8")
    before = sorted(os.listdir(tmp_path))
    assert soneimager.org_language(str(tmp_path)) == lang
    assert sorted(os.listdir(tmp_path)) == before


def test_the_language_is_set_before_anything_else_starts(monkeypatch, tmp_path):
    import importlib.util
    import soneimager
    from simager import i18n
    monkeypatch.undo()
    (tmp_path / "org_settings.json").write_text('{"language": "en"}', encoding="utf-8")
    monkeypatch.setattr(soneimager, "app_root", lambda: str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["app.py"])
    seen = []

    class Stop(Exception):
        pass

    def set_language(lang):
        seen.append(lang)
        raise Stop
    monkeypatch.setattr(i18n, "set_language", set_language)
    spec = importlib.util.spec_from_file_location("soneimager_app", os.path.join(os.path.dirname(__file__), "..", "app.py"))
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    with pytest.raises(Stop):
        app.main()
    assert seen == ["en"] and sorted(os.listdir(tmp_path)) == ["org_settings.json"]
