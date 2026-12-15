"""Live-Visio waveform tests (list-based wave structure): the tool builds D + single-list lanes, edits and reads them back. Uses the committed
stencil/visiowork.vssx; own InvisibleApp only (the real-UI harness is tests/visio_ui, final gate only)."""
import json
import re

import pytest

from tests.visio.test_stencil import geo, ps, roles, shown, vdoc, visio_pids  # noqa: F401  (vdoc is a fixture)
from visiowork import com
from visiowork.ops import Ops
from visiowork.stencil import build as sbuild
from visiowork.wave import build, readback
from visiowork.wave import struct as st
from visiowork.wave.codec import emit_wavedrom, parse_wavedrom

pytestmark = pytest.mark.visio
UNIT = 0.5
VSSX = sbuild.local_vssx()


def draw(vdoc, src, origin=(1.0, 8.0)):
    """Build `src` (WaveJSON) into the document; returns (doc, model Page)."""
    doc = parse_wavedrom(src) if isinstance(src, str) else src
    com.apply(vdoc, build.wave_ops(doc, 1, origin, UNIT, stencil=VSSX))
    return doc, com.read(vdoc).pages[0]


def lanes_of(pg):
    """The live lanes of every diagram on the page, top first (read from D's live registry)."""
    return [ln for d in st.diagrams(pg) for ln in st.live_lanes(pg, d)]


def members(pg, lane):
    """The list members of a lane: [tail, pad, phase spacer, cells...]."""
    return [pg.shapes[m] for m in pg.list_blocks(lane.id)]


def left(s):
    return s.bbox()[0]          # lists / D are pinned at their top-left (LocPin 0, Height)


def right(s):
    return s.bbox()[2]


def test_wave_diagram_op_returns_d_with_the_two_built_lanes_and_tool_edits_keep_the_structure(vdoc):
    """The tool never drags: `wave_diagram` drops the master (D + clk + rst_n, fully built, ungrouped) and returns D."""
    o = Ops()
    d = o.add("wave_diagram", master=f"{VSSX}!WaveDiagram", page=1, x=4, y=7, data={"Unit": "0.5", "NameCol": "1.5"})
    ids = com.apply(vdoc, o)
    pg = com.read(vdoc).pages[0]
    dd = pg.shapes[ids[d]]
    assert st.is_diagram(dd) and dd.master is None and dd.data["Unit"] in ("0.5", "0.5000") and not any(s.master == "WaveDiagram" for s in pg.shapes.values())
    ls = st.live_lanes(pg, dd)
    assert [(st.lane_name(pg, l), len(st.lane_cells(pg, l))) for l in ls] == [("clk", 8), ("rst_n", 8)]
    assert [cell_value(c) for c in st.lane_cells(pg, ls[0])] == list("pppppppp")
    assert [cell_value(c) for c in st.lane_cells(pg, ls[1])] == list("00111111")
    for l in ls:                                           # ONE list per lane: [tail, pad, phase, 8 cells], no list in a list
        ms = members(pg, l)
        assert len(ms) == 11 and [st.is_cell(m) for m in ms] == [False] * 3 + [True] * 8 and pg.containers[l.id].kind == "list"
        assert ms[1].size[0] == pytest.approx(1.5) and ms[2].size[0] == pytest.approx(0) and all(m.size[0] == pytest.approx(UNIT) for m in ms[3:])
        for a, b in zip(ms, ms[1:]):
            assert right(a) == pytest.approx(left(b), abs=1e-3)
        assert set(l.data) >= {"Lane", "Period", "Phase", "Src", "Async", "Lead"} and not {"Unit", "NameCol"} & set(l.data)
        assert "Entry" not in ms[3].data and "Value" in ms[3].data and "Label" in ms[3].data
    assert not [s for s in pg.shapes.values() if s.id in pg.containers and s.id == dd.id]       # D is a plain shape


def cell_value(c):
    return c.user.get("Val") or c.data.get("Value", "")


def test_diagram_placement(vdoc):
    """The lanes' top-left is the origin (the lane stack is top-anchored, one lane tall pitch); guards DROP_DX / DROP_DY."""
    _, pg = draw(vdoc, "{signal:[{name:'a',wave:'01'},{name:'b',wave:'10'}]}", origin=(1.0, 8.0))
    a, b = lanes_of(pg)
    dg = st.diagrams(pg)[0]
    assert left(a) == pytest.approx(1.0, abs=0.01) and left(b) == pytest.approx(1.0, abs=0.01)
    assert a.pin[1] == pytest.approx(8.0, abs=0.01)
    assert dg.pin[1] == pytest.approx(8.0 + build.MARGIN, abs=0.01) and left(dg) == pytest.approx(1.0 - build.MARGIN, abs=0.01)
    assert a.pin[1] - b.pin[1] == pytest.approx(build.LANE_PITCH, abs=0.01)


