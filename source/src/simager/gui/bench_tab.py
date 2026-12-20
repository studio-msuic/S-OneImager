"""Benchmark tab: runs the engine in benchmark mode on the selected source."""
from __future__ import annotations

import time

from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QCheckBox, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                             QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QTableWidget, QVBoxLayout, QWidget)

from ..timefmt import fmt_finish, fmt_hms
from ..benchmark.bench import DEFAULT_MATRIX
from ..i18n import tr
from .theme import note
from ..safety import checks
from ..engine import job as jobmod

COLS = [tr("状態"), tr("形式"), tr("圧縮"), tr("レベル"), tr("ワーカー"), tr("秒"), "MB/s", tr("CPUコア"), tr("圧縮率"),
        tr("工程稼働率")]
ST_WAIT, ST_RUN = tr("待機"), tr("実行中")
RUNNING = QColor("#fff3c4")


def _label(r: dict) -> str:
    comp = r["compression"] + (f" L{r['level']}" if r["compression"] == "deflate" else "")
    return tr("{fmt} / {comp} / ワーカー {workers}", fmt=r['format'], comp=comp, workers=r['workers'])


def parse_workers(text: str) -> list[int] | None:
    """"1,2,4" -> [1, 2, 4]; empty -> [4]; None when a value is not a whole number of at least 1."""
    try:
        text = text.replace("\u3001", ",").replace("\uff0c", ",")      # i18n-keep (Japanese commas)
        workers = [int(x) for x in text.split(",") if x.strip()] or [4]
    except ValueError:
        return None
    return workers if all(w >= 1 for w in workers) else None


