"""Second blind review R1-R9: clocks to the window end, arrow ends / direction, junction dots at bends, overlapping wires of a net,
stored label geometry, wave labels over traces, the single-block title, the page sized to its content."""
import json
import math

import pytest

from tests.unit.test_check import clk100, wave_page, write_vcd
from tests.unit.test_p6_p9 import sh
from visiowork import __main__ as cli
from visiowork import check as C
from visiowork import preview as pv
from visiowork.model import Document, Page
from visiowork.vsdx import read as vread
from visiowork.wave import build
from visiowork.wave.model import Cell, Lane, WaveDoc, lane_end
from visiowork.wave.vcd import quantize, read_vcd


def page(*shapes):
    return Document("x", [Page(1, "P", 20, 10, {s.id: s for s in shapes}, [], {})])


def wire(i, net, *pts):
    return sh(i, "Dynamic connector", 0, 0, 0, 0, {"Net": net}, True, list(pts))


# ---- R4: a T at a bend of another wire, or three wire ends at one point, needs a dot too
def test_r4_t_at_a_bend_without_dot():
    a = wire(1, "clk_d", (1, 1), (4, 1), (4, 5))          # the trunk bends at (4, 1)
    b = wire(2, "clk_d", (4, 1), (8, 1))                  # a branch starts at the bend: three ways meet there
    msgs = [v.message for v in C.d012(page(a, b))]
    assert any("net 'clk_d'" in m and "(4.00, 1.00)" in m and "without a junction dot" in m for m in msgs)
    dot = sh(9, "junction", 4, 1, 0.06, 0.06)
    assert C.d012(page(a, b, dot)) == []


def test_r4_three_wire_ends_and_a_plain_bend():
    ends = [wire(1, "rst", (1, 1), (4, 1)), wire(2, "rst", (4, 1), (8, 1)), wire(3, "rst", (4, 1), (4, 3))]
    assert len(C.d012(page(*ends))) == 1
    assert C.d012(page(wire(1, "rst", (1, 1), (4, 1), (4, 3)), wire(2, "rst", (4, 3), (6, 3)))) == []   # a chain is no branch


# ---- R9: a U-turn inside a wire, two wires of a net drawn over each other
def test_r9_u_turn_and_collinear_overlap():
    u = wire(1, "ping_d", (1, 1), (5, 1), (3, 1))                     # runs back over its own line
    hair = wire(2, "ping_d", (1, 3), (5, 3), (5, 3.05), (2, 3.05))   # out and back a hair apart
    msgs = [v.message for v in C.d015(page(u))] + [v.message for v in C.d015(page(hair))]
    assert len(msgs) == 2 and all("turns back over its own line" in m for m in msgs)
    a, b = wire(3, "pong_d", (1, 5), (6, 5)), wire(4, "pong_d", (4, 5), (9, 5), (9, 7))
    assert any("drawn over each other" in v.message for v in C.d015(page(a, b)))
    other = wire(5, "x", (4, 5), (9, 5))                             # another net on the line: S-rules' business, not D015
    assert C.d015(page(a, other)) == []
    assert C.d015(page(wire(6, "n", (1, 1), (4, 1), (4, 3), (6, 3)))) == []


# ---- R1: a clock runs to the window end (its last cycle cut there), and check compares up to the window end

def test_r1_clock_reaches_the_window_end(tmp_path):
    v = tmp_path / "t.vcd"
    write_vcd(v, {"clk": clk100(), "d": [(0, 0), (227, 1)]})
    wd = quantize(read_vcd(str(v), ["tb.clk", "tb.d"]), 660, ["tb.clk"], t_start=100)      # the window ends inside a cycle
    clk = next(ln for ln in wd.lanes if ln.name == "clk")
    assert lane_end(clk) * wd.unit_ns == pytest.approx(560)
    doc = wave_page(wd, v, 100, 660)
    assert C.d001(doc, tmp_path / "x.vsdx") == [] and C.d008(doc, tmp_path / "x.vsdx") == []


def test_r1_check_warns_about_a_lane_stopped_before_the_window_end(tmp_path):
    v = tmp_path / "t.vcd"
    write_vcd(v, {"clk": clk100()})
    short = Lane("clk", period=100, phase=77, lead="0", src="tb.clk", cells=[Cell("p") for _ in range(3)])
    out = C.d001(wave_page(WaveDoc(lanes=[short], unit_ns=1.0), v, 100, 700), tmp_path / "x.vsdx")
    assert any(o.severity == "warn" and "before the window end 700 ns" in o.message for o in out)


# ---- R2 / R3 / R5 / R6: arrows and spans as stored
@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def imported(env, obj, name="w"):
    src = env / f"{name}.json"
    src.write_text(json.dumps(obj))
    doc = str(env / f"{name}.vsdx")
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--plain", "--check", "warn"]) == 0
    return doc


HANDSHAKE = {"signal": [{"name": "clk", "wave": "p.......", "node": ".a......"},
                        {"name": "rst_n", "wave": "0.1.....", "node": "..b....."},
                        {"name": "req", "wave": "0..1..0.", "node": "...c...."},
                        {"name": "ack", "wave": "0...1..0", "node": "....d..."}],
             "edge": ["a~>b reset release", "c->d handshake", "b-~>c t_setup"],
             "visiowork": {"spans": [{"lanes": ["rst_n"], "start": 0, "end": 2, "label": "reset", "color": "#fcc"},
                                     {"lanes": ["req", "ack"], "start": 3, "end": 7, "label": "xfer", "color": "#cfc"}]}}


