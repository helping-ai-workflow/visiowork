import json

import jsonschema
import pathlib
import pytest

from tests.unit.fake_apply import FakeVisio
from visiowork.wave import build, readback
from visiowork.wave import struct as st
from visiowork.wave.codec import emit_wavedrom, parse_wavedrom
from visiowork.wave.model import Cell, Lane, WaveDoc

SCHEMA = json.loads((pathlib.Path(__file__).parents[2] / "schemas/ops.schema.json").read_text())


def wd(*lanes, **extra) -> WaveDoc:
    return parse_wavedrom(json.dumps({"signal": list(lanes), **extra}))


def built(doc: WaveDoc) -> FakeVisio:
    f = FakeVisio()
    f.apply(build.wave_ops(doc, 1, (1.0, 7.0), 0.5))
    return f


def lanes(f: FakeVisio):
    """The live lanes of the page's diagram, top first (read from D's registry, as the tool does)."""
    pg = f.doc.pages[0]
    return st.live_lanes(pg, st.diagrams(pg)[0])


def lane_blocks(f: FakeVisio, n: int = 0):
    """(lane, cells): the lane's cells, left to right (the tail / pad / phase spacer are not cells)."""
    pg = f.doc.pages[0]
    ln = lanes(f)[n]
    return ln, st.lane_cells(pg, ln)


def members(f: FakeVisio, n: int = 0):
    pg = f.doc.pages[0]
    return [pg.shapes[m] for m in pg.list_blocks(lanes(f)[n].id)]


def diagram(f: FakeVisio):
    return st.diagrams(f.doc.pages[0])[0]


def test_build_makes_one_diagram_of_single_list_lanes():
    f = built(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}, {"name": "c", "wave": "x="}))
    pg = f.doc.pages[0]
    d = diagram(f)
    ls = lanes(f)
    assert st.is_diagram(d) and d.master is None and d.data["Unit"] == "0.5" and d.data["NameCol"] == "1.5"
    assert [l.text for l in ls] == ["a", "b", "c"]                               # a lane's text is the signal name
    assert all(pg.containers[l.id].kind == "list" and st.is_lane(l) and l.master is None for l in ls)
    assert [[st.is_cell(m) for m in members(f, i)] for i in range(3)] == [[False, False, False, True, True]] * 3   # tail, pad, phase, cells
    assert [r for r, _ in st.registry(d)] == [1, 2, 3] and [i for _, i in st.registry(d)] == [l.id for l in ls]
    assert ls[0].pin[1] - ls[1].pin[1] == pytest.approx(build.LANE_PITCH)            # tight stack, top-anchored
    assert ls[0].pin[1] == pytest.approx(7.0)                    # a lane is pinned at its top-left: the lanes' top is the origin
    assert ls[0].pin[0] == pytest.approx(1.0, abs=1e-3)                                 # and their left edge
    assert not any(c.kind == "list" and c.id == d.id for c in pg.containers.values())    # D is a plain shape, not a list
    # set_cells: D's frame (0.6.9), right after the drop
    assert f.calls[:4] == ["wave_diagram", "set_cells", "wave_lane", "wave_lane_fill"] and "wave_lane_add" in f.calls


def test_build_two_or_fewer_lanes_reuses_the_dropped_lanes_and_sweeps_the_spare():
    f = built(wd({"name": "a", "wave": "01"}))
    assert [l.text for l in lanes(f)] == ["a"] and len(st.dead_lanes(f.doc.pages[0])) == 0
    assert "wave_lane_delete" in f.calls and "wave_sweep" in f.calls and "wave_lane_add" not in f.calls
    f = built(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}))
    assert "wave_lane_delete" not in f.calls and "wave_lane_add" not in f.calls


def test_build_one_block_per_cycle_with_explicit_values():
    # lead "0" at phase 1: the lane starts low; every block holds its own explicit value (no '.', no Entry)
    doc = wd({"name": "a", "wave": "1....", "phase": 1, "lead": "0"})
    lane, blocks = lane_blocks(built(doc))
    assert len(blocks) == 5
    assert [b.data["Value"] for b in blocks] == ["1"] * 5
    assert all("Entry" not in b.data for b in blocks)
    assert lane.text == "a" and lane.data["Lead"] == "0" and lane.data["Phase"] == "1"


def test_build_lane_with_more_or_fewer_cells_than_the_dropped_lanes():
    f = built(wd({"name": "a", "wave": "01" * 7}, {"name": "b", "wave": "1"}))
    _, blocks = lane_blocks(f, 0)
    assert [m.data["Value"] for m in blocks] == list("01" * 7)      # grown past the 8 cells of the dropped lane
    _, blocks = lane_blocks(f, 1)
    assert len(blocks) == 1                                          # shrunk from the right
    assert len(members(f, 1)) == 3 + 1


