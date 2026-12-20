"""After the image is final, the stop button only stops the verification (as in physical acquisition)."""
from __future__ import annotations

from ..acqlog.report import VERIFY_JA, verify_shown
from ..i18n import tr
from .announce import outcome

GREEN, YELLOW, RED = "#dcf5dc", "#fff3c4", "#ffd6d6"


class VerifyStop:
    def __init__(self, tab, after_final=("verify",)):
        self.tab = tab
        self.after_final = after_final
        self.label = tab.btn_cancel.text()
        self.reset()

    def reset(self) -> None:
        self.stage = ""
        self.cancel_sent = self.skip_sent = False
        self.tab.btn_cancel.setText(self.label)

    def on_stage(self, stage: str) -> None:
        self.stage = stage
        btn = self.tab.btn_cancel
        running = self.tab.mw.proc is not None and not self.cancel_sent
        if stage in self.after_final:
            btn.setText(tr("検証を止める（取得は完了済み）"))
            btn.setEnabled(running and not self.skip_sent)
        elif btn.text() != self.label:
            btn.setText(self.label)
            btn.setEnabled(running)

    def skip(self) -> bool:
        """True when the press stopped the verification (no question asked)."""
        if self.stage not in self.after_final or self.tab.mw.proc is None:
            return False
        self.tab.mw.proc.write(b"skip_verify\n")
        self.skip_sent = True
        self.tab.btn_cancel.setEnabled(False)
        self.tab.lbl_stage.setText(tr("検証を止めています…"))
        return True

    def cancelled(self) -> None:
        self.cancel_sent = True


def end_texts(r: dict, status_ja: dict) -> tuple[str, str, str]:
    """(stage line, banner line, banner color); the verification only when it gave PASS or FAIL."""
    st = r.get("status")
    vs = (r.get("verification") or {}).get("status", "NOT_VERIFIED")
    name = status_ja.get(st, st)
    if verify_shown(vs):
        stage = tr("{status} / 検証 {vs}", status=name, vs=vs)
        banner = tr("結果: {status}　／　検証: {vs}", status=name, vs=VERIFY_JA.get(vs, vs))
    else:
        stage, banner = name, tr("結果: {status}", status=name)
    color = {"done": GREEN, "warn": YELLOW}.get(outcome(r), RED)
    return stage, banner, color
