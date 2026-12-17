"""A span label is its own text-only shape at the front of the page (0.6.8): a click on it selects it, a double-click edits it.

0.6.6 wrote the label as the WaveSpan's own text, but a span is sent to the back (its translucent fill sits behind the waveform), so
every lane / cell / diagram shape drawn after it is hit first: a click on the label selected the cell under it and a double-click
edited the cell's value. The builder now draws the span with no text and its label as a separate Text shape (Role WaveSpanLabel, no
fill, no line: hit only on its text) after everything else on the page, linked to its span by Shape Data LabelKey. Readers take the
label from that shape, else from the span's own text (pages built by 0.6.6 / 0.6.7), else from Shape Data Label (before 0.6.6).
Arrow (WaveEdge) labels were already in front of every cell of their diagram: they stay the arrow's own text."""
import json
import re
import zipfile

import pytest

from visiowork import __main__ as cli
from visiowork import check
from visiowork import com
from visiowork import preview as pv
from visiowork.model import Page, Shape, is_leader, wave_label
from visiowork.vsdx.read import read
from visiowork.wave import readback

COM_CALLS = ("apply", "read", "export_png", "page_names", "attach")
# two made-up IP blocks, each with a span over a flat lane, one over two lanes, and arrows (one elbow, one with a long label)
SRC = {"signal": [
    ["xfer_a", ["src", {"name": "clk", "wave": "p..........."}, {"name": "rst_n", "wave": "0..1........"}],
               ["dst", {"name": "data", "wave": "x.=.=.=.x...", "data": ["a", "b", "c"], "node": "..a...b"},
                       {"name": "valid", "wave": "0.1.....0...", "node": "........c"}]],
    ["xfer_b", ["src", {"name": "clk_b", "wave": "p..........."}, {"name": "q", "wave": "0..1..0.1...", "node": "...d..e"}],
               ["dst", {"name": "ack", "wave": "0....1.0....", "node": ".....f"}]]],
    "edge": ["a~>b setup", "b-|>c hold time", "d->e tq", "e-f gap"],
    "visiowork": {"unit_ns": 10, "spans": [
        {"lanes": ["xfer_a/dst/data"], "start": 4, "end": 7, "label": "burst", "color": "yellow"},
        {"lanes": ["xfer_a/dst/data", "xfer_a/dst/valid"], "start": 1, "end": 9, "label": "window", "color": "blue"},
        {"lanes": ["xfer_b/src/q"], "start": 2, "end": 5, "label": "q high", "color": "red"}]}}
LABELS = {"burst", "window", "q high"}
LONG = "an_edited_label_far_wider_than_its_span"