def test_build_no_leftover_default_members():
    for wave, n in (("01", 2), ("0" * 12, 12), ("0", 1)):
        f = built(wd({"name": "a", "wave": wave}, {"name": "b", "wave": "1"}, {"name": "c", "wave": wave}))
        for i in (0, 2):
            assert len(members(f, i)) == 3 + n and len(lane_blocks(f, i)[1]) == n


def test_build_label_on_every_cell_of_a_data_segment():
    doc = wd({"name": "d", "wave": "=..=.", "data": ["A", "B"]})
    _, b = lane_blocks(built(doc))
    assert [x.data["Value"] for x in b] == ["="] * 5
    assert [x.data["Label"] for x in b] == ["A", "A", "A", "B", "B"]


def test_build_data_digits_become_equals():
    _, b = lane_blocks(built(wd({"name": "d", "wave": "3.4", "data": ["A", "B"]})))
    assert [(x.data["Value"], x.data["Label"]) for x in b] == [("=", "A"), ("=", "A"), ("=", "B")]


def test_build_gap_and_nodes():
    _, b = lane_blocks(built(wd({"name": "a", "wave": "1|0", "node": "a.b"})))
    assert [x.data["Value"] for x in b] == ["1", "|", "0"]
    assert [x.data["Node"] for x in b] == ["a", "", "b"]


def test_build_lane_data():
    doc = wd(["G", {"name": "x", "wave": "01", "period": 2, "phase": 1, "lead": "1", "src": "tb.u.x", "async": True}],
             unit_ns=None)
    doc.unit_ns = 2.5
    f = built(doc)
    lane, _ = lane_blocks(f)
    d = lane.data
    assert (d["Lane"], d["Period"], d["Phase"], d["Src"], d["Async"], d["Lead"]) == ("x", "2", "1", "tb.u.x", "1", "1")
    assert "Unit" not in d and "NameCol" not in d                  # Unit / NameCol live on the diagram now
    assert json.loads(d["Group"]) == ["G"] and d["UnitNs"] == "2.5"
    assert diagram(f).data["Unit"] == "0.5"


def test_build_ops_validate_and_never_expose_cycles():
    ops = build.wave_ops(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}), 1, (0, 5), 0.5)
    jsonschema.validate(json.loads(ops.to_json()), SCHEMA)
    assert "Cycles" not in ops.to_json() and "Entry" not in ops.to_json()
    assert {o["kind"] for o in ops.ops} == {"wave_diagram", "set_cells", "wave_lane", "wave_lane_fill"}     # set_cells: D's frame


def test_edges_and_spans_glue_to_block_points():
    doc = parse_wavedrom(
        "{signal:[{name:'a',wave:'01.0',node:'.a..'},{name:'b',wave:'0.10',node:'..b.'}],edge:['a~>b setup','a n'],"
        "visiowork:{spans:[{lanes:['b'],start:1,end:3,label:'rst',color:'#fc0'}]}}")
    f = built(doc)
    pg = f.doc.pages[0]
    by_master = lambda m: [s for s in pg.shapes.values() if s.master == m]
    edges, spans = by_master("WaveEdge"), by_master("WaveSpan")
    assert len(edges) == 2 and len(spans) == 1
    e = edges[0]
    g = {c.end: (pg.shapes[c.to_id], c.to_cp) for c in pg.connects if c.connector_id == e.id}
    assert g["begin"][0].data["Node"] == "a" and g["end"][0].data["Node"] == "b"
    assert g["begin"][1] == "nd" and g["end"][1] == "nd"          # the mark time, mid-row (P6)
    assert e.data["Arrow"] == "~>" and e.data["Label"] == "setup"
    note = [c for c in pg.connects if c.connector_id == edges[1].id]
    assert sorted(c.end for c in note) == ["begin", "end"] and len({(c.to_id, c.to_cp) for c in note}) == 1   # a note: both ends on its node
    sp = {c.end: (pg.shapes[c.to_id], c.to_cp) for c in pg.connects if c.connector_id == spans[0].id}
    assert sp["begin"][1] == "lt" and sp["end"][1] == "rb"                  # 1-D: first cell's lt .. last cell's rb
    assert sp["begin"][0].data["Value"] == "0"  # cell 1 of lane b (start = 1): "0.10"[1]
    assert sp["end"][0].data["Value"] == "1"    # last covered cell (end = 3 exclusive) is 2: "0.10"[2]
    assert spans[0].user["R"] == "255" and spans[0].user["G"] == "204" and spans[0].user["B"] == "0"
    # no Rows props; Lanes records the covered lanes for `visiowork check` (D026), never read back by the build
    assert set(spans[0].data) - {"LabelRow"} == {"Label", "Color", "Lanes", "LabelKey"}   # LabelKey: its label shape's (0.6.8)


