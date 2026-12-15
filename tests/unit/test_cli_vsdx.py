"""CLI `--via vsdx` (the default for page add|size, wave import, schem build, block build): new pages generated into the .vsdx file.

No Visio here: VISIOWORK_NO_VISIO=1 writes the package as is; the Visio step (com.finalize) is faked where a test needs it."""
import json
import pathlib
import shutil
import zipfile

import pytest

from visiowork import __main__ as cli
from visiowork import com
from visiowork.vsdx import deliver
from visiowork.vsdx.package import TEMPLATE
from visiowork.vsdx.read import read

SKILLS = pathlib.Path(__file__).resolve().parents[2] / "skills"
COM_CALLS = ("apply", "read", "export_png", "page_names", "attach")


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    for n in COM_CALLS:     # the generated path never talks to the live document
        monkeypatch.setattr(com, n, lambda *a, _n=n, **k: pytest.fail(f"com.{_n} called on the vsdx path"))
    return tmp_path


def _wavedrom(tmp_path):
    p = tmp_path / "w.json"
    p.write_text(json.dumps({"signal": [{"name": "clk", "wave": "p......."}, {"name": "d", "wave": "01.0.1x."}]}))
    return str(p)


def test_page_add_creates_the_document_and_pins_sizes(env, capsys):
    doc = str(env / "new.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "wave", "--width", "20", "--height", "6"]) == 0
    assert cli.main(["page", "add", "--doc", doc, "--name", "schem"]) == 0
    assert cli.main(["page", "size", "--doc", doc, "--page", "2", "--width", "14", "--height", "9"]) == 0
    out = capsys.readouterr().out
    assert "page: 1" in out and "page: 2" in out
    pages = read(doc).pages
    assert [(p.name, p.width, p.height) for p in pages] == [("wave", 20.0, 6.0), ("schem", 14.0, 9.0)]
    with zipfile.ZipFile(doc) as z:
        assert "DrawingSizeType" in z.read("visio/pages/pages.xml").decode()


def test_generated_pages_keep_earlier_pages_byte_for_byte(env, capsys):
    doc = str(env / "d.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "logic", "--width", "17", "--height", "11"]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(SKILLS / "drawing-logic-schematic" / "example-sync2.yaml"),
                     "--page", "1"]) == 0
    with zipfile.ZipFile(doc) as z:
        p1 = z.read("visio/pages/page1.xml")
    assert cli.main(["page", "add", "--doc", doc, "--name", "timing", "--width", "12", "--height", "4"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "2", "--wavedrom", _wavedrom(env)]) == 0
    out = capsys.readouterr().out
    assert "generated without Visio" in out
    with zipfile.ZipFile(doc) as z:
        assert z.read("visio/pages/page1.xml") == p1
    d = read(doc)
    assert any(s.master and s.master.startswith("DFF") for s in d.pages[0].shapes.values())
    lanes = [c for c in d.pages[1].containers.values() if c.kind == "list"]
    assert len(lanes) == 2
    # the wave diagram ungroups into master-less lanes and cells
    assert {s.name.split(".")[0] for s in d.pages[1].shapes.values()} >= {"WaveLane", "WaveBlock", "WaveFrame"}


