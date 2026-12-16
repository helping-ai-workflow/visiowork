"""Round-7 review, waveform import (a blind review of a multi-page document built with v0.6.x: run lanes, lane `marks`, edges, spans;
wide pages with two IP blocks each, every block split into clock-domain groups, a reset span over every lane of its group):
1 a span label stays over its span's time range (the x axis is time: a label beside its span sits over another time);
2 a fractional mark (or one on a fractional cell boundary) is glued at its time, not at the page origin;
3 a span on a lane that holds one value for the whole window covers that lane's row, not the whole block;
4 no span label is covered by another span's fill."""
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
from visiowork.wave import struct as st

from test_wave_r6 import PAGE, _labels, _shift, _spans, _tamper, imported


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def _errs(doc, fn):
    return [v for v in fn(vread.read(doc), doc) if v.severity == "error"]


def _copy(src, dst):
    with open(src, "rb") as f, open(dst, "wb") as g:
        g.write(f.read())
    return str(dst)


@pytest.fixture(scope="module")
def page_doc(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("r7")
    mp.setenv("VISIOWORK_NO_VISIO", "1")
    mp.setattr(cli, "OUT_DIR", str(tmp / "out"))
    doc, _ = imported(tmp, PAGE, "page")
    mp.undo()
    return doc


# ---------------------------------------------------------------- 1: a span label stays over its span's time range
OVERHANG = 0.15        # D021: inches a span label may run past either end of its span


def _label_ok(t, r, at=""):
    """Over its span's time range: within OVERHANG of the span's ends, or (placed above / below the span's rows) centred on it."""
    bx = t["box"]
    xc = (bx[0] + bx[2]) / 2
    if at in ("above", "below"):
        return abs(xc - (r[0] + r[2]) / 2) < 0.05
    return r[0] - 1e-6 <= xc <= r[2] + 1e-6 and bx[0] >= r[0] - OVERHANG and bx[2] <= r[2] + OVERHANG


def test_every_span_label_stays_over_its_span_time_range(page_doc):
    sc = pv.scene(page_doc, 1)
    spans = _spans(page_doc)
    for t in _labels(sc, "txt_span"):
        s = spans[t["sid"]]
        if s.data.get("Leader") in ("1", "1.0"):
            continue
        r = C._span_rect(s)
        assert _label_ok(t, r, s.data.get("LabelAt", "")), (t["label"], t["box"], r)
    assert _errs(page_doc, C.d021) == [] and _errs(page_doc, C.d011) == []


# the reported case: a 20 ns span over a pulse, labelled; the lane is high in the span and low right after it
EARLY = {"signal": [["IP_A",
                     ["master", {"name": "clk_s", "wave": "p" + "." * 39, "period": 10},
                      {"name": "event_s", "runs": [[0, "0"], [191, "1"], [211, "0"]]},
                      {"name": "nrz_s", "runs": [[0, "0"], [120, "1"], [330, "0"]]}],
                     ["slave", {"name": "clk_d", "wave": "n" + "." * 26, "period": 15},
                      {"name": "ping_d", "runs": [[0, "0"], [85, "1"], [225, "0"]]}]]],
         "visiowork": {"unit_ns": 1, "window_ns": [0, 400], "spans": [
             {"lanes": ["IP_A/master/event_s"], "start": 191, "end": 211, "label": "earlier event", "color": "#ccccff"},
             {"lanes": ["IP_A/master/nrz_s"], "start": 300, "end": 312, "label": "metastability", "color": "#ffcc99"}]}}


def test_a_label_wider_than_its_span_is_never_moved_sideways_in_time(env):
    doc, _ = imported(env, EARLY, "early")
    sc = pv.scene(doc, 1)
    spans = _spans(doc)
    for t in _labels(sc, "txt_span"):
        r = C._span_rect(spans[t["sid"]])
        assert _label_ok(t, r, spans[t["sid"]].data.get("LabelAt", "")), (t["label"], t["box"], r)
    assert _errs(doc, C.d021) == []


def test_a_one_word_label_that_cannot_fit_goes_centred_above_or_below_its_span(env):
    doc, _ = imported(env, EARLY, "above")
    sc = pv.scene(doc, 1)
    s = next(s for s in _spans(doc).values() if s.data.get("Label") == "metastability")
    t = next(x for x in _labels(sc, "txt_span") if x["sid"] == s.id)
    r, bx = C._span_rect(s), t["box"]
    assert s.data.get("LabelAt") in ("above", "below"), s.data
    assert abs((bx[0] + bx[2]) / 2 - (r[0] + r[2]) / 2) < 0.05, (bx, r)            # centred on the span's time range
    if s.data["LabelAt"] == "above":
        assert r[3] - 0.01 <= bx[1] <= r[3] + 0.15, (bx, r)                       # right above its rows
    else:
        assert r[1] - 0.15 <= bx[3] <= r[1] + 0.01, (bx, r)
    assert _errs(doc, C.d021) == []


def test_d021_errors_a_span_label_whose_centre_is_outside_its_span(page_doc, tmp_path):
    doc = _copy(page_doc, tmp_path / "side.vsdx")
    s = next(s for s in _spans(doc).values() if s.data.get("Label") == "ping and pong both high")
    t = next(x for x in _labels(pv.scene(doc, 1), "txt_span") if x["sid"] == s.id)
    r = C._span_rect(s)
    _shift(doc, s.id, r[2] + 0.05 - t["box"][0], 0.0)                     # beside the span, in its rows: over a later time
    msgs = [v.message for v in _errs(doc, C.d021)]
    assert any("'ping and pong both high'" in m and "time" in m for m in msgs), msgs


def test_d021_errors_a_span_label_overhanging_onto_an_edge(page_doc, tmp_path):
    doc = _copy(page_doc, tmp_path / "over.vsdx")
    s = next(s for s in _spans(doc).values() if s.data.get("Label") == "violation: pulse < 2 cycles")
    t = next(x for x in _labels(pv.scene(doc, 1), "txt_span") if x["sid"] == s.id)
    r = C._span_rect(s)
    # its centre just inside the span's end: the box runs ~1 in past it, over event_d's fall at 115 ns
    _shift(doc, s.id, r[2] - 0.02 - (t["box"][0] + t["box"][2]) / 2, (r[1] + r[3]) / 2 - (t["box"][1] + t["box"][3]) / 2)
    msgs = [v.message for v in _errs(doc, C.d021)]
    assert any("'violation: pulse < 2 cycles'" in m and "past" in m for m in msgs), msgs


def test_d021_errors_a_label_out_of_its_rows_without_a_placement_mark(env, tmp_path):
    doc, _ = imported(env, EARLY, "mark")
    s = next(s for s in _spans(doc).values() if s.data.get("Label") == "metastability")
    with zipfile.ZipFile(doc) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    x = parts["visio/pages/page1.xml"].decode()
    x2 = re.sub(r'(<Row N="LabelAt">.*?<Cell N="Value" V=")(above|below)"', r'\1"', x, flags=re.S)
    assert x2 != x
    parts["visio/pages/page1.xml"] = x2.encode()
    with zipfile.ZipFile(doc, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in parts.items():
            z.writestr(n, b)
    msgs = [v.message for v in _errs(doc, C.d021)]
    assert any("'metastability'" in m and "rows" in m for m in msgs), msgs


# ---------------------------------------------------------------- 2: a mark at a non-integer time
def _marks(ma, mb, extra=None):
    return {"signal": [{"name": "a", "runs": [[0, "0"], [100, "1"], [300, "0"]], "marks": {"a": ma}},
                       {"name": "b", "runs": [[0, "0"], [150.5, "1"], [250, "0"]], "marks": {"b": mb}},
                       {"name": "c", "runs": [[0, "1"], [320, "0"]]}],
            "edge": ["a->b ack"], "visiowork": {"unit_ns": 1, "window_ns": [0, 400], **(extra or {})}}


@pytest.mark.parametrize("ma, mb", [(200.5, 260), (200.25, 260.75), (120, 150.5), (100.5, 400)])
def test_a_fractional_mark_is_glued_at_its_time(env, ma, mb):
    doc, _ = imported(env, _marks(ma, mb), "m")
    d = vread.read(doc)
    e = next(s for s in d.pages[0].shapes.values() if s.master == "WaveEdge")
    x0, x1 = e.verts[0][0], e.verts[-1][0]
    origin = min(s.bbox()[0] for s in d.pages[0].shapes.values() if s.master == "WaveBlock")
    # the time origin is the cells' left edge; 0.065 in per ns
    assert abs(x0 - (origin + ma * 0.065)) < 0.02, (x0, origin, ma)
    assert abs(x1 - (origin + mb * 0.065)) < 0.02, (x1, origin, mb)
    assert [v.message for v in C.d020(d)] == []
    assert [v for v in C.d010(d) if v.severity == "error"] == []


# ---------------------------------------------------------------- 3: a span on a lane holding one value
def _lane_rows(doc):
    p = vread.read(doc).pages[0]
    out = {}
    for dg in st.diagrams(p):
        for ln in st.live_lanes(p, dg):
            g = json.loads(ln.data.get("Group") or "[]")
            out["/".join(g + [ln.data.get("Lane") or st.lane_name(p, ln)])] = ln.bbox()
    return out


def _quiet_page():
    p = copy.deepcopy(PAGE)
    for blk in p["signal"]:
        for grp in blk[1:]:
            for ln in grp[1:]:
                if ln["name"] == "rst_s_n":
                    ln["runs"] = [[0, "0"]]                          # a reset that never moves in the window
    p["visiowork"]["spans"] = [s for s in p["visiowork"]["spans"] if not s["label"].startswith("rst_")] + [
        {"lanes": ["IP_A/master/rst_s_n"], "start": 0, "end": 400, "label": "held in reset", "color": "#ffcccc"},
        {"lanes": ["IP_B/master/rst_s_n"], "start": 100, "end": 200, "label": "still held", "color": "#ffcccc"}]
    return p


def test_a_span_on_a_one_value_lane_covers_only_its_row(env):
    src = env / "quiet.json"
    src.write_text(json.dumps(_quiet_page()))
    doc = str(env / "quiet.vsdx")
    cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--check", "warn", "--unit-in", "0.065"])
    rows = _lane_rows(doc)
    spans = {s.data.get("Label"): C._span_rect(s) for s in _spans(doc).values()}
    for label, lane in (("held in reset", "IP_A/master/rst_s_n"), ("still held", "IP_B/master/rst_s_n")):
        r, b = spans[label], rows[lane]
        assert abs(r[1] - b[1]) < 0.02 and abs(r[3] - b[3]) < 0.02, (label, r, b)
    assert [v for v in C.d026(vread.read(doc)) if v.severity == "error"] == []


def test_a_reset_span_widens_to_its_clock_domain_group_not_the_block(env):
    p = copy.deepcopy(PAGE)
    p["visiowork"]["spans"] = [{"lanes": ["IP_A/slave/rst_d_n"], "start": 0, "end": 52, "label": "rst_d_n = 0", "color": "#ff9999"}]
    src = env / "dom.json"
    src.write_text(json.dumps(p))
    doc = str(env / "dom.vsdx")
    cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--check", "warn", "--unit-in", "0.065"])
    rows = _lane_rows(doc)
    r = C._span_rect(next(iter(_spans(doc).values())))
    top, bot = rows["IP_A/slave/clk_d"], rows["IP_A/slave/pong_q"]
    assert abs(r[3] - top[3]) < 0.02 and abs(r[1] - bot[1]) < 0.02, (r, top, bot)       # the slave group's rows, not the master's
    assert [v for v in C.d026(vread.read(doc)) if v.severity == "error"] == []


def _set_prop(doc, sid, name, value):
    """Set Shape Data `name` of shape `sid` (as stored) to `value`."""
    from xml.sax.saxutils import escape
    with zipfile.ZipFile(doc) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    x = parts["visio/pages/page1.xml"].decode()
    m = re.search(rf'<Shape ID="{sid}".*?</Shape>', x, re.S)
    body, n = re.subn(rf'(<Row N="{name}">.*?<Cell N="Value" V=")[^"]*"', lambda g: g.group(1) + escape(value, {'"': "&quot;"}) + '"',
                      m.group(0), count=1, flags=re.S)
    assert n == 1
    parts["visio/pages/page1.xml"] = (x[:m.start()] + body + x[m.end():]).encode()
    with zipfile.ZipFile(doc, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in parts.items():
            z.writestr(k, v)


def test_d026_errors_a_span_whose_box_covers_other_lanes(page_doc, tmp_path):
    doc = _copy(page_doc, tmp_path / "wide.vsdx")
    p = vread.read(doc).pages[0]
    s = next(s for s in p.shapes.values() if s.master == "WaveSpan" and s.data.get("Label") == "rst_s_n = 0")
    assert json.loads(s.data["Lanes"])[0] == "IP_A/master/clk_s" and len(json.loads(s.data["Lanes"])) == 5
    assert [v for v in C.d026(vread.read(doc)) if v.severity == "error"] == []
    _set_prop(doc, s.id, "Lanes", json.dumps(["IP_A/master/rst_s_n"]))     # one lane, its box over the whole group: the reported look
    msgs = [v.message for v in C.d026(vread.read(doc)) if v.severity == "error"]
    assert any("'rst_s_n = 0'" in m and "rows" in m for m in msgs), msgs


def test_d026_errors_a_reset_span_widened_over_the_whole_block(env, monkeypatch):
    from visiowork.wave import style
    from visiowork.wave.model import lane_path, span_lane_index

    def old(doc, roles):                  # v0.6.0: widened to the OUTERMOST group (the IP block), a quiet reset included
        for s in doc.spans:
            idx = span_lane_index(doc, s)
            if idx and not s.exact and all(roles.get(doc.lanes[i].name) == "reset" for i in idx):
                g = {doc.lanes[i].group[0] for i in idx if doc.lanes[i].group}
                s.lanes, s.widened = [lane_path(ln) for ln in doc.lanes if ln.group and ln.group[0] in g], True
    monkeypatch.setattr(style, "widen_reset_spans", old)
    src = env / "old.json"
    src.write_text(json.dumps(_quiet_page()))
    doc = str(env / "old.vsdx")
    cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--check", "warn", "--unit-in", "0.065"])
    msgs = [v.message for v in C.d026(vread.read(doc)) if v.severity == "error"]
    assert any("'held in reset'" in m and "groups" in m for m in msgs), msgs


# ---------------------------------------------------------------- 4: no label under another span's fill
COVER = {"signal": [["IP_A",
                     ["master", {"name": "clk_s", "wave": "p" + "." * 39, "period": 10},
                      {"name": "rst_s_n", "runs": [[0, "0"], [40, "1"]]},
                      {"name": "event_s", "runs": [[0, "0"], [60, "1"], [70, "0"]]},
                      {"name": "nrz_s", "runs": [[0, "0"], [70, "1"], [210, "0"]]}]]],
         "visiowork": {"unit_ns": 1, "window_ns": [0, 400], "spans": [
             {"lanes": ["IP_A/master/clk_s", "IP_A/master/nrz_s"], "start": 0, "end": 40, "label": "rst_s_n = 0", "color": "#ff9999",
              "exact": True},
             {"lanes": ["IP_A/master/clk_s", "IP_A/master/event_s"], "start": 0, "end": 40, "label": "clocks run, nothing moves",
              "color": "#ccffcc"}]}}


def _covered(doc):
    """[(label, covering span label)] of every span label under the fill of a span drawn in front of its own span."""
    p = vread.read(doc).pages[0]
    z = {sid: k for k, sid in enumerate(p.shapes)}
    spans = {s.id: s for s in p.shapes.values() if s.master == "WaveSpan"}
    out = []
    for t in _labels(pv.scene(doc, 1), "txt_span"):
        for o in spans.values():
            if o.id == t["sid"] or z[o.id] < z[t["sid"]]:
                continue
            r, bx = C._span_rect(o), t["box"]
            if min(bx[2], r[2]) - max(bx[0], r[0]) > 0.01 and min(bx[3], r[3]) - max(bx[1], r[1]) > 0.01:
                out.append((t["label"], o.data.get("Label")))
    return out


def test_no_span_label_is_covered_by_another_span(env):
    doc, _ = imported(env, COVER, "cover")
    assert _covered(doc) == []
    assert [v for v in C.d025(vread.read(doc), doc) if v.severity == "error"] == []


def _as_067(doc, sid):
    """The page as 0.6.6 / 0.6.7 built it for span sid: its label shape deleted, the label the span's own text."""
    pg = vread.read(doc).pages[0]
    lab = span_label_shape(pg, pg.shapes[sid])
    with zipfile.ZipFile(doc) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    x = parts["visio/pages/page1.xml"].decode()
    m = re.search(rf'<Shape ID="{lab.id}".*?</Shape>', x, re.S)
    x = x[:m.start()] + x[m.end():]
    m = re.search(rf'<Shape ID="{sid}".*?</Shape>', x, re.S)
    body = re.sub(r"<Text>.*?</Text>|<Text\s*/>", "", m.group(0), flags=re.S).replace("</Shape>", f"<Text>{lab.text}</Text></Shape>")
    parts["visio/pages/page1.xml"] = (x[:m.start()] + body + x[m.end():]).encode()
    with zipfile.ZipFile(doc, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in parts.items():
            z.writestr(n, b)


@pytest.mark.parametrize("old", [True, False])
def test_d025_errors_a_label_under_another_span(env, old):
    """A label that is its span's own text (0.6.6 / 0.6.7), moved under a span drawn in front of its own, is covered (error); a
    label shape (0.6.8) is in front of every span: moved there, it is not."""
    doc, _ = imported(env, COVER, "under")
    spans = _spans(doc)
    s = next(s for s in spans.values() if s.data.get("Label") == "rst_s_n = 0")
    o = next(s for s in spans.values() if s.data.get("Label") != "rst_s_n = 0")
    if old:
        _as_067(doc, s.id)
    t = next(x for x in _labels(pv.scene(doc, 1), "txt_span") if x["sid"] == s.id)
    r = C._span_rect(o)
    _shift(doc, s.id, (r[0] + r[2]) / 2 - (t["box"][0] + t["box"][2]) / 2, (r[1] + r[3]) / 2 - (t["box"][1] + t["box"][3]) / 2)
    t = next(x for x in _labels(pv.scene(doc, 1), "txt_span") if x["sid"] == s.id)
    assert C._span_rect(o)[0] <= (t["box"][0] + t["box"][2]) / 2 <= C._span_rect(o)[2]      # it was moved over the other span
    msgs = [v.message for v in C.d025(vread.read(doc), doc) if v.severity == "error"]
    assert any("'rst_s_n = 0'" in m and "covered" in m for m in msgs) == old, msgs