def test_span_over_two_lanes_glues_top_lane_begin_and_bottom_lane_end():
    doc = parse_wavedrom("{signal:[{name:'a',wave:'0101'},{name:'b',wave:'1010'},{name:'c',wave:'0000'}],"
                         "visiowork:{spans:[{lanes:['a','b'],start:1,end:3,label:'x',color:'red'}]}}")
    pg = built(doc).doc.pages[0]
    sp = next(s for s in pg.shapes.values() if s.master == "WaveSpan")
    g = {c.end: c for c in pg.connects if c.connector_id == sp.id}
    owner = {m: l for l in pg.shapes.values() if st.is_lane(l) for m in pg.list_blocks(l.id)}
    names = {l.id: l.text for l in pg.shapes.values() if st.is_lane(l)}
    assert names[owner[g["begin"].to_id].id] == "a" and names[owner[g["end"].to_id].id] == "b"
    assert readback.to_wavedoc(pg).spans[0].lanes == ["a", "b"]


@pytest.mark.parametrize("src", [
    "{signal:[{name:'clk',wave:'p....'},{name:'d',wave:'0.1.0'},{name:'q',wave:'x=.=x',data:['A','B']}]}",
    "{signal:[{name:'a',wave:'01.|.0'},{name:'b',wave:'zxz1.'},{name:'c',wave:'1.0.1'}]}",
    "{signal:[{name:'a',wave:'0.1',period:2,phase:1,lead:'0',src:'tb.a',async:true},{name:'b',wave:'10'}]}",
    "{signal:[['G',{name:'a',wave:'01'},['H',{name:'b',wave:'10'}],{name:'c',wave:'x1'}],{name:'d',wave:'0.'}]}",
    "{signal:[{name:'a',wave:'01.0',node:'.a..'},{name:'b',wave:'0.10',node:'..b.'}],edge:['a~>b setup','a n'],"
    "visiowork:{unit_ns:4,spans:[{lanes:['a','b'],start:1,end:3,label:'rst',color:'#fc0'}]}}",
    "{signal:[{name:'a',wave:'1.',phase:1,lead:'x'},{name:'z',wave:'1p.n'}]}",
])
def test_readback_roundtrip(src):
    doc = parse_wavedrom(src)
    f = built(doc)
    back = readback.to_wavedoc(f.doc.pages[0])
    assert emit_wavedrom(back) == emit_wavedrom(doc)


def test_readback_reads_the_effective_value_not_the_raw_prop():
    """typed text wins over Prop.Value: readback uses the block's User.Val / User.Lbl (here a hand-typed 'C' on a 0 block)."""
    f = built(wd({"name": "a", "wave": "0.1"}, {"name": "d", "wave": "x=."}))
    pg = f.doc.pages[0]
    _, ms = lane_blocks(f, 1)
    f.apply(_set_text(ms[1].id, "C"))                      # typed data label on the first '=' block
    f.apply(_set_text(ms[2].id, "C"))
    back = readback.to_wavedoc(pg)
    assert [(c.value, c.label) for c in back.lanes[1].cells] == [("x", None), ("=", "C"), ("=", "C")]
    _, la = lane_blocks(f, 0)
    f.apply(_set_text(la[1].id, "1"))                      # a typed level char
    assert [c.value for c in readback.to_wavedoc(pg).lanes[0].cells] == ["0", "1", "1"]
    assert json.loads(emit_wavedrom(readback.to_wavedoc(pg)))["signal"][1]["wave"] == "x=."


def _set_text(sid, text):
    from visiowork.ops import Ops
    o = Ops()
    o.add("set_text", shape=sid, text=text)
    return o


def test_sim_publishes_slots_and_signature():
    f = built(wd({"name": "d", "wave": "x=.0", "data": ["A"]}, {"name": "e", "wave": "0"}))
    lane, ms = lane_blocks(f)
    assert [b.user["Sig"] for b in ms] == ["x", "=A", "=A", "0"]
    assert [lane.user[f"Sl{i}"] for i in range(1, 5)] == ["x", "=A", "=A", "0"]


