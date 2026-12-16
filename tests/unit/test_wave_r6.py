"""Round-6 review, waveform placement (a blind review of a 16-page document built with v0.5.1: run lanes, marks, edges, spans,
27-28 in pages with two IP blocks each, every block split into clock-domain groups, a reset span over every lane of its group):
1 a span label sits on the span's OWN rows (inside, wrapped, beside it in its rows, else joined to it by a leader), never in the
  lane-name column (D011 / D021 errors);  2 a label running past its span does so only over a row free of edges;
3 arrow legs keep clear of the traces (D023 errors);  4 an arrow label is not drawn inside a span that is not the arrow's;
5 lane names scale with the page like the annotations, and one span-label size per page."""
import copy
import json
import math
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


def imported(env, obj, name="w", unit_in="0.065", extra=()):
    src = env / f"{name}.json"
    src.write_text(json.dumps(obj))
    doc = str(env / f"{name}.vsdx")
    rc = cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--plain", "--check", "warn",
                   "--unit-in", unit_in, *extra])
    return doc, rc


def _block(tag, n):
    return [tag,
            ["master", {"name": "clk_s", "wave": "p" + "." * 40, "period": 10},
             {"name": "rst_s_n", "runs": [[0, "0"], [38, "1"]]},
             {"name": "event_s", "runs": [[0, "0"], [60, "1"], [70, "0"], [200, "1"], [210, "0"]], "marks": {n[0]: 60}},
             {"name": "nrz_s", "runs": [[0, "0"], [70, "1"], [210, "0"]]},
             {"name": "master_pong_s", "runs": [[0, "0"], [150, "1"], [290, "0"]]}],
            ["slave", {"name": "clk_d", "wave": "n" + "." * 27, "period": 15},
             {"name": "rst_d_n", "runs": [[0, "0"], [52, "1"]]},
             {"name": "event_d", "runs": [[0, "0"], [100, "1"], [115, "0"], [240, "1"], [255, "0"]]},
             {"name": "ping_d", "runs": [[0, "0"], [85, "1"], [225, "0"]], "marks": {n[1]: 85}},
             {"name": "pong_q", "runs": [[0, "0"], [130, "1"], [270, "0"]], "marks": {n[2]: 135}}]]


# the reviewed page, as built: two IP blocks, each split into its clock-domain groups; a reset span over every lane of a group; a span
# over two lanes; one-lane spans whose labels are far wider than the span (a 14 ns box); arrows whose source / target time is a clock
# edge of a lane they pass; 400 ns at 0.065 in/ns: a ~30 in page
PAGE = {"signal": [_block("IP_A", "abc"), _block("IP_B", "xyz")],
        "edge": ["a~>b toggle crosses", "b->c ack", "x~>y toggle", "y->z ack", "a->c long hop"],
        "visiowork": {"unit_ns": 1, "window_ns": [0, 400], "spans": [
            {"lanes": ["IP_A/slave/clk_d", "IP_A/slave/pong_q"], "start": 0, "end": 52, "label": "rst_d_n = 0", "color": "#ff9999",
             "exact": True},
            {"lanes": ["IP_A/master/clk_s", "IP_A/master/master_pong_s"], "start": 0, "end": 38, "label": "rst_s_n = 0",
             "color": "#ff9999", "exact": True},
            {"lanes": ["IP_A/master/nrz_s"], "start": 300, "end": 330, "label": "high from an earlier event", "color": "#ccccff"},
            {"lanes": ["IP_A/slave/ping_d", "IP_A/slave/pong_q"], "start": 140, "end": 200, "label": "ping and pong both high",
             "color": "#ccffcc"},
            {"lanes": ["IP_A/master/master_pong_s"], "start": 292, "end": 306, "label": "cleared: lines only fall", "color": "#ffcc99"},
            {"lanes": ["IP_A/slave/event_d"], "start": 100, "end": 114, "label": "violation: pulse < 2 cycles", "color": "#ff9999"},
            {"lanes": ["IP_B/slave/clk_d", "IP_B/slave/pong_q"], "start": 0, "end": 52, "label": "rst_d_n = 0", "color": "#ff9999",
             "exact": True}]}}


