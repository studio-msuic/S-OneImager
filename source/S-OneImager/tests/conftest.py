import hashlib
import os
import random

import pytest

os.environ["SIMAGER_LANG"] = "ja"
os.environ["SIMAGER_NO_SOUND"] = "1"


def make_test_image(path: str, size: int, seed: int = 1) -> dict:
    """Mixed content: zeros, text-like (compressible) and random (incompressible) regions."""
    rnd = random.Random(seed)
    md5, sha = hashlib.md5(), hashlib.sha256()
    with open(path, "wb") as f:
        written = 0
        while written < size:
            n = min(size - written, rnd.choice([4096, 65536, 1 << 20]))
            kind = rnd.randrange(3)
            if kind == 0:
                data = bytes(n)
            elif kind == 1:
                data = (b"forensic evidence sector %08d " % (written // 512) * (n // 30 + 1))[:n]
            else:
                data = rnd.randbytes(n)
            f.write(data)
            md5.update(data)
            sha.update(data)
            written += n
    return {"md5": md5.hexdigest(), "sha256": sha.hexdigest(), "size": size}


@pytest.fixture
def image_file(tmp_path):
    def _make(size=48 << 20, seed=1, name="src.raw"):
        p = str(tmp_path / name)
        info = make_test_image(p, size, seed)
        info["path"] = p
        return info
    return _make


@pytest.fixture(autouse=True)
def _no_real_defrag_task(request, monkeypatch):
    """Keeps the tests away from the real ScheduledDefrag task (PowerShell / schtasks)."""
    if request.module.__name__.endswith("test_defrag_pause"):
        return
    import datetime
    from simager.device import defrag_pause as dp
    now = datetime.datetime.now(datetime.timezone.utc)
    monkeypatch.setattr(dp, "task_info", lambda run=None: {"enabled": True, "period": dp.DEFAULT_PERIOD,
                                                           "last_run": now, "error": ""})

    def refuse(action, run):
        raise AssertionError("schtasks must not run in tests")
    monkeypatch.setattr(dp, "_schtasks", refuse)
