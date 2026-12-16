"""Each waveform diagram has a visible, clickable frame (0.6.9).

D, the diagram's control shape, was drawn with no line and no fill (LinePattern 0, FillPattern 0, FillForegndTrans 1): nothing of it could
be hit, every click on a diagram landed on a lane or a cell (list members, which do not move alone), so a diagram could be moved only by a
lasso. `wave import` now gives D a thin light-grey solid line (0.5 pt, #bfbfbf) on its own outline (MARGIN outside its lanes) and still
no fill: a click on the line selects D, a drag moves it, the lanes follow D (their SETF cells), the cells their lane, the spans and arrows
their glued cells. The preview draws the frame; nothing written next to the frame crosses it (a group tag moves left of it, a block title
is centred above it, a span label in the room under the last lane sits below it); `visiowork check` reports nothing about it."""
import json

import pytest

from visiowork import __main__ as cli
from visiowork import check
from visiowork import com
from visiowork import preview as pv
from visiowork.vsdx.read import read
from visiowork.wave import build
from visiowork.wave import struct as st
from visiowork.wave.codec import parse_wavedrom

COM_CALLS = ("apply", "read", "export_png", "page_names", "attach")
LONG = "a_very_long_signal_name_x"       # widens the name column: the group tag lands right at the frame's left edge
# two made-up IP blocks; the bottom lane of pulse_b is a bus under a clock (its span's label goes into the room under the lanes); an arrow;
# a ruler (its "ns" unit right of the axis, by the frame's bottom-right corner)
SRC = {"signal": [
    ["pulse_a", ["ctl", {"name": "clk", "wave": "p......."}, {"name": LONG, "wave": "0.1..0.."},
                        {"name": "valid", "wave": "0.1..0..", "node": "..c..d"}]],
    ["pulse_b", ["ctl", {"name": "clk", "wave": "p......."}, {"name": "data", "wave": "x.=.=...", "data": ["a", "b"]}]]],
    "edge": ["c~>d hold"],
    "visiowork": {"unit_ns": 10, "spans": [
        {"lanes": ["pulse_a/ctl/" + LONG], "start": 2, "end": 5, "label": "high", "color": "blue"},
        {"lanes": ["pulse_b/ctl/data"], "start": 2, "end": 4, "label": "gap", "color": "yellow"}]}}
GREY = "#bfbfbf"
PT = 1 / 72