ROUNDTRIP = [
    "{signal:[{name:'clk',wave:'p....'},{name:'d',wave:'0.1.0'},{name:'q',wave:'x=.=x',data:['A','B']}]}",
    "{signal:[{name:'a',wave:'01.|.0'},{name:'b',wave:'zxz1.'},{name:'c',wave:'1.0.1'}]}",
    "{signal:[{name:'a',wave:'0.1',period:2,phase:1,lead:'0',src:'tb.a',async:true},{name:'b',wave:'10'}]}",
    "{signal:[['G',{name:'a',wave:'01'},['H',{name:'b',wave:'10'}],{name:'c',wave:'x1'}],{name:'d',wave:'0.'}]}",
    "{signal:[{name:'a',wave:'01.0',node:'.a..'},{name:'b',wave:'0.10',node:'..b.'}],edge:['a~>b setup','a n'],"
    "visiowork:{unit_ns:4,spans:[{lanes:['a','b'],start:1,end:3,label:'rst',color:'#fc0'}]}}",
    "{signal:[{name:'a',wave:'1.',phase:1,lead:'x'},{name:'z',wave:'1p.nPN'}]}",
]


@pytest.mark.parametrize("src", ROUNDTRIP)
def test_live_roundtrip(vdoc, src):
    doc, pg = draw(vdoc, src)
    assert emit_wavedrom(readback.to_wavedoc(pg)) == emit_wavedrom(doc)


# ---------------------------------------------------------------- block appearance (own Value; edges derived live from the neighbour)
S, YL, YH, YM = 0.06, 0.08, 0.32, 0.2   # slope width, low / high / mid level of a 0.5 x 0.4 block
APPEARANCE = [      # a loose block has no previous cell: only its own level is drawn
    ("0", {"level_low"}), ("1", {"level_high"}), ("l", {"level_low"}), ("H", {"level_high"}),
    ("x", {"unknown"}), ("z", {"level_z"}), ("=", {"data"}), ("3", {"data"}),
    ("p", {"clock_p"}), ("n", {"clock_n"}), ("|", {"gap"}),
]


@pytest.fixture
def blockdoc(vdoc):
    """A document with one loose WaveBlock; returns a function (value) -> set of shown geometry roles."""
    o = Ops()
    r = o.add("drop", master=f"{VSSX}!WaveBlock", page=1, x=3, y=5)
    sid = com.apply(vdoc, o)[r]

    def shown(value):
        o = Ops()
        o.add("set_data", shape=sid, data={"Value": value})
        com.apply(vdoc, o)
        g = geo(vdoc, sid)
        rs = roles("WaveBlock")
        assert len(g["noshow"]) == len(rs)
        return {r for r, ns in zip(rs, g["noshow"]) if not ns} - {"hit"}
    shown.sid = sid
    return shown


def test_block_appearance_table(blockdoc):
    bad = {v: got for v, want in APPEARANCE if (got := blockdoc(v)) != want}
    assert not bad, bad


def geoxy_rows(vdoc, sid, idx):
    from tests.visio.test_stencil import geoxy
    return [r[:2] for r in geoxy(vdoc, sid, idx)]


def span_dx(s, dy=0.4):
    """A WaveSpan is 1-D from a cell's lt to another's rb: its width is the diagonal, its horizontal extent is what scales / moves."""
    return (s.size[0] ** 2 - dy ** 2) ** 0.5


_DRAWN: dict = {}


def lane_block_geo(vdoc, wave, k, role):
    """geometry rows of block k of a lane drawn from `wave` (every block sits in a live list, so its edge is derived);
    several calls on one document stack their diagrams one below the other."""
    n = _DRAWN[vdoc] = _DRAWN.get(vdoc, -1) + 1
    _, pg = draw(vdoc, "{signal:[{name:'a',wave:'%s'}]}" % wave, origin=(1.0, 9.0 - 1.2 * n))
    b = cell_blocks(pg, lanes_of(pg)[n])[k]
    return geoxy_rows(vdoc, b.id, roles("WaveBlock").index(role)), b


def test_block_geometry_coordinates(vdoc):
    rise, b = lane_block_geo(vdoc, "01", 1, "edge_rise")
    assert rise == [pytest.approx([0, YL]), pytest.approx([0, YH])]         # reference: vertical edge
    level = geoxy_rows(vdoc, b.id, roles("WaveBlock").index("level_high"))
    assert level == [pytest.approx([0, YH]), pytest.approx([0.5, YH])]      # starts on the edge


def test_block_geometry_data_and_clock(vdoc):
    top, b = lane_block_geo(vdoc, "x=", 1, "data")
    assert top[0] == pytest.approx([S, YH]) and top[1] == pytest.approx([0.5, YH])   # hexagon top after a cross
    clk, b = lane_block_geo(vdoc, "p", 0, "clock_p")
    assert clk == [pytest.approx(p) for p in ([0, YL], [0, YH], [0.25, YH], [0.25, YL], [0.5, YL])]


def test_block_actions_and_connection_points(vdoc, blockdoc):
    from tests.visio.test_stencil import cps
    assert geo(vdoc, blockdoc.sid)["actions"] == 9        # visiowork + 設為 0/1/x/z + 設為 data + 設 data… + 插入下一格 / 上一格
    assert sorted(cps(vdoc, blockdoc.sid)) == sorted(["l", "r", "lt", "lb", "rt", "rb"])
    c = cps(vdoc, blockdoc.sid)
    assert c["lt"][:2] == pytest.approx((0, 0.4)) and c["rb"][:2] == pytest.approx((0.5, 0))
    for row, want in (("V1", "1"), ("Vx", "x"), ("V0", "0"), ("Vz", "z")):
        ps("-Cmd", "trigger", "-Path", com.to_win(vdoc), "-ShapeId", str(blockdoc.sid), "-Row", row)
        assert com.read(vdoc).pages[0].shapes[blockdoc.sid].data["Value"] == want