def _labels(sc, *tags):
    return [t for t in sc.items if t.get("k") == "text" and t.get("tag") in tags and "box" in t]


def _spans(doc):
    return {s.id: s for s in vread.read(doc).pages[0].shapes.values() if s.master == "WaveSpan"}


def _errors(doc, rule):
    d = vread.read(doc)
    fn = {"D011": lambda: C.d011(d, doc), "D014": lambda: C.d014(d, doc), "D021": lambda: C.d021(d, doc),
          "D023": lambda: C.d023(d, doc)}[rule]
    return [v for v in fn() if v.severity == "error"]


def _tamper(doc, sid, cell, value):
    with zipfile.ZipFile(doc) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    x = parts["visio/pages/page1.xml"].decode()
    m = re.search(rf'<Shape ID="{sid}".*?</Shape>', x, re.S)
    body = m.group(0)
    if re.search(rf'<Cell N="{cell}"', body):
        body = re.sub(rf'<Cell N="{cell}" V="[^"]*"( U="[^"]*")?( F="[^"]*")?', f'<Cell N="{cell}" V="{value}"', body, count=1)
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
    v = pv._Page(doc, 1).vals(sid)
    a = float(v.get("Angle") or 0)
    tx, ty = float(v["TxtPinX"]), float(v["TxtPinY"])
    _tamper(doc, sid, "TxtPinX", tx + dx * math.cos(a) + dy * math.sin(a))
    _tamper(doc, sid, "TxtPinY", ty - dx * math.sin(a) + dy * math.cos(a))