def test_set_period_and_phase_ops_are_deferred_edits():
    f = built(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}))
    pg = f.doc.pages[0]
    lane, _ = lane_blocks(f, 0)
    o = build.set_period(pg, lane.id, 2)
    assert [x["kind"] for x in o.ops] == ["set_data_deferred"] and o.ops[0]["data"] == {"Period": "2"}
    o2 = build.set_phase(pg, lane.id, 1, lead="0")
    assert o2.ops[0]["data"] == {"Phase": "1", "Lead": "0"}
    f.apply(o); f.apply(o2)
    back = readback.to_wavedoc(f.doc.pages[0]).lanes[0]
    assert (back.period, back.phase, back.lead) == (2, 1, "0")
    assert readback.to_wavedoc(f.doc.pages[0]).lanes[1].period == 1          # the other lane is untouched
    with pytest.raises(ValueError):
        build.set_period(pg, lane.id, 0)
    with pytest.raises(ValueError):
        build.set_phase(pg, lane.id, -1)
    with pytest.raises(ValueError):
        build.set_period(pg, 99999, 1)


def test_set_period_phase_per_diagram_and_layout_follows():
    f = built(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}))
    pg = f.doc.pages[0]
    d = diagram(f)
    f.apply(build.set_period(pg, None, 3, diagram_id=d.id))
    f.apply(build.set_phase(pg, None, 2, lead="1", diagram_id=d.id))
    back = readback.to_wavedoc(pg)
    assert [(l.period, l.phase, l.lead) for l in back.lanes] == [(3, 2, "1")] * 2
    _, cs = lane_blocks(f)
    ms = members(f)
    assert cs[0].size[0] == pytest.approx(1.5) and ms[2].size[0] == pytest.approx(2 * 0.5)     # Unit x Period / Phase x Unit


def test_set_unit_relayouts_every_lane():
    f = built(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}))
    pg = f.doc.pages[0]
    f.apply(build.set_unit(pg, unit_in=0.25, name_col=2.0))
    for n in (0, 1):
        ms = members(f, n)
        assert ms[1].size[0] == pytest.approx(2.0) and ms[3].size[0] == pytest.approx(0.25)     # pad = NameCol, cell = Unit x Period
    assert diagram(f).data["Unit"] == "0.25"
    with pytest.raises(ValueError):
        build.set_unit(pg, unit_in=0)
    with pytest.raises(ValueError):
        build.set_unit(pg)
    with pytest.raises(ValueError):
        build.set_unit(pg, diagram_id=12345, unit_in=1)


def test_insert_cycle_all_lanes_or_named():
    f = built(wd({"name": "a", "wave": "0110"}, {"name": "b", "wave": "x=.x", "data": ["A"]}, {"name": "c", "wave": "1010"}))
    pg = f.doc.pages[0]
    f.apply(build.insert_cycle(pg, 2))
    back = readback.to_wavedoc(pg)
    assert [len(l.cells) for l in back.lanes] == [5, 5, 5]
    # the new cell copies the previous one (col 2 copies col 1)
    assert [c.value for c in back.lanes[0].cells] == list("01110")
    assert [(c.value, c.label) for c in back.lanes[1].cells][1:4] == [("=", "A")] * 3
    assert [c.value for c in back.lanes[2].cells] == list("10010")
    assert json.loads(emit_wavedrom(back))["signal"][1]["wave"] == "x=..x"


def test_insert_cycle_selection_edges_and_errors():
    f = built(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}))
    pg = f.doc.pages[0]
    f.apply(build.insert_cycle(pg, 0, ["b"]))                         # col 0 copies the first cell
    f.apply(build.insert_cycle(pg, 2, ["a"]))                         # col == length appends a copy of the last cell
    back = readback.to_wavedoc(pg)
    assert [c.value for c in back.lanes[0].cells] == list("011")
    assert [c.value for c in back.lanes[1].cells] == list("110")
    with pytest.raises(ValueError, match="out of range"):
        build.insert_cycle(pg, 9)
    with pytest.raises(ValueError, match="no such lane"):
        build.insert_cycle(pg, 1, ["zz"])
    with pytest.raises(ValueError):
        build.insert_cycle(pg, -1)


def test_insert_cycle_refuses_mixed_periods_and_allows_one_period():
    f = built(wd({"name": "a", "wave": "0101"}, {"name": "b", "wave": "10", "period": 2}, {"name": "c", "wave": "01", "period": 2}))
    pg = f.doc.pages[0]
    with pytest.raises(ValueError, match="different Periods.*--lanes"):
        build.insert_cycle(pg, 1)
    with pytest.raises(ValueError, match="different Periods"):
        build.insert_cycle(pg, 1, ["a", "b"])
    f.apply(build.insert_cycle(pg, 1, ["b", "c"]))                      # one shared period: aligned
    back = readback.to_wavedoc(pg)
    assert [len(l.cells) for l in back.lanes] == [4, 3, 3]


