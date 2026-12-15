"""A span label sits on its span's own lanes or right next to them (wave import), never lanes away.

Reported on a long multi-block document: the labels of spans on a block's bottom lane (a bus) were drawn three lanes up, on the free
side of a flat lane the span does not cover, joined by a leader that crossed the lanes between; another document had span labels a
lane above their boxes. A bus lane holds no label (its segments are filled: a span's text, drawn behind them, would be hidden), so a
span on the bottom bus lane, whose neighbour above is a bus too, has its label right below the lane, in room the diagram keeps above
its ruler. D027 warns a span label that is neither on its span's rows nor reaching the lane row right above / below them."""
import pytest

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork import preview as pv
from visiowork.vsdx import read as vread

from test_wave_r6 import _labels, _shift, _spans, imported

PITCH = 0.4


def _block(tag, dout):
    return [tag,
            ["wr", {"name": "clk_w", "wave": "p" + "." * 59, "period": 10},
             {"name": "rst_w_n", "end": 600, "runs": [[0, "1"]]},
             {"name": "full_w", "end": 600, "runs": [[0, "1"], [300, "0"]]}],
            ["rd", {"name": "clk_r", "wave": "p" + "." * 59, "period": 10},
             {"name": "rst_r_n", "end": 600, "runs": [[0, "1"], [20, "0"], [70, "1"]]},
             {"name": "busy_r", "end": 600, "runs": [[0, "0"], [20, "1"], [480, "0"]]},
             {"name": "slot_r", "end": 600, "runs": [[0, "=1"], [20, "=0"], [300, "=2"]]},
             {"name": "ptr_r", "end": 600, "runs": [[0, "=04"], [20, "=00"]] + [[100 + 20 * k, f"={k + 1:02x}"] for k in range(20)]},
             dout]]


# two IP blocks on a wide page (its text scaled up); the bottom lane of each a bus, its neighbour above a bus too. Spans compete for the
# rows: two on the bottom lane of IP_B, one on the bus above it, one long one on the flat lane above that; one on IP_A's bottom lane
# over segments that each show their value
PAGE = {"signal": [_block("IP_A", {"name": "dout_r", "end": 600, "runs": [[0, "=3e"], [20, "=4a"]] +
                                   [[100 + 20 * k, f"={0x4b + k:02x}"] for k in range(20)]}),
                   _block("IP_B", {"name": "dout_r", "end": 600, "runs": [[0, "=3e"], [20, "=4a"]]})],
        "visiowork": {"unit_ns": 1, "window_ns": [0, 600], "spans": [
            {"lanes": ["IP_A/rd/dout_r"], "start": 100, "end": 160, "label": "out of order (4b-4d)", "color": "#ff9999"},
            {"lanes": ["IP_B/rd/ptr_r"], "start": 20, "end": 70, "label": "queued: 3e-4d lost at a reset (ok)", "color": "#ffd966"},
            {"lanes": ["IP_B/rd/dout_r"], "start": 120, "end": 180, "label": "no bad word", "color": "#c6efce"},
            {"lanes": ["IP_B/rd/dout_r"], "start": 340, "end": 400, "label": "no bad word", "color": "#c6efce"},
            {"lanes": ["IP_B/rd/busy_r"], "start": 20, "end": 470, "label": "busy until aligned", "color": "#c6efce"}]}}


@pytest.fixture(scope="module")
def page_doc(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("label_lane")
    mp.setenv("VISIOWORK_NO_VISIO", "1")
    mp.setattr(cli, "OUT_DIR", str(tmp / "out"))
    doc, rc = imported(tmp, PAGE, "page", unit_in="0.04")
    mp.undo()
    assert rc == 0
    return doc


def _gap(bx, r):
    """Inches between a label's box and its span's rows (y up; 0 or less when they overlap)."""
    return max(r[1] - bx[3], bx[1] - r[3])


def test_every_span_label_is_on_or_next_to_its_own_lanes(page_doc):
    spans = _spans(page_doc)
    sc = pv.scene(page_doc, 1)
    seen = 0
    for t in _labels(sc, "txt_span"):
        r = C._span_rect(spans[t["sid"]])
        assert _gap(t["box"], r) <= PITCH + 0.01, (t["label"], t["box"], r)
        seen += 1
    assert seen == len(PAGE["visiowork"]["spans"])
    d = vread.read(page_doc)
    assert C.d027(d, page_doc) == []


def test_a_bottom_bus_lane_label_goes_right_below_it_clear_of_lines_and_ruler(page_doc):
    spans = _spans(page_doc)
    sc = pv.scene(page_doc, 1)
    d = vread.read(page_doc)
    rulers = [s.bbox() for s in d.pages[0].shapes.values() if s.data.get("Role") in ("WaveRuler", "WaveRulerTick")]
    for t in _labels(sc, "txt_span"):
        s = spans[t["sid"]]
        if s.data.get("Label") not in ("no bad word", "out of order (4b-4d)"):
            continue
        r, bx = C._span_rect(s), t["box"]
        assert s.data.get("LabelAt") == "below", (t["label"], s.data)
        assert r[1] - 0.15 <= bx[3] <= r[1] + 0.01, (t["label"], bx, r)            # right below its rows
        assert abs((bx[0] + bx[2]) / 2 - (r[0] + r[2]) / 2) < 0.05, (t["label"], bx, r)
        assert not any(min(bx[2], q[2]) > max(bx[0], q[0]) and min(bx[3], q[3]) > max(bx[1], q[1]) for q in rulers), (t["label"], bx)
    assert [v for v in C.d014(d, page_doc) if "span label" in v.message] == []
    assert [v for v in C.d021(d, page_doc) if v.severity == "error"] == []
    assert C.d025(d, page_doc) == []


def test_d027_warns_a_span_label_two_lanes_away(page_doc, tmp_path):
    doc = str(tmp_path / "moved.vsdx")
    with open(page_doc, "rb") as f, open(doc, "wb") as g:
        g.write(f.read())
    s = next(s for s in _spans(doc).values() if s.data.get("Label") == "busy until aligned")
    _shift(doc, s.id, 0.0, -2.5 * PITCH)                       # down to the ptr_r lane, past the slot_r lane right below the span
    vs = C.d027(vread.read(doc), doc)
    assert [v.severity for v in vs] == ["warn"] and "'busy until aligned'" in vs[0].message, [v.message for v in vs]
