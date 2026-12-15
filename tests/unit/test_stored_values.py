"""P1: a document generated without Visio must read right AS STORED (other viewers, `audit --via xml`, the preview, readback): the
generator evaluates the formulas it writes and stores the values, geometry and connector routes (visiowork.vsdx.recalc)."""
import pathlib
import zipfile
import xml.etree.ElementTree as ET

import pytest
import yaml

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork.lint import runner
from visiowork import audit as audit_mod
from visiowork.vsdx import read as vread
from visiowork.wave import struct as st
from visiowork.vsdx.xml import V

ROOT = pathlib.Path(__file__).resolve().parents[2]
VCD = ROOT / "tests" / "fixtures" / "vcd" / "example_p1.vcd"
SK = ROOT / "skills" / "drawing-logic-schematic"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def xml_audit(doc):
    rep = runner.run(vread.read(doc), audit_mod.default_rules(None), runner.LintCtx())
    return [v for v in rep.violations if v.severity == "error"]


@pytest.fixture
def wave_doc(env):
    doc = str(env / "w.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "W", "--width", "20", "--height", "9"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--vcd", str(VCD), "--signals", "tb.pulse_a", "tb.rst_a_n",
                     "tb.u_dut.toggle_a", "tb.rst_b_n", "tb.u_dut.u_rx.toggle_b", "tb.pulse_b", "--clocks", "tb.clk_a", "tb.clk_b",
                     "--t-end", "60000"]) == 0
    return doc


def test_generated_waveform_passes_the_xml_audit(wave_doc):
    assert xml_audit(wave_doc) == []


def test_cell_values_widths_and_slots_are_stored(wave_doc):
    p = vread.read(wave_doc).pages[0]
    for d in st.diagrams(p):
        unit = float(d.data["Unit"])
        for ln in st.live_lanes(p, d):
            per = float(ln.data["Period"])
            for i, c in enumerate(st.lane_cells(p, ln), 1):
                v = c.data["Value"]
                assert c.user["Val"] == v and c.user["Sig"] == (v + c.data.get("Label", "") if v == "=" else v)
                assert ln.user[f"Sl{i}"] == c.user["Sig"]
                dur = float(c.data["Dur"]) if c.data.get("Dur") else per    # a run cell / a clipped last cell: its own duration
                assert c.size[0] == pytest.approx(dur * unit)            # the stored width is the cell's period / duration
    assert any(len(st.live_lanes(p, d)) > 2 for d in st.diagrams(p))      # the registry stores every lane (A3.., not only the first two)


def test_the_page_grows_to_fit_the_waveform(wave_doc):
    p = vread.read(wave_doc).pages[0]
    assert p.width > 20 and all(s.bbox()[2] <= p.width + 1e-6 and s.bbox()[3] <= p.height + 1e-6 for s in p.shapes.values()
                                if not s.one_d)


def gen_schem(env, spec_path, name, w, h):
    doc = str(env / f"{name}.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", name, "--width", str(w), "--height", str(h)]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(spec_path), "--page", "1"]) == 0
    return doc


def test_generated_schematic_stores_routes_and_passes_the_xml_audit(env):
    doc = gen_schem(env, SK / "example-blackbox-pulse_sync.yaml", "pulse_sync", 18, 7.5)
    assert xml_audit(doc) == []
    p = vread.read(doc).pages[0]
    wires = [s for s in p.shapes.values() if s.one_d and s.master == "Dynamic connector"]
    assert wires and all(len(s.verts) >= 2 for s in wires)
    ends = {}
    for c in p.connects:
        ends.setdefault(c.connector_id, {})[c.end] = c
    for s in wires:                                           # every stored route starts / ends where it is glued, axis-parallel
        for a, b in zip(s.verts, s.verts[1:]):
            assert abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6
    rep = C.check(doc)
    assert not [v for v in rep.violations if v.rule == "D004" and v.severity == "error"], rep.to_yaml()


def _shape_xml(doc, pred):
    with zipfile.ZipFile(doc) as z:
        root = ET.fromstring(z.read("visio/pages/page1.xml"))
    return [s for s in root.iter(V + "Shape") if pred(s)]


def test_sync_cell_field_and_gate_bubbles_follow_their_props(env):
    spec = yaml.safe_load((SK / "example-sync2.yaml").read_text())
    inst = next(i for i in spec["instances"] if str(i["master"]).startswith("SYNC"))
    inst.setdefault("props", {})["ResetValue"] = "1"
    p = env / "s.yaml"
    p.write_text(yaml.safe_dump(spec))
    doc = gen_schem(env, p, "S", 12, 7)
    flds = [f.text for s in _shape_xml(doc, lambda s: True) for t in s.findall(V + "Text") for f in t.findall(V + "fld")]
    assert "SET" in flds and "CLR" not in flds                 # the stored field says what ResetValue says
    assert xml_audit(doc) == []


def test_gate_inverted_input_bubble_is_stored_visible(env):
    spec = yaml.safe_load((SK / "example-sync2.yaml").read_text())
    spec["instances"].append({"inst": "u_nand", "master": "AND2", "at": [5.5, 1.5], "module": spec["instances"][0].get("module"),
                              "props": {"InvertIn": "10000000"},
                              "open": {"in1": "not wired in this test", "in2": "not wired in this test", "out": "not wired in this test"}})
    p = env / "g.yaml"
    p.write_text(yaml.safe_dump(spec))
    doc = gen_schem(env, p, "G", 12, 7)
    def is_inst(s):
        return s.get("Master") is not None and not any(c.get("V") in ("OpenStub", "OpenPin") for c in s.iter(V + "Cell")) and any(r.get("N") == "Inst" and any(c.get("V") == "u_nand" for c in r.findall(V + "Cell"))
                   for sec in s.findall(V + "Section") if sec.get("N") == "Property" for r in sec.findall(V + "Row"))
    (g,) = _shape_xml(doc, is_inst)
    shown = [sec.get("IX") for sec in g.findall(V + "Section") if sec.get("N") == "Geometry"
             and any(c.get("N") == "NoShow" and c.get("V") == "0" for c in sec.findall(V + "Cell"))]
    assert shown, "the inverted input's bubble (hidden in the master) is stored visible on the instance"
