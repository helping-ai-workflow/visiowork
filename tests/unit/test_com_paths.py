import pytest
from visiowork import com


def test_path_translation():
    assert com.to_win("/mnt/c/Users/x/a.vsdx") == r"C:\Users\x\a.vsdx"
    assert com.to_wsl(r"C:\Users\x\a.vsdx") == "/mnt/c/Users/x/a.vsdx"


def test_translation_is_idempotent():
    assert com.to_win(r"C:\Users\x\a.vsdx") == r"C:\Users\x\a.vsdx"
    assert com.to_wsl("/mnt/c/Users/x/a.vsdx") == "/mnt/c/Users/x/a.vsdx"


def test_script_is_utf8_bom():
    assert com.SCRIPT.read_bytes()[:3] == b"\xef\xbb\xbf"


def test_com_error_carries_stderr(monkeypatch):
    import subprocess
    monkeypatch.setenv("VISIOWORK_RECOVERY_INI", "/nonexistent/AutoRecover11.ini")   # _run scrubs the recovery list afterwards; keep it off the real file
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a[0], 1, b"", "boom \u4e2d".encode()) if a[0][0] == "powershell.exe" else
        subprocess.CompletedProcess(a[0], 0, "/x\n", ""))
    with pytest.raises(com.ComError, match="boom"):
        com.attach("/mnt/c/x.vsdx")
