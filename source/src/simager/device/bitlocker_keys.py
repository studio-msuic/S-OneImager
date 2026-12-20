"""BitLocker state and recovery-key capture (read only).

Only reads are performed: WMI Win32_EncryptableVolume getters (or PowerShell Get-BitLockerVolume as a
fallback).  Protection, conversion and lock state are never changed.

Recovery passwords and key bytes go to a separate file next to the image (``<base>.bitlocker.txt`` and
``<base>.<protectorID>.BEK``).  The objects returned for the normal logs (``VolumeState.to_log``) carry
neither, and their key names avoid the words that ``acqlog.report._scrub`` removes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field

from .. import crashlog
from ..i18n import tr
from ..winapi import kernel as k
from ..winapi.fileinfo import long_path as LP

TYPE_EXTERNAL, TYPE_NUMERICAL = 2, 3
PROTECTOR_TYPES = {0: "Unknown", 1: "TPM", 2: "ExternalKey", 3: "NumericalPassword", 4: "TPMAndPIN",
                   5: "TPMAndStartupKey", 6: "TPMAndPINAndStartupKey", 7: "PublicKey", 8: "Passphrase",
                   9: "TPMCertificate", 10: "CryptoAPINextGeneration"}
PROTECTOR_JA = {3: tr("回復パスワード"), 2: tr("外部キー・BEK"), 1: "TPM", 8: tr("パスフレーズ")}
CONVERSION_JA = {0: tr("完全に復号済み"), 1: tr("完全に暗号化済み"), 2: tr("暗号化中"), 3: tr("復号中"), 4: tr("暗号化一時停止"),
                 5: tr("復号一時停止")}
PROTECTION_JA = {0: tr("オフ"), 1: tr("オン"), 2: tr("不明")}
LOCK_JA = {0: tr("ロック解除"), 1: tr("ロック中")}
METHOD_JA = {0: tr("なし"), 1: "AES-128 (Diffuser)", 2: "AES-256 (Diffuser)", 3: "AES-128", 4: "AES-256",
             5: tr("ハードウェア暗号化"), 6: "XTS-AES-128", 7: "XTS-AES-256"}
VOLUME_TYPE_JA = {0: tr("OS ボリューム"), 1: tr("固定データボリューム"), 2: tr("リムーバブルデータボリューム")}
CONVERTING = (2, 3, 4, 5)
KEY_FILE_SUFFIX = ".bitlocker.txt"


def method_text(v) -> str:
    if v is None:
        return tr("不明")
    return METHOD_JA.get(v) or tr("不明（値 {v}）", v=v)


class ProviderError(Exception):
    pass


# ---------------------------------------------------------------- recovery password
def validate_recovery_password(text) -> tuple[bool, str]:
    """48 digits in 8 groups of 6; every group is divisible by 11 and below 11 * 65536."""
    groups = str(text or "").strip().split("-")
    if len(groups) != 8:
        return False, tr("グループ数が 8 ではありません")
    for g in groups:
        if not re.fullmatch(r"[0-9]{6}", g):
            return False, tr("6 桁の数字ではないグループがあります")
        n = int(g)
        if n % 11:
            return False, tr("11 で割り切れないグループがあります")
        if n // 11 >= 65536:
            return False, tr("範囲（11 × 65535 以下）を超えるグループがあります")
    return True, ""


# ---------------------------------------------------------------- providers
WBEM_TEXT = {0x80041003: tr("アクセスが拒否されました"),
             0x8004100E: tr("BitLocker の管理機能がありません（Windows の edition が対応していない可能性）"),
             0x80041010: tr("BitLocker のクラスがありません"), 0x80070005: tr("アクセスが拒否されました")}


def _why(e: Exception) -> str:
    try:
        import pywintypes
        if isinstance(e, pywintypes.com_error):
            hr = e.hresult & 0xFFFFFFFF if isinstance(e.hresult, int) else 0
            ex = e.excepinfo[2] if e.excepinfo and len(e.excepinfo) > 2 and e.excepinfo[2] else ""
            return f"{ex or WBEM_TEXT.get(hr, tr("COM エラー"))} (0x{hr:08X})"
    except Exception:
        pass
    return f"{type(e).__name__}: {e}"


class WmiProvider:
    """Win32_EncryptableVolume through the WMI scripting API (administrator rights required)."""

    name = "WMI (Win32_EncryptableVolume)"

    def is_admin(self) -> bool:
        return k.is_admin()

    @staticmethod
    def _call(v, method: str, **params):
        inp = None
        if params:
            inp = v.Methods_(method).InParameters.SpawnInstance_()
            for key, val in params.items():
                setattr(inp, key, val)
        out = v.ExecMethod_(method, inp)
        rv = getattr(out, "ReturnValue", 0)
        if rv:
            raise ProviderError(tr("{method} が失敗しました（0x{code:08X}）", method=method, code=int(rv) & 0xFFFFFFFF))
        return out

    def read_all(self, select=None, secrets: bool = True) -> list[dict]:
        with crashlog.suspended():
            return self._read_all(select, secrets)

    def _read_all(self, select, secrets: bool) -> list[dict]:
        co = None
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            co = pythoncom
        except Exception as e:
            raise ProviderError(tr("pywin32 を使えません（{why}）", why=_why(e)))
        try:
            try:
                svc = win32com.client.GetObject(
                    r"winmgmts:{impersonationLevel=impersonate,authenticationLevel=pktPrivacy}!"
                    r"\\.\root\CIMV2\Security\MicrosoftVolumeEncryption")
                vols = list(svc.ExecQuery("SELECT * FROM Win32_EncryptableVolume"))
            except Exception as e:
                raise ProviderError(tr("WMI の BitLocker 名前空間に接続できません（{why}）", why=_why(e)))
            out = []
            for v in vols:
                dev = str(v.DeviceID)
                letter = str(getattr(v, "DriveLetter", "") or "")
                if select and not select(dev, letter):
                    continue
                out.append(self._read_one(v, dev, letter, secrets))
            return out
        finally:
            co.CoUninitialize()

    def _read_one(self, v, dev: str, letter: str, secrets: bool) -> dict:
        rec: dict = {"device_id": dev, "drive_letter": letter, "persistent_volume_id": "", "volume_type": None,
                     "protection_status": None, "conversion_status": None, "encryption_percentage": None,
                     "lock_status": None, "encryption_method": None, "protectors": [], "errors": []}
        errs = rec["errors"]

        def get(label, fn):
            try:
                return fn()
            except Exception as e:
                errs.append(f"{label}: {_why(e)}")
                return None
        rec["persistent_volume_id"] = str(get("PersistentVolumeID", lambda: v.PersistentVolumeID) or "")
        vt = get("VolumeType", lambda: v.VolumeType)
        rec["volume_type"] = int(vt) if vt is not None else None
        cs = get("GetConversionStatus", lambda: self._call(v, "GetConversionStatus"))
        if cs is not None:
            rec["conversion_status"] = int(cs.ConversionStatus)
            ep = getattr(cs, "EncryptionPercentage", None)
            rec["encryption_percentage"] = int(ep) if ep is not None else None
        ps = get("GetProtectionStatus", lambda: self._call(v, "GetProtectionStatus"))
        if ps is not None:
            rec["protection_status"] = int(ps.ProtectionStatus)
        ls = get("GetLockStatus", lambda: self._call(v, "GetLockStatus"))
        if ls is not None:
            rec["lock_status"] = int(ls.LockStatus)
        em = get("GetEncryptionMethod", lambda: self._call(v, "GetEncryptionMethod"))
        if em is not None:
            rec["encryption_method"] = int(em.EncryptionMethod)
        ids_out = get("GetKeyProtectors", lambda: self._call(v, "GetKeyProtectors", KeyProtectorType=0))
        ids = [str(i) for i in (ids_out.VolumeKeyProtectorID or [])] if ids_out is not None else []
        locked = rec["lock_status"] == 1
        for pid in ids:
            p = {"id": pid, "type": None, "name": "", "numerical_password": None, "external_key": None, "errors": []}
            t = get("GetKeyProtectorType", lambda: self._call(v, "GetKeyProtectorType", VolumeKeyProtectorID=pid))
            if t is not None:
                p["type"] = int(t.KeyProtectorType)
            n = get("GetKeyProtectorFriendlyName",
                    lambda: self._call(v, "GetKeyProtectorFriendlyName", VolumeKeyProtectorID=pid))
            if n is not None:
                p["name"] = str(getattr(n, "FriendlyName", "") or "")
            if secrets and not locked:
                if p["type"] == TYPE_NUMERICAL:
                    try:
                        o = self._call(v, "GetKeyProtectorNumericalPassword", VolumeKeyProtectorID=pid)
                        p["numerical_password"] = str(o.NumericalPassword)
                    except Exception as e:
                        p["errors"].append(f"GetKeyProtectorNumericalPassword: {_why(e)}")
                elif p["type"] == TYPE_EXTERNAL:
                    try:
                        o = self._call(v, "GetKeyProtectorExternalKey", VolumeKeyProtectorID=pid)
                        p["external_key"] = bytes(int(b) & 0xFF for b in o.ExternalKey)
                    except Exception as e:
                        p["errors"].append(f"GetKeyProtectorExternalKey: {_why(e)}")
            rec["protectors"].append(p)
        return rec


PS_NAMES = {
    "conversion": {"FullyDecrypted": 0, "FullyEncrypted": 1, "EncryptionInProgress": 2, "DecryptionInProgress": 3,
                   "EncryptionSuspended": 4, "DecryptionSuspended": 5},
    "protection": {"Off": 0, "On": 1, "Unknown": 2},
    "lock": {"Unlocked": 0, "Locked": 1},
    "method": {"None": 0, "Aes128Diffuser": 1, "Aes256Diffuser": 2, "Aes128": 3, "Aes256": 4, "Hardware": 5,
               "XtsAes128": 6, "XtsAes256": 7},
    "type": {"Unknown": 0, "Tpm": 1, "ExternalKey": 2, "RecoveryPassword": 3, "TpmPin": 4, "TpmStartupKey": 5,
             "TpmPinStartupKey": 6, "PublicKey": 7, "Password": 8, "TpmCertificate": 9, "CryptoApiNextGeneration": 10},
    "volume_type": {"OperatingSystem": 0, "Data": 1},
}
PS_SCRIPT = (
    "$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "$r=@(Get-BitLockerVolume | ForEach-Object { $v=$_; [pscustomobject]@{"
    "MountPoint=@($v.MountPoint | ForEach-Object { [string]$_ }); VolumeType=[string]$v.VolumeType; VolumeStatus=[string]$v.VolumeStatus;"
    "ProtectionStatus=[string]$v.ProtectionStatus; LockStatus=[string]$v.LockStatus;"
    "EncryptionMethod=[string]$v.EncryptionMethod; EncryptionPercentage=[int]$v.EncryptionPercentage;"
    "KeyProtector=@($v.KeyProtector | ForEach-Object { [pscustomobject]@{"
    "Id=[string]$_.KeyProtectorId; Type=[string]$_.KeyProtectorType; RecoveryPassword=[string]$_.RecoveryPassword} }) } });"
    "ConvertTo-Json -InputObject $r -Depth 5 -Compress")


PS_NO_GUID = tr("PowerShell 経由ではボリューム GUID を確かめられませんでした")
_VOLUME_GUID = re.compile(r"^\\\\\?\\Volume\{[0-9A-Fa-f-]{36}\}\\?$")


def ps_mount_points(value) -> tuple[str, str]:
    """(volume GUID path, drive letter) from Get-BitLockerVolume's MountPoint: one string or a list of them, a drive
    letter (X:) or a \\\\?\\Volume{...}\\ path for a volume without one."""
    guid = letter = ""
    for m in value if isinstance(value, list) else [value]:
        m = str(m or "").strip()
        if _VOLUME_GUID.match(m):
            guid = guid or (m if m.endswith("\\") else m + "\\")
        elif len(m.rstrip("\\")) == 2 and m[1:2] == ":":
            letter = letter or m.rstrip("\\").upper()
    return guid, letter


def parse_powershell(text: str, secrets: bool = True) -> list[dict]:
    """Get-BitLockerVolume JSON -> provider records (no volume GUID, no external key bytes)."""
    text = (text or "").strip().lstrip("\ufeff")
    if not text:
        return []
    data = json.loads(text)
    if isinstance(data, dict):
        data = [data]
    out = []
    for d in data:
        locked = PS_NAMES["lock"].get(d.get("LockStatus"))
        guid, letter = ps_mount_points(d.get("MountPoint"))
        rec = {"device_id": guid, "drive_letter": letter, "persistent_volume_id": "",
               "volume_type": PS_NAMES["volume_type"].get(d.get("VolumeType")),
               "protection_status": PS_NAMES["protection"].get(d.get("ProtectionStatus")),
               "conversion_status": PS_NAMES["conversion"].get(d.get("VolumeStatus")),
               "encryption_percentage": d.get("EncryptionPercentage"), "lock_status": locked,
               "encryption_method": PS_NAMES["method"].get(d.get("EncryptionMethod")), "protectors": [],
               "errors": [tr("PowerShell 経由のため永続ボリューム ID・外部キー（BEK）は取得できません")]
                         + ([] if guid else [PS_NO_GUID])}
        em = d.get("EncryptionMethod")
        if em and em not in PS_NAMES["method"]:
            rec["errors"].append(tr("暗号化方式が既知の値ではありません（Get-BitLockerVolume の値: {v}）", v=em))
        kp = d.get("KeyProtector") or []
        if isinstance(kp, dict):
            kp = [kp]
        for p in kp:
            t = PS_NAMES["type"].get(p.get("Type"))
            rp = str(p.get("RecoveryPassword") or "") or None
            rec["protectors"].append({
                "id": str(p.get("Id") or ""), "type": t, "name": "",
                "numerical_password": rp if (secrets and locked != 1 and t == TYPE_NUMERICAL) else None,
                "external_key": None,
                "errors": ([tr("外部キー（BEK）は PowerShell 経由では取得できません")] if t == TYPE_EXTERNAL else [])})
        out.append(rec)
    return out


class PowerShellProvider:
    name = "PowerShell (Get-BitLockerVolume)"

    def is_admin(self) -> bool:
        return k.is_admin()

    def read_all(self, select=None, secrets: bool = True) -> list[dict]:
        try:
            p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                "-Command", PS_SCRIPT], capture_output=True, timeout=90, stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError) as e:
            raise ProviderError(tr("PowerShell を実行できません（{ename}: {err}）", ename=type(e).__name__, err=e))
        if p.returncode != 0:
            msg = (p.stderr or b"").decode("mbcs", "replace").strip().splitlines()
            raise ProviderError(tr("Get-BitLockerVolume が失敗しました") + (tr("（{text}）", text=msg[0][:200]) if msg else ""))
        try:
            recs = parse_powershell(p.stdout.decode("utf-8", "replace"), secrets)
        except ValueError as e:
            raise ProviderError(tr("Get-BitLockerVolume の出力を解釈できません（{err}）", err=e))
        for r in recs:
            if not r["device_id"] and r["drive_letter"]:
                try:
                    r["device_id"] = k.volume_guid_for_mount_point(r["drive_letter"] + "\\")
                except OSError:
                    continue
                r["errors"] = [e for e in r["errors"] if e != PS_NO_GUID]
        return [r for r in recs if not select or select(r["device_id"], r["drive_letter"])]


class FallbackProvider:
    """WMI first; PowerShell Get-BitLockerVolume when WMI cannot be used."""

    def __init__(self):
        self.name = WmiProvider.name
        self.fallback_reason = ""
        self._wmi, self._ps = WmiProvider(), PowerShellProvider()

    def is_admin(self) -> bool:
        return k.is_admin()

    def read_all(self, select=None, secrets: bool = True) -> list[dict]:
        try:
            self.name = WmiProvider.name
            return self._wmi.read_all(select, secrets)
        except ProviderError as e:
            self.fallback_reason = str(e)
            try:
                self.name = PowerShellProvider.name
                return self._ps.read_all(select, secrets)
            except ProviderError as e2:
                self.name = WmiProvider.name + " / " + PowerShellProvider.name
                raise ProviderError(tr("{first}；PowerShell でも取得できません（{second}）", first=e, second=e2))


def default_provider():
    return FallbackProvider()


# ---------------------------------------------------------------- state model
@dataclass
class ProtectorInfo:
    id: str
    type: int | None
    name: str = ""
    numerical_password: str | None = None
    password_valid: bool | None = None
    external_key: bytes | None = None
    bek_file: str | None = None
    errors: list = field(default_factory=list)

    @property
    def type_text(self) -> str:
        return PROTECTOR_TYPES.get(self.type, tr("不明")) if self.type is not None else tr("不明")


@dataclass
class VolumeState:
    guid_path: str
    mount_points: list = field(default_factory=list)
    label: str = ""
    size: int | None = None
    status: str = "OK"             # OK | NOT_LISTED | UNDETERMINED
    reason: str = ""
    hint_encrypted: bool | None = None
    hint_locked: bool | None = None
    persistent_volume_id: str = ""
    volume_type: int | None = None
    protection_status: int | None = None
    conversion_status: int | None = None
    encryption_percentage: int | None = None
    lock_status: int | None = None
    encryption_method: int | None = None
    protectors: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    notices: list = field(default_factory=list)

    @property
    def display(self) -> str:
        return ", ".join(self.mount_points) if self.mount_points else (self.guid_path or tr("(不明なボリューム)"))

    @property
    def determined(self) -> bool:
        return self.status in ("OK", "NOT_LISTED")

    @property
    def locked(self) -> bool:
        return self.lock_status == 1

    @property
    def converting(self) -> bool:
        return self.conversion_status in CONVERTING

    @property
    def encrypted(self) -> bool:
        return self.conversion_status not in (None, 0)

    @property
    def has_numerical(self) -> bool:
        return any(p.type == TYPE_NUMERICAL for p in self.protectors)

    @property
    def is_bitlocker(self) -> bool:
        return self.status == "OK" and (self.encrypted or bool(self.protectors))

    @property
    def unlocked_by_signature(self) -> bool:
        """BitLocker by the on-disk signature and readable decrypted, though Windows did not report its state."""
        return not self.is_bitlocker and self.hint_encrypted is True and self.hint_locked is False and not self.locked

    def to_log(self) -> dict:
        """Everything the normal logs may contain: no recovery password, no key bytes."""
        return {
            "volume": self.display, "guid": self.guid_path, "mount_points": list(self.mount_points),
            "label": self.label, "size": self.size, "state": self.status, "reason": self.reason,
            "persistent_volume_id": self.persistent_volume_id,
            "volume_type": VOLUME_TYPE_JA.get(self.volume_type, tr("不明")) if self.volume_type is not None else tr("不明"),
            "protection_status": self.protection_status,
            "protection_text": PROTECTION_JA.get(self.protection_status, tr("不明")),
            "lock_status": self.lock_status, "lock_text": LOCK_JA.get(self.lock_status, tr("不明")),
            "conversion_status": self.conversion_status,
            "conversion_text": CONVERSION_JA.get(self.conversion_status, tr("不明")),
            "encryption_percentage": self.encryption_percentage,
            "encryption_method": self.encryption_method, "method_text": method_text(self.encryption_method),
            "protectors": [{"protector_id": p.id, "type": p.type, "type_text": p.type_text, "name": p.name,
                            "numerical_pw_captured": bool(p.numerical_password) if p.type == TYPE_NUMERICAL else None,
                            "numerical_pw_valid": p.password_valid,
                            "external_bek_saved": bool(p.bek_file) if p.type == TYPE_EXTERNAL else None,
                            "bek_file": p.bek_file, "errors": list(p.errors)} for p in self.protectors],
            "errors": list(self.errors), "notices": list(self.notices),
        }


def _norm_guid(g: str) -> str:
    return (g or "").strip().lower().rstrip("\\")


def _letters(mounts) -> set[str]:
    return {m.rstrip("\\").upper() for m in mounts if len(m.rstrip("\\")) == 2 and m[1:2] == ":"}


def _state_from_record(t: dict, rec: dict, secrets: bool = True) -> VolumeState:
    st = VolumeState(guid_path=t.get("guid_path") or rec.get("device_id") or "",
                     mount_points=list(t.get("mount_points") or ([rec["drive_letter"] + "\\"] if rec.get("drive_letter") else [])),
                     label=t.get("label", ""), size=t.get("size"), hint_encrypted=t.get("hint_encrypted"),
                     hint_locked=t.get("hint_locked"))
    for f in ("persistent_volume_id", "volume_type", "protection_status", "conversion_status",
              "encryption_percentage", "lock_status", "encryption_method"):
        setattr(st, f, rec.get(f))
    st.errors = list(rec.get("errors") or [])
    for p in rec.get("protectors") or []:
        pi = ProtectorInfo(id=p.get("id", ""), type=p.get("type"), name=p.get("name", ""), errors=list(p.get("errors") or []))
        pw = p.get("numerical_password")
        if pw:
            ok, why = validate_recovery_password(pw)
            pi.password_valid = ok
            if ok:
                pi.numerical_password = str(pw).strip()
            else:
                pi.errors.append(tr("取得した回復パスワードが形式検査に合格しませんでした（{why}）。有効なものとして保存しません", why=why))
        elif secrets and p.get("type") == TYPE_NUMERICAL and st.lock_status != 1 and not pi.errors:
            pi.errors.append(tr("回復パスワードを取得できませんでした"))
        ek = p.get("external_key")
        if ek:
            pi.external_key = bytes(ek)
        st.protectors.append(pi)
    if st.conversion_status is None and st.protection_status is None:
        st.status, st.reason = "UNDETERMINED", "; ".join(st.errors) or tr("BitLocker の状態を取得できませんでした")
    return st


def read_states(targets: list[dict] | None, provider, secrets: bool) -> tuple[list[VolumeState], dict]:
    """Read BitLocker state of ``targets`` (None = every BitLocker volume of this PC).

    targets: dicts with guid_path, mount_points, label, size, hint_encrypted, hint_locked.
    Returns (states, meta); meta = {admin, method, error}.
    """
    meta = {"admin": bool(provider.is_admin()), "method": getattr(provider, "name", ""), "error": ""}

    def undetermined(reason: str) -> list[VolumeState]:
        meta["error"] = reason
        return [VolumeState(guid_path=t.get("guid_path", ""), mount_points=list(t.get("mount_points") or []),
                            label=t.get("label", ""), size=t.get("size"), status="UNDETERMINED", reason=reason,
                            hint_encrypted=t.get("hint_encrypted"), hint_locked=t.get("hint_locked"))
                for t in (targets or [])]
    if targets is not None and not targets:
        return [], meta
    if not meta["admin"]:
        return undetermined(tr("管理者権限がありません")), meta
    select = None
    if targets is not None:
        guids = {_norm_guid(t.get("guid_path")) for t in targets if t.get("guid_path")}
        letters = set().union(*[_letters(t.get("mount_points") or []) for t in targets]) if targets else set()
        select = lambda dev, letter: (bool(dev) and _norm_guid(dev) in guids) or (bool(letter) and letter.upper() in letters)
    try:
        recs = provider.read_all(select, secrets)
    except ProviderError as e:
        return undetermined(str(e)), meta
    except Exception as e:
        return undetermined(f"{type(e).__name__}: {e}"), meta
    meta["method"] = getattr(provider, "name", meta["method"])
    if targets is None:
        states = [_state_from_record({}, r, secrets) for r in recs]
        return [s for s in states if s.is_bitlocker], meta
    states = []
    for t in targets:
        g = _norm_guid(t.get("guid_path"))
        lt = _letters(t.get("mount_points") or [])
        rec = next((r for r in recs if g and _norm_guid(r["device_id"]) == g), None) or \
            next((r for r in recs if r["drive_letter"] and r["drive_letter"].upper() in lt), None)
        if rec is not None:
            states.append(_state_from_record(t, rec, secrets))
        elif t.get("hint_encrypted"):
            states.append(VolumeState(guid_path=t.get("guid_path", ""), mount_points=list(t.get("mount_points") or []),
                                      label=t.get("label", ""), size=t.get("size"), status="UNDETERMINED",
                                      reason=tr("BitLocker の管理対象として列挙されませんでした"), hint_encrypted=True,
                                      hint_locked=t.get("hint_locked")))
        else:
            states.append(VolumeState(guid_path=t.get("guid_path", ""), mount_points=list(t.get("mount_points") or []),
                                      label=t.get("label", ""), size=t.get("size"), status="NOT_LISTED",
                                      hint_encrypted=t.get("hint_encrypted"), hint_locked=t.get("hint_locked")))
    return states, meta


# ---------------------------------------------------------------- key files
def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(LP(path), "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _create_exclusive(path: str, data: bytes) -> None:
    with open(LP(path), "xb") as f:
        f.write(data)


def _safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", s)


def _create_unique(stem: str, data: bytes) -> str:
    for n in range(1, 100):
        cand = stem + (KEY_FILE_SUFFIX if n == 1 else f".bitlocker_{n}.txt")
        try:
            _create_exclusive(cand, data)
            return cand
        except FileExistsError:
            continue
    raise FileExistsError(stem + KEY_FILE_SUFFIX)


def key_file_text(states: list[VolumeState], case: dict | None, computer: str, captured_at: str,
                  method: str, app: str) -> str:
    c = case or {}
    L = [tr("{app} BitLocker 回復キー記録", app=app), "=" * 60,
         tr("【取扱注意】このファイルには BitLocker の回復パスワードが含まれます。"),
         tr("証拠イメージとは別に管理し、第三者に渡さないでください。通常のログ（.log.txt / .log.json）には記録しません。"), ""]
    for key, lab in (("case_number", tr("事件番号")), ("evidence_number", tr("証拠番号")), ("examiner", tr("担当者")),
                     ("description", tr("証拠名")), ("notes", tr("備考"))):
        if c.get(key):
            L.append(f"{lab}: {c[key]}")
    L += [tr("コンピューター名: {v}", v=computer), tr("取得日時: {v}", v=captured_at), tr("取得方法: {v}", v=method), ""]
    for i, s in enumerate(states, 1):
        L.append(tr("[ボリューム {i}] {name}", i=i, name=s.display))
        L.append(tr("  ドライブ/マウント: {v}", v=', '.join(s.mount_points) or tr("(なし)")))
        L.append(tr("  ボリュームGUID   : {v}", v=s.guid_path))
        L.append(f"  PersistentVolumeID: {s.persistent_volume_id or '-'}")
        if s.status != "OK":
            L.append(tr("  状態             : {v}", v=tr("確認できません（{reason}）", reason=s.reason)
                        if s.status == 'UNDETERMINED' else tr("BitLocker の対象ではありません")))
            L.append("")
            continue
        pct = tr("（{pct}%）", pct=s.encryption_percentage) if s.encryption_percentage is not None else ""
        L.append(tr("  種別             : {v}", v=VOLUME_TYPE_JA.get(s.volume_type, tr("不明"))))
        L.append(tr("  保護             : {prot} / ロック: {lock}", prot=PROTECTION_JA.get(s.protection_status, tr("不明")),
                    lock=LOCK_JA.get(s.lock_status, tr("不明"))))
        L.append(tr("  変換状態         : {v}{pct}", v=CONVERSION_JA.get(s.conversion_status, tr("不明")), pct=pct))
        L.append(tr("  暗号化方式       : {v}", v=method_text(s.encryption_method)))
        L.append(tr("  キープロテクター : {n} 件", n=len(s.protectors)))
        for p in s.protectors:
            L.append(tr("    - {id}  種別: {type}", id=p.id, type=p.type_text)
                     + (tr("（{text}）", text=PROTECTOR_JA[p.type]) if p.type in PROTECTOR_JA else "")
                     + (tr("  名称: {name}", name=p.name) if p.name else ""))
            if p.type == TYPE_NUMERICAL:
                L.append(tr("        回復キー ID    : {id}（回復画面には先頭 8 桁が表示されます）", id=p.id))
                if p.numerical_password:
                    L.append(tr("        回復パスワード : {v}", v=p.numerical_password))
                else:
                    L.append(tr("        回復パスワード : {v}", v=tr("取得できませんでした")))
            if p.type == TYPE_EXTERNAL:
                L.append(tr("        BEK ファイル   : {v}", v=p.bek_file and os.path.basename(p.bek_file) or tr("取得できませんでした")))
            for e in p.errors:
                L.append(f"        ! {e}")
        for e in s.errors:
            L.append(f"  ! {e}")
        for n in s.notices:
            L.append(tr("  注意: {v}", v=n))
        L.append("")
    return "\n".join(L) + "\n"


def write_key_files(states: list[VolumeState], dest_dir: str, base: str, case: dict | None, meta: dict,
                    captured_at: str, app: str = "S-Imager") -> dict:
    """Exclusive-create <base>.<protectorID>.BEK and <base>.bitlocker.txt; never overwrites."""
    from ..memory import sysinfo
    out: dict = {"file": None, "file_sha256": None, "bek_files": [], "failures": []}
    os.makedirs(LP(dest_dir), exist_ok=True)
    stem = os.path.join(dest_dir, base)
    for s in states:
        for p in s.protectors:
            if p.type == TYPE_EXTERNAL and p.external_key:
                path = stem + "." + _safe_name(p.id) + ".BEK"
                try:
                    _create_exclusive(path, p.external_key)
                    p.bek_file = path
                    out["bek_files"].append({"file": path, "sha256": _sha256_file(path), "protector_id": p.id,
                                             "volume": s.display})
                except OSError as e:
                    p.errors.append(tr("BEK ファイルを作成できません: {err}", err=e))
                    out["failures"].append(tr("{volume}: BEK ファイルを作成できません（{err}）", volume=s.display, err=e))
    text = key_file_text(states, case, sysinfo.computer_name(), captured_at, meta.get("method", ""), app)
    try:
        path = _create_unique(stem, text.encode("utf-8-sig"))
        out["file"], out["file_sha256"] = path, _sha256_file(path)
    except OSError as e:
        out["failures"].append(tr("回復キーの保存ファイルを作成できません: {err}", err=e))
    return out


def classify_failures(states: list[VolumeState]) -> list[str]:
    fails = []
    for s in states:
        if s.status == "UNDETERMINED":
            fails.append(tr("{volume}: BitLocker の状態を確認できません（{reason}）", volume=s.display, reason=s.reason))
            continue
        if not s.is_bitlocker:
            continue
        if s.locked:
            fails.append(tr("{volume}: ロックされているため回復キーを取得できません", volume=s.display))
        for p in s.protectors:
            if p.type == TYPE_NUMERICAL and not p.numerical_password and not s.locked:
                fails.append(tr("{volume}: 回復パスワード {id} を取得できませんでした（{reason}）", volume=s.display, id=p.id,
                                reason='; '.join(p.errors) or tr("理由不明")))
            if p.type == TYPE_EXTERNAL and not p.bek_file and not s.locked:
                fails.append(tr("{volume}: 外部キー {id} の BEK ファイルを保存できませんでした", volume=s.display, id=p.id))
    return fails


def run_capture(targets: list[dict] | None, dest_dir: str, base: str, case: dict | None, log, provider=None,
                app: str = "S-Imager", notices_for=None, check_keys=None) -> dict:
    """Capture keys of ``targets`` and write the key files.  Returns the sanitized record for the logs."""
    provider = provider or default_provider()
    log(tr("BitLocker の回復キーを取得します（読み取りのみ。保護・変換・ロックの状態は変更しません）"))
    states, meta = read_states(targets, provider, secrets=True)
    captured_at = time.strftime("%Y-%m-%d %H:%M:%S%z")
    if notices_for:
        for s in states:
            s.notices = notices_for(s)
    rec: dict = {"captured_at": captured_at, "method": meta["method"], "admin": meta["admin"],
                 "target_count": len(states) if targets is not None else None, "volumes": [], "failures": [],
                 "file": None, "file_sha256": None, "bek_files": [], "notes": []}
    if meta.get("error"):
        rec["notes"].append(meta["error"])
    secret_vols = [s for s in states if s.is_bitlocker]
    if secret_vols:
        files = write_key_files(secret_vols, dest_dir, base, case, meta, captured_at, app)
        rec.update({k_: files[k_] for k_ in ("file", "file_sha256", "bek_files")})
        rec["failures"] += files["failures"]
        if files["file"]:
            log(tr("回復キーを別ファイルに保存: {file}（SHA-256: {sha}）", file=files['file'], sha=files['file_sha256']))
        for b in files["bek_files"]:
            log(tr("外部キー（BEK）を別ファイルに保存: {file}（SHA-256: {sha}）", file=b['file'], sha=b['sha256']))
    elif meta.get("error") and targets is None:
        rec["failures"].append(tr("BitLocker の状態を確認できません（{reason}）", reason=meta['error']))
    elif not any(s.status == "UNDETERMINED" for s in states):
        log(tr("BitLocker で保護されたボリュームは見つかりませんでした（回復キーのファイルは作成しません）"))
    rec["volumes"] = [s.to_log() for s in states]
    rec["failures"] += classify_failures(states)
    for s in states:
        if s.is_bitlocker:
            pw = [p for p in s.protectors if p.type == TYPE_NUMERICAL]
            got = any(p.numerical_password for p in pw)
            log((tr("BitLocker {volume}: 保護 {prot} / {lock} / {conv} / 回復パスワード 取得済み") if got else
                 tr("BitLocker {volume}: 保護 {prot} / {lock} / {conv} / 回復パスワード 取得なし"))
                .format(volume=s.display, prot=PROTECTION_JA.get(s.protection_status, tr("不明")),
                        lock=LOCK_JA.get(s.lock_status, tr("不明")),
                        conv=CONVERSION_JA.get(s.conversion_status, tr("不明"))))
    if check_keys and secret_vols:
        try:
            rec["key_checks"] = check_keys(states, dest_dir, base, log)
        except Exception as e:
            rec["notes"].append(tr("ディスクを開く鍵（FVEK）の照合で例外: {err}", err=f"{type(e).__name__}: {e}"))
    for f in rec["failures"]:
        log("BitLocker: " + f)
    return rec


def report_lines(bl: dict | None) -> list[str]:
    """[BitLocker] section of the text logs (works on the scrubbed record)."""
    if not bl:
        return []
    L = [tr("[BitLocker 回復キー]")]
    add = L.append
    add(tr("  取得日時       : {v}", v=bl.get('captured_at', '-')))
    if bl.get('admin'):
        add(tr("  取得方法       : {method}（管理者権限: あり）", method=bl.get('method') or '-'))
    else:
        add(tr("  取得方法       : {method}（管理者権限: なし）", method=bl.get('method') or '-'))
    if bl.get("file"):
        add(tr("  回復キーを別ファイルに保存: {file}（SHA-256: {sha}）", file=bl['file'], sha=bl.get('file_sha256')))
    for b in bl.get("bek_files") or []:
        add(tr("  外部キー（BEK）を別ファイルに保存: {file}（SHA-256: {sha}）", file=b.get('file'), sha=b.get('sha256')))
    if not bl.get("file"):
        add(tr("  回復キーのファイル: 作成なし"))
    for v in bl.get("volumes") or []:
        add(tr("  ボリューム {volume}  GUID={guid}", volume=v.get('volume'), guid=v.get('guid')))
        if v.get("state") == "UNDETERMINED":
            add(tr("    状態: 確認できません（{reason}）", reason=v.get('reason')))
            continue
        if v.get("state") == "NOT_LISTED":
            add(tr("    状態: BitLocker の対象ではありません"))
            continue
        pct = tr("（{pct}%）", pct=v['encryption_percentage']) if v.get("encryption_percentage") is not None else ""
        add(tr("    保護 {prot} / {lock} / {conv}{pct} / {method} / {vtype}  PersistentVolumeID={pvid}",
               prot=v.get('protection_text'), lock=v.get('lock_text'), conv=v.get('conversion_text'), pct=pct,
               method=v.get('method_text'), vtype=v.get('volume_type'), pvid=v.get('persistent_volume_id') or '-'))
        for p in v.get("protectors") or []:
            extra = ""
            if p.get("numerical_pw_captured") is not None:
                extra = tr("  回復パスワード: 取得済み") if p["numerical_pw_captured"] else tr("  回復パスワード: 取得なし")
            if p.get("external_bek_saved") is not None:
                extra = tr("  BEK: 保存済み") if p["external_bek_saved"] else tr("  BEK: 保存なし")
            add(tr("    プロテクター {id}  {type}{extra}", id=p.get('protector_id'), type=p.get('type_text'), extra=extra))
        for n in v.get("notices") or []:
            add(tr("    注意: {v}", v=n))
    for f in bl.get("failures") or []:
        add(tr("  取得できなかった項目: {v}", v=f))
    for n in bl.get("notes") or []:
        add(tr("  備考: {v}", v=n))
    add("")
    return L
