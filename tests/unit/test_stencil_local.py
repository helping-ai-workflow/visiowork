"""The plugin stencil is opened from a verified copy in the Windows Temp dir, never straight from the WSL share."""
import hashlib
import os

from visiowork import com
from visiowork.stencil import build


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def _fake_win_tmp(monkeypatch, tmp_path):
    """Environment-independent: a POSIX 'Windows temp' dir, with the wslpath-based helpers stubbed out."""
    base = tmp_path / "wintmp"
    base.mkdir()
    monkeypatch.setattr(com, "win_tmp", lambda: str(base))
    monkeypatch.setattr(com, "_is_win", lambda p: True)
    monkeypatch.setattr(com, "to_wsl", lambda p: p)
    monkeypatch.setattr(com, "to_win", lambda p: p)


def test_local_vssx_is_a_verified_cached_copy(tmp_path, monkeypatch):
    _fake_win_tmp(monkeypatch, tmp_path)
    src = tmp_path / "visiowork.vssx"
    src.write_bytes(b"stencil-bytes-1")
    p1 = build.local_vssx(src)
    assert "wsl.localhost" not in p1.lower() and p1.endswith("visiowork.vssx") and p1 != str(src)
    assert _sha(p1) == _sha(src)
    m = os.path.getmtime(p1)
    assert build.local_vssx(src) == p1 and os.path.getmtime(p1) == m          # reused, not copied again
    src.write_bytes(b"stencil-bytes-2")                                       # a new version -> a new folder
    p2 = build.local_vssx(src)
    assert p2 != p1 and _sha(p2) == _sha(src)
    assert not [x for x in os.listdir(os.path.dirname(p2)) if x.endswith(".tmp")]
