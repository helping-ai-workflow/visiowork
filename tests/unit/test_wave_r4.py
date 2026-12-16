"""Round-4 review, waveform typesetting (four blind-reviewed comparison documents):
1 an arrow end at its exact mark time (lane `marks`), D020;  2 labels in a free spot, clear of lines, labels and arrows;
3 annotation / group-tag text readable at print scale, tags next to their lanes;  4 elbow routing for long arrows;  5 a time ruler."""
import copy
import json

import pytest

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork import preview as pv
from visiowork.vsdx import read as vread
from visiowork.wave import build, readback
from visiowork.wave.codec import emit_wavedrom, parse_wavedrom


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def imported(env, obj, name="w", check="warn", extra=(), unit_in="0.2"):
    src = env / f"{name}.json"
    src.write_text(json.dumps(obj))
    doc = str(env / f"{name}.vsdx")
    rc = cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--plain", "--check", check,
                   "--unit-in", unit_in, *extra])
    return doc, rc


# a comparison page like the reviewed ones: run lanes, two clock domains, a dense bus, a reset span, a narrow span with a long label,
# an arrow from the reset across five lanes, and a "no event" mark inside a long run (81 ns, the run starts at 74 ns)
DENSE = {"signal": [
    ["source",
     {"name": "clk_s", "wave": "p...........", "period": 10},
     {"name": "rst_n", "runs": [[0, "0"], [30, "1"]], "node": ".r"},
     {"name": "data_in", "runs": [[0, "=00"], [12, "=01"], [24, "=02"], [36, "=03"], [48, "=04"], [52, "=05"], [60, "=06"],
                                  [72, "=07"], [84, "=08"], [96, "=09"], [108, "=0a"]], "node": "....a"}],
    ["destination",
     {"name": "clk_d", "wave": "n.......", "period": 15},
     {"name": "sync1", "runs": [[0, "0"], [45, "1"]]},
     {"name": "sync2", "runs": [[0, "0"], [60, "1"]]},
     {"name": "busy", "runs": [[0, "0"], [33, "1"], [41, "0"], [64, "1"], [70, "0"]]},
     {"name": "q", "runs": [[0, "0"], [74, "1"]], "node": ".s", "marks": {"n": 81}}]],
    "edge": ["r~>s release", "a->n no event"],
    "visiowork": {"unit_ns": 1, "window_ns": [0, 120],
                  "spans": [{"lanes": ["rst_n"], "start": 0, "end": 30, "label": "reset asserted", "color": "red"},
                            {"lanes": ["data_in"], "start": 50, "end": 53, "label": "setup window violation", "color": "yellow"}]}}


def _page(doc):
    return vread.read(doc).pages[0]


def _edges(p):
    return {s.data.get("Label"): s for s in p.shapes.values() if s.master == "WaveEdge"}


def _x_of(p, t):
    """Page x of lane time t (base units): the lanes' time origin is the left edge of the first cell of a lane with phase 0."""
    d = next(s for s in p.shapes.values() if "Unit" in s.data and "NameCol" in s.data)
    unit = float(d.data["Unit"])
    lane = next(s for s in p.shapes.values() if s.data.get("Lane") == "clk_s")
    from visiowork.wave import struct as st
    first = st.lane_cells(p, lane)[0]
    return first.bbox()[0] + t * unit


# ---------------------------------------------------------------- 1: an arrow end at its exact mark time
def test_marks_parse_and_round_trip():
    d = parse_wavedrom(json.dumps(DENSE))
    q = d.lanes[-1]
    assert q.marks == {"n": 81}
    again = parse_wavedrom(emit_wavedrom(d))
    assert again.lanes[-1].marks == {"n": 81}


def test_a_mark_colliding_with_a_node_is_refused():
    bad = copy.deepcopy(DENSE)
    bad["signal"][1][-1]["marks"] = {"s": 81}
    with pytest.raises(ValueError, match="mark 's'"):
        parse_wavedrom(json.dumps(bad))


def test_arrow_end_is_drawn_at_its_mark_time(env):
    doc, rc = imported(env, DENSE)
    p = _page(doc)
    e = _edges(p)["no event"]
    assert e.verts, "the arrow to the mark is drawn"
    assert e.verts[-1][0] == pytest.approx(_x_of(p, 81), abs=0.01)        # not at the run's start (74)
    assert e.verts[0][0] == pytest.approx(_x_of(p, 48), abs=0.01)
    assert C.d018(vread.read(doc)) == [] and C.d020(vread.read(doc)) == []