def test_block_build_links_to_an_existing_page(env):
    doc = str(env / "b.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "alarm_hub", "--width", "16", "--height", "9"]) == 0
    assert cli.main(["page", "add", "--doc", doc, "--name", "top", "--width", "26", "--height", "16"]) == 0
    assert cli.main(["block", "build", "--doc", doc, "--spec", str(SKILLS / "drawing-block-diagram" / "example-small.yaml"),
                     "--page", "1"]) == 0
    assert cli.main(["block", "build", "--doc", doc, "--spec", str(SKILLS / "drawing-block-diagram" / "example-large.yaml"),
                     "--page", "2"]) == 0
    p2 = read(doc).pages[1]
    assert any(s.link for s in p2.shapes.values())


def test_refuses_a_document_open_in_visio(env, capsys):
    doc = env / "open.vsdx"
    assert cli.main(["page", "add", "--doc", str(doc), "--name", "a"]) == 0
    before = doc.read_bytes()
    deliver.lock_file(doc).write_text("")
    assert cli.main(["page", "add", "--doc", str(doc), "--name", "b"]) == 2
    assert cli.main(["wave", "import", "--doc", str(doc), "--page", "1", "--wavedrom", _wavedrom(env)]) == 2
    err = capsys.readouterr().err
    assert "open in Visio" in err and "--via com" in err
    assert doc.read_bytes() == before


def test_refuses_a_page_with_shapes_and_other_formats(env, capsys):
    doc = str(env / "full.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "t", "--width", "12", "--height", "4"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", _wavedrom(env)]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", _wavedrom(env)]) == 2
    assert "already has shapes" in capsys.readouterr().err
    assert cli.main(["page", "add", "--doc", str(env / "x.vsd"), "--name", "t"]) == 2
    assert ".vsdx files only" in capsys.readouterr().err


def test_with_visio_the_file_is_finalized_then_audited_from_xml(env, monkeypatch, capsys):
    """Where Visio is reachable, the package goes through com.finalize (open / recalc / heal / SaveAs / PNG) and the audit reads the
    saved file's XML."""
    calls = []

    def finalize(src, out, page=1, png=None):
        assert pathlib.Path(src).name.startswith(".") and pathlib.Path(src).exists()
        calls.append((pathlib.Path(out).name, page, png))
        shutil.copy(src, out)
        if png:
            pathlib.Path(png).parent.mkdir(parents=True, exist_ok=True)
            pathlib.Path(png).write_bytes(b"png")

    monkeypatch.delenv("VISIOWORK_NO_VISIO")
    monkeypatch.setattr(deliver, "visio_available", lambda: True)
    monkeypatch.setattr(com, "finalize", finalize)
    doc = str(env / "v.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "blk", "--width", "16", "--height", "9"]) == 0
    rc = cli.main(["block", "build", "--doc", doc, "--spec", str(SKILLS / "drawing-block-diagram" / "example-small.yaml"),
                   "--page", "1"])
    out = capsys.readouterr().out
    assert rc == 0 and "status: PASS" in out and "png: " in out
    assert [c[:2] for c in calls] == [("v.vsdx", 1), ("v.vsdx", 1)]
    assert not list(env.glob(".v.visiowork-gen.vsdx"))      # the staging file is gone


def test_via_com_keeps_the_live_path(env, monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(com, "apply", lambda path, ops, page=1: seen.append(path) or {})
    monkeypatch.setattr(com, "read", lambda path, page=None: __import__("visiowork.model", fromlist=["Document"]).Document(path, []))
    assert cli.main(["page", "add", "--via", "com", "--doc", r"C:\x\live.vsdx"]) in (0, 1, 2)
    assert seen == [r"C:\x\live.vsdx"]


def test_audit_reads_a_closed_vsdx_from_xml(env, tmp_path, capsys):
    ref = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "vsdx_ref" / "block_small" / "ref.vsdx"
    doc = tmp_path / "copy.vsdx"
    shutil.copy(ref, doc)
    rep = tmp_path / "r.yaml"
    assert cli.main(["audit", "--doc", str(doc), "--kind", "block", "--report", str(rep)]) == 0
    assert "status: PASS" in capsys.readouterr().out
    # open in Visio: the live document (unsaved edits) is what counts -> through COM
    deliver.lock_file(doc).write_text("")
    with pytest.raises(pytest.fail.Exception, match="com.read"):
        cli.main(["audit", "--doc", str(doc), "--kind", "block", "--report", str(rep)])


def _visio_saved_blank(path):
    """What Visio's SaveAs leaves of a blank generated document: no masters part at all (no rel, no content type)."""
    import re
    with zipfile.ZipFile(TEMPLATE) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    for n in [n for n in parts if n.startswith("visio/masters/")]:
        del parts[n]
    parts["visio/_rels/document.xml.rels"] = re.sub(rb'<Relationship [^>]*masters/masters.xml"/>', b"",
                                                    parts["visio/_rels/document.xml.rels"])
    parts["[Content_Types].xml"] = re.sub(rb'<Override PartName="/visio/masters/[^>]*/>', b"", parts["[Content_Types].xml"])
    with zipfile.ZipFile(path, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)


def test_a_visio_saved_blank_document_takes_more_pages(env):
    """PR #10 local phase Finding C: after the first `page add` went through Visio, the file has no masters part."""
    doc = env / "blank.vsdx"
    _visio_saved_blank(doc)
    assert cli.main(["page", "add", "--doc", str(doc), "--name", "w", "--width", "12", "--height", "4"]) == 0
    assert cli.main(["wave", "import", "--doc", str(doc), "--page", "2", "--wavedrom", _wavedrom(env)]) == 0
    assert cli.main(["page", "add", "--doc", str(doc), "--name", "s", "--width", "17", "--height", "11"]) == 0
    assert cli.main(["schem", "build", "--doc", str(doc), "--spec", str(SKILLS / "drawing-logic-schematic" / "example-sync2.yaml"),
                     "--page", "3"]) == 0
    d = read(str(doc))
    assert len(d.pages) == 3 and d.pages[1].containers and any(s.master for s in d.pages[2].shapes.values())


def test_a_connector_first_into_a_visio_saved_blank_document(env):
    """The Dynamic connector can be the first master of a masters-less document (block build draws frames and edges)."""
    doc = env / "blank2.vsdx"
    _visio_saved_blank(doc)
    from visiowork.vsdx.package import CONNECTOR, Doc
    d = Doc(doc, existing=True)
    assert d.master(CONNECTOR)[0] == "1"


def test_schem_build_with_a_gate_on_the_vsdx_path(env, capsys):
    """v0.3.1: a gate master's size formula uses LOOKUP; `schem build --via vsdx` failed with "unsupported function LOOKUP"."""
    import yaml
    spec = yaml.safe_load((SKILLS / "drawing-logic-schematic" / "example-sync2.yaml").read_text())
    spec["instances"].append({"inst": "u_and", "master": "AND2", "at": [5.5, 1.5], "module": "sync2_top",
                              "open": {"in1": "not wired in this test", "in2": "not wired in this test", "out": "not wired in this test"}})
    p = env / "gate.yaml"
    p.write_text(yaml.safe_dump(spec))
    doc = str(env / "g.vsdx")
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(p)]) == 0
    assert "generated without Visio" in capsys.readouterr().out
    shapes = read(doc).pages[0].shapes.values()
    assert [s.master for s in shapes if s.master == "AND2"] == ["AND2"]