# ---------------------------------------------------------------- list behaviour
def cell_blocks(pg, lane):
    return st.lane_cells(pg, lane)


def contiguous(ms):
    return all(right(a) == pytest.approx(left(b), abs=1e-3) for a, b in zip(ms, ms[1:]))


REFLOW = ("{signal:[{name:'a',wave:'01010101',node:'....a.b.'}],edge:['a~>b setup'],"
          "visiowork:{spans:[{lanes:['a'],start:4,end:7,label:'late',color:'#fc0'},"
          "{lanes:['a'],start:1,end:5,label:'wide',color:'#8cf'}]}}")


def test_insert_reflows_and_annotations_follow(vdoc):
    doc, pg = draw(vdoc, REFLOW)
    lane = lanes_of(pg)[0]
    before = cell_blocks(pg, lane)
    edge = next(s for s in pg.shapes.values() if s.master == "WaveEdge")
    late, wide = sorted((s for s in pg.shapes.values() if s.master == "WaveSpan"), key=lambda s: s.id)
    glue0 = sorted((c.connector_id, c.end, c.to_id, c.to_cp) for c in pg.connects)
    assert len(before) == 8 and edge.size[0] > 0
    # insert one cycle after the 3rd cell (column 3): the tool fires the 3rd block's own InsNext action
    com.apply(vdoc, build.insert_cycle(pg, 3))
    pg2 = com.read(vdoc).pages[0]
    lane2 = pg2.shapes[lane.id]
    after = cell_blocks(pg2, lane2)
    assert len(after) == 9 and contiguous(members(pg2, lane2))
    assert st.num(pg2.shapes[st.diagrams(pg2)[0].id].user["N1"]) == 9              # D's live registry follows
    assert [b.id for b in after[:3]] == [b.id for b in before[:3]]
    new = after[3]
    vals = [b.data["Value"] for b in before]
    assert [b.data["Value"] for b in after] == vals[:3] + [vals[2]] + vals[3:]          # the new cell copies its predecessor
    assert new.id not in {b.id for b in before} and st.is_cell(new) and new.size[0] == pytest.approx(UNIT)
    assert [b.id for b in after[4:]] == [b.id for b in before[3:]]
    for old in before[:3]:
        assert left(pg2.shapes[old.id]) == pytest.approx(left(old), abs=1e-3)
    for old in before[3:]:                      # every block from the old 4th cell on moves one cell right
        assert left(pg2.shapes[old.id]) == pytest.approx(left(old) + UNIT, abs=1e-3)
    # annotations glued to those blocks follow
    e2 = pg2.shapes[edge.id]
    assert e2.pin[0] == pytest.approx(edge.pin[0] + UNIT, abs=1e-3) and e2.size[0] == pytest.approx(edge.size[0], abs=1e-3)
    l2 = pg2.shapes[late.id]
    assert l2.pin[0] == pytest.approx(late.pin[0] + UNIT, abs=1e-3) and span_dx(l2) == pytest.approx(span_dx(late), abs=1e-3)
    w2 = pg2.shapes[wide.id]                    # spans the insertion point: grows by one cell (horizontal extent; 1-D width is the diagonal)
    assert span_dx(w2) == pytest.approx(span_dx(wide) + UNIT, abs=1e-3)
    assert w2.pin[0] - span_dx(w2) / 2 == pytest.approx(wide.pin[0] - span_dx(wide) / 2, abs=1e-3)
    glue1 = sorted((c.connector_id, c.end, c.to_id, c.to_cp) for c in pg2.connects)
    assert glue1 == glue0


def test_period_change_rescales_lane(vdoc):
    doc, pg = draw(vdoc, REFLOW)
    lane = lanes_of(pg)[0]
    before = members(pg, lane)
    edge = next(s for s in pg.shapes.values() if s.master == "WaveEdge")
    spans = sorted((s for s in pg.shapes.values() if s.master == "WaveSpan"), key=lambda s: s.id)
    glue0 = sorted((c.connector_id, c.end, c.to_id, c.to_cp) for c in pg.connects)
    com.apply(vdoc, build.set_period(pg, lane.id, 2))
    pg2 = com.read(vdoc).pages[0]
    lane2 = pg2.shapes[lane.id]
    after = members(pg2, lane2)
    assert [m.id for m in after] == [m.id for m in before]          # same members, same order
    assert after[1].size[0] == pytest.approx(1.5) and left(after[1]) == pytest.approx(left(before[1]), abs=1e-3)
    assert all(m.size[0] == pytest.approx(2 * UNIT) for m in after[3:])
    assert contiguous(after) and lane2.data["Period"] in ("2", "2.0")
    assert sorted((c.connector_id, c.end, c.to_id, c.to_cp) for c in pg2.connects) == glue0   # still glued
    for s0 in spans:                                                 # annotations scale with the lane (horizontal extent)
        assert span_dx(pg2.shapes[s0.id]) == pytest.approx(2 * span_dx(s0), abs=1e-3)
    back = readback.to_wavedoc(pg2)
    want = parse_wavedrom(REFLOW)
    want.lanes[0].period = 2
    want.spans = [type(s)(s.lanes, 2 * s.start, 2 * s.end, s.label, s.color) for s in want.spans]
    assert emit_wavedrom(back) == emit_wavedrom(want)
    # and back to 1
    com.apply(vdoc, build.set_period(pg2, lane.id, 1))
    pg3 = com.read(vdoc).pages[0]
    assert all(m.size[0] == pytest.approx(UNIT) for m in members(pg3, pg3.shapes[lane.id])[3:])
    assert emit_wavedrom(readback.to_wavedoc(pg3)) == emit_wavedrom(parse_wavedrom(REFLOW))