@pytest.fixture(scope="module")
def page_doc(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("r6")
    mp.setenv("VISIOWORK_NO_VISIO", "1")
    mp.setattr(cli, "OUT_DIR", str(tmp / "out"))
    doc, rc = imported(tmp, PAGE, "page")
    mp.undo()
    return doc


# ---------------------------------------------------------------- 1: a span label sits on its own rows
def _rows_of(span):
    r = C._span_rect(span)
    return r[1], r[3]


def test_every_span_label_sits_inside_its_span_rows(page_doc):
    sc = pv.scene(page_doc, 1)
    spans = _spans(page_doc)
    labels = _labels(sc, "txt_span")
    assert len(labels) == 7
    for t in labels:
        s = spans[t["sid"]]
        y0, y1 = _rows_of(s)
        if s.data.get("Leader") in ("1", "1.0"):
            continue
        if s.data.get("LabelAt") == "above":                                # round 7: centred right above / below its rows
            assert y1 - 0.01 <= t["box"][1] <= y1 + 0.15, (t["label"], t["box"], (y0, y1))
        elif s.data.get("LabelAt") == "below":
            assert y0 - 0.15 <= t["box"][3] <= y0 + 0.01, (t["label"], t["box"], (y0, y1))
        else:
            assert y0 - 0.01 <= t["box"][1] and t["box"][3] <= y1 + 0.01, (t["label"], t["box"], (y0, y1))
    assert _errors(page_doc, "D011") == [] and _errors(page_doc, "D021") == []


def test_a_wide_one_lane_label_stays_over_its_span_time_range(page_doc):
    # round 7 (supersedes "beside the span in its row"): the x axis is time, so a label wider than its span is wrapped, or centred
    # right above / below the span, never moved sideways
    sc = pv.scene(page_doc, 1)
    spans = _spans(page_doc)
    for name in ("high from an earlier event", "violation: pulse < 2 cycles", "cleared: lines only fall"):
        t = next(x for x in _labels(sc, "txt_span") if x["label"] == name)
        s = spans[t["sid"]]
        r = C._span_rect(s)
        bx = t["box"]
        if s.data.get("Leader") in ("1", "1.0"):
            continue                                                      # no room in or next to its rows: joined by a leader
        if s.data.get("LabelAt") in ("above", "below"):
            assert abs((bx[0] + bx[2]) / 2 - (r[0] + r[2]) / 2) < 0.05, (name, bx, r)
        else:
            assert r[1] - 0.01 <= bx[1] and bx[3] <= r[3] + 0.01, (name, bx, r)
            assert bx[0] >= r[0] - 0.15 and bx[2] <= r[2] + 0.15, (name, bx, r)


def test_no_label_enters_the_lane_name_column(page_doc):
    sc = pv.scene(page_doc, 1)
    origin = min(t["x0"] for t in sc.items if t.get("tag") == "lanename")       # the waveform's left edge (the name column's end)
    for t in _labels(sc, "txt_span", "txt_edge"):
        assert t["box"][0] >= origin - 1e-6, (t["label"], t["box"], origin)


def test_d021_errors_a_span_label_moved_to_another_lane(page_doc, tmp_path):
    doc = str(tmp_path / "moved.vsdx")
    with open(page_doc, "rb") as f, open(doc, "wb") as g:
        g.write(f.read())
    s = next(s for s in _spans(doc).values() if s.data.get("Label") == "ping and pong both high")
    _shift(doc, s.id, 0.0, -0.4)                                          # one lane down: onto event_d / below the span
    msgs = [v.message for v in _errors(doc, "D021")]
    assert any("'ping and pong both high'" in m and "rows" in m for m in msgs), msgs


def test_d011_errors_a_label_in_the_lane_name_column(page_doc, tmp_path):
    doc = str(tmp_path / "namecol.vsdx")
    with open(page_doc, "rb") as f, open(doc, "wb") as g:
        g.write(f.read())
    s = next(s for s in _spans(doc).values() if s.data.get("Label") == "rst_s_n = 0")
    t = next(x for x in _labels(pv.scene(doc, 1), "txt_span") if x["sid"] == s.id)
    origin = min(x["x0"] for x in pv.scene(doc, 1).items if x.get("tag") == "lanename")
    _shift(doc, s.id, origin - t["box"][2] + 0.3, 0.0)                       # its left part in the name column
    msgs = [v.message for v in _errors(doc, "D011")]
    assert any("'rst_s_n = 0'" in m and "name column" in m for m in msgs), msgs


LEADER = {"signal": [{"name": "c1", "wave": "p........."}, {"name": "c2", "wave": "p........."}, {"name": "c3", "wave": "p........."},
                     {"name": "d", "wave": "0........."}],
          "visiowork": {"spans": [{"lanes": ["c2"], "start": 3, "end": 5, "label": "clock stopped here", "color": "#ccccff"}]}}


def test_a_label_with_no_room_in_its_rows_gets_a_leader(env):
    doc, _ = imported(env, LEADER, "leader", unit_in="0.4")              # clock rows all round: no free side in / beside the span
    s = next(iter(_spans(doc).values()))
    assert s.data.get("Leader") in ("1", "1.0")
    leaders = [x for x in vread.read(doc).pages[0].shapes.values() if x.data.get("Role") == "WaveLeader"]
    assert len(leaders) == 1
    assert _errors(doc, "D011") == [] and _errors(doc, "D021") == []
    assert any(i.get("tag") == "leader" for i in pv.scene(doc, 1).items)


def test_a_leader_label_without_its_leader_is_an_error(env, monkeypatch):
    monkeypatch.setattr(build, "_leader", lambda *a, **k: None)          # the leader lost on the way
    doc, _ = imported(env, LEADER, "noleader", unit_in="0.4")
    msgs = [v.message for v in _errors(doc, "D021")]
    assert any("'clock stopped here'" in m and "rows" in m for m in msgs), msgs


# ---------------------------------------------------------------- 2: running past the span only over a row free of edges
def test_a_label_past_its_span_crosses_no_edge(page_doc):
    sc = pv.scene(page_doc, 1)
    spans = _spans(page_doc)
    edges = [(a, b) for i in sc.items if i.get("k") == "poly" and i.get("tag") in ("cell", "bus", "lead")
             for a, b in zip(i["pts"], i["pts"][1:]) if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) > 1e-6]
    for t in _labels(sc, "txt_span"):
        r = C._span_rect(spans[t["sid"]])
        bx = t["box"]
        for a, b in edges:
            if not (r[0] < a[0] < r[2]) and bx[0] < a[0] < bx[2] and min(a[1], b[1]) < bx[3] and max(a[1], b[1]) > bx[1]:
                pytest.fail(f"{t['label']!r} runs over an edge at x {a[0]:.2f} past its span")