def test_readback_keeps_the_mark(env):
    doc, _ = imported(env, DENSE)
    wd = readback.to_wavedoc(_page(doc))
    q = next(ln for ln in wd.lanes if ln.name == "q")
    assert q.marks == {"n": 81}
    assert any(e.src_node == "a" and e.dst_node == "n" for e in wd.edges)


def test_d020_fails_an_arrow_end_away_from_its_mark(env, monkeypatch):
    monkeypatch.setattr(build, "_mark_fraction", lambda lane, ci, t: 0.0)     # the old glue: the node cell's start
    doc, rc = imported(env, DENSE, "old", check="fail")
    msgs = [v.message for v in C.d020(vread.read(doc))]
    assert any("'no event'" in m and "81" in m for m in msgs), msgs
    assert rc == 1


# ---------------------------------------------------------------- 2: labels in a free spot
def _label_boxes(doc):
    sc = pv.scene(doc, 1)
    return [t for t in sc.items if t.get("k") == "text" and t.get("tag") in ("txt_span", "txt_edge") and "box" in t], sc


def test_labels_are_clear_of_lines_labels_and_arrows(env):
    doc, rc = imported(env, DENSE)
    d = vread.read(doc)
    assert C.d011(d, doc) == [] and C.d014(d, doc) == []
    labels, sc = _label_boxes(doc)
    assert len(labels) == 4
    arrows = [it["pts"] for it in sc.items if it.get("tag") == "edge"]
    for t in labels:
        for pts in arrows:
            assert not any(C._seg_hits(a, b, t["box"], 0.0) for a, b in zip(pts, pts[1:])), t["s"]
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            assert not C._hit(a["box"], b["box"], 0.0), (a["s"], b["s"])


def test_a_label_wider_than_its_span_goes_over_or_under_it(env):
    doc, _ = imported(env, DENSE)
    p = _page(doc)
    labels, sc = _label_boxes(doc)
    t = next(x for x in labels if x["s"] == "setup window violation")
    span = next(s for s in p.shapes.values() if s.master == "WaveSpan" and s.data.get("Label") == "setup window violation")
    x0, y0, x1, y1 = C._span_rect(span)
    bx = t["box"]
    # round 5: never beside it (sideways into unrelated time): centred over its time range, in the row just above / below it
    assert x0 - 1e-6 <= (bx[0] + bx[2]) / 2 <= x1 + 1e-6
    assert bx[1] >= y1 - 0.03 or bx[3] <= y0 + 0.03
    assert y0 - 0.45 <= bx[1] and bx[3] <= y1 + 0.45


def test_d014_reports_an_arrow_through_a_label(env, monkeypatch):
    monkeypatch.setattr(build, "_arrow_obstacles", lambda *a, **k: [])    # labels placed without knowing the other arrows
    obj = {"signal": [{"name": "a", "wave": "01........", "node": ".a"}, {"name": "b", "wave": "0........."},
                      {"name": "c", "wave": "0........."}, {"name": "d", "wave": "0.......1.", "node": "........d"}],
           "edge": ["a-|d cross"], "visiowork": {"spans": [{"lanes": ["b", "c"], "start": 7, "end": 9, "label": "S", "color": "red"}]}}
    doc, _ = imported(env, obj, "cross", unit_in="0.4")
    labels, sc = _label_boxes(doc)
    arrows = [it["pts"] for it in sc.items if it.get("tag") == "edge"]
    crossed = [t["s"] for t in labels if any(C._seg_hits(a, b, t["box"], 0.0) for pts in arrows for a, b in zip(pts, pts[1:]))]
    msgs = [v.message for v in C.d014(vread.read(doc), doc)]
    assert all(any(f"label {s!r}" in m and "crossed by an arrow" in m for m in msgs) for s in crossed), msgs


# ---------------------------------------------------------------- 3: readable text at print scale, tags next to their lanes
def test_annotation_and_group_text_is_at_least_8pt_at_print_scale(env):
    doc, _ = imported(env, DENSE)
    p = _page(doc)
    assert p.width > 20                                                   # a wide page, as reviewed (about 27 in)
    k = min(1.0, C.PRINT_WIDTH / p.width)
    sc = pv.scene(doc, 1)
    for t in sc.items:
        if t.get("k") == "text" and t.get("tag") in ("txt_span", "txt_edge", "group"):
            assert t["size"] * k >= 8.0 - 1e-6, (t["s"], t["size"], k)
    assert not [v for v in C.d014(vread.read(doc), doc) if "pt" in v.message]


def test_d014_warns_small_text_at_print_scale(env, monkeypatch):
    monkeypatch.setattr(build, "PRINT_WIDTH", 1e9)                        # the old sizes: 9 pt labels, 8 pt tags on a 27 in page
    doc, _ = imported(env, DENSE, "small")
    msgs = [v.message for v in C.d014(vread.read(doc), doc)]
    assert any("at print scale" in m and "release" in m for m in msgs), msgs
    assert any("group label 'source'" in m and "at print scale" in m for m in msgs), msgs


