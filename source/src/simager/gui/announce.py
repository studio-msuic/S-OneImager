"""保全の終了を音で知らせる。決まった文は同梱の WAV、イメージ名は PC に声があれば読み上げる。"""
from __future__ import annotations

import json
import os

from PySide6.QtCore import QLocale, QObject, QTimer

from .. import config
from ..i18n import tr

LANGS = ("en", "ja")
START_TIMEOUT_MS = 2500
SPEAK_TIMEOUT_MS = 15000
PARTIAL = ".partial"
NO_SOUND_ENV = "SIMAGER_NO_SOUND"

HEADLINES = {
    "done": (lambda n: tr("{name} の保全が完了しました", name=n), lambda: tr("保全が完了しました")),
    "acquired": (lambda n: tr("{name} の保全が完了しました。続けて検証しています", name=n),
                 lambda: tr("保全が完了しました。続けて検証しています")),
    "verified": (lambda n: tr("{name} の検証が完了しました。一致しています", name=n),
                 lambda: tr("検証が完了しました。一致しています")),
    "batch_ok": (lambda n: tr("一括検証が終わりました。すべて一致しています"),
                 lambda: tr("一括検証が終わりました。すべて一致しています")),
    "batch_ng": (lambda n: tr("一括検証が終わりました。確認が必要なものがあります"),
                 lambda: tr("一括検証が終わりました。確認が必要なものがあります")),
    "warn": (lambda n: tr("{name} の保全が完了しました（注意事項があります。結果を確認してください）", name=n),
             lambda: tr("保全が完了しました（注意事項があります。結果を確認してください）")),
    "fail": (lambda n: tr("{name} の保全は終わりましたが、検証が一致しませんでした", name=n),
             lambda: tr("保全は終わりましたが、検証が一致しませんでした")),
    "cancel": (lambda n: tr("{name} の保全を中止しました", name=n), lambda: tr("保全を中止しました")),
    "incomplete": (lambda n: tr("{name} の保全が完了しませんでした", name=n), lambda: tr("保全が完了しませんでした")),
}


def outcome(r: dict | None) -> str | None:
    """結果の種類（音声ファイル名の一部）。開始前に止めた BLOCKED は知らせない。"""
    if not r:
        return "incomplete"
    st = r.get("status")
    vs = (r.get("verification") or {}).get("status", "NOT_VERIFIED")
    if st == "BLOCKED":
        return None
    if st == "CANCELLED":
        return "cancel"
    if vs == "FAIL":
        return "fail"
    if st == "COMPLETE" and vs in ("PASS", "NOT_VERIFIED", "SKIPPED") and not r.get("read_error_bytes"):
        return "done"
    if st in ("COMPLETE", "COMPLETE_WITH_ERRORS", "COMPLETE_WITH_BAD_SECTORS", "PARTIAL", "PARTIAL_PARTS"):
        return "warn"
    return "incomplete"


def acquired_outcome(status: str | None) -> str:
    return "acquired" if status == "COMPLETE" else "warn"


def verify_outcome(r: dict | None) -> str | None:
    """取得完了をすでに知らせたあとの、検証の結果の知らせ。検証を止めたときは知らせない。"""
    if not r:
        return "incomplete"
    vs = (r.get("verification") or {}).get("status")
    return {"PASS": "verified", "FAIL": "fail"}.get(vs)


def image_name(r: dict | None) -> str:
    files = (r or {}).get("output_files") or []
    if not files:
        return ""
    name = os.path.basename(str(files[0]))
    return name[:-len(PARTIAL)] if name.endswith(PARTIAL) else name


def headline(r: dict | None) -> str:
    key = outcome(r)
    if key is None:
        return ""
    with_name, plain = HEADLINES[key]
    name = image_name(r)
    return with_name(name) if name else plain()


def voice_key(name: str) -> str:
    return name.removesuffix(" Desktop")


def clip_path(lang: str, key: str) -> str:
    return config.asset_path(os.path.join("announce", f"{lang}_{key}.wav"))


_SENTENCES: dict | None = None


def sentence(lang: str, key: str, name: str) -> str:
    global _SENTENCES
    if _SENTENCES is None:
        try:
            with open(config.asset_path(os.path.join("announce", "sentences.json")), encoding="utf-8") as f:
                _SENTENCES = json.load(f)
        except (OSError, ValueError):
            _SENTENCES = {}
    d = _SENTENCES.get(lang) or {}
    if name and d.get(key + "_name"):
        return d[key + "_name"].replace("{name}", name)
    return d.get(key, "")


