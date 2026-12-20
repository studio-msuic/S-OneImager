"""SMART / NVMe health shown next to the source disk (read in a background thread, cached per disk)."""
from __future__ import annotations

import html

from PySide6.QtCore import QObject, QThread, Signal

from ..device import smart
from ..i18n import tr
from .threads import keep_until_finished

COLORS = {smart.OK: "#dcf5dc", smart.WARN: "#fff3c4", smart.BAD: "#ffd6d6"}
UNKNOWN_COLOR = "#eeeeee"
READING = tr("SMART 情報を読み取っています…")


def disk_key(d) -> tuple:
    return (d.number, d.serial)


class _Reader(QThread):
    done = Signal(object, object)

    def __init__(self, key, disk):
        super().__init__()
        self.key, self.disk = key, disk

    def run(self) -> None:
        try:
            st = smart.read_disk_with_timeout(self.disk, 60)
        except Exception as e:
            st = {"disk": self.disk.number, "available": False, "health": None, "items": [], "attributes": [],
                  "summary": tr("この接続では SMART 情報を取得できません"), "reasons": [f"{type(e).__name__}: {e}"]}
        self.done.emit(self.key, st)


class SmartCache(QObject):
    ready = Signal(object, object)

    def __init__(self):
        super().__init__()
        self._cache: dict = {}
        self._threads: dict = {}

    def clear(self) -> None:
        self._cache.clear()

    def get(self, d) -> dict | None:
        return self._cache.get(disk_key(d))

    def request(self, d) -> dict | None:
        key = disk_key(d)
        if key in self._cache:
            return self._cache[key]
        if key not in self._threads:
            t = _Reader(key, d)
            t.done.connect(self._done)
            t.finished.connect(self._finished)
            self._threads[key] = t
            keep_until_finished(t)
            t.start()
        return None

    def _done(self, key, st) -> None:
        self._cache[key] = st
        self.ready.emit(key, st)

    def _finished(self) -> None:
        t = self.sender()
        if t is not None:
            self._forget(t.key)

    def _forget(self, key) -> None:
        t = self._threads.pop(key, None)
        if t is not None:
            t.deleteLater()

    def shutdown(self) -> None:
        for t in list(self._threads.values()):
            t.wait(2000)


def label_style(st: dict | None) -> str:
    color = COLORS.get((st or {}).get("health"), UNKNOWN_COLOR)
    return f"background:{color}; color:#000000; padding:4px; border-radius:3px"


def label_text(st: dict | None) -> str:
    if st is None:
        return READING
    text = tr("SMART: {summary}", summary=st.get("summary") or "-")
    short = smart.short_text(st)
    text += "\n" + short if short else ""
    if st.get("trim"):
        text += "\n" + smart.trim_text(st["trim"])
    return text


def detail_html(st: dict | None) -> str:
    if st is None:
        return f"<p><b>SMART</b>: {READING}</p>"
    color = COLORS.get(st.get("health"), UNKNOWN_COLOR)
    out = [f"<p style='background:{color};color:#000000'><b>SMART</b>: {html.escape(st.get('summary') or '-')}</p>"]
    if st.get("trim"):
        out.append(f"<p>{html.escape(smart.trim_text(st['trim']))}</p>")
    items = [i for i in st.get("items") or [] if not i["key"].startswith("ata_") or i["level"] != smart.OK]
    if items:
        out.append("<table>")
        for i in items:
            bg = f" style='background:{COLORS[i['level']]};color:#000000'" if i["level"] != smart.OK else ""
            out.append(f"<tr{bg}><td><b>{html.escape(str(i['label']))}</b></td><td>{html.escape(str(i['value']))}</td></tr>")
        out.append("</table>")
    attrs = st.get("attributes") or []
    if attrs:
        out.append("<p>" + tr("SMART 属性 {n} 項目（全項目は取得ログに記録します）", n=len(attrs)) + "</p>")
    return "".join(out)