@pytest.fixture
def doc(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    for n in COM_CALLS:
        monkeypatch.setattr(com, n, lambda *a, _n=n, **k: pytest.fail(f"com.{_n} called on the vsdx path"))
    w = tmp_path / "w.json"
    w.write_text(json.dumps(SRC))
    d = str(tmp_path / "a.vsdx")
    assert cli.main(["page", "add", "--doc", d, "--name", "w", "--width", "14", "--height", "8"]) == 0
    assert cli.main(["wave", "import", "--doc", d, "--page", "1", "--wavedrom", str(w)]) == 0
    return d


def _page(path):
    return read(path).pages[0]


def _spans(pg):
    return [s for s in pg.shapes.values() if s.master == "WaveSpan"]


def _label_shapes(pg):
    return [s for s in pg.shapes.values() if s.data.get("Role") == "WaveSpanLabel"]


def _edit(src, dst, sid, text=None, drop=False):
    """A copy of `src` whose top-level shape `sid` shows `text` as its own plain text (None: no text of its own), or is deleted."""
    with zipfile.ZipFile(src) as z:
        items = [(i, z.read(i.filename)) for i in z.infolist()]
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for i, b in items:
            if i.filename == "visio/pages/page1.xml":
                x = b.decode("utf-8")
                m = re.search(r'(<Shape ID="%d"[^>]*>)(.*?</Shape>)(?=\s*<Shape ID=|\s*</Shapes>)' % sid, x, re.S)
                assert m is not None and "<Shapes>" not in m.group(2), sid
                if drop:
                    x = x[:m.start()] + x[m.end():]
                    x = re.sub(r'<Connect [^>]*(?:FromSheet|ToSheet)="%d"[^>]*/>' % sid, "", x)
                else:
                    body = re.sub(r"<Text>.*?</Text>|<Text\s*/>", "", m.group(2), flags=re.S)
                    if text is not None:
                        body = re.sub(r"(</Shape>)$", f"<Text>{text}\n</Text>\\1", body)
                    x = x[:m.start()] + m.group(1) + body + x[m.end():]
                b = x.encode("utf-8")
            z.writestr(i, b)
    return dst


def _label_of(pg, span):
    key = span.data.get("LabelKey")
    got = [t for t in _label_shapes(pg) if key and t.data.get("LabelKey") == key]
    assert len(got) == 1, (span.id, key, [t.data for t in _label_shapes(pg)])
    return got[0]


def test_span_label_is_its_own_shape_in_front_of_everything(doc):
    pg = _page(doc)
    order = list(pg.shapes)                               # page order = z order (later = in front)
    spans = _spans(pg)
    assert {s.data.get("Label") for s in spans} == LABELS
    labels = _label_shapes(pg)
    assert sorted(t.text.strip() for t in labels) == sorted(LABELS)
    for s in spans:
        assert (s.text or "").strip() == "", f"span {s.data['Label']!r} still shows text of its own"
        t = _label_of(pg, s)
        assert t.text.strip() == s.data["Label"] and t.master == "Text"
    front = {t.id for t in labels}
    first = min(order.index(i) for i in front)
    # a leader (0.6.12: a 1-D line glued to its label, dropped after it) only touches the label's edge: it takes no click off the text
    behind = [pg.shapes[i] for i in order[first:] if i not in front and not is_leader(pg.shapes[i])]
    assert not behind, f"shapes drawn in front of a span label: {[(s.id, s.master) for s in behind]}"
    others = [s for s in pg.shapes.values() if s.id not in front and not is_leader(s)]
    assert any(s.master == "WaveBlock" for s in others) and max(order.index(s.id) for s in others) < first


def test_label_shape_is_text_only_in_the_span_label_look(doc):
    P = pv._Page(doc, 1)
    for s in _spans(P.pg):
        t = _label_of(P.pg, s)
        v, sv = P.vals(t.id), P.vals(s.id)
        assert v.get("FillPattern") == "0" and v.get("LinePattern") == "0", v
        for k in ("Character/0/Font", "Character/0/Size", "VerticalAlign"):
            assert v.get(k) == sv.get(k), (k, v.get(k), sv.get(k))
        assert v.get("TextBkgnd") == "0"                 # no text background (0.6.11; white before)
        assert v.get("Character/0/Color") in ("#000000", "0")
        assert v.get("Paragraph/0/HorzAlign") == "1"
        for k in ("LeftMargin", "RightMargin", "TopMargin", "BottomMargin"):
            assert abs(float(v[k]) - 4 / 72) < 1e-6, (k, v[k])
        # 0.6.12: as wide as Visio composes its text (TEXTWIDTH, its margins included): at least the box the span's text cells keep
        assert abs(float(v["Width"]) - float(sv["TxtWidth"])) < 1e-3 and abs(float(v["Height"]) - float(sv["TxtHeight"])) < 1e-6


def test_preview_draws_the_label_where_the_span_text_was(doc):
    """The label shape sits exactly where the span's own text block was drawn (the span keeps its text cells, no text): the preview
    is the same."""
    P = pv._Page(doc, 1)
    sc = pv.shared_scene(doc, 1)
    got = {t["sid"]: t for t in sc.items if t.get("tag") == "txt_span"}
    assert not [t for t in sc.items if t.get("tag") == "txt_textbox" and t.get("s", "").strip() in LABELS]
    for s in _spans(P.pg):
        want = pv.label_layout(P, s, s.data["Label"])
        t = got[s.id]
        assert t["label"] == s.data["Label"] and t["lid"] == _label_of(P.pg, s).id
        assert all(abs(a - b) < 1e-3 for a, b in zip(t["box"], want[0])), (t["box"], want[0])
        assert abs(t["size"] - want[2]) < 1e-6


def test_arrow_labels_are_in_front_of_every_cell_under_them(doc):
    """Arrow labels stay the arrow's own text: the WaveEdge is drawn after every cell of its diagram, and nothing drawn after it
    overlaps its label (a click on the label hits the arrow)."""
    pg = _page(doc)
    order = list(pg.shapes)
    sc = pv.shared_scene(doc, 1)
    edges = {t["sid"]: t["box"] for t in sc.items if t.get("tag") == "txt_edge"}
    assert {pg.shapes[i].text.strip() for i in edges} == {"setup", "hold time", "tq", "gap"}
    for eid, bx in edges.items():
        under = [s for s in pg.shapes.values() if not s.one_d and s.data.get("Role") != "WaveSpanLabel"
                 and _hit(s.bbox(), bx)]
        assert under and all(order.index(s.id) < order.index(eid) for s in under), \
            [(s.id, s.master) for s in under if order.index(s.id) > order.index(eid)]
        later = [s for s in pg.shapes.values() if order.index(s.id) > order.index(eid) and not s.one_d and _hit(s.bbox(), bx)]
        assert not later, [(s.id, s.master, s.text) for s in later]


def _hit(a, b) -> bool:
    return min(a[2], b[2]) - max(a[0], b[0]) > 0.005 and min(a[3], b[3]) - max(a[1], b[1]) > 0.005


def test_readback_preview_and_check_read_the_edited_label_shape(doc, tmp_path):
    pg = _page(doc)
    s = next(x for x in _spans(pg) if x.data["Label"] == "burst")
    e = _edit(doc, str(tmp_path / "e.vsdx"), _label_of(pg, s).id, "burst edited")
    assert sorted(x.label for x in readback.to_wavedoc(read(e).pages[0]).spans) == ["burst edited", "q high", "window"]
    got = {t["sid"]: t["label"] for t in pv.shared_scene(e, 1).items if t.get("tag") == "txt_span"}
    assert got[s.id] == "burst edited"
    assert wave_label(read(e).pages[0].shapes[s.id], read(e).pages[0]) == "burst edited"
    long_ = _edit(doc, str(tmp_path / "l.vsdx"), _label_of(pg, s).id, LONG)
    d011 = [v.message for v in check.check(long_).violations if v.rule in ("D011", "D021")]
    assert [m for m in d011 if LONG in m], d011


def test_deleted_label_shape_falls_back_to_the_span_text_then_prop_label(doc, tmp_path):
    pg = _page(doc)
    s = next(x for x in _spans(pg) if x.data["Label"] == "burst")
    lid = _label_of(pg, s).id
    gone = _edit(doc, str(tmp_path / "gone.vsdx"), lid, drop=True)
    assert lid not in read(gone).pages[0].shapes
    assert "burst" in [x.label for x in readback.to_wavedoc(read(gone).pages[0]).spans]       # Prop.Label
    old = _edit(gone, str(tmp_path / "old.vsdx"), s.id, "old text")                            # a 0.6.6 / 0.6.7 page: span text
    assert "old text" in [x.label for x in readback.to_wavedoc(read(old).pages[0]).spans]
    got = {t["sid"]: t["label"] for t in pv.shared_scene(old, 1).items if t.get("tag") == "txt_span"}
    assert got[s.id] == "old text"
    empty = _edit(doc, str(tmp_path / "empty.vsdx"), lid, "")                                   # label shape emptied
    assert "burst" in [x.label for x in readback.to_wavedoc(read(empty).pages[0]).spans]


def test_wave_label_follows_the_link():
    sp = Shape(1, "WaveSpan.1", "WaveSpan", "", {"Label": "rst", "LabelKey": "k1"}, {}, (0, 0), (1, 1), True, 1)
    lb = Shape(2, "Text.2", "Text", "reset window\n", {"Role": "WaveSpanLabel", "LabelKey": "k1"}, {}, (0, 0), (1, 0.2), False, 1)
    other = Shape(3, "Text.3", "Text", "other", {"Role": "WaveSpanLabel", "LabelKey": "k2"}, {}, (0, 0), (1, 0.2), False, 1)
    pg = Page(1, "w", 10, 5, {1: sp, 2: lb, 3: other})
    assert wave_label(sp, pg) == "reset window"
    assert wave_label(sp) == "rst"                        # no page: the span alone (its text, else Prop.Label)
    del pg.shapes[2]
    assert wave_label(sp, pg) == "rst"
    sp.text = "own text"
    assert wave_label(sp, pg) == "own text"