def test_phase_margin(vdoc):
    doc, pg = draw(vdoc, "{signal:[{name:'a',wave:'01',period:2},{name:'b',wave:'10'}]}")
    lane = lanes_of(pg)[0]
    before = members(pg, lane)
    com.apply(vdoc, build.set_phase(pg, lane.id, 1, lead="1"))
    pg2 = com.read(vdoc).pages[0]
    after = members(pg2, pg2.shapes[lane.id])
    assert [m.id for m in after] == [m.id for m in before]
    name, spacer, b0 = after[1], after[2], after[3]
    assert name.size[0] == pytest.approx(1.5) and left(name) == pytest.approx(left(before[1]), abs=1e-3)
    assert spacer.size[0] == pytest.approx(1 * UNIT)                # Phase (base units) x Unit, NOT x Period (Phase is in base units)
    assert left(b0) == pytest.approx(right(name) + 1 * UNIT, abs=1e-3)
    assert contiguous(after)
    # the margin draws the lead level (the value over [t_start, phase))
    g = geo(vdoc, spacer.id)
    rs = roles("WaveBlockPhase")
    assert {r for r, ns in zip(rs, g["noshow"]) if not ns} - {"hit"} == {"lead_high"}
    back = readback.to_wavedoc(pg2).lanes[0]
    assert (back.period, back.phase, back.lead) == (2, 1, "1")
    # the other lane is untouched
    other = members(pg2, lanes_of(pg2)[1])
    assert other[2].size[0] == pytest.approx(0)
    # phase back to 0 removes the margin
    com.apply(vdoc, build.set_phase(pg2, lane.id, 0))
    pg3 = com.read(vdoc).pages[0]
    assert members(pg3, pg3.shapes[lane.id])[2].size[0] == pytest.approx(0)
    assert readback.to_wavedoc(pg3).lanes[0].lead is None


def test_lead_to_first_cell_edge(vdoc, tmp_path):
    """A lane with Phase > 0 whose Lead level differs from the first cell's level draws the vertical edge at the boundary
    (period 6 / phase 3 / lead 0, first cell 1 -> rising edge); an equal level draws none; a falling edge for lead 1 -> cell 0."""
    src = ("{signal:[{name:'a',wave:'10',period:6,phase:3,lead:'0'},{name:'b',wave:'01',period:6,phase:3,lead:'1'},"
           "{name:'c',wave:'11',period:6,phase:3,lead:'1'},{name:'d',wave:'11',period:6,phase:3},{name:'e',wave:'11',period:6}]}")
    doc, pg = draw(vdoc, src)
    ls = lanes_of(pg)
    first = [st.lane_cells(pg, l)[0] for l in ls]
    got = [shown(vdoc, c.id, "WaveBlock") for c in first]
    assert "edge_rise" in got[0] and "level_high" in got[0] and not {"edge_fall", "edge_cross"} & got[0]
    assert "edge_fall" in got[1] and "level_low" in got[1] and "edge_rise" not in got[1]
    for k in (2, 3, 4):                                    # same level / no lead / no phase: no edge at the boundary
        assert not {"edge_rise", "edge_fall", "edge_cross", "edge_z"} & got[k], (k, got[k])
    # the second cell of lane a keeps its own edge (1 -> 0)
    assert "edge_fall" in shown(vdoc, st.lane_cells(pg, ls[0])[1].id, "WaveBlock")
    out = com.export_png(vdoc, 1, str(tmp_path / "lead.png"))
    assert open(out, "rb").read(4) == b"\x89PNG"
    import shutil, os
    keep = os.environ.get("VISIOWORK_KEEP_PNG_LEAD")
    if keep:
        shutil.copyfile(out, keep)


def test_export_png_of_a_full_diagram(vdoc, tmp_path):
    src = ("{signal:[{name:'clk',wave:'pPnN....'},{name:'rst_n',wave:'0.1.....',node:'..a.....'},"
           "['bus',{name:'data',wave:'x=.=.zx=',data:['A','B','C']},{name:'v',wave:'01|01|10'}],"
           "{name:'q',wave:'0.1.0.1.',phase:1,lead:'1',node:'.....b..'}],edge:['a~>b hold'],"
           "visiowork:{spans:[{lanes:['rst_n'],start:0,end:2,label:'reset',color:'#fc0'}]}}")
    draw(vdoc, src, origin=(0.5, 9.5))
    out = com.export_png(vdoc, 1, str(tmp_path / "wave.png"))
    assert open(out, "rb").read(4) == b"\x89PNG"
    import shutil, os
    keep = os.environ.get("VISIOWORK_KEEP_PNG")
    if keep:
        shutil.copyfile(out, keep)


