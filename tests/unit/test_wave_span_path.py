"""Span lanes by group path: `spans[].lanes` entries may be "<group>/<lane>" (nested groups joined by "/"), resolved within that
group; a plain name keeps its meaning and is an error when several lanes carry it; readback writes the qualified form exactly when
the plain name would be ambiguous, so it round-trips."""
import pytest

from tests.unit.test_wave_build import built
from visiowork.wave import build, readback
from visiowork.wave import struct as st
from visiowork.wave.codec import emit_wavedrom, parse_wavedrom

TWO = ("{signal:[['pulse_a',{name:'clk',wave:'p...'},{name:'event_s',wave:'0100'},{name:'event_d',wave:'0010'}],"
       "['pulse_b',{name:'clk',wave:'p...'},{name:'event_s',wave:'0100'},{name:'event_d',wave:'0001'}]],"
       "visiowork:{spans:[{lanes:%s,start:1,end:3,label:'win',color:'#fc0'}]}}")


def covered(pg):
    """(group, lane name) of the first and last lane the page's one span is glued to."""
    sp = next(s for s in pg.shapes.values() if s.master == "WaveSpan")
    g = {c.end: c for c in pg.connects if c.connector_id == sp.id}
    owner = {m: l for l in pg.shapes.values() if st.is_lane(l) for m in pg.list_blocks(l.id)}
    back = readback.to_wavedoc(pg)
    rows = [l.id for l in st.live_lanes(pg, st.diagrams(pg)[0])]
    lane = lambda c: back.lanes[rows.index(owner[c.to_id].id)]
    return [(lane(g[e]).group[-1], lane(g[e]).name) for e in ("begin", "end")]


def test_span_over_the_second_groups_lanes_builds_and_covers_exactly_them():
    doc = parse_wavedrom(TWO % "['pulse_b/event_s','pulse_b/event_d']")
    pg = built(doc).doc.pages[0]
    assert covered(pg) == [("pulse_b", "event_s"), ("pulse_b", "event_d")]


def test_qualified_names_in_the_first_group_still_work():
    pg = built(parse_wavedrom(TWO % "['pulse_a/event_d']")).doc.pages[0]
    assert covered(pg) == [("pulse_a", "event_d"), ("pulse_a", "event_d")]


def test_ambiguous_plain_name_is_rejected_with_the_candidates():
    doc = parse_wavedrom(TWO % "['event_d']")
    with pytest.raises(ValueError) as e:
        build.wave_ops(doc, 1, (1.0, 7.0), 0.5)
    assert "event_d" in str(e.value) and "pulse_a/event_d" in str(e.value) and "pulse_b/event_d" in str(e.value)


def test_unique_plain_name_keeps_its_meaning():
    src = ("{signal:[['G',{name:'a',wave:'01'},{name:'b',wave:'10'}],['H',{name:'c',wave:'01'}]],"
           "visiowork:{spans:[{lanes:['b','H/c'],start:0,end:2,label:'x',color:'red'}]}}")
    pg = built(parse_wavedrom(src)).doc.pages[0]
    assert covered(pg) == [("G", "b"), ("H", "c")]
    assert readback.to_wavedoc(pg).spans[0].lanes == ["b", "c"]        # unique: plain names on readback


def test_nested_group_path():
    src = ("{signal:[['top',['A',{name:'x',wave:'01'}],['B',{name:'x',wave:'10'}]]],"
           "visiowork:{spans:[{lanes:['top/B/x'],start:0,end:2,label:'s',color:'red'}]}}")
    pg = built(parse_wavedrom(src)).doc.pages[0]
    assert covered(pg) == [("B", "x"), ("B", "x")]
    assert readback.to_wavedoc(pg).spans[0].lanes == ["top/B/x"]


def test_non_adjacent_check_uses_the_resolved_lanes():
    doc = parse_wavedrom(TWO % "['pulse_a/event_d','pulse_b/event_d']")
    with pytest.raises(ValueError, match="not adjacent"):
        build.wave_ops(doc, 1, (1.0, 7.0), 0.5)


def test_readback_round_trips_with_repeated_lane_names():
    doc = parse_wavedrom(TWO % "['pulse_b/event_s','pulse_b/event_d']")
    back = readback.to_wavedoc(built(doc).doc.pages[0])
    assert back.spans[0].lanes == ["pulse_b/event_s", "pulse_b/event_d"]
    assert emit_wavedrom(back) == emit_wavedrom(doc)
    again = readback.to_wavedoc(built(parse_wavedrom(emit_wavedrom(back))).doc.pages[0])
    assert emit_wavedrom(again) == emit_wavedrom(doc)