def test_readback_follows_lane_order_and_groups():
    src = "{signal:[['G',{name:'a',wave:'01'},{name:'b',wave:'10'}],{name:'c',wave:'x1'}]}"
    f = built(parse_wavedrom(src))
    pg = f.doc.pages[0]
    back = readback.to_wavedoc(pg)
    assert [(l.name, l.group) for l in back.lanes] == [("a", ["G"]), ("b", ["G"]), ("c", [])]
    assert emit_wavedrom(back) == emit_wavedrom(parse_wavedrom(src))


# ---------------------------------------------------------------- reference appearance
REF_SRC = ("{signal:[['master',{name:'clk',wave:'p..'},{name:'sig_a',wave:'01.',color:'blue',weight:1.75}],"
      "['slave',{name:'stage_d',wave:'0.1',color:'#d26e00'},{name:'pend',wave:'x=.',data:['A'],color:'#c81e1e'}]],"
      "visiowork:{title:'P2 pend',note:'line1\\nline2',group_colors:{master:'blue',slave:'#14823c'}}}")


def test_lane_color_roundtrip():
    doc = parse_wavedrom(REF_SRC)
    assert [l.color for l in doc.lanes] == [None, "#1450be", "#d26e00", "#c81e1e"]
    assert doc.lanes[1].weight == 1.75 and doc.group_colors == {"master": "#1450be", "slave": "#14823c"}
    f = built(doc)
    pg = f.doc.pages[0]
    ls = lanes(f)
    assert [l.data["Color"] for l in ls] == ["", "#1450be", "#d26e00", "#c81e1e"]
    assert ls[1].data["Weight"] == "1.75" and ls[0].data["Weight"] == "1"
    assert emit_wavedrom(readback.to_wavedoc(pg)) == emit_wavedrom(doc)


def test_color_names_and_short_hex_are_normalized():
    d = parse_wavedrom("{signal:[{name:'a',wave:'0',color:'#F00'},{name:'b',wave:'0',color:'green'},{name:'c',wave:'0',color:'nope'}]}")
    assert [l.color for l in d.lanes] == ["#ff0000", "#14823c", None]


def test_group_label_and_separator():
    doc = parse_wavedrom(REF_SRC)
    pg = built(doc).doc.pages[0]
    hs = sorted((s for s in pg.shapes.values() if s.master == "WaveHeader"), key=lambda s: -s.pin[1])
    assert [(h.data["Title"], h.data["Rows"], h.data["Sep"], h.data["Color"]) for h in hs] == \
        [("master", "2", "0", "#1450be"), ("slave", "2", "1", "#14823c")]
    lane0 = lanes(built(doc))[0]
    left = lane0.pin[0]
    assert all(h.pin[0] - h.size[0] / 2 < left for h in hs)          # the label sits left of the name column
    assert hs[0].pin[1] - hs[1].pin[1] == pytest.approx(2 * build.LANE_PITCH)   # one header per group extent


def test_wave_title_and_note_box():
    doc = parse_wavedrom(REF_SRC)
    pg = built(doc).doc.pages[0]
    t = {s.data["Role"]: s for s in pg.shapes.values() if s.master == "Text"}
    assert set(t) == {"WaveTitle", "WaveNote"}
    assert t["WaveTitle"].text == "P2 pend" and t["WaveNote"].text == "line1\nline2"
    top = max(s.pin[1] for s in pg.shapes.values() if st.is_lane(s))
    bottom = min(s.pin[1] for s in pg.shapes.values() if st.is_lane(s))
    assert t["WaveTitle"].pin[1] > top and t["WaveNote"].pin[1] < bottom
    out = readback.to_wavedoc(pg)
    assert (out.title, out.note) == ("P2 pend", "line1\nline2")


def test_plain_doc_has_no_title_or_note_shapes():
    pg = built(wd({"name": "a", "wave": "01"})).doc.pages[0]
    assert not [s for s in pg.shapes.values() if s.master in ("Text", "WaveHeader")]


def test_theme_missing_names_expected_path(monkeypatch, tmp_path):
    import visiowork.stencil.build as sb
    from visiowork.wave import color
    monkeypatch.setattr(color, "_THEME", {})
    monkeypatch.setattr(sb, "SRC_DIR", tmp_path / "nope")
    monkeypatch.setattr(sb, "load_theme", lambda src_dir=None: sb.yaml.safe_load(open(tmp_path / "nope" / "_theme.yaml")))
    with pytest.raises(RuntimeError, match=r"nope.*_theme\.yaml.*PYTHONPATH"):
        color.theme()