def test_diagram_drop_on_a_page_that_is_not_the_last(vdoc):
    """Acceptance finding: after add_page the new page is the window's active one and a list master dropped on an earlier page came
    out empty; apply makes the target page active first."""
    o = Ops()
    o.add("add_page", name="later", width=10, height=8)
    o.add("add_page", name="last", width=10, height=8)
    com.apply(vdoc, o)
    assert "Active 1" in ps("-Cmd", "activepage", "-Path", com.to_win(vdoc))
    o = Ops()
    for pgno in (1, 2):
        o.add("wave_diagram", master=f"{VSSX}!WaveDiagram", page=pgno, x=5, y=5)
    com.apply(vdoc, o)
    assert "Active 1" in ps("-Cmd", "activepage", "-Path", com.to_win(vdoc))      # the user's window stays on its page
    doc = com.read(vdoc)
    for pg in doc.pages[:2]:
        assert [len(members(pg, l)) for l in lanes_of(pg)] == [11, 11], pg.name
    assert [p.name for p in com.read(vdoc, 2).pages] == ["later"]      # read(page) returns just that page


# ---------------------------------------------------------------- final-review fixes (I2 / I7)
def test_apply_targets_own_document_window_not_the_active_one(vdoc):
    """I2: two documents in one instance, the OTHER one has the focus: a wave import to vdoc's page 2 must land in vdoc."""
    import os
    import uuid
    other = os.path.join(com._tmpdir(), f"oth-{uuid.uuid4().hex[:8]}.vsdx")
    o = Ops()
    o.add("add_page", name="P2", width=20, height=10)
    com.apply(vdoc, o)
    try:
        name = ps("-Cmd", "second", "-Path", com.to_win(vdoc), "-Row", com.to_win(other)).splitlines()[-1].strip()
        assert ps("-Cmd", "activedoc", "-Path", com.to_win(vdoc)).strip() == name      # focus is on the other document
        doc = parse_wavedrom("{signal:[{name:'d',wave:'0.1.'}]}")
        com.apply(vdoc, build.wave_ops(doc, 2, (1.0, 8.0), UNIT, stencil=VSSX), 2)
        pg2 = com.read(vdoc).pages[1]
        lane = lanes_of(pg2)[0]
        assert len(members(pg2, lane)) >= 4 and st.live_lanes(pg2, st.diagrams(pg2)[0])
        assert not com.read(vdoc).pages[0].shapes.keys() - {1}                       # page 1 untouched (only the fixture rect)
        assert not com.read(other).pages[0].shapes                                    # the other document is untouched
        assert "Saved True" in ps("-Cmd", "info", "-Path", com.to_win(other))
        assert ps("-Cmd", "activedoc", "-Path", com.to_win(vdoc)).strip() == name      # focus restored
    finally:
        ps("-Cmd", "quit", "-Path", com.to_win(other), "-ProcId", "0")
        if os.path.exists(other):
            os.remove(other)


def test_audit_waveform_live_slots_in_sync_and_doc_unsaved(vdoc, capsys):
    """A freshly drawn diagram audits clean live (slots read back equal the blocks' User.Sig: no W009), and the audit never saves.
    (The old `--fix` repair of a wrong Entry is gone with Entry: no waveform rule is auto-fixable; the fix path itself has fake-COM unit tests.)"""
    from visiowork import __main__ as cli
    from visiowork import audit as audit_mod
    from visiowork.lint import runner
    draw(vdoc, "{signal:[{name:'d',wave:'0.1.0.'},{name:'q',wave:'x=.=x.',data:['A','B']}]}")
    rules = audit_mod.default_rules("waveform")
    pg = com.read(vdoc).pages[0]
    lane = lanes_of(pg)[1]
    assert [lane.user[f"Sl{i}"] for i in range(1, 7)] == ["x", "=A", "=A", "=B", "x", "x"]
    rep = runner.run(com.read(vdoc), rules, runner.LintCtx(kind="waveform"))
    assert not [v for v in rep.violations if v.rule in ("W008", "W009")], rep.violations
    import tempfile
    out = tempfile.mktemp(suffix=".yaml")
    cli.main(["audit", "--doc", vdoc, "--kind", "waveform", "--report", out])
    assert "Saved False" in ps("-Cmd", "info", "-Path", com.to_win(vdoc))


def test_insert_cycle_every_lane_keeps_columns_aligned(vdoc):
    _, pg = draw(vdoc, "{signal:[{name:'clk',wave:'p.....'},{name:'a',wave:'010101'},{name:'d',wave:'x=..=x',data:['A','B']}]}")
    before = [cell_blocks(pg, l) for l in lanes_of(pg)]
    com.apply(vdoc, build.insert_cycle(pg, 2))
    pg2 = com.read(vdoc).pages[0]
    ls = lanes_of(pg2)
    after = [cell_blocks(pg2, l) for l in ls]
    assert [len(x) for x in after] == [7, 7, 7]
    for k in range(7):                                   # every column lines up across the three lanes
        assert max(left(x[k]) for x in after) - min(left(x[k]) for x in after) == pytest.approx(0, abs=1e-3)
    back = readback.to_wavedoc(pg2)
    assert [json.loads(emit_wavedrom(back))["signal"][i]["wave"] for i in range(3)] == ["p......", "01.0101", "x=...=x"]
    com.apply(vdoc, build.insert_cycle(pg2, 0, ["a"]))          # one lane only: the columns of that lane shift, the lane gets longer
    assert [len(cell_blocks(com.read(vdoc).pages[0], l)) for l in lanes_of(com.read(vdoc).pages[0])] == [7, 8, 7]