def test_d011_errors_a_label_past_its_span_over_an_edge(page_doc, tmp_path):
    doc = str(tmp_path / "edge.vsdx")
    with open(page_doc, "rb") as f, open(doc, "wb") as g:
        g.write(f.read())
    s = next(s for s in _spans(doc).values() if s.data.get("Label") == "violation: pulse < 2 cycles")
    t = next(x for x in _labels(pv.scene(doc, 1), "txt_span") if x["sid"] == s.id)
    r = C._span_rect(s)
    # centre it on the span: it overhangs both ends, over event_d's fall at 115 ns
    _shift(doc, s.id, (r[0] + r[2]) / 2 - (t["box"][0] + t["box"][2]) / 2, (r[1] + r[3]) / 2 - (t["box"][1] + t["box"][3]) / 2)
    msgs = [v.message for v in _errors(doc, "D011")]
    assert any("'violation: pulse < 2 cycles'" in m and "edge" in m for m in msgs), msgs


# ---------------------------------------------------------------- 3: arrow legs keep clear of the traces
def _legs(sc):
    for it in sc.items:
        if it.get("tag") == "edge":
            yield it, list(zip(it["pts"], it["pts"][1:]))


def _trace_segs(sc):
    return [(a, b) for i in sc.items if i.get("k") == "poly" and i.get("tag") in ("cell", "bus", "lead")
            for a, b in zip(i["pts"], i["pts"][1:])]


def test_arrow_legs_keep_clear_of_traces(page_doc):
    sc = pv.scene(page_doc, 1)
    segs = _trace_segs(sc)
    ends = {}
    for it, legs in _legs(sc):
        for p0, p1 in legs:
            if abs(p0[1] - p1[1]) < 1e-6:                  # a level leg: never within 0.06 in of a level trace over 0.3 in
                along = sum(max(0.0, min(max(p0[0], p1[0]), max(a[0], b[0])) - max(min(p0[0], p1[0]), min(a[0], b[0])))
                            for a, b in segs if abs(a[1] - b[1]) < 1e-6 and abs(a[1] - p0[1]) <= C.HLEG_ERR + 1e-6)
                assert along <= C.HLEG_RUN + 1e-6, (it["label"], p0, p1, along)
    assert _errors(page_doc, "D023") == []


def test_long_hop_vertical_legs_miss_the_clock_edges(page_doc):
    # 'long hop' goes from 60 ns (a clk_d edge) to 135 ns (another clk_d edge): no vertical leg may run on a trace edge of a lane
    # it passes (its own end rows aside)
    sc = pv.scene(page_doc, 1)
    it = next(i for i in sc.items if i.get("tag") == "edge" and i.get("label") == "long hop")
    rows = [(t["y0"], t["y0"] + 0.4) for t in sc.items if t.get("tag") == "lanename"]
    own = [r for r in rows if any(r[0] <= q[1] <= r[1] for q in (it["pts"][0], it["pts"][-1]))]
    vert = [(a, b) for a, b in _trace_segs(sc) if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) > 1e-6
            and not any(r[0] - 1e-6 <= (a[1] + b[1]) / 2 <= r[1] + 1e-6 for r in own)]
    for p0, p1 in zip(it["pts"], it["pts"][1:]):
        if abs(p0[0] - p1[0]) < 1e-6:
            lo, hi = sorted((p0[1], p1[1]))
            for a, b in vert:
                if abs(a[0] - p0[0]) <= C.VLEG_ERR and min(hi, max(a[1], b[1])) - max(lo, min(a[1], b[1])) > 0.01:
                    pytest.fail(f"long hop: vertical leg at x {p0[0]:.2f} on a trace edge ({a}, {b})")


