"""S-One Imager window: one button that makes a copy of every internal disk onto the USB it runs from."""
from __future__ import annotations

import json
import os
import sys

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication, QIcon
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

import simager
from simager import config
from simager.device import bitlocker_plan as bp
from simager.device import defrag_pause
from simager.engine import job as jobmod
from simager.engine.dest_guard import volume_id
from simager.gui import about
from simager.gui.threads import keep_until_finished
from simager.winapi.power import KeepAwake

from . import __version__, log_dir
from . import app_root as default_app_root
from . import plan as pl
from . import record as rc
from .i18n import tr

APP_TITLE = "S-One Imager"
BUTTON_TEXT = tr("ディスクの完全コピーを作成します")
BUTTON_TEXT_PLAIN = tr("ディスクのコピーを作成します")
OK_STYLE = "padding:10px;border-radius:6px;background:#dcf5dc;color:#174d17"
CAUTION_STYLE = "padding:10px;border-radius:6px;background:#fff3c4;color:#5c4300"
BAD_STYLE = "padding:10px;border-radius:6px;background:#ffe3e3;color:#7a1515"
INFO_STYLE = "padding:10px;border-radius:6px;background:#eef3fa;color:#16325c"
DEST_MIN_FREE = 64 << 20
STOP_SLOW_MS = 120_000


class ScanWorker(QObject):
    done = Signal(object, object)

    def __init__(self, app_root: str):
        super().__init__()
        self.app_root = app_root

    def run(self):
        try:
            disks, vols = pl.scan()
            self.done.emit(pl.build(disks, vols, self.app_root), None)
        except Exception as e:
            self.done.emit(None, e)


def font(pt: int, bold: bool = False) -> QFont:
    f = QFont()
    f.setPointSize(pt)
    f.setBold(bold)
    return f


def shutdown_block(hwnd: int, reason: str | None) -> bool:
    """ShutdownBlockReasonCreate (reason) / ShutdownBlockReasonDestroy (None), declared so that a 64-bit window handle
    is passed whole."""
    import ctypes
    import ctypes.wintypes as wt
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.ShutdownBlockReasonCreate.argtypes = [wt.HWND, wt.LPCWSTR]
    u32.ShutdownBlockReasonCreate.restype = wt.BOOL
    u32.ShutdownBlockReasonDestroy.argtypes = [wt.HWND]
    u32.ShutdownBlockReasonDestroy.restype = wt.BOOL
    if reason is None:
        return bool(u32.ShutdownBlockReasonDestroy(hwnd))
    return bool(u32.ShutdownBlockReasonCreate(hwnd, reason))