def test_set_unit_in_place_keeps_every_cell_in_its_list(vdoc):
    """DeferRecalc: a plain Unit / NameCol edit ejects the cells; the tool's deferred edit does not."""
    _, pg = draw(vdoc, "{signal:[{name:'a',wave:'0101'},{name:'b',wave:'1100'}]}")
    dg = st.diagrams(pg)[0]
    n0 = [len(pg.containers[l.id].members) for l in lanes_of(pg)]
    com.apply(vdoc, build.set_unit(pg, dg.id, 0.3, 2.0))
    pg2 = com.read(vdoc).pages[0]
    assert [len(pg2.containers[l.id].members) for l in lanes_of(pg2)] == n0
    for l in lanes_of(pg2):
        ms = members(pg2, l)
        assert ms[1].size[0] == pytest.approx(2.0) and all(m.size[0] == pytest.approx(0.3) for m in ms[3:])
        assert contiguous(ms)
    a, b = (cell_blocks(pg2, l) for l in lanes_of(pg2))
    assert all(left(x) == pytest.approx(left(y), abs=1e-3) for x, y in zip(a, b))
    assert emit_wavedrom(readback.to_wavedoc(pg2)) == emit_wavedrom(parse_wavedrom("{signal:[{name:'a',wave:'0101'},{name:'b',wave:'1100'}]}"))


# ---------------------------------------------------------------- reference appearance
def cell(vdoc, sid, name) -> str:
    return ps("-Cmd", "cell", "-Path", com.to_win(vdoc), "-ShapeId", str(sid), "-Cell", name)


REF_SRC = ("{signal:[['master',{name:'clk',wave:'p.'},{name:'sig_a',wave:'01',color:'#1450be',weight:1.75}],"
          "['slave',{name:'pd',wave:'10',color:'#d26e00'}]],"
          "visiowork:{title:'T',note:'n1\\nn2',group_colors:{master:'#1450be',slave:'#14823c'}}}")


def num(s) -> float:
    return float(re.match(r"-?[\d.]+", s).group())


def rgb(s):
    return tuple(int(x) for x in re.findall(r"\d+", s)[:3])


def test_name_is_the_lane_text_right_aligned_and_lane_colored(vdoc):
    """the signal name is the lane's own text (no name cell with geometry); right-aligned, coloured like the lane."""
    _, pg = draw(vdoc, REF_SRC)
    for lane, want in zip(lanes_of(pg), [(0, 0, 0), (20, 80, 190), (210, 110, 0)]):
        assert lane.text in ("clk", "sig_a", "pd")
        assert num(cell(vdoc, lane.id, "Para.HorzAlign")) == 2
        assert num(cell(vdoc, lane.id, "RightMargin")) == pytest.approx(0.1, abs=0.01)
        assert rgb(cell(vdoc, lane.id, "Char.Color")) == want
        assert lane.style["LinePattern"] in ("0", "0.0")
        blocks = st.lane_cells(pg, lane)
        assert rgb(blocks[0].style["LineColor"]) == want
    sig_a = st.lane_cells(pg, lanes_of(pg)[1])[0]
    assert num(sig_a.style["LineWeight"]) == pytest.approx(1.75, abs=0.01) and sig_a.style["LineWeight"].endswith("pt")
    assert num(st.lane_cells(pg, lanes_of(pg)[0])[0].style["LineWeight"]) == pytest.approx(1.0, abs=0.01)


def test_phase_spacer_follows_lane_colour_and_weight(vdoc):
    """the lead stub of a coloured lane (phase > 0) is drawn in the lane colour / weight, not black."""
    _, pg = draw(vdoc, "{signal:[{name:'sig_a',wave:'01',color:'#1450be',weight:1.75,phase:1,lead:'0'},"
                       "{name:'k',wave:'01',phase:1,lead:'0'}],visiowork:{unit_ns:1}}")
    for lane, want, wt in zip(lanes_of(pg), [(20, 80, 190), (0, 0, 0)], [1.75, 1.0]):
        spacer = members(pg, lane)[2]
        assert not st.is_cell(spacer) and spacer.size[0] > 0
        assert rgb(spacer.style["LineColor"]) == want
        assert num(spacer.style["LineWeight"]) == pytest.approx(wt, abs=0.01)


def test_binary_edges_vertical(vdoc):
    for wave, role in (("01", "edge_rise"), ("10", "edge_fall")):
        (x0, y0), (x1, y1) = lane_block_geo(vdoc, wave, 1, role)[0]
        assert x0 == pytest.approx(x1) and y0 != pytest.approx(y1)
    level = lane_block_geo(vdoc, "01", 1, "level_high")[0]
    assert level[0][0] == pytest.approx(0)                      # the level starts on the edge
    (x0, _), (x1, _) = lane_block_geo(vdoc, "x=", 1, "data")[0][:2]      # CROSS hexagon keeps its slanted ends
    assert x0 == pytest.approx(S)
    (a, _), (b, _) = lane_block_geo(vdoc, "x1", 1, "edge_cross")[0][:2]
    assert b - a == pytest.approx(S)


def test_group_label_and_separator(vdoc):
    _, pg = draw(vdoc, REF_SRC)
    hs = sorted((s for s in pg.shapes.values() if s.master == "WaveHeader"), key=lambda s: -s.pin[1])
    assert [h.text for h in hs] == ["master", "slave"]
    assert [rgb(cell(vdoc, h.id, "Char.Color")) for h in hs] == [(20, 80, 190), (20, 130, 60)]
    sep = [geo(vdoc, h.id)["noshow"] for h in hs]
    assert sep[0] != sep[1]                                       # only the second group has the separator line
    lane = lanes_of(pg)[0]
    assert hs[0].pin[0] - hs[0].size[0] / 2 < left(lane)
    assert emit_wavedrom(readback.to_wavedoc(pg)) == emit_wavedrom(parse_wavedrom(REF_SRC))