def test_group_tag_sits_next_to_its_lanes(env):
    doc, _ = imported(env, DENSE)
    sc = pv.scene(doc, 1)
    names = [t for t in sc.items if t.get("tag") == "lanename"]
    tags = [t for t in sc.items if t.get("tag") == "group"]
    assert {t["s"] for t in tags} == {"source", "destination"}
    for g in tags:
        own = [t for t in names if g["box"][1] - 0.5 <= t["y"] <= g["box"][3] + 0.5]
        left = min(t["x"] - len(t["s"]) * t["size"] / 72 * 0.55 for t in own)   # the longest lane name's left end (at its own size)
        fx0 = min(f["x0"] for f in sc.items if f.get("tag") == "frame")         # the diagram's frame (0.6.9)
        assert g["box"][2] <= left + 1e-6, (g["s"], g["box"], left)
        # right next to its names; a tag that would cross the frame sits just left of it instead
        assert left - g["box"][2] < 0.25 or abs(g["box"][2] - (fx0 - build.FRAME_CLEAR)) < 1e-3, (g["s"], g["box"], left, fx0)


# ---------------------------------------------------------------- 4: elbow routing
def _axis_parallel(pts):
    return all(abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6 for a, b in zip(pts, pts[1:]))


def test_a_long_arrow_is_an_elbow(env):
    doc, _ = imported(env, DENSE)
    e = _edges(_page(doc))["release"]
    assert len(e.verts) in (3, 4) and _axis_parallel(e.verts)            # round 5: or across in the gap between two lanes (|-|)
    assert e.data.get("Route") in ("-|", "|-", "|-|")
    sc = pv.scene(doc, 1)
    drawn = next(it for it in sc.items if it.get("tag") == "edge" and it.get("label") == "release")
    assert len(drawn["pts"]) == len(e.verts) and _axis_parallel(drawn["pts"])
    assert C.d010(vread.read(doc)) == []


def test_a_short_arrow_stays_straight_and_straight_route_is_kept(env):
    obj = copy.deepcopy(DENSE)
    doc, _ = imported(env, obj)
    assert len(_edges(_page(doc))["no event"].verts) == 2 or _axis_parallel(_edges(_page(doc))["no event"].verts)
    obj["visiowork"]["edge_route"] = "straight"
    doc, _ = imported(env, obj, "straight")
    assert len(_edges(_page(doc))["release"].verts) == 2


def test_wavedrom_orthogonal_shapes_are_drawn_orthogonal(env):
    obj = {"signal": [{"name": "a", "wave": "01..", "node": ".a"}, {"name": "b", "wave": "0.1.", "node": "..b"}],
           "edge": ["a|->b v-first"]}
    doc, _ = imported(env, obj, "vh", unit_in="0.4")
    e = _edges(_page(doc))["v-first"]
    assert len(e.verts) == 3 and abs(e.verts[0][0] - e.verts[1][0]) < 1e-6        # vertical first, then horizontal


# ---------------------------------------------------------------- 5: time ruler
def _ruler(p):
    return [s for s in p.shapes.values() if s.data.get("Role") == "WaveRulerTick"]


def test_run_lane_page_gets_a_ns_ruler(env):
    doc, _ = imported(env, DENSE)
    p = _page(doc)
    ticks = _ruler(p)
    axis = [s for s in p.shapes.values() if s.data.get("Role") == "WaveRuler"]
    assert ticks and len(axis) == 1 and axis[0].text == ""                # no placeholder text on the axis
    for s in ticks:
        ns = float(s.data["Ns"])
        assert s.text == f"{ns:g}"
        assert s.pin[0] == pytest.approx(_x_of(p, ns), abs=0.01)          # unit_ns 1, window from 0
    assert {float(s.data["Ns"]) for s in ticks} >= {0.0, 50.0, 100.0}


def test_ruler_is_off_for_grid_pages_unless_asked(env):
    obj = {"signal": [{"name": "a", "wave": "01.0"}, {"name": "b", "wave": "0.1."}], "visiowork": {"unit_ns": 2}}
    doc, _ = imported(env, obj, "grid")
    assert not _ruler(_page(doc))
    doc, _ = imported(env, obj, "grid_on", extra=("--ruler", "on"), unit_in="0.5")
    assert {float(s.data["Ns"]) for s in _ruler(_page(doc))} >= {0.0, 4.0}
    doc, _ = imported(env, DENSE, "dense_off", extra=("--ruler", "off"))
    assert not _ruler(_page(doc))
