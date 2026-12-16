"""Round-5 review, waveform typesetting (a blind review of a 16-page document built with v0.5.0: run lanes, marks, edges, spans,
~27 in pages with two IP blocks each):
1 a span / arrow label stays attached to its span / arrow (D021);  2 every exact-time page gets its ruler (D022);
3 an elbow arrow does not run along a trace, and is drawn in a colour no lane uses (D023);  4 a span is drawn behind the traces (D024);
5 two annotations in one row are placed apart."""
import copy
import json
import re
import zipfile

import pytest

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork import preview as pv
from visiowork.model import span_label_shape
from visiowork.vsdx import read as vread
from visiowork.wave import build


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def imported(env, obj, name="w", check="warn", extra=(), unit_in="0.06"):
    src = env / f"{name}.json"
    src.write_text(json.dumps(obj))
    doc = str(env / f"{name}.vsdx")
    rc = cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--plain", "--check", check,
                   "--unit-in", unit_in, *extra])
    return doc, rc


def _block(tag, nodes, ev, sq, po, mark):
    r, a, b, m = nodes
    return [tag,
            ["master", {"name": "clk_s", "wave": "p" + "." * 40, "period": 10},
             {"name": "rst_s_n", "runs": [[0, "0"], [38, "1"]], "node": "." + r},
             {"name": "event_d", "runs": ev, "node": ".." + a, "color": "red"}],
            ["slave", {"name": "clk_d", "wave": "n" + "." * 27, "period": 15},
             {"name": "sync_q", "runs": sq, "node": "..." + b},
             {"name": "pulse_o", "runs": po, "marks": {m: mark}}]]


EV = [[0, "0"], [33, "1"], [61, "0"], [69, "1"], [131, "0"], [292, "1"], [378, "0"]]
SQ = [[0, "0"], [231, "1"], [242, "0"], [253, "1"], [391, "0"]]
PO = [[0, "0"], [15, "1"], [49, "0"], [109, "1"], [195, "0"], [200, "1"], [222, "0"], [250, "1"], [334, "0"]]
# a reviewed page, as built: two IP blocks, run lanes, a reset span with a long label, 2 ns spans with long labels, a span whose label
# does not fit, arrows across blocks' rows (elbows), a "no event" mark inside a long run; 400 ns at 0.06 in/ns: a ~27 in page
PAGE = {"signal": [_block("IP_A", "rabm", EV, SQ, PO, 320), _block("IP_B", "wxyz", EV[:4] + [[88, "0"]], SQ, PO, 320)],
        "edge": ["r~>b release", "a->m no event (allowed: late)", "w~>y release", "x->z no event"],
        "visiowork": {"unit_ns": 1, "window_ns": [0, 400], "spans": [
            {"lanes": ["IP_A/master/rst_s_n"], "start": 0, "end": 38, "label": "rst_s_n = 0: source side in reset", "color": "#ff9999",
             "exact": True},
            {"lanes": ["IP_A/master/event_d"], "start": 43, "end": 45, "label": "lost (allowed: glitch)", "color": "#ffcc99"},
            {"lanes": ["IP_A/slave/sync_q"], "start": 58, "end": 78, "label": "high from an earlier event", "color": "#ccccff"},
            {"lanes": ["IP_B/master/event_d"], "start": 10, "end": 12, "label": "phantom (no source edge)", "color": "#ff9999"}]}}


def _scene(doc):
    return pv.scene(doc, 1)


def _labels(sc, tag):
    return [t for t in sc.items if t.get("k") == "text" and t.get("tag") == tag and "box" in t]


def _span_rects(doc):
    p = vread.read(doc).pages[0]
    return {s.id: C._span_rect(s) for s in p.shapes.values() if s.master == "WaveSpan"}


# ---------------------------------------------------------------- 1: a label stays attached to its span / arrow
def test_span_labels_stay_over_their_own_span(env):
    doc, _ = imported(env, PAGE)
    sc = _scene(doc)
    rects = _span_rects(doc)
    labels = _labels(sc, "txt_span")
    assert len(labels) == 4
    p = vread.read(doc).pages[0]
    for t in labels:
        r = rects[t["sid"]]
        bx = t["box"]
        if p.shapes[t["sid"]].data.get("Leader") in ("1", "1.0"):
            continue                                                      # round 6: no room in its rows, joined by a leader
        at = p.shapes[t["sid"]].data.get("LabelAt")
        if at in ("above", "below"):                                      # round 7: centred right above / below its rows
            # centred on the span, or pushed right only as far as the lane-name column needs: its centre over the span's time
            assert r[0] <= (bx[0] + bx[2]) / 2 <= r[2], (t["s"], bx, r)
            assert (r[3] - 0.01 <= bx[1] <= r[3] + 0.15) if at == "above" else (r[1] - 0.15 <= bx[3] <= r[1] + 0.01), (t["s"], bx, r)
            continue
        # round 6: in the span's own rows; round 7: over the span's time range (never moved sideways)
        assert bx[0] >= r[0] - 0.15 - 1e-6 and bx[2] <= r[2] + 0.15 + 1e-6, (t["s"], bx, r)
        assert bx[1] >= r[1] - 0.01 and bx[3] <= r[3] + 0.01, (t["s"], bx, r)
    assert C.d021(vread.read(doc), doc) == []


