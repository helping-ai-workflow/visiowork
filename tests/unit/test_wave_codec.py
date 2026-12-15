import json

import pytest

from visiowork.wave.codec import emit_wavedrom, parse_wavedrom
from visiowork.wave.model import Cell, Edge, Lane, Span, WaveDoc


def sig(wave, **kw):
    return parse_wavedrom(json.dumps({"signal": [dict(name="a", wave=wave, **kw)]})).lanes[0]


@pytest.mark.parametrize("w", ["0...", "0.0.", "0000"])
def test_repeaters_are_cycles(w):
    assert len(sig(w).cells) == 4


def test_gap_counts():
    l = sig("0|0")
    assert len(l.cells) == 3 and l.cells[1].value == "|"
    assert len(sig("0||0").cells) == 4


def test_dot_expands_to_previous_value():
    assert [c.value for c in sig("01.x.").cells] == ["0", "1", "1", "x", "x"]
    assert [c.value for c in sig("1|.").cells] == ["1", "|", "1"]
    assert all("." != c.value for c in sig("p...").cells)


def test_data_labels_attach_to_run_start():
    l = sig("=..=", data=["A", "B"])
    assert [c.label for c in l.cells] == ["A", "A", "A", "B"]        # a repeater carries its segment's label (every block holds its own)
    assert [c.label for c in sig("=.", data="X Y").cells] == ["X", "X"]


def test_period_phase_roundtrip():
    doc = parse_wavedrom('{signal:[{name:"a",wave:"01",period:2,phase:1}]}')
    l = doc.lanes[0]
    assert (l.period, l.phase) == (2, 1)
    assert parse_wavedrom(emit_wavedrom(doc)) == doc
    assert "period" not in emit_wavedrom(parse_wavedrom('{signal:[{name:"a",wave:"01"}]}'))


def test_groups_flatten_depth_first():
    doc = parse_wavedrom(
        "{signal:[{name:'a',wave:'0'},['G',{name:'b',wave:'1'},['H',{name:'c',wave:'x'}],"
        "{name:'d',wave:'0'}],{name:'e',wave:'1'}]}")
    assert [(l.name, l.group) for l in doc.lanes] == [
        ("a", []), ("b", ["G"]), ("c", ["G", "H"]), ("d", ["G"]), ("e", [])]
    assert parse_wavedrom(emit_wavedrom(doc)) == doc
    assert json.loads(emit_wavedrom(doc))["signal"][1][0] == "G"


def test_edges_roundtrip():
    text = ("{signal:[{name:'a',wave:'01.0',node:'.a..'},{name:'b',wave:'0.10',node:'..b.'}],"
            "edge:['a~>b setup','a b note'],}")
    doc = parse_wavedrom(text)
    assert doc.lanes[0].cells[1].node == "a"
    assert doc.lanes[1].cells[2].node == "b"
    assert doc.edges[0] == Edge("a", "b", "setup", "~>")
    assert parse_wavedrom(emit_wavedrom(doc)) == doc
    assert json.loads(emit_wavedrom(doc))["edge"][0] == "a~>b setup"


def test_emit_compresses_runs():
    doc = WaveDoc(lanes=[Lane("a", cells=[Cell("0"), Cell("0"), Cell("0", cont=True), Cell("1")])])
    assert json.loads(emit_wavedrom(doc))["signal"][0]["wave"] == "0..1"
    doc = WaveDoc(lanes=[Lane("a", cells=[Cell("=", "A"), Cell("=", "A"), Cell("=", "A", cont=True), Cell("=", "B")])])
    out = json.loads(emit_wavedrom(doc))["signal"][0]
    assert out["wave"] == "=..=" and out["data"] == ["A", "B"]


def test_roundtrip_full_doc_with_extras():
    doc = WaveDoc(
        lanes=[Lane("clk", cells=[Cell("p")] + [Cell("p", cont=True)] * 3, async_=True),
               Lane("d", 2, 1, [Cell("="), Cell("|"), Cell("=", "X"), Cell("z")], ["G"])],
        edges=[Edge("a", "b", "t", "->")], unit_ns=10.0,
        spans=[Span(["clk", "d"], 1, 3, "win", "#ff0000")])
    assert parse_wavedrom(emit_wavedrom(doc)) == doc


def test_relaxed_json_and_spacer_lane():
    doc = parse_wavedrom("// c\n{signal:[{}, {name:'x', wave:\"01\",},], /* k */ }")
    assert doc.lanes[0].cells == [] and doc.lanes[1].name == "x"
    assert parse_wavedrom(emit_wavedrom(doc)) == doc


def test_bad_input_raises():
    with pytest.raises(ValueError):
        parse_wavedrom("{signal:[")


def test_src_roundtrip():
    doc = WaveDoc(lanes=[Lane("a", cells=[Cell("0"), Cell("1")], src="top.x"), Lane("b")])
    assert json.loads(emit_wavedrom(doc))["signal"][0]["src"] == "top.x"
    assert parse_wavedrom(emit_wavedrom(doc)) == doc


@pytest.mark.parametrize("w,want", [("==", "=."), ("=.", "=."), ("00", "0."), ("0.", "0."), ("1|.", "1|."), ("=|=.", "=|.."),
                                    ("x.x", "x.."), ("0110", "01.0"), ("01.0", "01.0")])
def test_cont_roundtrip_exact(w, want):
    """emit compresses consecutive equal cells (value and label) to '.'; the compressed text parses back to the same cells."""
    doc = parse_wavedrom(json.dumps({"signal": [{"name": "a", "wave": w}]}))
    assert json.loads(emit_wavedrom(doc))["signal"][0]["wave"] == want
    assert parse_wavedrom(emit_wavedrom(doc)) == doc


def test_equal_data_cells_compress_only_with_equal_labels():
    out = json.loads(emit_wavedrom(WaveDoc(lanes=[Lane("a", cells=[Cell("=", "A"), Cell("=", "A"), Cell("=", "B"), Cell("=", "B"), Cell("=")])])))
    assert out["signal"][0]["wave"] == "=.=.=" and out["signal"][0]["data"] == ["A", "B"]


def test_adjacent_data_cells_stay_separate_boxes():
    l = sig("==", data=["A", "B"])
    assert [c.cont for c in l.cells] == [False, False]
    out = json.loads(emit_wavedrom(WaveDoc(lanes=[l])))["signal"][0]
    assert out["wave"] == "==" and out["data"] == ["A", "B"]


def test_leading_dot_is_x():
    l = sig("..0")
    assert [c.value for c in l.cells] == ["x", "x", "0"]
    assert [c.cont for c in l.cells] == [False, False, False]  # each leading dot is a literal x


@pytest.mark.parametrize("bad", ['"a"', "1.5", "true"])
def test_bad_span_bounds_raise(bad):
    text = '{signal:[], visiowork:{spans:[{lanes:[],start:%s,end:2}]}}' % bad
    with pytest.raises(ValueError, match="start"):
        parse_wavedrom(text)


def test_lead_roundtrip():
    doc = WaveDoc(lanes=[Lane(name="a", period=5, phase=2, lead="1",
                              cells=[Cell("0"), Cell("1")]),
                         Lane(name="b", cells=[Cell("0")])])
    back = parse_wavedrom(emit_wavedrom(doc))
    assert back.lanes[0].lead == "1" and back.lanes[1].lead is None
    assert '"lead"' not in emit_wavedrom(WaveDoc(lanes=[Lane(name="b", cells=[Cell("0")])]))
