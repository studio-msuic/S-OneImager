"""紹介プレゼン用の画面写真（docs/screenshots）。取得エンジンは動かさず、試験用のディスク一覧（2 台）で窓を各状態にする。

実行: ..\\.venv\\Scripts\\python tools\\make_screenshots.py [出力フォルダ]
"""
import os
import sys
import tempfile
import time
from types import SimpleNamespace

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "docs", "screenshots"))
os.environ["QT_QPA_PLATFORM"] = "windows"
os.environ["QT_SCALE_FACTOR"] = str(1.5 / max(1.0, __import__("ctypes").windll.shcore.GetScaleFactorForDevice(0) / 100))
os.environ["SIMAGER_LANG"] = "ja"
os.environ["SIMAGER_NO_SOUND"] = "1"
sys.path[:0] = [os.path.join(HERE, "src"), os.path.join(ROOT, "src")]

from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])

from simager import i18n  # noqa: E402

i18n.set_language("ja")
import soneimager  # noqa: E402
from simager.device import defrag_pause as dp  # noqa: E402
from simager.gui import about, theme  # noqa: E402
from simager.safety.paths import Location  # noqa: E402
from soneimager import __version__  # noqa: E402
from soneimager import plan as pl  # noqa: E402
from soneimager import window as pw  # noqa: E402
from soneimager.i18n import tr  # noqa: E402

theme.apply(app)
GB = 10 ** 9
tmp = tempfile.mkdtemp(prefix="oneimager_shots_")
soneimager.org_settings_path = lambda root=None: os.path.join(tmp, "none", "org_settings.json")
pl.disk_source = lambda d, vols: {"kind": "disk", "mode": "disk", "fingerprint": {"number": d.number}, "size": d.size,
                                  "label": f"PhysicalDrive{d.number}"}
pl.bitlocker_plan_for = lambda *a, **k: (None, [])
pl.preflight = lambda p, resolver=None: []
pl.recheck = lambda p, root, *a, **k: ([], True)
pl.dest_changed = lambda *a, **k: ""
pw.log_dir = lambda: os.path.join(tmp, "logs")
pw.volume_id = lambda path: {"guid": "shots"}
pw.ProvisionWindow._launch = lambda self, spec: None


def refuse(action, run):
    raise AssertionError("schtasks")


dp._schtasks = refuse


class Res:
    def __init__(self, app_disks):
        self.app_disks = app_disks

    def resolve(self, path):
        return Location(path=path, kind="local", disk_numbers=list(self.app_disks))


def build(app_disks=(9,), free=4000 * GB):
    disks = [SimpleNamespace(number=n, bus_type=bus, size=size, removable=False, model="M", serial=f"S{n}",
                             path=f"\\\\.\\PhysicalDrive{n}")
             for n, bus, size in ((0, "NVMe", 2000 * GB), (1, "SATA", 1000 * GB), (9, "USB", 4000 * GB))]
    p = pl.build(disks, [], "E:\\S-OneImager", resolver=Res(app_disks), dest_info=lambda path: ("exFAT", free),
                 when=time.mktime((2026, 12, 20, 9, 30, 0, 0, 0, -1)))
    p.out_dir = os.path.join(tmp, "OneImager_PC-01_20261220_093000")
    return p


def settle():
    for _ in range(25):
        app.processEvents()
        time.sleep(0.02)


def hidden(w):
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    w.show()
    settle()
    return w


def window(plan):
    pw.ProvisionWindow._scan = lambda self: self._scanned(plan, None)
    return hidden(pw.ProvisionWindow(app_root="E:\\S-OneImager"))


def save(w, name):
    settle()
    w.grab().save(os.path.join(OUT, name + ".png"))
    print(name, w.width(), w.height(), flush=True)


def main():
    os.makedirs(OUT, exist_ok=True)
    w = window(build(app_disks=(0,)))
    save(w, "1_not_usb")
    w.close()
    w = window(build(free=1000 * GB))
    save(w, "3_no_space")
    w.close()
    w = window(build())
    save(w, "2_ready")
    w.start()
    w.progress = SimpleNamespace(fraction=0.30, phase="copy", remaining=lambda: 2 * 3600 + 55 * 60)
    w._update_status()
    save(w, "4_running")
    w.results = [{"status": "COMPLETE", "verification": {"status": "PASS"}, "output_files": [f"Disk{n}.E01"]}
                 for n in (0, 1)]
    w._all_done()
    save(w, "5_done")
    b = w.btn_credit
    corner = QRect(b.mapTo(w, QPoint(0, 0)), b.size()).adjusted(-260, -70, 0, 0)
    corner = QRect(corner.left(), corner.top(), w.width() - corner.left(), w.height() - corner.top())
    w.grab(corner).save(os.path.join(OUT, "6_credit.png"))
    d = hidden(about.AboutDialog(w, pw.APP_TITLE, __version__, tr("ボタン 1 つでディスクの完全コピー"),
                                 folder=os.path.join(HERE, "build", "dist", "S-OneImager")))
    save(d, "7_about")


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)