def test_span_named_colors_come_from_theme():
    assert build.span_rgb("red") == (255, 225, 225)          # reference reset shading
    assert build.span_rgb("#fc0") == (255, 204, 0)
    assert build.span_rgb("nonsense") == (255, 235, 150)


def test_vcd_doc_survives_ops_sim_readback_point_by_point():
    """codec -> ops -> sim -> readback: every lane's (value, label) per cell, period, phase and lead are identical (VCD import equality)."""
    import pathlib
    from visiowork.wave import vcd
    fix = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "vcd" / "example_p1.vcd"
    names = ["tb.clk_a", "tb.clk_b"]
    tr = vcd.read_vcd(str(fix), names)
    doc = vcd.quantize(tr, max(t for v in tr.values() for t, _ in v), names, timescale_ns=vcd.vcd_timescale_ns(str(fix)))
    back = readback.to_wavedoc(built(doc).doc.pages[0])
    assert len(back.lanes) == len(doc.lanes) >= 2
    for a, b in zip(doc.lanes, back.lanes):
        assert (a.name, a.period, a.phase, a.lead) == (b.name, b.period, b.phase, b.lead)
        want = [(v, l or None) for v, l, _ in build.effective_cells(a.cells)]
        assert [(c.value, c.label) for c in b.cells] == want
    assert emit_wavedrom(back) == emit_wavedrom(doc)


def test_span_over_non_adjacent_lanes_is_rejected_and_adjacent_roundtrips():
    src = ("{signal:[{name:'a',wave:'0101'},{name:'b',wave:'1010'},{name:'c',wave:'0000'}],"
           "visiowork:{spans:[{lanes:%s,start:1,end:3,label:'x',color:'red'}]}}")
    with pytest.raises(ValueError, match="not adjacent"):
        build.wave_ops(parse_wavedrom(src % "['a','c']"), 1, (1, 7), 0.5)
    for lanes in ("['a','b']", "['b','c']", "['b']"):
        doc = parse_wavedrom(src % lanes)
        assert emit_wavedrom(readback.to_wavedoc(built(doc).doc.pages[0])) == emit_wavedrom(doc)


def test_cap_400_cells_refused_in_build_and_insert_cycle():
    build.wave_ops(wd({"name": "a", "wave": "0" * 400}), 1, (1, 7), 0.5)
    with pytest.raises(ValueError, match="401 cycles"):
        build.wave_ops(wd({"name": "a", "wave": "0" * 401}), 1, (1, 7), 0.5)
    f = built(wd({"name": "a", "wave": "01" * 200}))
    with pytest.raises(ValueError, match="cannot insert"):
        build.insert_cycle(f.doc.pages[0], 5)


def test_data_label_with_tilde_quote_or_too_long_is_refused():
    for bad in ("a~b", 'say "hi"', "x" * 79):
        doc = wd({"name": "d", "wave": "x=x", "data": [bad]})
        with pytest.raises(ValueError, match="data label"):
            build.wave_ops(doc, 1, (1.0, 7.0), 0.5)
    build.wave_ops(wd({"name": "d", "wave": "x=x", "data": ["x" * 78]}), 1, (1.0, 7.0), 0.5)     # the limit itself is fine


def test_add_lane_below_named_lane_with_cycles_and_value():
    f = built(wd({"name": "a", "wave": "0101"}, {"name": "b", "wave": "1010"}))
    pg = f.doc.pages[0]
    f.apply(build.add_lane(pg, "a", "new", cycles=4, value="1"))
    back = readback.to_wavedoc(f.doc.pages[0])
    assert [l.name for l in back.lanes] == ["a", "new", "b"]
    assert [c.value for c in back.lanes[1].cells] == list("1111")
    f.apply(build.add_lane(f.doc.pages[0], "top", "t0"))
    f.apply(build.add_lane(f.doc.pages[0], "b", "wide", cycles=12))
    back = readback.to_wavedoc(f.doc.pages[0])
    assert [l.name for l in back.lanes] == ["t0", "a", "new", "b", "wide"]
    assert [len(l.cells) for l in back.lanes] == [8, 4, 4, 4, 12]
    for bad in (dict(after="zz", name="n"), dict(after="a", name=" "), dict(after="a", name="n", cycles=0),
                dict(after="a", name="n", value="=")):
        with pytest.raises(ValueError):
            build.add_lane(f.doc.pages[0], **bad)


