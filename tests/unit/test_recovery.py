import os

from visiowork import com

ROOT = r"C:\Users\u\AppData\Local\Temp\visiowork"
OWN1 = r"<983040>C:\Users\u\AppData\Local\Temp\visiowork\stx-b341512e.vsdx||0"
OWN2 = r"<983041>c:\users\u\appdata\local\temp\VISIOWORK\sub\a.vsdx||0"
OTHER = r"<983042>C:\Users\u\Documents\keep.vsdx||0"
SIB = r"<983043>C:\Users\u\AppData\Local\Temp\visiowork-other\x.vsdx||0"


def test_removes_only_own_root_lines_and_keeps_crlf():
    text = "\r\n".join([OWN1, OTHER, OWN2, SIB]) + "\r\n"
    out, n = com.scrub_recovery_text(text, ROOT)
    assert n == 2
    assert out == OTHER + "\r\n" + SIB + "\r\n"


def test_idempotent_and_no_trailing_newline_preserved():
    text = OTHER + "\r\n" + OWN1
    out, n = com.scrub_recovery_text(text, ROOT)
    assert (out, n) == (OTHER + "\r\n", 1)
    assert com.scrub_recovery_text(out, ROOT) == (out, 0)


def test_empty_and_mixed_endings():
    assert com.scrub_recovery_text("\r\n", ROOT) == ("\r\n", 0)
    out, n = com.scrub_recovery_text(OTHER + "\n" + OWN1 + "\r\n" + OTHER + "\r\n", ROOT)
    assert (out, n) == (OTHER + "\n" + OTHER + "\r\n", 1)


def test_scrub_recovery_file(tmp_path, monkeypatch):
    ini = tmp_path / "AutoRecover11.ini"
    monkeypatch.setenv("VISIOWORK_RECOVERY_INI", str(ini))
    monkeypatch.setenv("VISIOWORK_TMP", ROOT)
    assert com.scrub_recovery() == 0          # missing file
    ini.write_bytes(("\r\n".join([OWN1, OTHER, OWN2]) + "\r\n").encode())
    assert com.scrub_recovery() == 2
    assert ini.read_bytes() == (OTHER + "\r\n").encode()
    assert com.scrub_recovery() == 0
    assert not [p for p in os.listdir(tmp_path) if p.endswith(".tmp")]


COPY_FORM = r"<983040>C:\Users\u\AppData\Local\Temp\visiowork\stx-1359edf4.vsdx|C:\Users\u\AppData\Local\Microsoft\Visio\VSOBFF3.vsdm|0"


def test_three_field_entry_removed_and_copy_reported():
    text = COPY_FORM + "\r\n" + OTHER + "\r\n"
    out, n = com.scrub_recovery_text(text, ROOT)
    assert (out, n) == (OTHER + "\r\n", 1)
    assert com.scrub_recovery_text2(text, ROOT)[2] == [r"C:\Users\u\AppData\Local\Microsoft\Visio\VSOBFF3.vsdm"]
    assert com.scrub_recovery_text2(OWN1 + "\r\n", ROOT)[2] == []


def test_foreign_three_field_entry_kept():
    line = r"<1>C:\Users\u\Documents\a.vsdx|C:\Users\u\AppData\Local\Microsoft\Visio\VSO1.vsdm|0"
    assert com.scrub_recovery_text(line + "\r\n", ROOT) == (line + "\r\n", 0)


def test_copy_deleted_only_under_visio_dir(tmp_path, monkeypatch):
    vdir = tmp_path / "Visio"
    vdir.mkdir()
    ini = vdir / "AutoRecover11.ini"
    good = vdir / "VSOBFF3.vsdm"
    wrongname = vdir / "notes.vsdm"
    elsewhere = tmp_path / "VSOX.vsdm"
    for f in (good, wrongname, elsewhere):
        f.write_text("x")
    monkeypatch.setenv("VISIOWORK_RECOVERY_INI", str(ini))
    monkeypatch.setenv("VISIOWORK_TMP", ROOT)
    monkeypatch.setattr(com, "to_win", lambda p: p)
    monkeypatch.setattr(com, "to_wsl", lambda p: p)
    ini.write_bytes("\r\n".join([f"<1>{ROOT}\\a.vsdx|{good}|0", f"<2>{ROOT}\\b.vsdx|{wrongname}|0",
                                 f"<3>{ROOT}\\c.vsdx|{elsewhere}|0", f"<4>{ROOT}\\d.vsdx||0"]).encode() + b"\r\n")
    assert com.scrub_recovery() == 4
    assert not good.exists() and wrongname.exists() and elsewhere.exists()