class Announcer(QObject):
    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.engine = None
        self.tts: dict = {}
        self.voices: dict[str, list] = {lang: [] for lang in LANGS}
        self._loaded = False
        self._seq = 0
        self._pending: dict | None = None
        self._next: tuple | None = None

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            from PySide6.QtTextToSpeech import QTextToSpeech
            engines = QTextToSpeech.availableEngines()
            self.engine = next((e for e in ("winrt", "sapi") if e in engines), None)
            if not self.engine:
                return
            for lang in LANGS:
                t = QTextToSpeech(self.engine, self)
                t.setLocale(QLocale("ja_JP" if lang == "ja" else "en_US"))
                want = QLocale.Language.Japanese if lang == "ja" else QLocale.Language.English
                self.voices[lang] = [v for v in t.availableVoices() if v.locale().language() == want]
                t.stateChanged.connect(lambda st, lang=lang: self._on_state(st, lang))
                self.tts[lang] = t
        except Exception:
            self.engine, self.tts = None, {}
            self.voices = {lang: [] for lang in LANGS}

    def voice_names(self, lang: str) -> list[str]:
        self._load()
        return [voice_key(v.name()) for v in self.voices.get(lang, [])]

    def notify(self, r: dict | None) -> None:
        self.play(outcome(r), image_name(r))

    def play(self, key: str | None, name: str, queue: bool = False) -> None:
        """queue=True: 読み上げの途中なら、終わってから続けて読む。"""
        s = self.settings
        if key is None or not s.get("announce", True) or os.environ.get(NO_SOUND_ENV):
            return
        if queue and self._pending is not None:
            self._next = (key, name)
            return
        lang = s.get("announce_language", "en")
        lang = lang if lang in LANGS else "en"
        self.stop()
        if not s.get("announce_name", True):
            name = ""
        elif name and not s.get("announce_ext", True):
            name = os.path.splitext(name)[0]
        has_clip = os.path.isfile(clip_path(lang, key))
        if has_clip and not name:
            self._play_clip(lang, key)
            return
        self._load()
        speak_lang = lang if self.voices[lang] else ("en" if self.voices["en"] else None)
        if speak_lang is None:
            self._play_clip(lang, key) if has_clip else self._beep()
            return
        if has_clip:
            text = name + (" の" if speak_lang == "ja" else "")  # i18n-keep
            after = fail = (lambda: self._play_clip(lang, key))
            limit = SPEAK_TIMEOUT_MS
        else:
            text = sentence(speak_lang, key, name)
            after, fail = None, self._beep
            limit = SPEAK_TIMEOUT_MS * 2
        self._speak(speak_lang, text, after, fail, limit)

    def _speak(self, lang: str, text: str, after, fail, limit: int) -> None:
        vs = self.voices[lang]
        keys = [voice_key(v.name()) for v in vs]
        want = self.settings.get("announce_voice_" + lang, "")
        t = self.tts[lang]
        try:
            t.setVoice(vs[keys.index(want)] if want in keys else vs[0])
        except Exception:
            pass
        self._seq += 1
        self._pending = {"seq": self._seq, "lang": lang, "started": False, "after": after, "fail": fail, "limit": limit}
        QTimer.singleShot(START_TIMEOUT_MS, lambda seq=self._seq: self._timeout(seq))
        try:
            t.say(text)
        except Exception:
            self._finish(self._seq, failed=True)

    def stop(self) -> None:
        self._pending = None
        self._next = None
        self._stop_clip()
        for t in self.tts.values():
            try:
                t.stop()
            except Exception:
                pass

    def _timeout(self, seq: int) -> None:
        p = self._pending
        if p and p["seq"] == seq and not p["started"]:
            self._finish(seq, failed=True)

    def _on_state(self, st, lang: str) -> None:
        from PySide6.QtTextToSpeech import QTextToSpeech
        p = self._pending
        if not p or p["lang"] != lang:
            return
        if st == QTextToSpeech.State.Speaking:
            p["started"] = True
            QTimer.singleShot(p["limit"], lambda seq=p["seq"]: self._finish(seq, failed=True))
        elif st == QTextToSpeech.State.Error:
            self._finish(p["seq"], failed=True)
        elif st == QTextToSpeech.State.Ready and p["started"]:
            self._finish(p["seq"], failed=False)

    def _finish(self, seq: int, failed: bool) -> None:
        p = self._pending
        if not p or p["seq"] != seq:
            return
        self._pending = None
        if failed:
            try:
                self.tts[p["lang"]].stop()
            except Exception:
                pass
        nxt = p["fail"] if failed else p["after"]
        if nxt:
            nxt()
        if self._next is not None and self._pending is None:
            key, name = self._next
            self._next = None
            self.play(key, name)

    def _beep(self) -> None:
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass

    def _play_clip(self, lang: str, key: str) -> None:
        try:
            import winsound
            winsound.PlaySound(clip_path(lang, key), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception:
            pass

    def _stop_clip(self) -> None:
        try:
            import winsound
            winsound.PlaySound(None, 0)
        except Exception:
            pass
