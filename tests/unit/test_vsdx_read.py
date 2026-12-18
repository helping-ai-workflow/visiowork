"""The XML audit reader (visiowork.vsdx.read): the model the COM reader gives, read from a Visio-saved .vsdx.

The reference documents are Visio-saved, so their caches are fresh: the audit through the XML reader must see what the fixture
README documents about them (the COM path's stale slots, Visio's page reset) and nothing else."""
import json
import pathlib

import pytest

from visiowork import audit
from visiowork.lint import runner
from visiowork.vsdx.read import read

FIX = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "vsdx_ref"


def _audit(doc, kind):
    ctx = runner.LintCtx(kind=kind)
    ctx.page_names = {p.name for p in doc.pages}
    return runner.run(doc, audit.default_rules(kind), ctx)


@pytest.mark.parametrize("name", ["block_small", "block_large"])
def test_block_references_pass_the_audit_read_from_xml(name):
    rep = _audit(read(str(FIX / name / "ref.vsdx")), "block")
    assert rep.status == "PASS", [v.message for v in rep.violations]


@pytest.mark.parametrize("name", ["wave_small", "wave_p2ph1"])
def test_wave_audit_from_xml_finds_exactly_the_documented_stale_slots(name):
    rep = _audit(read(str(FIX / name / "ref.vsdx")), "waveform")
    slots = json.loads((FIX / name / "slots.json").read_text())
    want = sorted(int(i) for lane in slots.values() for i in lane["examples"])
    got = sorted(int(v.message.split(" cycle ")[1].split(":")[0]) for v in rep.violations if v.rule == "W009")
    assert got == want
    # the rest is Visio's page reset of the COM build (C005) and the lanes' differing time lengths (W008, a warning)
    assert {v.rule for v in rep.violations} <= {"W009", "W008", "C005"}


def test_wave_two_reference_passes():
    assert _audit(read(str(FIX / "wave_two" / "ref.vsdx")), "waveform").status == "PASS"


def test_reader_mirrors_the_dump():
    dump = json.loads((FIX / "block_large" / "dump.json").read_text())
    doc = read(str(FIX / "block_large" / "ref.vsdx"))
    assert [p.name for p in doc.pages] == [p["name"] for p in dump["pages"]]
    for p, dp in zip(doc.pages, dump["pages"]):
        tops = [s for s in dp["shapes"] if s["parent"] is None]
        assert sorted(p.shapes) == sorted(s["id"] for s in tops)
        for s in tops:
            sh = p.shapes[s["id"]]
            assert sh.master == s["master"]
            assert sh.text == s["text"].replace("\r\n", "\n").rstrip("\n")
            assert sh.pin == pytest.approx((float(s["cells"]["PinX"][0]), float(s["cells"]["PinY"][0])), abs=1e-6)
        ends = [c for c in dp["connects"] if c["FromPart"] in ("9", "12")]
        assert len(p.connects) == len(ends)
    # one page only, like com.read(path, page)
    assert [p.index for p in read(str(FIX / "block_large" / "ref.vsdx"), 2).pages] == [2]


def test_generated_block_reads_like_the_reference(tmp_path):
    """Before Visio opens it, a generated block page already reads like the COM build except for the connectors' routes."""
    from visiowork.vsdx.interp import generate_from_ops_json
    out = tmp_path / "g.vsdx"
    generate_from_ops_json(str(FIX / "block_small" / "ops.json")).save(out)
    ref, gen = read(str(FIX / "block_small" / "ref.vsdx")), read(str(out))
    rp, gp = ref.pages[0], gen.pages[0]
    assert sorted(rp.shapes) == sorted(gp.shapes)
    for sid, a in rp.shapes.items():
        b = gp.shapes[sid]
        assert (a.name, a.master, a.text, a.data, a.layers, a.link) == (b.name, b.master, b.text, b.data, b.layers, b.link)
        if not a.one_d:
            assert a.pin == pytest.approx(b.pin, abs=1e-3) and a.size == pytest.approx(b.size, abs=1e-3), sid
    assert {k: v.members for k, v in rp.containers.items()} == {k: v.members for k, v in gp.containers.items()}
    assert _audit(gen, "block").status == "PASS"


def test_an_unrouted_connector_reads_with_no_route(tmp_path):
    """A generated dynamic connector has no Geometry of its own until Visio routes it: it reads with empty `verts` (the route
    rules then report it unchecked), not the master's placeholder bend, which would be judged as a real route."""
    from visiowork.vsdx.interp import generate_from_ops_json
    out = tmp_path / "g.vsdx"
    generate_from_ops_json(str(FIX / "block_small" / "ops.json")).save(out)
    ref, gen = read(str(FIX / "block_small" / "ref.vsdx")), read(str(out))
    gen_wires = [s for s in gen.pages[0].shapes.values() if s.one_d and s.dynamic]
    ref_wires = [s for s in ref.pages[0].shapes.values() if s.one_d and s.dynamic]
    assert gen_wires and ref_wires
    assert all(s.verts == [] for s in gen_wires), [s.verts for s in gen_wires][:2]
    assert all(len(s.verts) >= 2 for s in ref_wires)