class ProvisionWindow(QMainWindow):
    def __init__(self, app_root: str | None = None):
        super().__init__()
        defrag_pause.restore_leftover()
        self.app_root = app_root or default_app_root()
        self.setWindowTitle(f"{APP_TITLE} {__version__}")
        self.setWindowIcon(QIcon(config.asset_path("s_imager.ico")))
        self.resize(720, 360)
        self.plan: pl.Plan | None = None
        self.proc: QProcess | None = None
        self.record: rc.Record | None = None
        self.dest_id: dict | None = None
        self._dest_lost = ""
        self.results: list[dict | None] = []
        self.index = -1
        self.progress: pl.Progress | None = None
        self.started = rc.now()
        self.full = True
        self._buf = b""
        self._result = None
        self._closing = False
        self._dest_problem = ""

        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)
        self.lbl_title = QLabel(tr("このパソコンのディスクの完全コピーを、この USB に作成します"))
        self.lbl_title.setFont(font(15, True))
        self.lbl_title.setWordWrap(True)
        lay.addWidget(self.lbl_title)
        self.lbl_info = QLabel(tr("パソコンの中を確認しています…"))
        self.lbl_info.setFont(font(11))
        self.lbl_info.setWordWrap(True)
        lay.addWidget(self.lbl_info)
        self.btn = QPushButton(BUTTON_TEXT)
        self.btn.setObjectName("start")
        self.btn.setFont(font(16, True))
        self.btn.setProperty("primary", True)
        self.btn.setStyleSheet("QPushButton { min-height: 64px; font-size: 17pt; }")
        self.btn.setEnabled(False)
        self.btn.clicked.connect(self.start)
        lay.addWidget(self.btn)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setMinimumHeight(22)
        self.bar.hide()
        lay.addWidget(self.bar)
        self.lbl_status = QLabel("")
        self.lbl_status.setFont(font(12))
        self.lbl_status.setWordWrap(True)
        self.lbl_status.hide()
        lay.addWidget(self.lbl_status)
        self.lbl_msg = QLabel("")
        self.lbl_msg.setFont(font(12))
        self.lbl_msg.setWordWrap(True)
        self.lbl_msg.hide()
        lay.addWidget(self.lbl_msg)
        lay.addStretch(1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.btn_credit = about.credit_button(None, 18, APP_TITLE, self.open_about)
        foot.addWidget(self.btn_credit)
        lay.addLayout(foot)
        self.setCentralWidget(w)
        app = QGuiApplication.instance()
        if app is not None:
            app.commitDataRequest.connect(self._on_session_end)
        self._scan()

    # ------------------------------------------------------------------ before the button
    def _scan(self):
        self._thread = QThread()
        self._worker = ScanWorker(self.app_root)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._scanned)
        self._worker.done.connect(self._thread.quit)
        self._thread.worker = self._worker
        keep_until_finished(self._thread)
        self._thread.start()

    def _scanned(self, plan, err):
        if err is not None or plan is None:
            self._show_problem(tr("パソコンの中を確認できませんでした。この USB を渡した担当者に連絡してください。"),
                              [f"{type(err).__name__}: {err}"] if err else [])
            self.lbl_info.setText("")
            return
        self.plan = plan
        self.full = not plan.may_omit
        self.btn.setText(BUTTON_TEXT if self.full else BUTTON_TEXT_PLAIN)
        self.lbl_title.setText(tr("このパソコンのディスクの完全コピーを、この USB に作成します") if self.full
                               else tr("このパソコンのディスクのコピーを、この USB に作成します"))
        if plan.targets:
            total = sum(int(t.disk.size or 0) for t in plan.targets)
            self.lbl_info.setText(tr("コピーするディスク: {n} 台（合計 {size}）", n=len(plan.targets), size=pl.gb(total)))
        else:
            self.lbl_info.setText("")
        if plan.problem:
            self._show_problem(plan.problem, plan.details)
            return
        self.btn.setEnabled(True)

    def _show_problem(self, text: str, details: list[str], write_log: bool = True):
        self.lbl_msg.setText(text)
        self.lbl_msg.setStyleSheet(BAD_STYLE)
        self.lbl_msg.show()
        self.btn.setEnabled(False)
        self._details = details
        if not write_log or not pl.started_from_usb(self.app_root):    # nothing on the PC's own disks
            return
        try:
            folder = log_dir()
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"S-OneImager_{rc.now().replace(':', '').replace(' ', '_')}.txt")
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n".join([f"[{rc.now()}] {text}"] + ["  " + d for d in details]) + "\n")
        except OSError:
            pass

    # ------------------------------------------------------------------ the button
    def open_about(self) -> None:
        about.AboutDialog(self, APP_TITLE, __version__, tr("ボタン 1 つでディスクの完全コピー")).exec()

    def start(self):
        p = self.plan
        if p is None or p.problem or self.proc is not None or self.record is not None:
            return
        self.btn.setEnabled(False)
        self.lbl_msg.hide()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            try:
                changed, same_usb = pl.recheck(p, self.app_root)
            except Exception as e:
                changed, same_usb = [f"{type(e).__name__}: {e}"], False
            if changed:
                self._show_problem(tr("起動したときと、パソコンや USB の状態が変わりました。このウィンドウを閉じて、もう一度起動してください。"),
                                   changed, write_log=same_usb)
                return
            try:
                os.makedirs(p.out_dir, exist_ok=False)
                self.dest_id = volume_id(p.out_dir)
                for t in p.targets:
                    t.spec["dest_volumes"] = {p.out_dir: self.dest_id}
                self.record = rc.Record(p.out_dir)
                self.record.write(rc.header(p, self.app_root, self.started))
                self.record.event(tr("「{button}」が押されました", button=self.btn.text()))
                bad = pl.preflight(p)
            except Exception as e:
                bad = [f"{type(e).__name__}: {e}"]
            if not bad and self.record is not None and not self.record.ok:
                bad = [tr("操作記録を USB に書き込めません: {err}", err=self.record.error)]
            if not bad and not self.dest_id:
                bad = [tr("保存先の USB を見分けられません")]
        finally:
            QApplication.restoreOverrideCursor()
        if bad:
            if self.record:
                self.record.write([tr("安全確認で開始できませんでした:")] + ["  " + b for b in bad])
            self._show_problem(tr("コピーを始められませんでした。この USB を渡した担当者に連絡してください。"), bad)
            return
        self.awake = KeepAwake(tr("S-One Imager: ディスクの完全コピー中") if self.full else tr("S-One Imager: ディスクのコピー中"))
        self.awake.start()
        self._block_shutdown(True)
        self.progress = pl.Progress([pl.job_units(t.spec, t.size) for t in p.targets],
                                    [bool(t.spec.get("verify")) for t in p.targets])
        self.results = []
        self.bar.setValue(0)
        self.bar.show()
        self.btn.hide()
        self.lbl_title.setText(tr("完全コピーを作成しています") if self.full else tr("ディスクのコピーを作成しています"))
        self._next()

    def _next(self):
        self.index += 1
        p = self.plan
        if self.index >= len(p.targets) or not self.record.ok:
            self._all_done()
            return
        t = p.targets[self.index]
        why = self._dest_check()
        if why:
            self._dest_lost = why
            self._all_done()
            return
        if not self.record.event(tr("PhysicalDrive{n} のコピーを開始", n=t.disk.number)) or not self.record.ok:
            self._all_done()
            return
        self.progress.start_job(self.index)
        self._result = None
        self._update_status()
        self._launch(t.spec)

    def _launch(self, spec: dict):
        work = spec["work_dir"]
        try:
            for sub in ("tmp", "engine"):
                os.makedirs(os.path.join(work, sub), exist_ok=True)
        except OSError as e:
            self.record.event(tr("取得エンジンを起動できませんでした: {err}", err=e))
            self._job_finished(-1)
            return
        self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        tmp = os.path.join(work, "tmp")
        env.insert("TEMP", tmp)
        env.insert("TMP", tmp)
        env.insert("PYTHONDONTWRITEBYTECODE", "1")
        if not getattr(sys, "frozen", False):
            env.insert("PYTHONPATH", os.path.dirname(os.path.dirname(os.path.abspath(simager.__file__))))
        self.proc.setProcessEnvironment(env)
        self.proc.setWorkingDirectory(os.path.join(work, "engine"))
        self._buf = b""
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(lambda *_: defrag_pause.restore_leftover())
        self.proc.finished.connect(lambda code, _st: self._job_finished(code))
        if getattr(sys, "frozen", False):
            self.proc.start(sys.executable, ["--engine"])
        else:
            self.proc.start(sys.executable, ["-m", "simager.engine.main"])
        if not self.proc.waitForStarted(10000):
            err = self.proc.errorString()
            self.proc = None
            self.record.event(tr("取得エンジンを起動できませんでした: {err}", err=err))
            self._job_finished(-1)
            return
        self.proc.write((json.dumps(spec, ensure_ascii=False) + "\n").encode("utf-8"))

    def _read(self):
        if self.proc is None:
            return
        self._buf += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            if not line.strip():
                continue
            try:
                ev = json.loads(line.decode("utf-8"))
            except ValueError:
                continue
            if ev.get("type") == "result":
                self._result = ev["result"]
            else:
                self.progress.event(ev)
                if not self._closing:
                    self._update_status()

    def _update_status(self):
        n = len(self.plan.targets)
        pr = self.progress
        self.bar.setValue(int(pr.fraction * 1000))
        left = pr.remaining()
        head = [tr("ディスク {i} / {n}", i=self.index + 1, n=n) if n > 1 else "",
                tr("データをコピーしています") if pr.phase == "copy" else tr("コピーしたデータを確認しています")]
        nums = [tr("進み具合 {pct}%", pct=f"{pr.fraction * 100:.0f}"),
                tr("残り {t}", t=bp.duration_text(left)) if left is not None else tr("残り時間を計算しています")]
        self.lbl_status.setText("　".join(x for x in head if x) + "\n" + "　".join(nums) + "\n" +
                                tr("パソコンの電源を切らず、ふたを閉じず、USB を抜かずにお待ちください。"))
        self.lbl_status.show()

    def _job_finished(self, code: int):
        self.proc = None
        t = self.plan.targets[self.index]
        r = self._result
        self.results.append(r)
        self.progress.finish_job()
        why = self._dest_check()
        if why:
            self._dest_lost = why
        else:
            self.record.event(rc.result_line(t, r) + ("" if r else tr("（終了コード {code}）", code=code)))
            for line in rc.key_lines(r):
                self.record.event(line)
        if self._closing:
            if not self._dest_lost:
                self.record.event(tr("取得エンジンの終了を確かめました（コピーは完成していません）"))
            self._stopped()
            return
        if self._dest_lost:
            self._all_done()
            return
        if not self.record.ok:
            if self.index + 1 < len(self.plan.targets):
                self.record.event(tr("残りのディスクには進みません: {why}",
                                     why=tr("操作記録を USB に書き込めません: {err}", err=self.record.error)))
            self._all_done()
            return
        if rc.succeeded(r):
            self._next()
            return
        why = self._stop_reason(r)
        if why or self.index + 1 >= len(self.plan.targets):
            if why and self.index + 1 < len(self.plan.targets):
                self.record.event(tr("残りのディスクには進みません: {why}", why=why))
            self._all_done()
            return
        self.record.event(tr("このディスクは最後まで作成できませんでしたが、保存先の USB は使えるため、次のディスクに進みます"))
        self._next()

    def _dest_check(self) -> str:
        try:
            return pl.dest_changed(self.plan, self.app_root, self.dest_id)
        except Exception as e:
            return f"{type(e).__name__}: {e}"

    def _stop_reason(self, r: dict | None) -> str:
        """Why the remaining disks are not copied after a failure ('' = go on with the next disk)."""
        if not r:
            return tr("取得エンジンから結果が返りませんでした")
        if r.get("status") == "BLOCKED":
            return tr("安全確認で取得しませんでした")
        if not self._dest_ok():
            return self._dest_problem
        return ""

    def _dest_ok(self) -> bool:
        if self.record is None or not self.record.ok or not os.path.isdir(self.plan.out_dir):
            self._dest_problem = tr("保存先の USB に書き込めません")
            return False
        try:
            _fs, free = jobmod._dest_volume_info(self.plan.out_dir)
        except Exception:
            free = None
        rest = sum(t.size for t in self.plan.targets[self.index + 1:])
        if free is not None and (free < DEST_MIN_FREE or free < rest):
            self._dest_problem = tr("保存先の USB の空きが足りません（空き {free}／残りのディスクに必要 {need}）",
                                    free=pl.gb(free), need=pl.gb(rest))
            return False
        return True

    def _all_done(self):
        self._release_awake()
        self._block_shutdown(False)
        p = self.plan
        cautions = list(p.cautions)
        outcomes = [rc.outcome(r) for r in self.results]
        risk = any(r and r.get("bitlocker_decrypted_at_risk") for r in self.results)
        lost = self._dest_lost or self._dest_check()
        all_ran = len(self.results) == len(p.targets)
        good = all_ran and all(o in (rc.OK, rc.CAUTION) for o in outcomes)
        self.lbl_status.hide()
        if good and not cautions and all(o == rc.OK for o in outcomes):
            whole = self.full and not any(r.get("bitlocker_ranges") for r in self.results)
            title = tr("完全コピーを作成しました") if whole else tr("ディスクのコピーを作成しました")
            text = tr("コピーと照合が終わりました。このウィンドウを閉じてから、USB を抜いて提出してください。")
            style, last = OK_STYLE, tr("すべて終了しました")
        elif good:
            reasons = []
            if any(rc.read_errors(r) for r in self.results):
                reasons.append(tr("ディスクの一部に読み取れない場所がありました"))
            if any(rc.container_problems(r) for r in self.results if r):
                reasons.append(tr("ファイルごとのハッシュを計算できなかったものがあります"))
            if cautions:
                reasons.append(tr("コピーしていないディスクがあります"))
            if risk:
                reasons.append(tr("読み取れる形のコピーの一部が完全ではありません"))
            title = tr("コピーは終わりましたが、担当者の確認が必要です")
            text = tr("コピーと照合は終わりましたが、{reasons}。", reasons=tr("、").join(reasons) or tr("確認が必要なことがあります"))
            text += (tr("パソコンの電源は切らずに、この USB を渡した担当者に連絡してください。") if risk
                     else tr("このウィンドウを閉じてから USB を抜き、この USB を渡した担当者に連絡してください。"))
            style, last = CAUTION_STYLE, tr("終了しました（注意事項あり）")
        else:
            some = any(o in (rc.OK, rc.CAUTION) for o in outcomes)
            title = tr("最後まで作成できなかったディスクがあります") if some else tr("コピーを最後まで作成できませんでした")
            text = tr("この USB を渡した担当者に連絡してください。")
            if risk:
                text += tr("パソコンの電源は切らないでください。")
            text += tr("ここまでの記録は USB に残っています。")
            style, last = BAD_STYLE, tr("途中で終了しました")
        if lost:
            title = tr("保存先の USB を確かめられなくなりました")
            text = tr("{why}。最後の記録は書いていません。パソコンの電源を切らず、この USB を渡した担当者に連絡してください。", why=lost)
            style = BAD_STYLE
        else:
            self.record.write(rc.summary(p, self.results, cautions) + [f"[{rc.now()}] {last}"])
            if not self.record.ok:
                title = tr("保存先の USB に書き込めなくなりました")
                text = tr("記録を USB に書き込めなかったため、コピーが完了したことを確かめられません。"
                          "パソコンの電源を切らず、この USB を渡した担当者に連絡してください。")
                style = BAD_STYLE
        self.lbl_title.setText(title)
        if style in (OK_STYLE, CAUTION_STYLE):
            self.bar.setValue(1000)
        else:
            self.bar.hide()
        self.lbl_msg.setText(text)
        self.lbl_msg.setStyleSheet(style)
        self.lbl_msg.show()

    def _release_awake(self):
        awake = getattr(self, "awake", None)
        if awake is not None:
            awake.stop()

    # ------------------------------------------------------------------ stopping and Windows shutting down
    def _block_shutdown(self, on: bool):
        """While copying, Windows names this window when someone shuts down or signs out (``_on_session_end`` asks it
        to wait)."""
        try:
            shutdown_block(int(self.winId()), tr("ディスクをコピーしています。終わるまでパソコンの電源を切らないでください")
                           if on else None)
        except Exception:
            pass

    def _on_session_end(self, manager):
        if self.proc is not None and not self._closing:
            if self.record:
                self.record.event(tr("Windows の終了（シャットダウン・サインアウト）が求められたため、待つように返しました（コピー中）"))
            manager.cancel()

    def _stopping_slow(self):
        if self.proc is not None and self._closing:
            self.lbl_msg.setText(tr("停止に時間がかかっています。パソコンの電源を切らず、USB を抜かずに、このままお待ちください。"))

    def _stopped(self):
        self._release_awake()
        self._block_shutdown(False)
        self.lbl_status.hide()
        self.bar.hide()
        self.lbl_title.setText(tr("コピーを止めました"))
        self.lbl_msg.setText(tr("コピーは完成していません。この USB を渡した担当者に連絡してください。"))
        self.lbl_msg.setStyleSheet(BAD_STYLE)
        if self.record is not None and not self._dest_lost:
            self.record.write(rc.summary(self.plan, self.results, list(self.plan.cautions)))
        QTimer.singleShot(0, self.close)

    def closeEvent(self, e):
        if self.proc is not None:
            if self._closing:
                e.ignore()
                return
            if QMessageBox.question(self, APP_TITLE, tr("コピーの途中です。やめるとコピーは完成しません。やめますか？"),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self._closing = True
            if self.record:
                self.record.event(tr("ウィンドウを閉じてコピーをやめることになりました。取得エンジンに中止を伝えました"))
            self.proc.write(b"cancel\n")
            self.lbl_title.setText(tr("コピーを止めています"))
            self.lbl_status.hide()
            self.lbl_msg.setText(tr("コピーを安全に停止しています。USB を抜かずにお待ちください。"))
            self.lbl_msg.setStyleSheet(INFO_STYLE)
            self.lbl_msg.show()
            QTimer.singleShot(STOP_SLOW_MS, self._stopping_slow)
            e.ignore()
            return
        th = getattr(self, "_thread", None)
        if th is not None and th.isRunning():
            th.quit()
            th.wait(10000)
        self._release_awake()
        self._block_shutdown(False)
        e.accept()