def test_a_label_that_fits_inside_its_span_shrinks_or_wraps_before_leaving_it(env):
    obj = {"signal": [{"name": "a", "wave": "0" * 20}, {"name": "b", "wave": "0" * 20}],
           "visiowork": {"spans": [{"lanes": ["a"], "start": 2, "end": 6, "label": "source side in reset", "color": "red"}]}}
    doc, _ = imported(env, obj, "wrap", unit_in="0.25")                 # the span is 1 in wide: 9 pt one line is too wide
    sc = _scene(doc)
    t = _labels(sc, "txt_span")[0]
    r = next(iter(_span_rects(doc).values()))
    # round 6: one size per page (no shrinking it alone), no room for two lines in one lane; round 7: never moved sideways in time,
    # so centred right below the span's row (lane a is the first lane: nothing above it)
    s = next(x for x in vread.read(doc).pages[0].shapes.values() if x.master == "WaveSpan")
    assert s.data.get("LabelAt") == "below", s.data
    assert abs((t["box"][0] + t["box"][2]) / 2 - (r[0] + r[2]) / 2) < 0.05, (t["box"], r)
    assert r[1] - 0.15 <= t["box"][3] <= r[1] + 0.01, (t["box"], r)
    assert t["size"] >= 8.0 - 1e-6
    assert C.d014(vread.read(doc), doc) == [] and C.d021(vread.read(doc), doc) == []