def test_wave_title_and_note_box(vdoc):
    _, pg = draw(vdoc, REF_SRC)
    t = {s.data["Role"]: s for s in pg.shapes.values() if s.master == "Text"}
    assert t["WaveTitle"].text == "T" and t["WaveNote"].text == "n1\nn2"
    assert rgb(t["WaveNote"].style["FillForegnd"]) == (245, 248, 252) and rgb(t["WaveNote"].style["LineColor"]) == (120, 120, 120)
    assert t["WaveTitle"].pin[1] > max(l.pin[1] for l in lanes_of(pg)) > min(l.pin[1] for l in lanes_of(pg)) > t["WaveNote"].pin[1]   # lane pin = its top


def test_single_char_data_labels_stay_data(vdoc):
    """A data label shown through the field (User.FLab) is read back by SHAPETEXT: 0 / 1 / x / Z labels must not turn into levels."""
    doc, pg = draw(vdoc, "{signal:[{name:'d',wave:'=.=.=.=.',data:['0','1','x','Z']}]}")
    back = readback.to_wavedoc(com.read(vdoc).pages[0])
    assert [(c.value, c.label) for c in back.lanes[0].cells][::2] == [("=", "0"), ("=", "1"), ("=", "x"), ("=", "Z")]
    assert all(c.value == "=" for c in back.lanes[0].cells)


def test_add_lane_inserts_below_named_lane(vdoc):
    _, pg = draw(vdoc, "{signal:[{name:'a',wave:'0101'},{name:'b',wave:'1010'}]}")
    com.apply(vdoc, build.add_lane(pg, "a", "mid", cycles=4, value="1", stencil=VSSX))
    pg2 = com.read(vdoc).pages[0]
    back = readback.to_wavedoc(pg2)
    assert [l.name for l in back.lanes] == ["a", "mid", "b"]
    assert [c.value for c in back.lanes[1].cells] == list("1111")
    assert not [v for v in runner_lint(vdoc) if v.rule in ("W008", "W009")]


def runner_lint(vdoc):
    from visiowork import audit as audit_mod
    from visiowork.lint import runner
    return runner.run(com.read(vdoc), audit_mod.default_rules("waveform"), runner.LintCtx(kind="waveform")).violations


# ---------------------------------------------------------------- tool ops: lanes, soft delete + sweep, registry
def shape_count(vdoc) -> int:
    return len(com.read(vdoc).pages[0].shapes)


def test_delete_lane_soft_deletes_then_sweeps_everything_it_left(vdoc):
    """The lane's own delete is a soft delete (headless the dead lane's cells fall out as loose shapes): the tool deletes the lane AND those cells,
    D's registry gets the slot back and the next lane reuses it."""
    _, pg = draw(vdoc, "{signal:[{name:'a',wave:'0101'},{name:'b',wave:'1010'},{name:'c',wave:'x1x1'}]}")
    base = len(pg.shapes)
    d = st.diagrams(pg)[0]
    com.apply(vdoc, build.delete_lane(pg, "b"))
    pg2 = com.read(vdoc).pages[0]
    assert [st.lane_name(pg2, l) for l in lanes_of(pg2)] == ["a", "c"] and st.dead_lanes(pg2) == []
    assert len(pg2.shapes) == base - (1 + 3 + 4)                                   # the lane, its tail / pad / phase and its 4 cells: nothing loose is left
    assert not [s for s in pg2.shapes.values() if "Ord" in s.user and not st.is_lane(s) and not any(s.id in c.members for c in pg2.containers.values())]
    d2 = pg2.shapes[d.id]
    assert st.num(d2.user["NL"]) == 2 and st.num(d2.user["Free"]) == 2 and [r for r, _ in st.registry(d2)] == [1, 2]
    assert [st.num(l.user["Row"]) for l in lanes_of(pg2)] == [1, 2]
    assert emit_wavedrom(readback.to_wavedoc(pg2)) == emit_wavedrom(parse_wavedrom("{signal:[{name:'a',wave:'0101'},{name:'c',wave:'x1x1'}]}"))
    com.apply(vdoc, build.add_lane(pg2, "a", "n", cycles=4, value="1", stencil=VSSX))
    pg3 = com.read(vdoc).pages[0]
    assert [st.lane_name(pg3, l) for l in lanes_of(pg3)] == ["a", "n", "c"] and st.num(lanes_of(pg3)[1].user["Slot"]) == 2
    assert not [v for v in runner_lint(vdoc) if v.rule in ("W009", "W010")]


def test_w010_reports_a_lane_the_menu_deleted_until_the_tool_sweeps_it(vdoc):
    _, pg = draw(vdoc, "{signal:[{name:'a',wave:'0101'},{name:'b',wave:'1010'}]}")
    o = Ops()
    o.add("wave_lane_delete", lane=lanes_of(pg)[1].id)
    com.apply(vdoc, o)
    assert [v.rule for v in runner_lint(vdoc) if v.rule == "W010"] == ["W010"]
    com.apply(vdoc, build.sweep(com.read(vdoc).pages[0]))
    assert not [v for v in runner_lint(vdoc) if v.rule == "W010"]
    assert [st.lane_name(com.read(vdoc).pages[0], l) for l in lanes_of(com.read(vdoc).pages[0])] == ["a"]


