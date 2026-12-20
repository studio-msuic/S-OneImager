"""Rescue acquisition tab: ddrescue-style multi-pass imaging of a failing physical disk."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                             QDoubleSpinBox, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                             QScrollArea, QSizePolicy, QSpinBox, QSplitter, QTabWidget, QVBoxLayout, QWidget)

from ..timefmt import fmt_finish, fmt_hms
from .. import APP_NAME, config
from ..acqlog.report import VERIFY_JA, human
from ..device import disk_timeout
from ..device.identity import DiskFingerprint
from ..i18n import tr
from ..rescue import job as rjob
from ..rescue.job import STATUS_JA, text_report
from ..rescue.rescue_map import MAP_SUFFIX
from ..safety import checks
from ..winapi import kernel as k
from .announce import headline
from .logical_tab import format_eta
from .content_view import ContentView, volumes_of_disk
from .disk_tree import DiskTree
from . import smart_view
from .naming import EvidenceRow, NameRow, apply_hash_defaults, case_note_label, check_names
from .safety_view import CheckThread, SafetyPanel
from .threads import keep_until_finished
from .verify_stop import VerifyStop, end_texts

EXPLAIN = (tr("障害のある媒体向けの取得です。読める領域を先に大きなブロックで取得し、読めない箇所は飛ばして後から "
           "Trim・Scrape・Retry（必要なら逆方向）で回収します。読み込みは 1 本のみで、並列化しません。"
           "取得状態は保存先の Rescue Map に随時保存され、中断後も同じ媒体であることを確認したうえで続きから再開できます。"
           "媒体が切断された場合は不良セクタとして扱わず停止します（「切断時」の「自動で再開する」を選ぶと、再接続を待って続けます）。"))
OUT_NOTE = tr("一時 RAW（スパース）に救出してから最終形式を作成します。保存先には媒体容量以上（E01/AFF4 は約 2 倍）の空きが必要です。")
TIMEOUT_NOTE = tr("読み取りが応答しないとき、Windows はこの時間待ってから同じ読み取りを 8 回やり直します。"
                  "短くすると、不良箇所で止まる時間が減ります。すべてのディスクに効く設定で、短すぎると、"
                  "止まっている HDD が回り出すのを待つ間にもエラーになることがあります。変更は Windows の再起動後に効きます。")
PT_NOTE = tr("Windows の読み取りの代わりに、媒体へ読み取り命令（READ）を直接送ります。不良箇所で止まる時間を 1 命令ごとに"
             "上限で打ち切り、媒体が返したエラーの内容（センスデータ）をログに残します。媒体を書き込みもできるハンドルで開きますが、"
             "送る命令は読み取り・識別と SCT ERC だけに限っています。開始時に容量と数か所の内容を通常の読み取りと照合し、"
             "合わない・通らない接続（カードリーダー等）では通常の読み取りで続けます。SCT ERC は電源を切ると戻る設定で、"
             "読み取りの終了時に元の値へ戻します（戻せなかったときはログに残ります）。対応は主に NAS 向け・業務用の HDD です。")
SATA_NOTE = tr("この媒体は USB 変換を通してつながっています。傷んだ HDD は、PC の SATA 端子に直接つなぐと、"
               "固まったときに切断されにくくなり、媒体が返したエラーの内容がそのまま記録され、強化読み取りの "
               "SCT ERC の命令も届きやすくなります。USB のままでも取得はできます。")
GREEN, YELLOW, RED = "#dcf5dc", "#fff3c4", "#ffd6d6"


def usb_hdd(d) -> bool:
    """USB-attached, fixed, not known to be an SSD: a disk that could be moved to a SATA port."""
    return d.bus_type == "USB" and d.removable is not True and d.seek_penalty is not False
PASS_JA = {"copy1": tr("Copy（順方向）"), "copy2": tr("Copy（逆方向）"), "copy3": tr("Copy（スキップなし）"), "trim": "Trim",
           "scrape": "Scrape", "retry": "Retry"}
BLOCKS = ((64 << 10, "64 KiB"), (256 << 10, "256 KiB"), (1 << 20, "1 MiB"), (4 << 20, "4 MiB"))
STATE_COLORS = {"FINISHED": "#3fae49", "UNTRIED": "#b4b4b4", "NON_TRIMMED": "#e6c840", "NON_SCRAPED": "#e6c840",
                "BAD": "#d83a3a", "RETRY_PENDING": "#ee8a2a"}
PROGRESS_KEYS = (("finished", "FINISHED"), ("untried", "UNTRIED"), ("non_trimmed", "NON_TRIMMED"),
                 ("non_scraped", "NON_SCRAPED"), ("bad", "BAD"), ("retry_pending", "RETRY_PENDING"))
BAD_TABLE_ROWS = 200
AUTO_NOTE = tr("電源が一瞬切れて切断される SD カードなどで使います。切断されたら同じ媒体が再び現れるのを待ち、識別情報・安全確認・"
               "取得済みデータの照合をやり直してから続きを読みます。同じ位置で「後回しにする回数」だけ切断した範囲は、読めない範囲として後回しにします。"
               "再接続のたびに Windows がボリュームを認識するので、「USBライトブロッカー」タブで書き込み防止と自動マウントの無効化をしてから使ってください。")


def rescue_report(spec: dict, resolver=None) -> checks.SafetyReport:
    """The checks RescueJob runs before opening the source, plus input problems."""
    s, o = spec["source"], spec["output"]
    problems, complete = [], True
    if not s:
        problems.append(tr("取得元の物理ディスクを選択してください"))
        complete = False
    else:
        ok, why = DiskFingerprint(**s["fingerprint"]).identifiable()
        if not ok:
            problems.append(tr("この媒体は識別できないため取得できません: {why}", why=why))
    if not o["dest_dir"] or not o["base_name"]:
        problems.append(tr("保存先フォルダとファイル名を指定してください"))
        complete = False
    elif any(c in o["base_name"] for c in '\\/:*?"<>|'):
        problems.append(tr("ファイル名に使用できない文字が含まれています"))
    if not spec["hashes"]:
        problems.append(tr("ハッシュ方式を 1 つ以上選択してください"))
    if not spec["work_dir"] or not spec["log_dir"]:
        problems.append(tr("作業フォルダとログ保存先を物理保全タブで指定してください"))
        complete = False
    mp = spec["rescue"].get("resume_map")
    if mp and not os.path.isfile(mp):
        problems.append(tr("Rescue Map が見つかりません: {path}", path=mp))
    rep = rjob.preview_report(spec, resolver) if complete else checks.SafetyReport()
    for p in problems:
        rep.add(tr("設定"), tr("入力"), checks.UNSAFE, p)
    return rep


def pass_ja(name: str) -> str:
    if name and name.startswith("retry") and name[5:].isdigit():
        return f"Retry {name[5:]}"
    return PASS_JA.get(name, name or "-")




class MapBar(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(26)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.size_total = 0
        self.sizes: dict[str, int] = {}
        self.ranges: list | None = None

    def clear(self):
        self.size_total, self.sizes, self.ranges = 0, {}, None
        self.update()

    def set_progress(self, s: dict):
        self.size_total = int(s.get("size") or 0)
        self.sizes = {st: int(s.get(key) or 0) for key, st in PROGRESS_KEYS}
        rng = s.get("map")
        self.ranges = list(rng) if isinstance(rng, (list, tuple)) and rng else None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#e8e8e8"))
        total = self.size_total or sum(self.sizes.values())
        if total > 0:
            if self.ranges:
                for rg in self.ranges:
                    try:
                        a, b, st = rg[0], rg[1], rg[2]
                    except (IndexError, TypeError):
                        continue
                    x0, x1 = a / total * w, b / total * w
                    p.fillRect(QRectF(x0, 0, max(1.0, x1 - x0), h), QColor(STATE_COLORS.get(st, "#b4b4b4")))
            else:
                x = 0.0
                for _key, st in PROGRESS_KEYS:
                    seg = self.sizes.get(st, 0) / total * w
                    if seg > 0:
                        p.fillRect(QRectF(x, 0, max(1.0, seg), h), QColor(STATE_COLORS[st]))
                        x += seg
        p.setPen(QColor("#808080"))
        p.drawRect(0, 0, w - 1, h - 1)
        p.end()


class RescueTab(QWidget):
    STALL_SECONDS = 5

    def __init__(self, mw):
        super().__init__()
        from .main_window import COMPRESSIONS
        self.mw = mw
        self.compressions = COMPRESSIONS
        self.result = None
        self.engine_error = ""
        self.resume_map = ""
        self.report = None
        self.spec_checked = None
        self.resolver = None
        self._token = 0
        self._threads: list[CheckThread] = []
        self._check_specs: dict = {}
        s = mw.settings
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)

        page = QWidget()
        page_lay = QVBoxLayout(page)
        ex = QLabel(EXPLAIN)
        ex.setWordWrap(True)
        page_lay.addWidget(ex)
        cols = QHBoxLayout()
        left = QVBoxLayout()
        right_w = QWidget()
        right = QVBoxLayout(right_w)
        right.setContentsMargins(0, 0, 0, 0)
        # only the settings column scrolls (small screens); the disk views on the left shrink instead
        self.settings_scroll = QScrollArea()
        self.settings_scroll.setWidgetResizable(True)
        self.settings_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.settings_scroll.setWidget(right_w)
        cols.addLayout(left, 1)
        cols.addWidget(self.settings_scroll, 1)
        page_lay.addLayout(cols, 1)

        g = QGroupBox(tr("取得元（物理ディスク）"))
        v = QVBoxLayout(g)
        row = QHBoxLayout()
        self.cb_disk = QComboBox()
        self.cb_disk.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cb_disk.setMinimumContentsLength(30)
        self.cb_disk.currentIndexChanged.connect(self._disk_changed)
        self.btn_refresh = QPushButton(tr("一覧を更新"))
        self.btn_refresh.clicked.connect(self.reload_inventory)
        row.addWidget(self.cb_disk, 1)
        row.addWidget(self.btn_refresh)
        v.addLayout(row)
        self.lbl_disk = QLabel(tr("取得元を選択してください"))
        self.lbl_disk.setWordWrap(True)
        self.lbl_disk.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.lbl_disk)
        self.lbl_smart = QLabel()
        self.lbl_smart.setWordWrap(True)
        self.lbl_smart.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_smart.setVisible(False)
        v.addWidget(self.lbl_smart)
        self.lbl_sata = QLabel(SATA_NOTE)
        self.lbl_sata.setWordWrap(True)
        self.lbl_sata.setStyleSheet(f"padding:6px;color:#3a2a00;background:{YELLOW}")
        self.lbl_sata.setVisible(False)
        v.addWidget(self.lbl_sata)
        mw.smart.ready.connect(self._smart_ready)
        left.addWidget(g)

        g = QGroupBox(tr("選択ディスクの構成（確認用）"))
        v = QVBoxLayout(g)
        self.disk_tree = DiskTree()
        self.disk_tree.tree.setMinimumHeight(100)
        self.disk_tree.tree.setColumnWidth(0, 300)
        v.addWidget(self.disk_tree)
        self.content_view = ContentView(orientation=Qt.Orientation.Vertical)
        self.content_view.tree.tree.setMinimumHeight(100)
        self.content_view.preview.setMinimumHeight(80)
        v.addWidget(self.content_view, 1)
        self._tree_disk = self._tree_vols = None
        left.addWidget(g, 1)

        g = QGroupBox(tr("出力"))
        f = QFormLayout(g)
        self.cb_format = QComboBox()
        self.cb_format.addItems(["RAW", "E01", "AFF4"])
        self.cb_comp = QComboBox()
        self.sp_level = QSpinBox()
        self.sp_level.setRange(1, 9)
        self.sp_level.setValue(1)
        self.ed_dest = QLineEdit(s.get("rescue_dest_dir", ""))
        self.btn_dest = QPushButton(tr("参照…"))
        self.btn_dest.clicked.connect(self.pick_dest)
        r = QHBoxLayout()
        r.addWidget(self.ed_dest)
        r.addWidget(self.btn_dest)
        self.ed_base = QLineEdit(time.strftime("%Y%m%d_"))
        self.name_row = NameRow(self.ed_base, model=lambda: getattr(self.current_disk(), "model", ""))
        fr = QHBoxLayout()
        fr.addWidget(self.cb_format, 1)
        fr.addWidget(QLabel(tr("圧縮")))
        fr.addWidget(self.cb_comp, 2)
        fr.addWidget(QLabel(tr("圧縮レベル")))
        fr.addWidget(self.sp_level)
        f.addRow(tr("形式"), fr)
        f.addRow(tr("保存先フォルダ"), r)
        f.addRow(tr("ファイル名（拡張子なし）"), self.name_row)
        self.ck_md5, self.ck_sha1, self.ck_sha256 = QCheckBox("MD5"), QCheckBox("SHA-1"), QCheckBox("SHA-256")
        apply_hash_defaults(self.ck_md5, self.ck_sha1, self.ck_sha256)
        self.ck_verify = QCheckBox(tr("取得後にイメージを再読込して検証する"))
        self.ck_verify.setChecked(True)
        hr = QHBoxLayout()
        for w in (self.ck_md5, self.ck_sha1, self.ck_sha256, self.ck_verify):
            hr.addWidget(w)
        hr.addStretch()
        f.addRow(tr("ハッシュ・検証"), hr)
        note = QLabel(OUT_NOTE)
        note.setWordWrap(True)
        f.addRow(note)
        right.addWidget(g)
        self.cb_format.currentTextChanged.connect(self._format_changed)
        self._format_changed(self.cb_format.currentText())

        g = QGroupBox(tr("救出設定"))
        f = QFormLayout(g)
        self.cb_block = QComboBox()
        for size, lab in BLOCKS:
            self.cb_block.addItem(lab, size)
        self.cb_block.setCurrentIndex(self.cb_block.findData(1 << 20))
        self.ck_reverse = QCheckBox(tr("逆方向パスを行う"))
        self.ck_reverse.setChecked(True)
        self.sp_retries = QSpinBox()
        self.sp_retries.setRange(0, 10)
        self.sp_retries.setValue(1)
        br = QHBoxLayout()
        br.addWidget(self.cb_block)
        br.addSpacing(12)
        br.addWidget(QLabel(tr("リトライ回数")))
        br.addWidget(self.sp_retries)
        br.addSpacing(12)
        br.addWidget(self.ck_reverse)
        br.addStretch()
        f.addRow(tr("ブロックサイズ"), br)
        row = QHBoxLayout()
        self.btn_resume = QPushButton(tr("Rescue Map を選んで再開…"))
        self.btn_resume.clicked.connect(self.pick_resume)
        self.btn_new = QPushButton(tr("新規"))
        self.btn_new.clicked.connect(self.clear_resume)
        row.addWidget(self.btn_resume)
        row.addWidget(self.btn_new)
        row.addStretch()
        f.addRow(tr("再開"), row)
        self.lbl_resume = QLabel(tr("新規に取得します"))
        self.lbl_resume.setWordWrap(True)
        self.lbl_resume.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f.addRow("", self.lbl_resume)
        self.ck_finish = QCheckBox(tr("残りを読まずに、ここまでの結果で最終イメージを作る"))
        self.ck_finish.setEnabled(False)
        f.addRow("", self.ck_finish)
        self.ck_auto = QCheckBox(tr("自動で再開する（SD カードの瞬断など）"))
        self.ck_auto.setChecked(bool(s.get("rescue_auto_reconnect", False)))
        self.sp_wait = QSpinBox()
        self.sp_wait.setRange(1, 1440)
        self.sp_wait.setValue(int(s.get("rescue_reconnect_wait_min", 10)))
        self.sp_wait.setSuffix(tr(" 分"))
        self.sp_spot = QSpinBox()
        self.sp_spot.setRange(1, 20)
        self.sp_spot.setValue(int(s.get("rescue_same_spot_limit", 3)))
        self.sp_spot.setSuffix(tr(" 回"))
        f.addRow(tr("切断時"), self.ck_auto)
        for lab, w in ((tr("再接続の待ち時間"), self.sp_wait), (tr("後回しにする回数"), self.sp_spot)):
            row = QHBoxLayout()
            row.addWidget(w)
            row.addStretch()
            f.addRow(lab, row)
        note = QLabel(AUTO_NOTE)
        note.setWordWrap(True)
        f.addRow(note)
        self.ck_auto.toggled.connect(self._auto_toggled)
        self._auto_toggled(self.ck_auto.isChecked())
        self.dt_backend = None
        self.lbl_timeout = QLabel()
        self.lbl_timeout.setWordWrap(True)
        self.lbl_timeout.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.sp_timeout = QSpinBox()
        self.sp_timeout.setRange(disk_timeout.MIN_SECONDS, disk_timeout.MAX_SECONDS)
        self.sp_timeout.setValue(15)
        self.sp_timeout.setSuffix(tr(" 秒"))
        self.btn_timeout = QPushButton(tr("変更"))
        self.btn_timeout.clicked.connect(self.change_timeout)
        self.btn_timeout_restore = QPushButton(tr("元に戻す"))
        self.btn_timeout_restore.clicked.connect(self.restore_timeout)
        row = QHBoxLayout()
        row.addWidget(self.sp_timeout)
        row.addWidget(self.btn_timeout)
        row.addWidget(self.btn_timeout_restore)
        row.addStretch()
        f.addRow(tr("Windows の待ち時間"), self.lbl_timeout)
        f.addRow("", row)
        note = QLabel(TIMEOUT_NOTE)
        note.setWordWrap(True)
        f.addRow(note)
        right.addWidget(g)
        self.update_timeout()

        g = QGroupBox(tr("強化読み取り（パススルー）"))
        f = QFormLayout(g)
        self.ck_pt = QCheckBox(tr("パススルーで読む（1 命令ごとに待ち時間の上限をかけ、媒体の応答を記録する）"))
        self.ck_pt.setChecked(bool(s.get("rescue_passthrough", False)))
        self.sp_pt_timeout = QSpinBox()
        self.sp_pt_timeout.setRange(1, 120)
        self.sp_pt_timeout.setValue(int(s.get("rescue_pt_timeout", 10)))
        self.sp_pt_timeout.setSuffix(tr(" 秒"))
        self.ck_erc = QCheckBox(tr("HDD の中の読み直し時間の上限（SCT ERC）を設定する"))
        self.ck_erc.setChecked(bool(s.get("rescue_erc", False)))
        self.sp_erc = QDoubleSpinBox()
        self.sp_erc.setRange(0.5, 30.0)
        self.sp_erc.setSingleStep(0.5)
        self.sp_erc.setDecimals(1)
        self.sp_erc.setValue(float(s.get("rescue_erc_seconds", 2.0)))
        self.sp_erc.setSuffix(tr(" 秒"))
        f.addRow(self.ck_pt)
        for lab, w in ((tr("1 命令の待ち時間の上限"), self.sp_pt_timeout), ("", self.ck_erc), (tr("読み直し時間の上限"), self.sp_erc)):
            row = QHBoxLayout()
            row.addWidget(w)
            row.addStretch()
            f.addRow(lab, row)
        note = QLabel(PT_NOTE)
        note.setWordWrap(True)
        f.addRow(note)
        right.addWidget(g)
        self.ck_pt.toggled.connect(self._pt_toggled)
        self.ck_erc.toggled.connect(self._pt_toggled)
        self._pt_toggled()

        g = QGroupBox(tr("ケース情報"))
        cg = QGridLayout(g)
        self.ed_case, self.ed_evid, self.ed_exam, self.ed_desc, self.ed_notes = (QLineEdit() for _ in range(5))
        self.ed_exam.setText(s.get("examiner", ""))
        self.evid_row = EvidenceRow(self.ed_desc, self.ed_base)
        for r_, c_, lab, ed in ((0, 0, tr("事件番号"), self.ed_case), (0, 2, tr("証拠番号"), self.ed_evid),
                                (1, 0, tr("担当者"), self.ed_exam), (1, 2, tr("備考"), self.ed_notes)):
            cg.addWidget(QLabel(lab), r_, c_)
            cg.addWidget(ed, r_, c_ + 1)
        cg.addWidget(QLabel(tr("証拠名（Description）")), 2, 0)
        cg.addWidget(self.evid_row, 2, 1, 1, 3)
        cg.addWidget(case_note_label(), 3, 0, 1, 4)
        cg.setColumnStretch(1, 1)
        cg.setColumnStretch(3, 1)
        right.addWidget(g)
        right.addStretch()
        row = QHBoxLayout()
        self.btn_next = QPushButton(tr("安全確認へ進む"))
        self.btn_next.setMinimumHeight(40)
        self.btn_next.setMinimumWidth(160)
        self.btn_next.clicked.connect(lambda: self.tabs.setCurrentWidget(self.safety_page))
        row.addStretch()
        row.addWidget(self.btn_next)
        right.addLayout(row)
        page_scroll = QScrollArea()
        page_scroll.setWidgetResizable(True)
        page_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        page_scroll.setWidget(page)
        self.source_page = page_scroll
        self.tabs.addTab(page_scroll, tr("1. 取得元・救出設定"))

        self.safety = SafetyPanel(tr("取得元のディスク番号・モデル名・シリアル番号・容量を目視で確認しました"))
        self.safety.run_clicked.connect(self.run_safety)
        self.safety.ck_confirm.stateChanged.connect(self.refresh_start)
        self.btn_start = QPushButton(tr("取得開始"))
        self.btn_start.setMinimumHeight(40)
        self.btn_start.setMinimumWidth(160)
        self.btn_start.clicked.connect(self.start)
        self.safety.add_action(self.btn_start)
        self.safety_page = self.safety
        self.tabs.addTab(self.safety, tr("2. 安全確認・取得開始"))

        pg = QWidget()
        pv_lay = QVBoxLayout(pg)
        self.lbl_stage = QLabel(tr("待機中"))
        bold = QFont()
        bold.setPointSize(12)
        bold.setBold(True)
        self.lbl_stage.setFont(bold)
        pv_lay.addWidget(self.lbl_stage)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self._stage_text, self._stage_t0 = "", 0.0
        self._busy_timer = QTimer(self)
        self._busy_timer.setInterval(1000)
        self._busy_timer.timeout.connect(self._tick_stage)
        self._prog_pass, self._last_prog_t, self._dt_text = "", 0.0, ""
        self._stall_timer = QTimer(self)
        self._stall_timer.setInterval(1000)
        self._stall_timer.timeout.connect(self._tick_stall)
        pv_lay.addWidget(self.bar)
        self.map_bar = MapBar()
        pv_lay.addWidget(self.map_bar)
        legend = QLabel(" ".join(f"<span style='color:{STATE_COLORS[st]}'>■</span>{lab}" for st, lab in (
            ("FINISHED", tr("取得済み")), ("UNTRIED", tr("未試行")), ("NON_TRIMMED", tr("未トリム/未スクレイプ")), ("BAD", tr("不良")),
            ("RETRY_PENDING", tr("再試行待ち")))))
        pv_lay.addWidget(legend)
        split = QSplitter(Qt.Orientation.Horizontal)
        pw = QWidget()
        grid = QGridLayout(pw)
        self.pv = {}
        names = [("pass", tr("現在のパス")), ("offset", tr("現在のオフセット")), ("finished", "Finished"), ("untried", "Untried"),
                 ("non_trimmed", "Non-trimmed"), ("non_scraped", "Non-scraped"), ("bad", "Bad"),
                 ("retry_pending", "Retry pending"), ("speed", tr("Read 速度")), ("good_pct", "Good %"),
                 ("bad_pct", "Bad %"), ("eta", "ETA"), ("errors", tr("エラー数")), ("reconnects", tr("切断・再開"))]
        for key, lab in names:
            lb = QLabel(lab + ":")
            lb.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            val = QLabel("-")
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.pv[key] = val
            r = grid.rowCount()
            grid.addWidget(lb, r, 0)
            grid.addWidget(val, r, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(grid.rowCount(), 1)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(pw)
        gp = QGroupBox(tr("進捗"))
        QVBoxLayout(gp).addWidget(sc)
        split.addWidget(gp)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        gl = QGroupBox(tr("ログ"))
        QVBoxLayout(gl).addWidget(self.log_view)
        split.addWidget(gl)
        split.setSizes([620, 620])
        pv_lay.addWidget(split, 1)
        row = QHBoxLayout()
        self.btn_cancel = QPushButton(tr("中止"))
        self.btn_cancel.setMinimumHeight(40)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel)
        self.vstop = VerifyStop(self)
        row.addStretch()
        row.addWidget(self.btn_cancel)
        pv_lay.addLayout(row)
        self.progress_page = pg
        self.tabs.addTab(pg, tr("3. 取得進捗"))

        rp = QWidget()
        rv = QVBoxLayout(rp)
        self.banner = QLabel(tr("まだ取得していません"))
        self.banner.setWordWrap(True)
        rv.addWidget(self.banner)
        self.lbl_bad = QLabel("")
        self.lbl_bad.setWordWrap(True)
        rv.addWidget(self.lbl_bad)
        self.lbl_pt = QLabel("")
        self.lbl_pt.setWordWrap(True)
        self.lbl_pt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rv.addWidget(self.lbl_pt)
        row = QHBoxLayout()
        self.btn_bl_keys = QPushButton(tr("BitLocker の鍵を指定して、読めなかったファイルを調べる…"))
        self.btn_bl_keys.setToolTip(tr("暗号化されていてファイルを特定できなかったパーティションを、回復パスワード・回復キーの"
                                       "ファイル・BEK・.fvek で開いて調べ直します。救出のログは変えず、一覧は別の CSV に書きます"))
        self.btn_bl_keys.clicked.connect(self.recheck_with_keys)
        self.btn_bl_keys.setVisible(False)
        row.addWidget(self.btn_bl_keys)
        row.addStretch(1)
        rv.addLayout(row)
        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        mono = QFont("MS Gothic")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.result_view.setFont(mono)
        rv.addWidget(self.result_view, 1)
        self.result_page = rp
        self.tabs.addTab(rp, tr("4. 取得結果"))
        self.refresh_disks()
        self.tabs.currentChanged.connect(self.tab_changed)
        self.watch_inputs()

    # ------------------------------------------------------------------ source
    def showEvent(self, e):
        super().showEvent(e)
        if self.mw.proc is None:
            self.refresh_disks()
        self.update_timeout()

    # ------------------------------------------------------------------ Windows disk timeout
    def update_timeout(self) -> dict:
        st = disk_timeout.status(self.dt_backend)
        self.lbl_timeout.setText(disk_timeout.describe(st))
        admin = k.is_admin()
        self.sp_timeout.setEnabled(admin and st["set"] is not None)
        self.btn_timeout.setEnabled(admin and st["set"] is not None)
        self.btn_timeout_restore.setEnabled(admin and bool(st["managed"]))
        tip = "" if admin else tr("変更には管理者として起動が必要です")
        for w in (self.sp_timeout, self.btn_timeout, self.btn_timeout_restore):
            w.setToolTip(tip)
        return st

    def change_timeout(self):
        n = self.sp_timeout.value()
        if QMessageBox.question(self, APP_NAME, tr(
                "Windows の読み取りの待ち時間を {n} 秒にします（応答しない 1 か所で最大 約 {total}）。\n"
                "すべてのディスクに効く設定です。変更は Windows の再起動後に効きます。\n"
                "変更前の値は記録し、「元に戻す」で戻せます。\n\n変更しますか？",
                n=n, total=disk_timeout.fmt_wait(n * disk_timeout.ATTEMPTS))) != QMessageBox.StandardButton.Yes:
            return
        try:
            disk_timeout.set_seconds(n, self.dt_backend)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP_NAME, tr("待ち時間を変更できませんでした。\n\n{err}", err=e))
        else:
            QMessageBox.information(self, APP_NAME, tr("変更しました。Windows を再起動すると効きます。"))
        self.update_timeout()

    def restore_timeout(self):
        try:
            disk_timeout.restore(self.dt_backend)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("待ち時間を元に戻せませんでした。\n\n{err}", err=e))
        else:
            QMessageBox.information(self, APP_NAME, tr("元に戻しました。Windows を再起動すると効きます。"))
        self.update_timeout()

    def reload_inventory(self):
        self.mw.refresh_inventory()
        inv = getattr(self.mw, "_inv", None)
        done = getattr(inv, "done", None)
        if done is not None:
            done.connect(self._inventory_reloaded)
        self.refresh_disks()

    def _inventory_reloaded(self, *_):
        QTimer.singleShot(0, self.refresh_disks)

    def refresh_disks(self):
        keep = self.current_disk()
        key = (keep.number, keep.serial) if keep else None
        self.cb_disk.blockSignals(True)
        self.cb_disk.clear()
        for d in self.mw.disks:
            self.cb_disk.addItem(tr("PhysicalDrive{num}  {model}  {serial}  {size}", num=d.number,
                                    model=d.model or tr("(モデル不明)"), serial=d.serial or tr("(シリアル不明)"),
                                    size=human(d.size)), d)
        idx = -1
        if key:
            idx = next((i for i in range(self.cb_disk.count())
                        if (self.cb_disk.itemData(i).number, self.cb_disk.itemData(i).serial) == key), -1)
        self.cb_disk.setCurrentIndex(idx)
        self.cb_disk.blockSignals(False)
        self._disk_changed()

    def current_disk(self):
        i = self.cb_disk.currentIndex()
        return self.cb_disk.itemData(i) if i >= 0 else None

    def _disk_changed(self, *_):
        d = self.current_disk()
        self.name_row.refresh_model()
        if d is None:
            self.lbl_disk.setText(tr("取得元を選択してください") if self.cb_disk.count() else
                                  tr("物理ディスクが見つかりません（「一覧を更新」を押してください）"))
            self._show_tree(None)
            self.lbl_smart.setVisible(False)
            self.lbl_sata.setVisible(False)
            return
        self.lbl_sata.setVisible(usb_hdd(d))
        self._show_smart(d, self.mw.smart.request(d))
        self.lbl_disk.setText(
            tr("モデル: {model}　シリアル: {serial}\n容量: {size} ({bytes} bytes)　"
               "セクタ: 論理 {logical} / 物理 {physical}　接続: {bus}", model=d.model or '-', serial=d.serial or '-',
               size=human(d.size), bytes=d.size, logical=d.logical_sector_size, physical=d.physical_sector_size,
               bus=d.bus_type or '-')
            + (tr("　システムディスク") if d.is_system else "")
            + (tr("　S-Imager の実行元") if getattr(d, "runs_app", False) else "")
            + (tr("\nUSB 機器のインスタンスID: {id}", id=d.usb["instance_id"]) if getattr(d, "usb", None) else ""))
        self._show_tree(d)

    def _show_smart(self, d, st):
        self.lbl_smart.setText(smart_view.label_text(st))
        self.lbl_smart.setStyleSheet(smart_view.label_style(st))
        self.lbl_smart.setVisible(True)

    def _smart_ready(self, key, st):
        d = self.current_disk()
        if d is not None and smart_view.disk_key(d) == key:
            self._show_smart(d, st)

    def _show_tree(self, d):
        vols = self.mw.vols
        if d is self._tree_disk and vols is self._tree_vols:
            return
        self._tree_disk, self._tree_vols = d, vols
        self.disk_tree.set_disk(d, vols if d is not None else None)
        self.content_view.set_volumes(volumes_of_disk(vols, d) if d is not None else None, d)

    def source_spec(self, d) -> dict:
        fp = DiskFingerprint.from_disk(d)
        encrypted = [v for v in self.mw.vols if d.number in v.disk_numbers and (v.bitlocker or {}).get("encrypted")]
        from ..device import automount
        from ..device import removable_read
        from ..device import usb_writeblock as usb_wb
        from .content_view import volumes_of_disk
        from .main_window import disk_bitlocker_text, media_history
        src = {
            "kind": "disk", "mode": "disk_bitlocker" if encrypted or getattr(d, "bitlocker_partitions", None) else "disk",
            "device_path": d.path,
            "fingerprint": fp.to_dict(), "size": d.size, "model": d.model, "serial": d.serial, "bus_type": d.bus_type,
            "buses": [d.bus_type], "removable": d.removable, "label": d.display_name, "usb": getattr(d, "usb", {}),
            "bitlocker_text": disk_bitlocker_text(d, self.mw.vols),
            "write_state": {"os_read_only": d.os_read_only, "media_writable": d.writable,
                            "automount": automount.source_describe(automount.status(), d.removable),
                            "removable_deny_read": removable_read.describe(removable_read.status())},
            **media_history(volumes_of_disk(self.mw.vols, d)),
        }
        src["write_state"]["usb_write_blocker"] = usb_wb.source_state(src, writable_of=lambda _p: d.writable)["text"]
        return src

    # ------------------------------------------------------------------ output / resume
    def _format_changed(self, fmt):
        self.cb_comp.clear()
        for key, lab in self.compressions[fmt]:
            self.cb_comp.addItem(lab, key)
        self.sp_level.setEnabled(fmt != "RAW")

    def pick_dest(self):
        d = QFileDialog.getExistingDirectory(self, tr("保存先フォルダ"), self.ed_dest.text())
        if d:
            self.ed_dest.setText(os.path.normpath(d))

    def pick_resume(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("再開する Rescue Map"), self.ed_dest.text(),
                                           "Rescue Map (*.rescue.map.json)")
        if p:
            self.set_resume(p)

    def set_resume(self, path: str):
        path = os.path.normpath(path)
        if not path.endswith(MAP_SUFFIX):
            QMessageBox.warning(self, APP_NAME, tr("Rescue Map のファイル名は {suffix} で終わる必要があります", suffix=MAP_SUFFIX))
            return
        self.resume_map = path
        self.ed_dest.setText(os.path.dirname(path))
        self.ed_base.setText(os.path.basename(path)[:-len(MAP_SUFFIX)])
        for w in (self.ed_dest, self.name_row, self.btn_dest):
            w.setEnabled(False)
        self.lbl_resume.setText(tr("再開: {path}\n保存先とファイル名はマップに合わせて固定されます", path=path))
        self.ck_finish.setEnabled(True)
        self.on_inputs_changed()

    def _auto_toggled(self, on):
        self.sp_wait.setEnabled(on)
        self.sp_spot.setEnabled(on)

    @staticmethod
    def _open_how(spec) -> str:
        p = spec["rescue"].get("passthrough")
        if not p:
            return tr("媒体は読み取り専用で開きます。")
        erc = tr("HDD の読み直し時間の上限（SCT ERC）を {v:.1f} 秒に設定し、終了時に元の値へ戻します（電源を切ると戻る設定）。",
                 v=p["erc"] / 10) if p.get("erc") is not None else ""
        return tr("強化読み取り（パススルー）のため、媒体を書き込みもできるハンドルで開きます。"
                  "送る命令は読み取り・識別と SCT ERC だけです。{erc}\n\n", erc=erc)

    def _pt_toggled(self, *_):
        on = self.ck_pt.isChecked()
        self.sp_pt_timeout.setEnabled(on)
        self.ck_erc.setEnabled(on)
        self.sp_erc.setEnabled(on and self.ck_erc.isChecked())

    def clear_resume(self):
        self.resume_map = ""
        for w in (self.ed_dest, self.name_row, self.btn_dest):
            w.setEnabled(True)
        self.lbl_resume.setText(tr("新規に取得します"))
        self.ck_finish.setChecked(False)
        self.ck_finish.setEnabled(False)
        self.on_inputs_changed()

    # ------------------------------------------------------------------ safety check
    def watch_inputs(self):
        mw = self.mw
        sigs = [self.cb_disk.currentIndexChanged, self.cb_format.currentIndexChanged, self.cb_comp.currentIndexChanged,
                self.sp_level.valueChanged, self.ed_dest.textChanged, self.ed_base.textChanged,
                self.ck_md5.toggled, self.ck_sha1.toggled, self.ck_sha256.toggled, self.ck_verify.toggled,
                self.cb_block.currentIndexChanged, self.ck_reverse.toggled, self.sp_retries.valueChanged,
                self.ck_finish.toggled, self.ck_auto.toggled, self.sp_wait.valueChanged, self.sp_spot.valueChanged,
                self.ck_pt.toggled, self.sp_pt_timeout.valueChanged, self.ck_erc.toggled, self.sp_erc.valueChanged,
                mw.ed_work.textChanged, mw.ed_log.textChanged, mw.ck_log_to_dest.toggled]
        sigs += [ed.textChanged for ed in (self.ed_case, self.ed_evid, self.ed_exam, self.ed_desc, self.ed_notes)]
        for sg in sigs:
            sg.connect(self.on_inputs_changed)

    def can_start(self, report) -> bool:
        return bool(report is not None and report.can_start)

    def tab_changed(self, i):
        if (self.tabs.widget(i) is self.safety_page and self.mw.proc is None and self.safety.btn_check.isEnabled()
                and not self.check_is_current()):
            self.run_safety()

    def check_is_current(self) -> bool:
        return self.report is not None and self.spec_checked == self.build_spec()

    def on_inputs_changed(self, *_):
        if (self.report is not None or not self.safety.btn_check.isEnabled()) and not self.check_is_current():
            self._token += 1
            self.report = None
            self.spec_checked = None
            self.safety.btn_check.setEnabled(True)
            self.safety.clear(tr("設定が変更されました。安全確認をやり直してください"))
        self.refresh_start()

    def refresh_start(self, *_):
        ok = self.can_start(self.report) and self.check_is_current() and self.mw.proc is None
        ck = self.safety.ck_confirm
        ck.setEnabled(ok)
        if not ok and ck.isChecked():
            ck.blockSignals(True)
            ck.setChecked(False)
            ck.blockSignals(False)
        self.btn_start.setEnabled(ok and ck.isChecked())

    def run_safety(self):
        self._token += 1
        token = self._token
        self.report = None
        self.spec_checked = None
        self.safety.ck_confirm.setChecked(False)
        spec = self.build_spec()
        self.safety.clear(tr("安全確認を実行しています…"))
        self.safety.btn_check.setEnabled(False)
        self.refresh_start()
        resolver = self.resolver
        t = CheckThread(token, lambda: rescue_report(spec, resolver))
        self._check_specs[token] = spec
        t.done.connect(self._check_done)
        self._threads.append(t)
        t.finished.connect(self._check_finished)
        keep_until_finished(t)
        t.start()

    def _check_done(self, token, rep, err):
        spec = self._check_specs.pop(token, None)
        if spec is not None:
            self.on_checked(token, rep, err, spec)

    def _check_finished(self):
        t = self.sender()
        if t is not None:
            self.forget_thread(t)

    def forget_thread(self, t):
        if t in self._threads:
            self._threads.remove(t)
        t.deleteLater()

    def wait_checks(self, msec: int = 30000) -> None:
        for t in list(self._threads):
            t.wait(msec)

    def on_checked(self, token, rep, err, spec):
        if token != self._token:
            return
        self.safety.btn_check.setEnabled(True)
        if rep is None:
            self.safety.clear(tr("安全確認に失敗しました: {err}", err=err))
            self.safety.banner.setStyleSheet("padding:6px;color:#000000;background:#ffd6d6")
            self.refresh_start()
            return
        self.report = rep
        self.spec_checked = spec
        self.safety.show_report(rep)
        self.refresh_start()

    # ------------------------------------------------------------------ spec / start
    def hashes(self) -> list[str]:
        return [n for ck, n in ((self.ck_md5, "md5"), (self.ck_sha1, "sha1"), (self.ck_sha256, "sha256")) if ck.isChecked()]

    def build_spec(self) -> dict:
        d = self.current_disk()
        if self.resume_map:
            dest = os.path.dirname(self.resume_map)
            base = os.path.basename(self.resume_map)[:-len(MAP_SUFFIX)]
        else:
            dest, base = self.ed_dest.text().strip(), self.ed_base.text().strip()
        rescue = {"block_size": int(self.cb_block.currentData()), "reverse": self.ck_reverse.isChecked(),
                  "retries": self.sp_retries.value()}
        if self.ck_auto.isChecked():
            rescue.update(auto_reconnect=True, reconnect_wait=self.sp_wait.value() * 60,
                          same_spot_limit=self.sp_spot.value())
        if self.ck_pt.isChecked():
            rescue["passthrough"] = {"timeout": self.sp_pt_timeout.value(),
                                     "erc": int(round(self.sp_erc.value() * 10)) if self.ck_erc.isChecked() else None}
        if self.resume_map:
            rescue["resume_map"] = self.resume_map
            if self.ck_finish.isChecked():
                rescue.update(passes=[], finish_now=True)
        return {
            "mode": "rescue",
            "source": self.source_spec(d) if d is not None else {},
            "output": {"dest_dir": dest, "base_name": base, "format": self.cb_format.currentText(),
                       "compression": self.cb_comp.currentData(), "level": self.sp_level.value()},
            "rescue": rescue,
            "hashes": self.hashes(),
            "verify": self.ck_verify.isChecked(),
            "case": {"case_number": self.ed_case.text(), "evidence_number": self.ed_evid.text(),
                     "examiner": self.ed_exam.text(), "description": self.ed_desc.text(), "notes": self.ed_notes.text()},
            "work_dir": self.mw.ed_work.text().strip(),
            "log_dir": self.mw.log_dir_for(dest),
        }

    def start(self):
        mw = self.mw
        if mw.proc is not None:
            QMessageBox.warning(self, APP_NAME, tr("取得・ベンチマーク・検証のいずれかを実行中です"))
            return
        d = self.current_disk()
        if d is None:
            QMessageBox.warning(self, APP_NAME, tr("取得元の物理ディスクを選択してください"))
            return
        ok, why = DiskFingerprint.from_disk(d).identifiable()
        if not ok:
            QMessageBox.warning(self, APP_NAME, tr("この媒体は識別できないため取得できません: {why}", why=why))
            return
        if not k.is_admin():
            QMessageBox.warning(self, APP_NAME, tr("物理ディスクの取得には管理者として起動が必要です"))
            return
        spec = self.build_spec()
        o = spec["output"]
        if not o["dest_dir"] or not o["base_name"]:
            QMessageBox.warning(self, APP_NAME, tr("保存先フォルダとファイル名を指定してください"))
            return
        if any(c in o["base_name"] for c in '\\/:*?"<>|'):
            QMessageBox.warning(self, APP_NAME, tr("ファイル名に使用できない文字が含まれています"))
            return
        if not spec["hashes"]:
            QMessageBox.warning(self, APP_NAME, tr("ハッシュ方式を 1 つ以上選択してください"))
            return
        if not spec["work_dir"] or not spec["log_dir"]:
            QMessageBox.warning(self, APP_NAME, tr("作業フォルダとログ保存先を物理保全タブで指定してください"))
            return
        if self.resume_map and not os.path.isfile(self.resume_map):
            QMessageBox.warning(self, APP_NAME, tr("Rescue Map が見つかりません: {path}", path=self.resume_map))
            return
        if not check_names(self, o["base_name"], spec["case"]["description"]):
            return
        if not (self.can_start(self.report) and self.spec_checked == spec):
            QMessageBox.warning(self, APP_NAME, tr("安全確認が未実行、または安全確認の後に設定が変更されました。"
                                "「2. 安全確認・取得開始」タブで安全確認をやり直してください。"))
            self.on_inputs_changed()
            self.tabs.setCurrentWidget(self.safety_page)
            return
        s = spec["source"]
        kind = tr("再開") if self.resume_map else tr("新規")
        if spec["rescue"].get("finish_now"):
            kind = tr("再開・残りを読まずに最終イメージを作成")
        elif spec["rescue"].get("auto_reconnect"):
            kind += tr("・切断時に自動で再開")
        if QMessageBox.question(
                self, APP_NAME,
                tr("次の媒体のレスキュー保全を開始します（{kind}）。\n\n{label}\nモデル: {model}\n"
                   "シリアル: {serial}\n容量: {size}\n\n"
                   "保存先: {dest}\nファイル名: {name}（{fmt}）\n\n"
                   "{open_how}選択した媒体に間違いはありませんか？", kind=kind,
                   label=s.get('label'), model=s.get('model'), serial=s.get('serial') or '-',
                   size=human(s.get('size')), dest=o['dest_dir'], name=o['base_name'],
                   fmt=o['format'], open_how=self._open_how(spec))) != QMessageBox.StandardButton.Yes:
            return
        work = spec["work_dir"]
        for sub in ("tmp", "engine"):
            os.makedirs(os.path.join(work, sub), exist_ok=True)
        mw.settings.update({"rescue_dest_dir": o["dest_dir"], "rescue_auto_reconnect": self.ck_auto.isChecked(),
                            "rescue_reconnect_wait_min": self.sp_wait.value(),
                            "rescue_same_spot_limit": self.sp_spot.value(), "rescue_passthrough": self.ck_pt.isChecked(),
                            "rescue_pt_timeout": self.sp_pt_timeout.value(), "rescue_erc": self.ck_erc.isChecked(),
                            "rescue_erc_seconds": self.sp_erc.value(), **mw.log_settings()})
        mw.save_settings(dict(mw.settings))
        self.result = None
        self.engine_error = ""
        self.log_view.clear()
        self.result_view.clear()
        self.bar.setValue(0)
        self.map_bar.clear()
        for v in self.pv.values():
            v.setText("-")
        self.pv["reconnects"].setStyleSheet("")
        self.lbl_bad.setText("")
        self.show_passthrough(None)
        self.banner.setText(tr("レスキュー保全を実行中です"))
        self.banner.setStyleSheet("padding:8px;font-size:12pt;font-weight:bold")
        self.lbl_stage.setText(tr("開始しています…"))
        self.tabs.setCurrentWidget(self.progress_page)
        self.spec_checked = None
        self.vstop.reset()
        self.btn_cancel.setEnabled(True)
        self._prog_pass = ""
        self._dt_text = disk_timeout.describe(disk_timeout.status(self.dt_backend))
        self._stall_timer.start()
        mw.launch_engine(spec, self.on_event, self.on_finished)
        self.refresh_start()
        mw._update_start()

    def cancel(self):
        if self.mw.proc is None or self.vstop.skip():
            return
        if QMessageBox.question(self, APP_NAME, tr("レスキュー保全を中止しますか？（Rescue Map と一時 RAW は保持され、後で再開できます）")
                                ) == QMessageBox.StandardButton.Yes and self.mw.proc is not None:
            self.vstop.cancelled()
            self.mw.proc.write(b"cancel\n")
            self.btn_cancel.setEnabled(False)
            self.lbl_stage.setText(tr("中止しています…"))

    # ------------------------------------------------------------------ events
    def on_event(self, ev: dict):
        t = ev.get("type")
        if t in ("stage", "progress", "verify_progress"):
            self._prog_pass = ""
        if t == "stage":
            self.vstop.on_stage(ev.get("stage", ""))
            self._busy(ev.get("text", ""))
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} {ev.get('text')}")
        elif t == "log":
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} {ev.get('message', '')}")
        elif t == "verify_skipped":
            self._not_busy()
            self.lbl_stage.setText(tr("検証を止めました"))
        elif t == "rescue_progress":
            self._not_busy()
            self.show_progress(ev)
        elif t == "progress":
            self._not_busy()
            tot = ev.get("total") or 1
            done, el = ev.get("bytes_done", 0), ev.get("elapsed") or 0
            self.bar.setValue(min(1000, int(done / tot * 1000)))
            self.lbl_stage.setText(tr("最終イメージを作成中 {pct:.1f}%  {speed:,.1f} MB/s", pct=min(100.0, done / tot * 100),
                                      speed=(done / el if el else 0) / 1e6))
        elif t == "verify_progress":
            self._not_busy()
            tot = ev.get("total") or 1
            done, el = ev.get("bytes", 0), ev.get("elapsed") or 0
            self.bar.setValue(min(1000, int(done / tot * 1000)))
            speed = done / el if el else 0
            self.lbl_stage.setText(tr("ハッシュ計算・検証中 {pct:.1f}%  {speed:,.1f} MB/s", pct=min(100.0, done / tot * 100),
                                      speed=speed / 1e6))
        elif t == "rescue_reconnect":
            self.pv["reconnects"].setText(tr("{n} 回（最後の切断位置 {off}）", n=ev.get("count", 0),
                                             off=f"{ev.get('offset') or 0:,}"))
            self.pv["reconnects"].setStyleSheet("color:#b00000;font-weight:bold")
        elif t == "result":
            self.result = ev.get("result")
        elif t == "engine_error":
            self.engine_error = ev.get("message", "")
            self.log_view.appendPlainText(f"{time.strftime('%H:%M:%S')} "
                                          + tr("エンジン内部エラー: {err}", err=self.engine_error))

    def _busy(self, text: str):
        self._stage_text, self._stage_t0 = text, time.time()
        self.bar.setRange(0, 0)
        self._busy_timer.start()
        self._tick_stage()

    def _tick_stage(self):
        self.lbl_stage.setText(tr("{text}　経過 {el}", text=self._stage_text, el=fmt_hms(time.time() - self._stage_t0)))

    def _not_busy(self):
        if self._busy_timer.isActive():
            self._busy_timer.stop()
            self.bar.setRange(0, 1000)

    def _tick_stall(self):
        waited = time.time() - self._last_prog_t
        if self._prog_pass and not self._busy_timer.isActive() and waited >= self.STALL_SECONDS:
            self.lbl_stage.setText(tr("{pass_name}　取得元の応答を待っています　経過 {el}\n"
                                      "（Windows の読み取りの待ち時間: {dt}）", pass_name=pass_ja(self._prog_pass),
                                      el=fmt_hms(waited), dt=self._dt_text))

    def show_progress(self, s: dict):
        pv = self.pv
        self._prog_pass, self._last_prog_t = s.get("pass") or "", time.time()
        size = s.get("size") or 0
        self.bar.setValue(min(1000, int((s.get("finished") or 0) / size * 1000)) if size else 0)
        self.map_bar.set_progress(s)
        pv["pass"].setText(pass_ja(s.get("pass", "")))
        pv["offset"].setText(f"{s.get('offset', 0):,} ({human(s.get('offset', 0))})")
        for key in ("finished", "untried", "non_trimmed", "non_scraped", "bad", "retry_pending"):
            n = s.get(key) or 0
            pv[key].setText(f"{human(n)} ({n:,} B)")
        pv["bad"].setStyleSheet("color:#b00000;font-weight:bold" if s.get("bad") else "")
        pv["speed"].setText(f"{s.get('speed_mbps') or 0:,.1f} MB/s")
        pv["good_pct"].setText(f"{s.get('good_pct') or 0:.4f} %")
        pv["bad_pct"].setText(f"{s.get('bad_pct') or 0:.4f} %")
        pv["eta"].setText(format_eta(s) if s.get("eta_seconds") is not None else tr("計算中"))
        pv["errors"].setText(tr("{errors:,}（読み取り {reads:,} 回）", errors=s.get('errors') or 0, reads=s.get('reads') or 0))
        pv["errors"].setStyleSheet("color:#b00000;font-weight:bold" if s.get("errors") else "")
        self.lbl_stage.setText(tr("{pass_name}　{pct:.2f}% 取得済み　{speed:,.1f} MB/s", pass_name=pass_ja(s.get('pass', '')),
                                  pct=(s.get('good_pct') or 0), speed=s.get('speed_mbps') or 0))

    def on_finished(self, code):
        self.mw.proc = None
        self._stall_timer.stop()
        self._not_busy()
        self.btn_cancel.setEnabled(False)
        self.on_inputs_changed()
        self.mw._update_start()
        r = self.result
        if not r:
            msg = tr("取得エンジンが異常終了しました（終了コード {code}）", code=code) + (
                f": {self.engine_error}" if self.engine_error else "")
            self.lbl_stage.setText(msg)
            self.banner.setText(msg)
            self.banner.setStyleSheet(f"padding:8px;font-size:12pt;font-weight:bold;background:{RED}")
            self.result_view.setPlainText(tr("取得エンジンから結果が返りませんでした。Rescue Map が残っていれば再開できます。"))
            self.tabs.setCurrentWidget(self.result_page)
            self.mw.announcer.notify(None)
            return
        bad = r.get("bad_ranges") or []
        stage_text, res_text, color = end_texts(r, STATUS_JA)
        self.lbl_stage.setText(stage_text)
        head = headline(r)
        self.banner.setText((head + "\n" if head else "") + res_text)
        self.banner.setStyleSheet(f"padding:8px;font-size:13pt;font-weight:bold;background:{color}")
        if bad:
            self.lbl_bad.setText(tr("読み取り不能領域: {n} 範囲（ゼロ埋め。Rescue Map とログに記録）", n=len(bad)))
            self.lbl_bad.setStyleSheet(f"padding:6px;font-weight:bold;color:#b00000;background:{YELLOW}")
        else:
            self.lbl_bad.setText("")
            self.lbl_bad.setStyleSheet("")
        self.show_passthrough(r.get("passthrough"))
        from ..rescue import affected as aff
        self.btn_bl_keys.setVisible(aff.needs_key(r.get("affected")))
        try:
            text = text_report(r)
        except Exception as e:
            text = self.fallback_report(r) + tr("\n（詳細レポートの生成に失敗: {etype}: {err}）", etype=type(e).__name__, err=e)
        self.result_view.setPlainText(text)
        self.tabs.setCurrentWidget(self.result_page)
        self.mw.announcer.notify(r)

    def recheck_with_keys(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        from ..rescue import affected as aff
        r = self.result or {}
        log_json = next((f for f in r.get("log_files") or [] if f.lower().endswith(".log.json")), "")
        if not log_json:
            return
        files, _ = QFileDialog.getOpenFileNames(self, tr("BitLocker の鍵のファイル（なければキャンセル）"),
                                                os.path.dirname(log_json),
                                                tr("鍵のファイル (*.txt *.bek *.BEK *.fvek);;すべてのファイル (*)"))
        text, ok = QInputDialog.getText(self, APP_NAME, tr("回復パスワード（48 桁）またはパスワード（なければ空欄）:"))
        texts = [text] if ok and text.strip() else []
        self.btn_bl_keys.setEnabled(False)
        self.lbl_stage.setText(tr("BitLocker の鍵で、読めなかったファイルを調べています…"))
        th = CheckThread(0, lambda: aff.recheck(r, log_json, files, texts))
        th.done.connect(lambda _t, a, err: self._rechecked(a, err))
        keep_until_finished(th)
        self._recheck_thread = th
        th.start()

    def _rechecked(self, a, err: str) -> None:
        from ..rescue import affected as aff
        self.btn_bl_keys.setEnabled(True)
        if err:
            self.lbl_stage.setText("")
            QMessageBox.warning(self, APP_NAME, tr("調べられませんでした。\n\n{err}", err=err))
            return
        lines = aff.summary_lines(a, human)
        if a.get("key_files"):
            lines.insert(0, tr("鍵の候補: {names}", names=", ".join(a["key_files"])))
        if a.get("csv"):
            lines.append(tr("一覧（CSV）: {path}", path=a["csv"]))
        elif a.get("csv_withheld"):
            lines.append(tr("保存先（{folder}）が取得元と別のディスクだと確かめられないため、CSV は書いていません。"
                            "当たったファイル:", folder=a["csv_withheld"]))
            lines += [f"  {f['path']}  ({human(f['affected'])})" for f in a["files"]]
        else:
            lines.append(tr("当たったファイルはありません"))
        self.lbl_stage.setText(tr("BitLocker の鍵で調べ直しました"))
        self.result_view.appendPlainText("\n" + tr("── BitLocker の鍵で調べ直した結果 ──") + "\n" + "\n".join(lines))
        self.btn_bl_keys.setVisible(aff.needs_key(a))

    def show_passthrough(self, p) -> None:
        text, level = rjob.passthrough_summary(p)
        self.lbl_pt.setText(text)
        bg = {"warn": YELLOW, "error": RED}.get(level)
        self.lbl_pt.setStyleSheet(f"padding:6px;font-weight:bold;color:#000000;background:{bg}" if bg else
                                  ("padding:6px" if text else ""))

    def fallback_report(self, r: dict) -> str:
        bad = r.get("bad_ranges") or []
        lines = [tr("結果: {status}  {text}", status=r.get('status'), text=STATUS_JA.get(r.get('status'), '')),
                 tr("検証: {v}", v=(r.get('verification') or {}).get('status')),
                 tr("読み取り不能領域: {n} 範囲", n=len(bad))]
        for b in bad[:BAD_TABLE_ROWS]:
            lines.append(f"  offset={b.get('offset')} length={b.get('length')} sectors={b.get('sectors')} "
                         f"error={b.get('error_code')} retries={b.get('retries')}")
        if len(bad) > BAD_TABLE_ROWS:
            lines.append(tr("  …ほか {n} 範囲（ログ参照）", n=len(bad) - BAD_TABLE_ROWS))
        lines += [tr("出力: {f}", f=f) for f in r.get("output_files", [])]
        lines += [tr("マップ: {v}", v=v) for kk, v in (r.get("files") or {}).items() if kk == "map"]
        lines += [tr("ログ: {f}", f=f) for f in r.get("log_files", [])]
        lines += [str(m) for m in r.get("messages", [])]
        return "\n".join(lines)