@pytest.fixture(scope="module")
def doc(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("frame")
    mp.setenv("VISIOWORK_NO_VISIO", "1")
    mp.setattr(cli, "OUT_DIR", str(tmp / "out"))
    for n in COM_CALLS:
        mp.setattr(com, n, lambda *a, _n=n, **k: pytest.fail(f"com.{_n} called on the vsdx path"))
    w = tmp / "w.json"
    w.write_text(json.dumps(SRC))
    d = str(tmp / "a.vsdx")
    try:
        assert cli.main(["page", "add", "--doc", d, "--name", "w", "--width", "14", "--height", "8"]) == 0
        assert cli.main(["wave", "import", "--doc", d, "--page", "1", "--wavedrom", str(w), "--ruler", "on", "--unit-in", "0.3"]) == 0
    finally:
        mp.undo()
    return d


def _page(path):
    return read(path).pages[0]


def _frames(sc):
    return [i for i in sc.items if i.get("tag") == "frame"]


def test_every_diagram_has_a_thin_grey_line_and_no_fill(doc):
    pg = _page(doc)
    ds = st.diagrams(pg)
    assert len(ds) == 2
    for d in ds:
        assert d.style.get("LinePattern") == "1", d.style
        assert abs(float(d.style["LineWeight"]) - 0.5 * PT) < 1e-6, d.style
        assert d.style.get("LineColor", "").lower() == GREY, d.style
        assert d.style.get("FillPattern") == "0", d.style           # no fill: it never takes a click meant for a cell inside it
        assert not d.hidden


def test_the_ops_set_the_frame_on_the_dropped_diagram():
    wd = parse_wavedrom(json.dumps(SRC))
    o = build.page_ops(wd, 1, (1.0, 7.0), 0.3)
    ds = [op["ref"] for op in o.ops if op["kind"] == "wave_diagram"]
    framed = {op["shape"] for op in o.ops if op["kind"] == "set_cells" and op["cells"] == build.FRAME_CELLS}
    assert len(ds) == 2 and set(ds) <= framed


def test_the_preview_draws_each_frame_on_ds_outline(doc):
    pg = _page(doc)
    sc = pv.scene(doc, 1)
    fr = {i["sid"]: i for i in _frames(sc)}
    assert set(fr) == {d.id for d in st.diagrams(pg)}
    for d in st.diagrams(pg):
        f = fr[d.id]
        assert f["stroke"] == GREY and f["fill"] is None and abs(f["w"] - 0.5) < 1e-9
        lanes = st.live_lanes(pg, d)
        m = build.MARGIN
        assert abs(f["x0"] - d.bbox()[0]) < 1e-6 and abs(f["y1"] - d.bbox()[3]) < 1e-6           # D's top-left pin
        assert abs(f["x0"] - (min(ln.bbox()[0] for ln in lanes) - m)) < 1e-6
        assert abs(f["y1"] - (max(ln.bbox()[3] for ln in lanes) + m)) < 1e-6
        assert abs(f["x1"] - (max(ln.bbox()[2] for ln in lanes) + m)) < 1e-6
        assert abs(f["y0"] - (min(ln.bbox()[1] for ln in lanes) - m)) < 1e-6


def test_frames_stay_on_the_page_and_apart(doc):
    pg = _page(doc)
    fs = sorted(_frames(pv.scene(doc, 1)), key=lambda f: -f["y1"])
    for f in fs:
        assert 0 < f["x0"] < f["x1"] < pg.width and 0 < f["y0"] < f["y1"] < pg.height, f
    a, b = fs
    assert a["y0"] - b["y1"] >= build.BLOCK_TITLE_H, (a, b)             # the next block's header fits between them


def _text_box(t):
    """(x0, y0, x1, y1) of a preview text item: its own box, else estimated from its size, anchor and alignment."""
    if t.get("box"):
        return t["box"]
    h = t["size"] / 72 * 1.2 * (str(t["s"]).count("\n") + 1)
    w = max(len(x) for x in str(t["s"]).split("\n")) * t["size"] / 72 * 0.55
    x0 = {"start": t["x"], "middle": t["x"] - w / 2, "end": t["x"] - w}[t.get("anchor", "start")]
    y0 = {"top": t["y"] - h, "middle": t["y"] - h / 2, "bottom": t["y"]}[t.get("valign", "middle")]
    return x0, y0, x0 + w, y0 + h


def test_no_text_crosses_a_frame(doc):
    sc = pv.scene(doc, 1)
    assert len(_frames(sc)) == 2
    texts = [t for t in sc.items if t.get("k") == "text" and str(t.get("s", "")).strip() and t.get("tag") != "footer"]
    assert {"group", "txt_span", "txt_edge"} <= {t["tag"] for t in texts}
    eps = 0.005
    for f in _frames(sc):
        for t in texts:
            x0, y0, x1, y1 = _text_box(t)
            for y in (f["y0"], f["y1"]):
                assert not (y0 + eps < y < y1 - eps and x0 < f["x1"] and x1 > f["x0"]), (t["s"], (x0, y0, x1, y1), f)
            for x in (f["x0"], f["x1"]):
                assert not (x0 + eps < x < x1 - eps and y0 < f["y1"] and y1 > f["y0"]), (t["s"], (x0, y0, x1, y1), f)


def test_a_label_in_the_room_under_the_lanes_sits_below_the_frame(doc):
    pg = _page(doc)
    gap = [s for s in pg.shapes.values() if s.master == "WaveSpan" and s.data.get("Label") == "gap"]
    assert gap and gap[0].data.get("LabelAt") == "below"
    lab = [s for s in pg.shapes.values() if s.data.get("Role") == "WaveSpanLabel" and s.data.get("LabelKey") == gap[0].data["LabelKey"]]
    fb = [f for f in _frames(pv.scene(doc, 1)) if f["y0"] < lab[0].bbox()[3] + 0.5][-1]
    assert lab[0].bbox()[3] <= fb["y0"] + 0.006, (lab[0].bbox(), fb)      # the label shape is 0.01 in taller than its text box


def test_the_group_tag_by_a_long_name_is_left_of_the_frame(doc):
    sc = pv.scene(doc, 1)
    fa = max(_frames(sc), key=lambda f: f["y1"])
    tags = [t for t in sc.items if t.get("tag") == "group" and fa["y0"] < t["y"] < fa["y1"]]
    assert tags and all(t["box"][2] <= fa["x0"] - build.FRAME_CLEAR + 1e-4 for t in tags), (tags, fa)


def test_check_reports_nothing_about_the_frame(doc):
    pg = _page(doc)
    ids = {d.id for d in st.diagrams(pg)}
    rep = check.check(doc)
    hits = [v for v in rep.violations if ids & set(v.shape_ids or [])]
    assert not hits, [(v.rule, v.message) for v in hits]
    assert not [v for v in rep.violations if v.severity == "error"], [(v.rule, v.message) for v in rep.violations]


def test_spans_and_arrows_are_glued_to_the_diagrams_cells(doc):
    """What a drag of the frame carries along: D's lanes follow it (their SETF cells), the cells their lane, and every span and arrow
    has both ends glued to cells of those lanes, so it follows them. The text shapes around a diagram (block title, group tags, span
    label shapes, leaders, ruler) are not glued: a lasso moves the whole drawing (see the CHANGELOG)."""
    pg = _page(doc)
    cells = {c.id: d.id for d in st.diagrams(pg) for ln in st.live_lanes(pg, d) for c in st.lane_cells(pg, ln)}
    ends: dict = {}
    for c in pg.connects:
        ends.setdefault(c.connector_id, {})[c.end] = c.to_id
    ones = [s for s in pg.shapes.values() if s.master in ("WaveSpan", "WaveEdge")]
    assert {s.master for s in ones} == {"WaveSpan", "WaveEdge"}
    for s in ones:
        e = ends.get(s.id, {})
        assert set(e) == {"begin", "end"} and e["begin"] in cells and e["end"] in cells, (s.master, s.id, e)
        assert cells[e["begin"]] == cells[e["end"]]                           # both ends in one diagram