def _tamper(doc, sid, cell, value):
    """Rewrite one stored cell of shape sid as a constant (what a hand edit or an older build leaves)."""
    with zipfile.ZipFile(doc) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    x = parts["visio/pages/page1.xml"].decode()
    m = re.search(rf'<Shape ID="{sid}".*?</Shape>', x, re.S)
    body = re.sub(rf'<Cell N="{cell}" V="[^"]*"( F="[^"]*")?', f'<Cell N="{cell}" V="{value}"', m.group(0), count=1)
    parts["visio/pages/page1.xml"] = (x[:m.start()] + body + x[m.end():]).encode()
    with zipfile.ZipFile(doc, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in parts.items():
            z.writestr(n, b)


def _shift(doc, sid, dx, dy):
    """Move a shape's label by (dx, dy) page inches: a span's label shape (0.6.8: its own shape in front of the page), else the 1-D
    shape's own text (its TxtPin is in the shape's rotated frame)."""
    pg = vread.read(doc).pages[0]
    lab = span_label_shape(pg, pg.shapes[sid])
    if lab is not None:
        _tamper(doc, lab.id, "PinX", lab.pin[0] + dx)
        _tamper(doc, lab.id, "PinY", lab.pin[1] + dy)
        return
    import math
    v = pv._Page(doc, 1).vals(sid)
    a = float(v.get("Angle") or 0)
    tx, ty = float(v["TxtPinX"]), float(v["TxtPinY"])
    _tamper(doc, sid, "TxtPinX", tx + dx * math.cos(a) + dy * math.sin(a))
    _tamper(doc, sid, "TxtPinY", ty - dx * math.sin(a) + dy * math.cos(a))


def test_d021_fails_a_span_label_moved_away_from_its_span(env):
    doc, _ = imported(env, PAGE)
    p = vread.read(doc).pages[0]
    s = next(s for s in p.shapes.values() if s.master == "WaveSpan" and s.data.get("Label", "").startswith("lost"))
    _shift(doc, s.id, 2.0, 0.0)                                          # 2 in right of where it was put
    msgs = [v.message for v in C.d021(vread.read(doc), doc)]
    assert any("'lost (allowed: glitch)'" in m and ("away from its span" in m or "outside its span's rows" in m) for m in msgs), msgs


def test_arrow_labels_stay_next_to_their_arrow(env):
    doc, _ = imported(env, PAGE)
    sc = _scene(doc)
    paths = {it["sid"]: it["pts"] for it in sc.items if it.get("tag") == "edge"}
    for t in _labels(sc, "txt_edge"):
        d = min(C._box_seg_dist(t["box"], a, b) for a, b in zip(paths[t["sid"]], paths[t["sid"]][1:]))
        assert d <= C.EDGE_LABEL_NEAR + 1e-6, (t["s"], d)


def test_d021_fails_an_arrow_label_moved_away_from_its_arrow(env):
    doc, _ = imported(env, PAGE)
    p = vread.read(doc).pages[0]
    e = next(s for s in p.shapes.values() if s.master == "WaveEdge" and s.data.get("Label") == "no event")
    _shift(doc, e.id, 0.0, -1.5)                                         # 1.5 in below its arrow
    msgs = [v.message for v in C.d021(vread.read(doc), doc)]
    assert any("arrow label 'no event'" in m for m in msgs), msgs


# ---------------------------------------------------------------- 2: every exact-time page gets its ruler
GRID_VCD = {"signal": [{"name": "clk", "wave": "p.......", "period": 2, "src": "tb.clk"},
                       {"name": "q", "wave": "0..1..0.", "period": 2, "src": "tb.q"}],
            "visiowork": {"unit_ns": 5, "window_ns": [41, 121]}}


def _rulers(doc):
    return [s for s in vread.read(doc).pages[0].shapes.values() if s.data.get("Role") == "WaveRuler"]


def test_a_vcd_page_whose_lanes_all_sit_on_their_clock_grid_gets_a_ruler(env):
    doc, _ = imported(env, GRID_VCD, "grid", unit_in="0.2")               # a VCD window, every lane on its grid: no run lane
    assert len(_rulers(doc)) == 1
    ticks = {float(s.data["Ns"]) for s in vread.read(doc).pages[0].shapes.values() if s.data.get("Role") == "WaveRulerTick"}
    assert ticks and min(ticks) >= 41 and max(ticks) <= 121
    assert C.d022(vread.read(doc)) == []


def test_two_block_pages_get_one_ruler_per_block(env):
    doc, _ = imported(env, PAGE)
    assert len(_rulers(doc)) == 2
    assert C.d022(vread.read(doc)) == []


def test_d022_warns_an_exact_time_diagram_without_a_ruler(env, monkeypatch):
    monkeypatch.setattr(build, "_ruler", lambda *a, **k: 0.0)            # the ruler lost on the way
    doc, _ = imported(env, PAGE, "lost")
    v = C.d022(vread.read(doc))
    assert len(v) == 2 and all(x.severity == "warn" and "without a time ruler" in x.message for x in v), [x.message for x in v]
    monkeypatch.undo()
    doc, _ = imported(env, PAGE, "off", extra=("--ruler", "off"))          # turned off on purpose: no warning
    assert C.d022(vread.read(doc)) == []


# ---------------------------------------------------------------- 3: elbow arrows do not read as waveform

def test_elbow_legs_keep_clear_of_the_traces(env):
    doc, _ = imported(env, PAGE)
    sc = _scene(doc)
    cells = [s.bbox() for s in vread.read(doc).pages[0].shapes.values() if s.master == "WaveBlock"]
    for it in sc.items:
        if it.get("tag") != "edge":
            continue
        for a, b in zip(it["pts"], it["pts"][1:]):
            if abs(a[1] - b[1]) < 1e-6:          # a level leg: not inside a lane's level band (where it reads as the lane's level)
                inside = sum(max(0.0, min(max(a[0], b[0]), c[2]) - max(min(a[0], b[0]), c[0])) for c in cells
                             if c[1] + 0.2 * (c[3] - c[1]) - 0.005 <= a[1] <= c[1] + 0.8 * (c[3] - c[1]) + 0.005)
                assert inside <= C.LEG_RUN + 1e-6, (it["label"], a, b, inside)
    assert C.d023(vread.read(doc), doc) == []


def test_arrows_are_drawn_in_a_colour_no_lane_uses(env):
    doc, _ = imported(env, PAGE)
    sc = _scene(doc)
    lane_cols = {i["stroke"].lower() for i in sc.items if i.get("tag") in ("cell", "bus") and i.get("stroke")}
    assert "#c81e1e" in lane_cols                                          # event_d is red
    for it in sc.items:
        if it.get("tag") == "edge":
            assert all(C._color_dist(it["stroke"], c) > C.COLOR_NEAR for c in lane_cols), it["stroke"]
    for t in _labels(sc, "txt_edge"):
        assert t["color"].lower() == next(i["stroke"] for i in sc.items if i.get("tag") == "edge").lower()


def test_an_edge_color_from_the_source_is_kept(env):
    obj = copy.deepcopy(PAGE)
    obj["visiowork"]["edge_color"] = "#006400"
    doc, _ = imported(env, obj, "green")
    sc = _scene(doc)
    assert {i["stroke"].lower() for i in sc.items if i.get("tag") == "edge"} == {"#006400"}


def test_d023_warns_the_old_elbow_and_red_arrows(env, monkeypatch):
    monkeypatch.setattr(build, "_choose_route", lambda cands, *a, **k: cands[0])     # always the first candidate: |- at mid-row
    monkeypatch.setattr(build, "edge_color", lambda doc: "#c00000")                 # the old red
    doc, _ = imported(env, PAGE, "old")
    msgs = [v.message for v in C.d023(vread.read(doc), doc)]
    assert any("runs along a waveform line" in m for m in msgs), msgs
    assert any("same colour as lane" in m for m in msgs), msgs


def test_d023_warns_a_vertical_leg_on_a_trace_edge(env):
    # a's node at 4 (its rise); c rises at 4 too: a vertical leg at x(4) down through c reads as c's edge
    obj = {"signal": [{"name": "a", "wave": "0...1.....", "node": "....p"}, {"name": "b", "wave": "0........."},
                      {"name": "c", "wave": "0...1....."}, {"name": "d", "wave": "0.......1.", "node": "........q"}],
           "edge": ["p|->q late"]}
    doc, _ = imported(env, obj, "vert", unit_in="0.4")
    msgs = [v.message for v in C.d023(vread.read(doc), doc)]
    assert any("vertical leg" in m and "'late'" in m for m in msgs), msgs


def test_auto_elbow_avoids_a_trace_edge_where_it_can(env):
    obj = {"signal": [{"name": "a", "wave": "0...1.....", "node": "....p"}, {"name": "b", "wave": "0........."},
                      {"name": "c", "wave": "0...1....."}, {"name": "d", "wave": "0.......1.", "node": "........q"}],
           "edge": ["p->q late"]}
    doc, _ = imported(env, obj, "vauto", unit_in="0.4")
    assert C.d023(vread.read(doc), doc) == []


# ---------------------------------------------------------------- 4: spans behind the traces
def test_spans_are_behind_every_trace_and_translucent(env):
    doc, _ = imported(env, PAGE)
    assert C.d024(vread.read(doc)) == []
    p = pv._Page(doc, 1)
    for s in vread.read(doc).pages[0].shapes.values():
        if s.master == "WaveSpan":
            assert float(p.vals(s.id)["FillForegndTrans"]) >= 0.5


def test_d024_fails_a_span_drawn_over_a_trace(env, monkeypatch):
    from visiowork.vsdx import interp

    def to_front(self, op):
        pg, s = self.shape(op["shape"])
        if s in pg.shapes:
            pg.shapes.remove(s)
            pg.shapes.append(s)
    monkeypatch.setattr(interp.Backend, "op_send_to_back", to_front)
    doc, _ = imported(env, PAGE, "front")
    v = C.d024(vread.read(doc))
    assert v and all(x.severity == "error" and "in front of" in x.message for x in v), [x.message for x in v]


# ---------------------------------------------------------------- 5: two annotations in one row are placed apart
def test_labels_in_one_row_keep_apart(env):
    doc, _ = imported(env, PAGE)
    sc = _scene(doc)
    labels = _labels(sc, "txt_span") + _labels(sc, "txt_edge")
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            A, B = a["box"], b["box"]
            if A[1] < B[3] and B[1] < A[3]:                                    # one row
                gap = max(B[0] - A[2], A[0] - B[2])
                assert gap >= C.LABEL_GAP - 1e-6, (a["s"], b["s"], gap)


def test_band_labels_keep_clear_of_the_other_labels(env):
    # clock lanes only: no flat stretch, so the span and the arrow labels both fall back to the band between two lanes
    obj = {"signal": [{"name": "c1", "wave": "p.........", "node": "..a"}, {"name": "c2", "wave": "p........."},
                      {"name": "c3", "wave": "p.........", "node": "......b"}],
           "edge": ["a-b arrow label"],
           "visiowork": {"spans": [{"lanes": ["c2"], "start": 2, "end": 7, "label": "span label", "color": "red"},
                                   {"lanes": ["c2"], "start": 3, "end": 6, "label": "inner one", "color": "blue"}]}}
    doc, _ = imported(env, obj, "band", unit_in="0.3")
    labels = _labels(_scene(doc), "txt_span") + _labels(_scene(doc), "txt_edge")
    assert len(labels) == 3
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            assert not C._hit(a["box"], b["box"], -C.LABEL_GAP + 1e-6), (a["s"], b["s"])
    assert [v for v in C.d011(vread.read(doc), doc) if "overlap" in v.message or "close" in v.message] == []