class BenchTab(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        self.running = False
        lay = QVBoxLayout(self)
        lay.addWidget(note(tr("選択中の取得元の先頭から指定容量を、各形式で実際に取得して速度を測定します。"
                                "出力は「取得設定」の保存先の一時フォルダに書き、測定後に削除します。")))
        row = QHBoxLayout()
        self.sp_limit = QSpinBox()
        self.sp_limit.setRange(64, 1 << 20)
        self.sp_limit.setValue(2048)
        self.sp_limit.setSuffix(" MiB")
        self.ed_workers = QLineEdit("1,2,4,8")
        self.ck_nobuf = QCheckBox(tr("キャッシュ無効で読む（デバイスのみ）"))
        self.btn = QPushButton(tr("ベンチマーク開始"))
        self.btn.clicked.connect(self.start)
        self.btn_cancel = QPushButton(tr("中止"))
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel)
        self.btn_csv = QPushButton(tr("CSV で保存…"))
        self.btn_csv.setEnabled(False)
        self.btn_csv.clicked.connect(self.save_csv)
        self.result = None
        for w in (QLabel(tr("測定容量")), self.sp_limit, QLabel(tr("圧縮ワーカー数")), self.ed_workers, self.ck_nobuf,
                  self.btn, self.btn_cancel, self.btn_csv):
            row.addWidget(w)
        row.addStretch()
        lay.addLayout(row)

        self.lbl_status = QLabel(tr("待機中"))
        f = QFont()
        f.setPointSize(12)
        f.setBold(True)
        self.lbl_status.setFont(f)
        lay.addWidget(self.lbl_status)
        grid = QGridLayout()
        self.bar_all = QProgressBar()
        self.bar_all.setFormat(tr("%v / %m 件"))
        self.bar_run = QProgressBar()
        self.bar_run.setRange(0, 1000)
        self.bar_run.setFormat("%p%")
        self.lbl_run = QLabel("-")
        self.lbl_time = QLabel("-")
        grid.addWidget(QLabel(tr("全体:")), 0, 0)
        grid.addWidget(self.bar_all, 0, 1)
        grid.addWidget(self.lbl_time, 0, 2)
        grid.addWidget(QLabel(tr("実行中の測定:")), 1, 0)
        grid.addWidget(self.bar_run, 1, 1)
        grid.addWidget(self.lbl_run, 1, 2)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        lay.addWidget(self.table, 1)
        self.env = QPlainTextEdit()
        self.env.setReadOnly(True)
        self.env.setMaximumHeight(140)
        lay.addWidget(self.env)

    # ------------------------------------------------------------------
    def _plan(self, workers: list[int]) -> list[dict]:
        return [dict(m, workers=w) for m in DEFAULT_MATRIX
                for w in (workers if m["compression"] != "none" else workers[:1])]

    def start(self):
        mw = self.mw
        if mw.proc is not None:
            QMessageBox.warning(self, tr("ベンチマーク"), tr("取得またはベンチマークを実行中です"))
            return
        if not mw.source:
            QMessageBox.warning(self, tr("ベンチマーク"), tr("取得元を選択してください"))
            return
        spec = mw.build_spec()
        if not spec["output"]["dest_dir"]:
            QMessageBox.warning(self, tr("ベンチマーク"), tr("取得設定で保存先を指定してください"))
            return
        src_spec, _ = jobmod.build_source_spec(spec)
        rep = checks.run_checks(src_spec, [spec["output"]["dest_dir"]], jobmod.work_paths(spec))
        from ..benchmark.bench import bench_output_checks
        rep.items += bench_output_checks(dict(spec, limit_bytes=self.sp_limit.value() << 20))
        if not rep.can_start:
            QMessageBox.critical(self, tr("ベンチマーク"), tr("安全確認で開始条件を満たしません。\n\n") + rep.text())
            return
        workers = parse_workers(self.ed_workers.text())
        if workers is None:
            QMessageBox.warning(self, tr("ベンチマーク"), tr("圧縮ワーカー数は 1 以上の整数をカンマ区切りで入力してください（例: 1,2,4,8）"))
            return
        spec.update(benchmark=True, limit_bytes=self.sp_limit.value() << 20, workers_list=workers, matrix=DEFAULT_MATRIX)
        spec["perf"]["no_buffering"] = self.ck_nobuf.isChecked()
        plan = self._plan(workers)
        self.table.setRowCount(len(plan))
        from .main_window import ro_item
        for r, p in enumerate(plan):
            vals = [ST_WAIT, p["format"], p["compression"], p["level"] if p["compression"] == "deflate" else "-",
                    p["workers"], "", "", "", "", ""]
            for c, v in enumerate(vals):
                self.table.setItem(r, c, ro_item(v))
        self.bar_all.setRange(0, len(plan))
        self.bar_all.setValue(0)
        self.bar_run.setValue(0)
        self.lbl_status.setText(tr("ベンチマークを準備しています（安全確認・取得元を開いています）…"))
        self.lbl_run.setText("-")
        self.env.setPlainText("")
        self.t0 = time.time()
        self.done_runs = 0
        self.running = True
        self.btn.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.btn_csv.setEnabled(False)
        self.result = None
        self.spec = spec
        mw.launch_engine(spec, self.on_event, self.on_finished)

    def cancel(self):
        if self.mw.proc is not None:
            self.mw.proc.write(b"cancel\n")
            self.btn_cancel.setEnabled(False)
            self.lbl_status.setText(tr("中止しています（実行中の測定を停止中）…"))

    def _set_row_state(self, run: int, text: str, color: QColor | None):
        from .main_window import ro_item
        self.table.setItem(run, 0, ro_item(text, color))
        if color is not None:
            for c in range(1, self.table.columnCount()):
                it = self.table.item(run, c)
                if it:
                    it.setBackground(QBrush(color))
                    it.setForeground(QBrush(QColor("#000000")))
        self.table.scrollToItem(self.table.item(run, 0))

    def _elapsed_text(self, runs: int) -> str:
        el = time.time() - self.t0
        txt = tr("経過 {el}", el=fmt_hms(el))
        if self.done_runs:
            eta = el / self.done_runs * (runs - self.done_runs)
            txt += tr(" / 残り目安 {eta}", eta=fmt_hms(eta))
        return txt

    def on_event(self, ev):
        from .main_window import ro_item
        t = ev.get("type")
        if t == "bench_env":
            self.env.setPlainText("\n".join(f"{k}: {v}" for k, v in ev["env"].items()))
        elif t == "bench_start":
            run, runs = ev["run"], ev["runs"]
            self.lbl_status.setText(tr("測定中 {n} / {runs}: {label}", n=run + 1, runs=runs, label=_label(ev)))
            self.bar_run.setValue(0)
            self.lbl_run.setText(f"0 / {ev['bytes'] / 1048576:,.0f} MiB")
            self._set_row_state(run, ST_RUN, RUNNING)
            self.lbl_time.setText(self._elapsed_text(runs))
        elif t == "bench_progress":
            tot = ev["total"] or 1
            self.bar_run.setValue(int(ev["bytes_done"] / tot * 1000))
            speed = ev["bytes_done"] / ev["elapsed"] / 1e6 if ev["elapsed"] else 0
            self.lbl_run.setText(f"{ev['bytes_done'] / 1048576:,.0f} / {tot / 1048576:,.0f} MiB   {speed:,.1f} MB/s")
            self.lbl_time.setText(self._elapsed_text(ev["runs"]))
        elif t == "bench_row":
            r = ev["row"]
            run = r.get("run", self.done_runs)
            self.done_runs += 1
            self.bar_all.setValue(self.done_runs)
            self.bar_run.setValue(1000)
            vals = [r.get("status", r.get("error", "")), r["format"], r["compression"],
                    r.get("level") if r["compression"] == "deflate" else "-", r.get("workers"),
                    r.get("seconds", "-"), r.get("MBps", "-"), r.get("cpu_cores", "-"), r.get("ratio", "-"),
                    " ".join(f"{k}={v}" for k, v in (r.get("stages") or {}).items())]
            for c, v in enumerate(vals):
                self.table.setItem(run, c, ro_item(v))
            if r.get("status") != "COMPLETE":
                self._set_row_state(run, vals[0], QColor("#ffd6d6"))
        elif t == "bench_done":
            if ev.get("error"):
                self.lbl_status.setText(tr("ベンチマークを開始できませんでした"))
                self.env.appendPlainText(ev["error"])
            else:
                res = ev["result"]
                self.result = res
                self.btn_csv.setEnabled(True)
                self.env.appendPlainText(tr("\n結果ファイル: {file}\nCSV: {csv}\n全形式の取得時 MD5 一致: {md5}",
                                            file=ev.get('file'), csv=ev.get('csv'), md5=res['consistent_md5']))

    def save_csv(self):
        if not self.result:
            return
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self, tr("ベンチマーク結果を CSV で保存"),
                                              time.strftime("benchmark_%Y%m%d_%H%M%S.csv"), "CSV (*.csv)")
        if not path:
            return
        src_spec, _ = jobmod.build_source_spec(self.spec)
        st, msg, _d, _n = checks.classify_path(checks.Resolver(), path, src_spec)
        if st != checks.SAFE:
            QMessageBox.critical(self, tr("ベンチマーク"), tr("この場所には保存できません（{st}）: {msg}", st=checks.STATUS_JA[st], msg=msg))
            return
        from ..benchmark.bench import write_csv
        try:
            write_csv(self.result, path, mode="w")
        except OSError as e:
            QMessageBox.critical(self, tr("ベンチマーク"), tr("保存に失敗しました: {err}", err=e))
            return
        self.env.appendPlainText(tr("CSV を保存しました: {path}", path=path))

    def on_finished(self, code):
        self.mw.proc = None
        self.running = False
        self.btn.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        total = self.bar_all.maximum()
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.text() in (ST_WAIT, ST_RUN):
                self._set_row_state(r, tr("未実施（中止）"), None)
        if self.done_runs >= total and total:
            self.lbl_status.setText(tr("完了: {n} 件の測定が終わりました（{el}）", n=self.done_runs, el=self._elapsed_text(total)))
        else:
            self.lbl_status.setText(tr("終了: {n} / {total} 件で停止しました", n=self.done_runs, total=total))