def test_insert_cycle_count():
    f = built(wd({"name": "a", "wave": "01"}))
    f.apply(build.insert_cycle(f.doc.pages[0], 1, count=3))
    assert [c.value for c in readback.to_wavedoc(f.doc.pages[0]).lanes[0].cells] == list("00001")
    with pytest.raises(ValueError):
        build.insert_cycle(f.doc.pages[0], 1, count=0)


# ---------------------------------------------------------------- registry, soft delete, sweep
def test_sim_publishes_the_live_registry_derived_from_the_lanes():
    f = built(wd({"name": "a", "wave": "0101"}, {"name": "b", "wave": "10"}, {"name": "c", "wave": "x1"}))
    d = diagram(f)
    assert (d.user["NL"], d.user["Free"], d.user["Max"]) == ("3", "4", "4")
    assert [(d.user[f"A{k}"], d.user[f"R{k}"], d.user[f"N{k}"]) for k in (1, 2, 3, 4)] == \
        [("1", "1", "4"), ("1", "2", "2"), ("1", "3", "2"), ("0", "0", "0")]
    assert [st.num(l.user["Row"]) for l in lanes(f)] == [1, 2, 3]


def test_delete_lane_soft_deletes_then_sweeps_and_frees_the_slot():
    f = built(wd({"name": "a", "wave": "0101"}, {"name": "b", "wave": "10"}, {"name": "c", "wave": "x1"}))
    pg = f.doc.pages[0]
    o = build.delete_lane(pg, "b")
    assert [x["kind"] for x in o.ops] == ["wave_lane_delete", "wave_sweep"]
    n_before = len(pg.shapes)
    f.apply(o)
    pg = f.doc.pages[0]
    assert [l.text for l in lanes(f)] == ["a", "c"] and st.dead_lanes(pg) == []
    assert len(pg.shapes) < n_before and diagram(f).user["NL"] == "2" and diagram(f).user["Free"] == "2"
    assert [st.num(l.user["Row"]) for l in lanes(f)] == [1, 2]
    assert emit_wavedrom(readback.to_wavedoc(pg)) == emit_wavedrom(wd({"name": "a", "wave": "0101"}, {"name": "c", "wave": "x1"}))
    # the freed slot is reused by the next lane (the first dead slot)
    f.apply(build.add_lane(pg, "a", "n", cycles=2))
    assert [l.text for l in lanes(f)] == ["a", "n", "c"] and st.num(lanes(f)[1].user["Slot"]) == 2


def test_delete_lane_refuses_the_last_lane_and_unknown_names():
    f = built(wd({"name": "a", "wave": "01"}))
    with pytest.raises(ValueError, match="only lane"):
        build.delete_lane(f.doc.pages[0], "a")
    f = built(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}))
    with pytest.raises(ValueError, match="no such lane"):
        build.delete_lane(f.doc.pages[0], "zz")


def test_sweep_removes_a_lane_left_soft_deleted_by_the_menu():
    """the right-click delete only marks the lane (Del = 1): the tool's sweep removes it and what it left behind."""
    f = built(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}, {"name": "c", "wave": "x1"}))
    pg = f.doc.pages[0]
    from visiowork.ops import Ops
    o = Ops()
    o.add("wave_lane_delete", lane=lanes(f)[1].id)
    f.apply(o)
    pg = f.doc.pages[0]
    assert [l.text for l in st.dead_lanes(pg)] == ["b"] and [l.text for l in lanes(f)] == ["a", "c"]
    f.apply(build.sweep(pg))
    assert st.dead_lanes(f.doc.pages[0]) == [] and [l.text for l in lanes(f)] == ["a", "c"]


def test_add_lane_takes_the_longest_length_and_name_signal_then_is_filled():
    f = built(wd({"name": "a", "wave": "0101"}, {"name": "b", "wave": "10"}))
    o = build.add_lane(f.doc.pages[0], "b", "n", cycles=3, value="z")
    assert [x["kind"] for x in o.ops] == ["wave_lane_add", "wave_lane_fill"] and o.ops[0]["where"] == "below"
    assert build.add_lane(f.doc.pages[0], "top", "t").ops[0]["where"] == "above"
    f.apply(o)
    back = readback.to_wavedoc(f.doc.pages[0])
    assert [l.name for l in back.lanes] == ["a", "b", "n"] and [c.value for c in back.lanes[2].cells] == list("zzz")


def test_add_lane_refuses_a_33rd_lane():
    f = built(wd(*[{"name": f"s{i}", "wave": "0"} for i in range(32)]))
    assert len(lanes(f)) == 32
    with pytest.raises(ValueError, match="32 lanes"):
        build.add_lane(f.doc.pages[0], "s0", "x")