def test_d023_errors_a_level_leg_on_a_trace(env, monkeypatch):
    obj = {"signal": [{"name": "a", "wave": "0.1.......", "node": "..p"}, {"name": "b", "wave": "0........."},
                      {"name": "c", "wave": "0........."}, {"name": "d", "wave": "0.......1.", "node": "........q"}],
           "edge": ["p->q late"]}
    real = build._edge_path

    def on_line(src, dst, style, mode, unit_in, pitch, others, lines=None):
        _, pts, _ = real(src, dst, style, mode, unit_in, pitch, others, lines)
        gy = 1.8 * pitch                                              # on lane b's low line
        return "|-|", build._route_pts("|-|", pts[0], pts[-1], gy), gy
    monkeypatch.setattr(build, "_edge_path", on_line)
    doc, _ = imported(env, obj, "online", unit_in="0.4")
    msgs = [v.message for v in _errors(doc, "D023")]
    assert any("'late'" in m and "level leg" in m for m in msgs), msgs


def test_d023_errors_a_vertical_leg_on_a_trace_edge(env):
    # WaveDrom's own |- shape, drawn as it says: its vertical leg at x(4) runs down through c's rise at 4
    obj = {"signal": [{"name": "a", "wave": "0...1.....", "node": "....p"}, {"name": "b", "wave": "0........."},
                      {"name": "c", "wave": "0...1....."}, {"name": "d", "wave": "0.......1.", "node": "........q"}],
           "edge": ["p|->q late"]}
    doc, _ = imported(env, obj, "vert", unit_in="0.4")
    msgs = [v.message for v in _errors(doc, "D023")]
    assert any("'late'" in m and "vertical leg" in m for m in msgs), msgs


def test_gap_leg_takes_the_band_whose_traces_are_farthest_apart(env):
    # a -> d over b and c: between b (high) and c (low) the traces are 1.0 lane apart; the other gaps are tighter
    obj = {"signal": [{"name": "a", "wave": "01........", "node": ".p"}, {"name": "b", "wave": "1........."},
                      {"name": "c", "wave": "0........."}, {"name": "d", "wave": "0.......1.", "node": "........q"},
                      {"name": "e", "wave": "1........."}],
           "edge": ["p->q far"]}
    doc, _ = imported(env, obj, "far", unit_in="0.4")
    sc = pv.scene(doc, 1)
    it = next(i for i in sc.items if i.get("tag") == "edge")
    lanes = {t["label"]: t for t in sc.items if t.get("tag") == "lanename"}
    level = [p0 for p0, p1 in zip(it["pts"], it["pts"][1:]) if abs(p0[1] - p1[1]) < 1e-6 and abs(p0[0] - p1[0]) > 0.5]
    assert level, it["pts"]
    b, c = lanes["b"], lanes["c"]                                     # the leg between b's high line and c's low line
    assert min(b["y"], c["y"]) < level[0][1] < max(b["y"], c["y"]), (level, b["y"], c["y"])
    assert _errors(doc, "D023") == []


# ---------------------------------------------------------------- 4: an arrow label stays out of another span
def test_arrow_labels_are_not_inside_a_span_that_is_not_theirs(page_doc):
    sc = pv.scene(page_doc, 1)
    spans = _spans(page_doc)
    paths = {it["sid"]: it["pts"] for it in sc.items if it.get("tag") == "edge"}
    for t in _labels(sc, "txt_edge"):
        ends = (paths[t["sid"]][0], paths[t["sid"]][-1])
        for s in spans.values():
            r = C._span_rect(s)
            mine = any(r[0] - 1e-6 <= x <= r[2] + 1e-6 and r[1] - 1e-6 <= y <= r[3] + 1e-6 for x, y in ends)
            if not mine:
                assert not C._hit(t["box"], r), (t["label"], s.data.get("Label"))
    assert _errors(page_doc, "D021") == []


