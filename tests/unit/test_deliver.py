"""deliver.py never overwrites: an existing target stops the run before any Visio work."""
from tests.fixtures.acceptance import deliver


def test_existing_target_is_never_overwritten(tmp_path, capsys, monkeypatch):
    f = tmp_path / "pulse_sync_example_proof.vsdx"
    f.write_bytes(b"keep")
    monkeypatch.setattr(deliver.pf, "visio_pids", lambda: (_ for _ in ()).throw(AssertionError("Visio touched")))
    assert deliver.main(["--target", str(f)]) == 3
    assert f.read_bytes() == b"keep"
    assert "already exists" in capsys.readouterr().err


def test_lock_file_stops_the_run_before_any_visio(tmp_path, capsys, monkeypatch):
    f = tmp_path / "pulse_sync_example_proof.vsdx"
    f.write_bytes(b"keep")
    (tmp_path / "~$$visiowork.~vssx").write_bytes(b"lock")
    monkeypatch.setattr(deliver.pf, "visio_pids", lambda: (_ for _ in ()).throw(AssertionError("Visio touched")))
    assert deliver.main(["--target", str(f), "--overwrite"]) == 3
    assert f.read_bytes() == b"keep" and "lock" in capsys.readouterr().err


def test_lock_files_found_beside_both_deliverables(tmp_path):
    t = tmp_path / "pulse_sync_example_proof.vsdx"
    assert deliver.lock_files(str(t)) == []
    (tmp_path / "~$$pulse_sync_example_proof.~vsdx").write_bytes(b"")
    (tmp_path / "~$$visiowork.~vssx").write_bytes(b"")
    assert sorted(x.split("~$$")[1] for x in deliver.lock_files(str(t))) == ["pulse_sync_example_proof.~vsdx", "visiowork.~vssx"]


def _stage(tmp_path):
    st = tmp_path / "stage"
    st.mkdir()
    (st / "doc.vsdx").write_bytes(b"NEWDOC")
    (st / deliver.STENCIL).write_bytes(b"NEWSTEN")
    return st


def test_publish_is_atomic_replace_with_no_leftovers(tmp_path):
    st = _stage(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    (out / "RT.vsdx").write_bytes(b"old")
    assert deliver.publish(st, "doc.vsdx", str(out / "RT.vsdx")) == 0
    assert (out / "RT.vsdx").read_bytes() == b"NEWDOC" and (out / deliver.STENCIL).read_bytes() == b"NEWSTEN"
    assert sorted(p.name for p in out.iterdir()) == ["RT.vsdx", deliver.STENCIL]          # no tmp files left


def test_lock_appearing_after_the_build_stops_publish(tmp_path, capsys, monkeypatch):
    st = _stage(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    (out / "RT.vsdx").write_bytes(b"old")
    (out / deliver.STENCIL).write_bytes(b"oldS")
    real = deliver.lock_files
    calls = []

    def late(t):                                            # no lock at the start, one appears while the tmp copies are written
        calls.append(1)
        if len(calls) >= 2:
            (out / "~$$RT.~vsdx").write_bytes(b"")
        return real(t)
    monkeypatch.setattr(deliver, "lock_files", late)
    assert deliver.publish(st, "doc.vsdx", str(out / "RT.vsdx")) == 3
    assert (out / "RT.vsdx").read_bytes() == b"old" and (out / deliver.STENCIL).read_bytes() == b"oldS"
    assert sorted(p.name for p in out.iterdir()) == sorted(["RT.vsdx", deliver.STENCIL, "~$$RT.~vsdx"])
    assert "lock" in capsys.readouterr().err


def test_default_target_is_neutral_and_derived_from_the_windows_profile(monkeypatch):
    monkeypatch.setattr(deliver.com, "win_tmp", lambda: "C:\\Users\\someone\\AppData\\Local\\Temp\\visiowork")
    assert deliver.default_target() == "C:\\Users\\someone\\Downloads\\pulse_sync_example_proof.vsdx"
