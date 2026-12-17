"""A span label stays inside its own lane group; two spans that touch read as two (wave import).

Reported reading imported pages with lane groups (a group tag left of each run of lanes): a narrow span on a group's second lane, its
own row and the group's lanes holding no free flat stretch, had its label drawn on the row of the PREVIOUS group's last lane (joined
by a leader): the reader took it for an event of the other group. D027 accepted it, "the lane row right above" being checked without
regard to groups; it now also warns a span label on a row of another group. Two spans on one lane, the first ending where the next
starts, in one colour, drew as one block, their two labels pointing into it (the leaders crossing): touching spans of one colour now
get a thin outline in a darker shade of their fill (the preview draws it too), and each label is centred over its own span.

0.6.11: kept inside its group, a label on a crowded group (no free side next to its span) fell back to "centred on the span" over its
traces (D014; past the span over an edge: D011 / D021). It now takes the nearest free spot on any row of its own group, joined by a
leader; D027 accepts a leadered label lanes away on its own group's rows (unleadered, or on another group's row, it still warns)."""
import pytest

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork import preview as pv
from visiowork.vsdx import read as vread

from test_wave_r6 import _labels, _shift, _spans, imported

# two groups; the span sits on the second lane of "dst", whose rows hold no flat stretch wide enough for its label (a clock, a lane
# toggling every few ns, a bus); the last lane of "src", right above "dst", is flat all the way: a free side the label must not take
GROUPS = {"signal": [["src", {"name": "clk_a", "wave": "p.........", "period": 10},
                      {"name": "flag_a", "runs": [[0, "1"]], "end": 100}],
                     ["dst", {"name": "clk_b", "wave": "p.........", "period": 10},
                      {"name": "tog_b", "end": 100, "runs": [[0, "0"], [30, "1"], [33, "0"], [36, "1"], [39, "0"], [42, "1"],
                                                             [45, "0"], [48, "1"]]},
                      {"name": "bus_b", "end": 100, "runs": [[0, "=1"], [20, "=2"], [40, "=3"]]}]],
          "visiowork": {"unit_ns": 1, "window_ns": [0, 100], "spans": [
              {"lanes": ["dst/tog_b"], "start": 33, "end": 45, "label": "glitch on b", "color": "#ffd966"}]}}

