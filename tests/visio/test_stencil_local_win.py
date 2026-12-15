"""local_vssx on a real WSL host returns a Windows path (needs wslpath / Windows Temp; no Visio process is started)."""
import pytest

from visiowork import com
from visiowork.stencil import build

pytestmark = pytest.mark.visio


def test_local_vssx_is_a_windows_path():
    p = build.local_vssx()
    assert com._is_win(p) and "wsl.localhost" not in p.lower() and p.endswith("visiowork.vssx")