def test_r2_r5_r6_stored_arrows_and_labels(env):
    doc = imported(env, HANDSHAKE)
    d = vread.read(doc)
    assert C.d010(d) == [] and C.d013(d) == []                     # each arrow end inside its target lane's level band, forward in time
    P = pv._Page(doc, 1)
    for s in P.pg.shapes.values():
        if s.master in ("WaveEdge", "WaveSpan"):
            v = P.vals(s.id)
            assert abs(float(v["TxtAngle"]) + float(v["Angle"])) < 1e-6      # R5: the label geometry is stored, not the master's stale one
            if s.master == "WaveEdge":
                assert math.dist(s.verts[0], (float(v["BeginX"]), float(v["BeginY"]))) < 1e-3
    assert C.d014(d, doc) == []                                    # R6: no label over a waveform line
    sc = pv.scene(doc, 1)
    boxes = [t["box"] for t in sc.items if t.get("tag") in ("txt_span", "txt_edge")]
    assert len(boxes) == 5 and not any(C._hit(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:])


def test_r6_check_reports_a_label_on_a_trace(env, monkeypatch):
    monkeypatch.setattr(build, "_edge_label_free", lambda *a, **k: None)                                           # no free spot
    monkeypatch.setattr(build, "_edge_label_near", lambda *a, **k: ({"TxtPinY": "0.1 in"}, (0, 0, 0, 0)))   # the old spot
    doc = imported(env, HANDSHAKE, "old")
    assert any("arrow label" in v.message and "waveform line" in v.message for v in C.d014(vread.read(doc), doc))


def test_r3_arrow_back_in_time_is_a_warning(env):
    doc = imported(env, {"signal": [{"name": "a", "wave": "0..1", "node": "...x"}, {"name": "b", "wave": "01..", "node": ".y.."}],
                         "edge": ["x->y back"]}, "back")
    out = C.d013(vread.read(doc))
    assert len(out) == 1 and out[0].severity == "warn" and "back in time" in out[0].message


# ---- R7: a page that is ONE IP block (nested groups under one top-level group) gets its title as a header above the first lane
NESTED = {"signal": [["sync_top", ["master", {"name": "clk_m", "wave": "p......."}, {"name": "req", "wave": "0.1....."}],
                      ["slave", {"name": "clk_s", "wave": "p......."}, {"name": "ack", "wave": "0....1.."}]]]}


def test_r7_single_block_title_above_the_first_lane(env):
    doc = imported(env, NESTED, "blk")
    p = vread.read(doc).pages[0]
    title = next(s for s in p.shapes.values() if s.data.get("Role") == "WaveBlockTitle")
    lanes_top = max(s.bbox()[3] for s in p.shapes.values() if "Lane" in s.data)
    assert title.text == "sync_top" and lanes_top < title.pin[1] < lanes_top + build.BLOCK_TITLE_H
    assert not any(s.master == "WaveHeader" and s.data.get("Title") == "sync_top" for s in p.shapes.values())
    assert [v for v in C.d006(vread.read(doc))] == []


def test_r7_check_reports_a_block_title_beside_its_groups(env, monkeypatch):
    real = build.blocks
    monkeypatch.setattr(build, "page_ops", lambda doc, *a, **k: build.wave_ops(doc, *a, **{x: y for x, y in k.items() if x != "notes"}))
    doc = imported(env, NESTED, "old")
    monkeypatch.setattr(build, "blocks", real)
    assert any("has no header above its first lane" in v.message for v in C.d006(vread.read(doc)))


# ---- R8: the page is sized to its figure
def test_r8_page_sized_to_the_content(env):
    doc = imported(env, NESTED, "fit")
    assert C.d016(vread.read(doc)) == []
    big = Document("x", [Page(1, "P", 20, 20, {1: sh(1, "Text", 2, 2, 2, 1)}, [], {})])
    out = C.d016(big)
    assert len(out) == 1 and out[0].severity == "warn" and "size the page to the content" in out[0].message


# ---- D009: a span starting ON the reset's assertion (within float noise) is attributed to it, not to the release
def test_d009_span_starting_on_the_reset_fall():
    from tests.unit.fake_apply import FakeVisio
    from visiowork.wave.codec import parse_wavedrom
    from visiowork.wave.model import Span
    d = parse_wavedrom(json.dumps({"signal": [
        {"name": "rst_n", "runs": [[0, "1"], [37, "0"], [560, "1"]], "end": 2240},
        {"name": "rd_ptr", "runs": [[0, "=0"], [130, "=1"], [900, "=2"]], "end": 2240}], "visiowork": {"unit_ns": 0.1}}))
    for start in (37, 37.000001, 37.4):                    # (603.0 - 599.3) / 0.1 is not exactly 37
        d.spans = [Span(["rst_n", "rd_ptr"], start, 560, "reset", "#fcc", exact=True)]
        f = FakeVisio()
        f.apply(build.page_ops(d, 1, (1.0, 9.0), 0.003))
        assert C.d009(f.doc) == [], start