def test_d021_errors_an_arrow_label_inside_another_span(page_doc, tmp_path):
    doc = str(tmp_path / "inspan.vsdx")
    with open(page_doc, "rb") as f, open(doc, "wb") as g:
        g.write(f.read())
    sc = pv.scene(doc, 1)
    s = next(s for s in _spans(doc).values() if s.data.get("Label") == "ping and pong both high")
    r = C._span_rect(s)
    e = next(t for t in _labels(sc, "txt_edge") if t["label"] == "ack" and t["box"][1] > r[1] - 2)
    _shift(doc, e["sid"], (r[0] + r[2]) / 2 - (e["box"][0] + e["box"][2]) / 2, (r[1] + r[3]) / 2 - (e["box"][1] + e["box"][3]) / 2)
    msgs = [v.message for v in _errors(doc, "D021")]
    assert any("arrow label 'ack'" in m and "span" in m for m in msgs), msgs


# ---------------------------------------------------------------- 5: lane names at print scale; one span-label size
def test_lane_names_are_at_least_8pt_at_print_scale(page_doc):
    p = vread.read(page_doc).pages[0]
    assert p.width > 25
    k = min(1.0, C.PRINT_WIDTH / p.width)
    names = [t for t in pv.scene(page_doc, 1).items if t.get("tag") == "lanename"]
    assert names and all(t["size"] * k >= 8.0 - 1e-6 for t in names), sorted({t["size"] for t in names})
    # the names fit their column
    for t in names:
        assert t["x0"] - 0.1 - len(t["label"]) * t["size"] / 72 * 0.55 >= t["x0"] - _namecol(page_doc) - 1e-6, t["label"]


def _namecol(doc):
    d = next(s for s in vread.read(doc).pages[0].shapes.values() if s.data.get("NameCol"))
    return float(d.data["NameCol"])


def test_d014_warns_lane_names_small_at_print_scale(page_doc, tmp_path):
    doc = str(tmp_path / "names.vsdx")
    with open(page_doc, "rb") as f, open(doc, "wb") as g:
        g.write(f.read())
    lane = next(s for s in vread.read(doc).pages[0].shapes.values() if s.data.get("Lane") == "nrz_s")
    _tamper(doc, lane.id, "Size", 10 / 72)                                     # the old 10 pt name on a 30 in page
    msgs = [v.message for v in C.d014(vread.read(doc), doc)]
    assert any("lane name 'nrz_s'" in m and "print scale" in m for m in msgs), msgs


def test_one_span_label_size_per_page(page_doc):
    sizes = {round(t["size"], 2) for t in _labels(pv.scene(page_doc, 1), "txt_span")}
    assert len(sizes) == 1, sizes


def test_d014_warns_mixed_span_label_sizes(page_doc, tmp_path):
    doc = str(tmp_path / "mixed.vsdx")
    with open(page_doc, "rb") as f, open(doc, "wb") as g:
        g.write(f.read())
    s = next(s for s in _spans(doc).values() if s.data.get("Label") == "rst_s_n = 0")
    size = next(t["size"] for t in _labels(pv.scene(doc, 1), "txt_span") if t["sid"] == s.id)
    pg = vread.read(doc).pages[0]
    _tamper(doc, (span_label_shape(pg, pg.shapes[s.id]) or s).id, "Size", (size - 1.3) / 72)   # its label shape (0.6.8)
    msgs = [v.message for v in C.d014(vread.read(doc), doc)]
    assert any("span labels" in m and "sizes" in m for m in msgs), msgs