def test_insert_cycle_lands_where_asked_even_in_the_lane_an_insert_signal_clicked(vdoc):
    """After `insert below` the clicked lane keeps a hole in its list orders (1,3,4..) and its next InsNext lands one cell too far: the
    tool renumbers the lane first."""
    _, pg = draw(vdoc, "{signal:[{name:'a',wave:'00111111'},{name:'b',wave:'10101010'},{name:'c',wave:'01010101'}]}")
    com.apply(vdoc, build.insert_cycle(pg, 2, ["a"]))
    back = readback.to_wavedoc(com.read(vdoc).pages[0])
    assert [c.value for c in back.lanes[0].cells] == list("000111111")           # the new cell copies cell 1 (a 0) and sits at column 2
    assert [c.value for c in back.lanes[1].cells] == list("10101010")


def test_import_grows_and_shrinks_lanes_from_the_dropped_8_cells(vdoc):
    _, pg = draw(vdoc, "{signal:[{name:'long',wave:'0101010101010101'},{name:'short',wave:'10'},{name:'one',wave:'x'}]}")
    assert [len(st.lane_cells(pg, l)) for l in lanes_of(pg)] == [16, 2, 1]
    assert [st.num(st.diagrams(pg)[0].user[f"N{k}"]) for k in (1, 2, 3)] == [16, 2, 1]
    assert not [v for v in runner_lint(vdoc) if v.rule == "W009"]                 # every slot agrees with its cell


def test_delete_last_cycle_keeps_the_lane_and_annotations_follow(vdoc):
    """Deleting the LAST cell is the one single-cell delete that keeps a lane in place headless (a middle delete ejects the lane: the real-UI
    Delete-key on a middle cell is on the real-UI gate list). The lane gets shorter, the glued edge / spans stay put."""
    doc, pg = draw(vdoc, REFLOW)
    lane = lanes_of(pg)[0]
    before = cell_blocks(pg, lane)
    edge = next(s for s in pg.shapes.values() if s.master == "WaveEdge")
    spans = sorted((s for s in pg.shapes.values() if s.master == "WaveSpan"), key=lambda s: s.id)
    o = Ops()
    o.add("delete", shape=before[-1].id)
    com.apply(vdoc, o)
    pg2 = com.read(vdoc).pages[0]
    assert [l.id for l in lanes_of(pg2)] == [lane.id]                                  # the lane is still live in its row
    after = cell_blocks(pg2, pg2.shapes[lane.id])
    assert len(after) == 7 and contiguous(members(pg2, pg2.shapes[lane.id])) and [b.id for b in after] == [b.id for b in before[:-1]]
    assert pg2.shapes[edge.id].pin[0] == pytest.approx(edge.pin[0], abs=1e-3)
    for s0 in spans:
        assert span_dx(pg2.shapes[s0.id]) == pytest.approx(span_dx(s0), abs=1e-3)
    back = readback.to_wavedoc(pg2)
    assert len(back.lanes[0].cells) == 7 and not [v for v in runner_lint(vdoc) if v.rule in ("W003", "W009", "W010")]


def test_sweep_of_one_diagram_leaves_another_diagram_alone(vdoc):
    _, pg = draw(vdoc, "{signal:[{name:'a',wave:'0101'},{name:'b',wave:'1010'}]}", origin=(1.0, 8.0))
    draw(vdoc, "{signal:[{name:'c',wave:'0011'},{name:'d',wave:'1100'},{name:'e',wave:'x1x1'}]}", origin=(1.0, 5.0))
    pg = com.read(vdoc).pages[0]
    d1, d2 = st.diagrams(pg)
    n_other = len([s for s in pg.shapes.values() if st.is_cell(s)])
    com.apply(vdoc, build.delete_lane(pg, "b", d1.id))
    pg2 = com.read(vdoc).pages[0]
    assert [st.lane_name(pg2, l) for l in lanes_of(pg2)] == ["a", "c", "d", "e"] and st.dead_lanes(pg2) == []
    assert len([s for s in pg2.shapes.values() if st.is_cell(s)]) == n_other - 4              # only b's 4 cells went
    assert emit_wavedrom(readback.to_wavedoc(pg2, d1.id)) == emit_wavedrom(parse_wavedrom("{signal:[{name:'a',wave:'0101'}]}"))
    assert emit_wavedrom(readback.to_wavedoc(pg2, d2.id)) == emit_wavedrom(parse_wavedrom(
        "{signal:[{name:'c',wave:'0011'},{name:'d',wave:'1100'},{name:'e',wave:'x1x1'}]}"))


def test_delete_last_cycle_in_the_lane_an_insert_signal_clicked_on(vdoc):
    """lane b was the clicked lane of the import's "insert below" (hole in its list orders): the tool renumbers it first, so the delete keeps it."""
    _, pg = draw(vdoc, "{signal:[{name:'a',wave:'0101'},{name:'b',wave:'1010'},{name:'c',wave:'0011'}]}")
    b = lanes_of(pg)[1]
    o = Ops()
    o.add("delete", shape=cell_blocks(pg, b)[-1].id)
    com.apply(vdoc, o)
    back = readback.to_wavedoc(com.read(vdoc).pages[0])
    assert [(l.name, len(l.cells)) for l in back.lanes] == [("a", 4), ("b", 3), ("c", 4)]