# a crowded group: next to the span only a clock, two lanes toggling every 3 ns and a bus; its one flat lane is three rows down
CROWDED = {"signal": [["src", {"name": "clk_a", "wave": "p.........", "period": 10},
                       {"name": "flag_a", "runs": [[0, "1"]], "end": 100}],
                      ["dst", {"name": "clk_b", "wave": "p.........", "period": 10},
                       {"name": "tog_b", "end": 100, "runs": [[t, "1" if (t // 3) % 2 else "0"] for t in range(0, 100, 3)]},
                       {"name": "tog_c", "end": 100, "runs": [[t, "0" if (t // 3) % 2 else "1"] for t in range(1, 100, 3)]},
                       {"name": "bus_d", "end": 100, "runs": [[0, "=1"], [20, "=2"], [40, "=3"], [60, "=4"]]},
                       {"name": "quiet_b", "end": 100, "runs": [[0, "0"]]}]],
           "visiowork": {"unit_ns": 1, "window_ns": [0, 100], "spans": [
               {"lanes": ["dst/tog_b"], "start": 40, "end": 52, "label": "crowded group event", "color": "#ffd966"}]}}

# two spans on one lane, the first ending where the second starts, one colour; a third, apart, keeps the plain look
TOUCH = {"signal": [["src", {"name": "clk_a", "wave": "p.........", "period": 10},
                     {"name": "req_a", "end": 100, "runs": [[0, "0"], [30, "1"], [60, "0"]]},
                     {"name": "data_a", "end": 100, "runs": [[0, "=0"], [30, "=5"], [60, "=0"]]}]],
         "visiowork": {"unit_ns": 1, "window_ns": [0, 100], "spans": [
             {"lanes": ["src/req_a"], "start": 37, "end": 51, "label": "first beat", "color": "#c6efce"},
             {"lanes": ["src/req_a"], "start": 51, "end": 65, "label": "second beat", "color": "#c6efce"},
             {"lanes": ["src/req_a"], "start": 80, "end": 95, "label": "idle", "color": "#c6efce"}]}}


def _build(tmp_path_factory, obj, name, unit_in):
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp(name)
    mp.setenv("VISIOWORK_NO_VISIO", "1")
    mp.setattr(cli, "OUT_DIR", str(tmp / "out"))
    doc, rc = imported(tmp, obj, name, unit_in=unit_in)
    mp.undo()
    assert rc == 0
    return doc


@pytest.fixture(scope="module")
def groups_doc(tmp_path_factory):
    return _build(tmp_path_factory, GROUPS, "groups", "0.065")


@pytest.fixture(scope="module")
def crowded_doc(tmp_path_factory):
    return _build(tmp_path_factory, CROWDED, "crowded", "0.065")


@pytest.fixture(scope="module")
def touch_doc(tmp_path_factory):
    return _build(tmp_path_factory, TOUCH, "touch", "0.04")


def _rows(doc):
    """{lane path: (y0, y1)} (one diagram per page here)."""
    return {k: v[0] for k, v in C._lane_paths(vread.read(doc).pages[0]).items()}


def _overlap(bx, row):
    return min(bx[3], row[1]) - max(bx[1], row[0])


def test_a_span_label_stays_on_its_own_groups_rows(groups_doc):
    rows = _rows(groups_doc)
    labs = _labels(pv.scene(groups_doc, 1), "txt_span")
    assert len(labs) == 1
    bx = labs[0]["box"]
    for path, row in rows.items():
        if path.startswith("src/"):
            assert _overlap(bx, row) <= 0.005, (path, bx, row)
    assert C.d027(vread.read(groups_doc), groups_doc) == []


def test_d027_warns_a_span_label_on_another_groups_row(groups_doc, tmp_path):
    doc = str(tmp_path / "moved.vsdx")
    with open(groups_doc, "rb") as f, open(doc, "wb") as g:
        g.write(f.read())
    rows = _rows(doc)
    s = next(iter(_spans(doc).values()))
    bx = _labels(pv.scene(doc, 1), "txt_span")[0]["box"]
    # its bottom just under the "src" group's last row, as the defect drew it: within a lane pitch of the span (the old test passes it)
    _shift(doc, s.id, 0.0, rows["src/flag_a"][0] - 0.04 - bx[1])
    nb = _labels(pv.scene(doc, 1), "txt_span")[0]["box"]
    r = C._span_rect(s)
    assert max(r[1] - nb[3], nb[1] - r[3]) <= (r[3] - r[1]) + 0.01          # still "next to" its span's rows
    vs = C.d027(vread.read(doc), doc)
    assert [v.severity for v in vs] == ["warn"] and "'glitch on b'" in vs[0].message and "src" in vs[0].message, \
        [v.message for v in vs]


def test_touching_spans_of_one_colour_are_outlined(touch_doc):
    spans = {s.data.get("Label"): s for s in _spans(touch_doc).values()}
    for lab in ("first beat", "second beat"):
        st_ = spans[lab].style
        assert str(st_.get("LinePattern")) not in ("", "0", "0.0", "None"), (lab, st_)
    assert str(spans["idle"].style.get("LinePattern") or "0") in ("0", "0.0"), spans["idle"].style
    rects = {it.get("label"): it for it in pv.scene(touch_doc, 1).items if it.get("tag") == "span"}
    for lab in ("first beat", "second beat"):
        assert rects[lab].get("stroke"), rects[lab]
        assert rects[lab]["stroke"].lower() != rects[lab]["fill"].lower(), rects[lab]
    assert rects["idle"].get("stroke") is None, rects["idle"]


def test_each_touching_span_label_points_at_its_own_span(touch_doc):
    """Each label is centred over its own span; one that cannot be (it is wider than its span and the room is taken) is joined by a
    leader and stays on its own side: never centred over, or past, the span it touches (it would read as that span's label, the two
    leaders crossing)."""
    spans = _spans(touch_doc)
    rect = {s.data.get("Label"): C._span_rect(s) for s in spans.values()}
    xc = {}
    for t in _labels(pv.scene(touch_doc, 1), "txt_span"):
        s = spans[t["sid"]]
        lab, r = t["label"], rect[t["label"]]
        xc[lab] = (t["box"][0] + t["box"][2]) / 2
        if not r[0] - 1e-3 <= xc[lab] <= r[2] + 1e-3:
            assert s.data.get("Leader") == "1", (lab, t["box"], r)
    a, b = rect["first beat"], rect["second beat"]
    assert xc["first beat"] <= a[2] + 1e-3, (xc, a)           # not over / past "second beat"
    assert xc["second beat"] >= b[0] - 1e-3, (xc, b)          # not over / past "first beat"
    assert any(rect[k][0] - 1e-3 <= xc[k] <= rect[k][2] + 1e-3 for k in ("first beat", "second beat")), xc


def test_a_crowded_groups_label_takes_a_free_row_of_its_group_with_a_leader(crowded_doc):
    rows = _rows(crowded_doc)
    s = next(iter(_spans(crowded_doc).values()))
    bx = _labels(pv.scene(crowded_doc, 1), "txt_span")[0]["box"]
    assert s.data.get("Leader") == "1", s.data
    for path, row in rows.items():
        if path.startswith("src/"):
            assert _overlap(bx, row) <= 0.005, (path, bx, row)
    assert _overlap(bx, rows["dst/quiet_b"]) > 0, (bx, rows["dst/quiet_b"])         # the group's one free row
    d = vread.read(crowded_doc)
    assert [v.message for v in C.d014(d, crowded_doc) if "span label" in v.message] == []
    assert [v.message for v in C.d011(d, crowded_doc) if v.severity == "error"] == []
    assert [v.message for v in C.d021(d, crowded_doc) if v.severity == "error"] == []
    assert C.d027(d, crowded_doc) == []


def test_d027_still_warns_a_far_label_without_a_leader(crowded_doc):
    d = vread.read(crowded_doc)
    s = next(x for x in d.pages[0].shapes.values() if x.master == "WaveSpan")
    s.data["Leader"] = ""
    vs = C.d027(d, crowded_doc)
    assert [v.severity for v in vs] == ["warn"] and "lane(s) away" in vs[0].message, [v.message for v in vs]
