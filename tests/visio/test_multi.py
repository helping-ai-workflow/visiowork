"""Live-Visio (headless, own InvisibleApp) tests for two schematics / two wave diagrams on one page (v0.1.1): everything is judged from a
readback of the real document, never from FakeVisio."""
import pathlib

import pytest
import yaml

from tests.fixtures.acceptance import proof as pf
from tests.visio.test_stencil import ps, vdoc, visio_pids  # noqa: F401  (vdoc is a fixture)
from visiowork import com
from visiowork.wave import build as wbuild
from visiowork.wave import codec, readback, vcd
from visiowork.wave import struct as st

pytestmark = pytest.mark.visio
VCD = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "vcd" / "example_p1.vcd"
SIGNALS = ["tb.clk_a", "tb.pulse_a", "tb.clk_b", "tb.pulse_b"]
CLOCKS = ["tb.clk_a", "tb.clk_b"]


def blank(path, w, h):
    ps("-Cmd", "blankpage", "-Path", com.to_win(path), "-ShapeId", "1", "-Row", f"{w},{h},multi")


def bbox_union(shapes):
    bs = [s.bbox() for s in shapes]
    return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)


def test_two_schematics_one_page(vdoc, tmp_path):
    before = visio_pids()
    h = pf.SCHEM_H
    blank(vdoc, pf.SCHEM_W, 2 * h + 1.0)
    spec = str(pf.ACC / "schem.yaml")
    for scope, dy in (("a", h + 0.5), ("b", 0.0)):            # a above b; the spec's own y range is < SCHEM_H
        rc, out = pf.run_cli(["schem", "build", "--via", "com", "--doc", vdoc, "--spec", spec, "--page", "1", "--offset", f"0,{dy}", "--scope", scope])
        assert rc in (0, 1), out
    pg = com.read(vdoc).pages[0]
    by = {k: [s for s in pg.shapes.values() if s.data.get("Scope") == k] for k in ("a", "b")}
    assert by["a"] and by["b"] and len(by["a"]) == len(by["b"])
    a0, a1 = bbox_union([s for s in by["a"] if not s.one_d])[1::2]
    b0, b1 = bbox_union([s for s in by["b"] if not s.one_d])[1::2]
    assert b1 < a0, f"b ({b0:.2f}..{b1:.2f}) overlaps a ({a0:.2f}..{a1:.2f})"
    glued = {}
    for c in pg.connects:
        glued.setdefault(c.connector_id, set()).add(c.end)
    for k in ("a", "b"):
        conns = [s for s in by[k] if s.one_d]
        assert conns, k
        for s in conns:
            assert glued.get(s.id) == {"begin", "end"}, f"scope {k}: connector {s.id} is not glued on both ends"
        assert not [s for s in pg.shapes.values() if s.one_d and not s.data.get("Scope")]
    for k in ("a", "b"):
        rep = tmp_path / f"audit-{k}.yaml"
        rc, out = pf.run_cli(["audit", "--doc", vdoc, "--kind", "schematic", "--scope", k, "--report", str(rep)])
        assert yaml.safe_load(rep.read_text("utf-8"))["errors"] == 0, out
    assert visio_pids() <= before


def test_two_wave_diagrams_one_page(vdoc):
    before = visio_pids()
    tr = vcd.read_vcd(str(VCD), SIGNALS)
    t_end = max(t for v in tr.values() for t, _ in v)
    src = vcd.quantize(tr, t_end, CLOCKS, timescale_ns=vcd.vcd_timescale_ns(str(VCD)))
    units = pf.units(src)
    unit_in = pf.unit_in(src)
    room = wbuild.LANE_PITCH * len(src.lanes) + pf.NOTE_ROOM        # lanes + note, with the next diagram's title room above it
    w = round(1.0 + wbuild.NAME_COL + units * unit_in + 2.0, 2)
    blank(vdoc, w, 2 * room + 2.0)
    for oy in (2 * room + 1.0, room + 0.5):
        rc, out = pf.run_cli(["wave", "import", "--via", "com", "--doc", vdoc, "--vcd", str(VCD), "--signals", *SIGNALS, "--clocks", *CLOCKS,
                              "--page", "1", "--unit-in", str(unit_in), "--origin", f"1.0,{oy}"])
        assert rc in (0, 1), out
    pg = com.read(vdoc).pages[0]
    ds = st.diagrams(pg)
    assert len(ds) == 2
    rc, out = pf.run_cli(["wave", "readback", "--doc", vdoc, "--page", "1"])
    assert rc == 2                                                  # more than one diagram: must name one
    want = codec.emit_wavedrom(src)
    for d in ds:
        assert codec.emit_wavedrom(readback.to_wavedoc(pg, d.id)) == want
        rc, out = pf.run_cli(["wave", "readback", "--doc", vdoc, "--page", "1", "--diagram", str(d.id)])
        assert rc == 0 and codec.emit_wavedrom(codec.parse_wavedrom(out)) == want
    assert visio_pids() <= before