def test_lint_w010_flags_a_leftover_dead_lane_and_sweep_clears_it():
    from visiowork import audit as audit_mod
    from visiowork.lint import runner
    f = built(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}))
    from visiowork.ops import Ops
    o = Ops()
    o.add("wave_lane_delete", lane=lanes(f)[1].id)
    f.apply(o)
    rules = audit_mod.default_rules("waveform")
    rep = runner.run(f.doc, rules, runner.LintCtx(kind="waveform"))
    assert [v.rule for v in rep.violations if v.rule == "W010"] == ["W010"] and rep.status == "PASS"
    f.apply(build.sweep(f.doc.pages[0]))
    assert not [v for v in runner.run(f.doc, rules, runner.LintCtx(kind="waveform")).violations if v.rule == "W010"]


def test_wave_ops_refuse_more_than_32_lanes_up_front():
    ok = wd(*[{"name": f"s{i}", "wave": "01"} for i in range(32)])
    build.wave_ops(ok, 1, (1, 7), 0.5)
    with pytest.raises(ValueError, match="33 lanes.*32"):
        build.wave_ops(wd(*[{"name": f"s{i}", "wave": "01"} for i in range(33)]), 1, (1, 7), 0.5)


def test_soft_delete_frees_the_slot_at_once_like_the_registry():
    from visiowork.ops import Ops
    f = built(wd({"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}, {"name": "c", "wave": "x1"}))
    d = diagram(f)
    o = Ops()
    o.add("wave_lane_delete", lane=lanes(f)[1].id)
    f.apply(o)
    d = diagram(f)
    assert d.user["A2"] == "0" and d.user["Free"] == "2" and len(st.dead_lanes(f.doc.pages[0])) == 1       # dead, not swept yet
    f.apply(build.add_lane(f.doc.pages[0], "a", "n", cycles=2))                                            # takes the freed slot 2
    assert st.num(lanes(f)[1].user["Slot"]) == 2 and [l.text for l in lanes(f)] == ["a", "n", "c"]


# ---- two diagrams on one page (v0.1.1 A3)
def _two_diagrams():
    a = wd({"name": "a", "wave": "0101"}, {"name": "b", "wave": "1.01"})
    b = wd({"name": "c", "wave": "01"}, {"name": "d", "wave": "10"})
    a.title, a.note, b.title, b.note = "T1", "N1", "T2", "N2"
    f = FakeVisio()
    f.apply(build.wave_ops(a, 1, (1.0, 10.0), 0.5))
    f.apply(build.wave_ops(b, 1, (1.0, 5.0), 0.5))
    return f, a, b, st.diagrams(f.doc.pages[0])


def test_readback_two_diagrams_needs_diagram():
    f, a, b, ds = _two_diagrams()
    pg = f.doc.pages[0]
    with pytest.raises(ValueError) as e:
        readback.to_wavedoc(pg)
    msg = str(e.value)
    assert "the page has 2 wave diagrams: name one with --diagram <id>" in msg and all(str(d.id) in msg for d in ds)
    first, second = readback.to_wavedoc(pg, ds[0].id), readback.to_wavedoc(pg, ds[1].id)
    assert [ln.name for ln in first.lanes] == ["a", "b"] and [ln.name for ln in second.lanes] == ["c", "d"]
    assert [c.value for c in first.lanes[0].cells] == ["0", "1", "0", "1"]
    assert (first.title, first.note) == ("T1", "N1") and (second.title, second.note) == ("T2", "N2")
    with pytest.raises(ValueError, match="not a wave diagram"):
        readback.to_wavedoc(pg, 99999)


def test_readback_two_diagrams_title_only_on_one():
    a = wd({"name": "a", "wave": "01"})
    a.title = "only"
    b = wd({"name": "c", "wave": "01"})
    f = FakeVisio()
    f.apply(build.wave_ops(a, 1, (1.0, 10.0), 0.5))
    f.apply(build.wave_ops(b, 1, (1.0, 5.0), 0.5))
    d1, d2 = st.diagrams(f.doc.pages[0])
    assert readback.to_wavedoc(f.doc.pages[0], d1.id).title == "only"
    assert not readback.to_wavedoc(f.doc.pages[0], d2.id).title


def test_readback_single_diagram_unchanged_with_or_without_id():
    doc = wd({"name": "a", "wave": "0101"})
    doc.title, doc.note = "T", "N"
    f = built(doc)
    pg = f.doc.pages[0]
    d = st.diagrams(pg)[0]
    assert readback.to_wavedoc(pg) == readback.to_wavedoc(pg, d.id)
    assert (readback.to_wavedoc(pg).title, readback.to_wavedoc(pg).note) == ("T", "N")
