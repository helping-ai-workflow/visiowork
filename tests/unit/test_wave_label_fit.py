"""0.6.12: a label never wraps by accident in Visio, and a span label's leader is a glued 1-D line (wave import).

1 Reported in real Visio: a span label broke over two lines, even inside one word. The label shape's width came from the builder's own
  estimate (0.55 em a character + 0.08 in), narrower than Arial's real advance widths and than the shape's own 4 pt + 4 pt margins.
  The estimate is now Arial's advance widths with a safety factor (never below the old one) plus the shape's margins, the label
  shape's Width is the formula GUARD(TEXTWIDTH(TheText)) (Visio sizes it to the text it composes), an arrow label's TxtWidth too, and
  a label drawn on two lines carries an explicit line break (no width-driven wrap).
2 A leader (a label lanes away from its span) was a Text shape drawing a line as its geometry: moving the label left the line behind.
  It is now a 1-D line (Role WaveLeader) glued at its begin to a connection point of the label shape and at its end to a connection
  point of the span's cell, so it follows the label and the waveform. A page built before 0.6.12 (a Text-shape leader) still reads."""
import json
import math
import re
import zipfile

import pytest

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork import preview as pv
from visiowork import textw
from visiowork.model import span_label_shape, wave_label
from visiowork.vsdx import read as vread
from visiowork.vsdx.package import Doc
from visiowork.wave import build, readback

from test_wave_label_group import CROWDED, TOUCH
from test_wave_r6 import LEADER, _errors, _labels, _spans, _tamper, imported

# Arial advance widths (1/1000 em) of the characters used below (Arial / Liberation Sans, metric-compatible)
ARIAL = {"x": 500, "i": 222, "u": 556, "p": 556, "h": 556, "a": 556, "n": 556, "t": 278, "o": 556, "m": 833, "W": 944, "M": 833, "R": 722, "E": 667, "_": 556,
         "D": 722, "A": 667, "T": 611, "I": 278}
PAD = 2 * 4 / 72                  # the span label shape's 4 pt left + right margins


def _arial_in(word, size):
    return sum(ARIAL[c] for c in word) / 1000 * size / 72


@pytest.mark.parametrize("word", ["maximum", "WRITE_MEM", "MMMMWWWW", "DATA_WMM"])
def test_the_label_estimate_holds_a_long_word_in_arial(word):
    for size in (8.0, 9.0, 13.5):
        w, _ = build._label_wh(word, size)
        assert w >= _arial_in(word, size) * 1.1, (word, size, w, _arial_in(word, size))      # the box it is placed by
        assert textw.text_w(word, size) >= _arial_in(word, size) * 1.1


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
def touch_doc(tmp_path_factory):
    return _build(tmp_path_factory, TOUCH, "touch", "0.04")


@pytest.fixture(scope="module")
def leader_doc(tmp_path_factory):
    return _build(tmp_path_factory, LEADER, "leader", "0.4")


@pytest.fixture(scope="module")
def crowded_doc(tmp_path_factory):
    return _build(tmp_path_factory, CROWDED, "crowded", "0.065")


EDGES = {"signal": [{"name": "req", "wave": "0.1.....0...", "node": "..a"},
                    {"name": "ack", "wave": "0....1..0...", "node": ".....b"}],
         "edge": ["a~>b WRITE_MEM handshake"]}


@pytest.fixture(scope="module")
def edge_doc(tmp_path_factory):
    return _build(tmp_path_factory, EDGES, "edges", "0.4")


def _shape_xml(path, sid) -> str:
    with zipfile.ZipFile(path) as z:
        x = z.read("visio/pages/page1.xml").decode()
    return re.search(rf'<Shape ID="{sid}".*?</Shape>', x, re.S).group(0)


def _cell(xml, name):
    m = re.search(rf'<Cell N="{name}"([^>]*)/?>', xml)
    return dict(re.findall(r'(\w+)="([^"]*)"', m.group(1))) if m else {}


def _label_shapes(doc):
    pg = vread.read(doc).pages[0]
    return pg, [(s, span_label_shape(pg, s)) for s in pg.shapes.values() if s.master == "WaveSpan"]


def test_a_span_label_shape_is_as_wide_as_its_text(touch_doc):
    pg, pairs = _label_shapes(touch_doc)
    assert pairs
    for s, lab in pairs:
        assert lab is not None
        c = _cell(_shape_xml(touch_doc, lab.id), "Width")
        assert "TEXTWIDTH(TheText)" in c.get("F", ""), c
        # the stored width (what readers see before Visio recalculates) holds the text at Arial's widths and the margins
        text = lab.text
        size = float(_cell(_shape_xml(touch_doc, lab.id), "Size").get("V") or 0) * 72 or build.label_font()
        widest = max(text.split("\n"), key=len)
        assert float(c["V"]) >= textw.text_w(widest, size) + PAD, (text, c)


def test_a_two_line_label_breaks_explicitly(touch_doc):
    pg, pairs = _label_shapes(touch_doc)
    two = [lab for _, lab in pairs if lab is not None and "\n" in lab.text]
    assert two, [lab.text for _, lab in pairs]
    for lab in two:
        lines = lab.text.split("\n")
        assert len(lines) == 2 and all(lines), lab.text
    # readers still see the label as written in the source (one line)
    got = {wave_label(s, pg) for s, _ in pairs}
    assert {"first beat", "second beat", "idle"} <= got, got
    wd = readback.to_wavedoc(vread.read(touch_doc).pages[0])
    assert {"first beat", "second beat", "idle"} <= {s.label for s in wd.spans}
    sc = pv.scene(touch_doc, 1)
    t = next(x for x in _labels(sc, "txt_span") if x["label"] == "second beat")
    assert t["s"].count("\n") == 1


def test_an_arrow_label_block_is_as_wide_as_its_text(edge_doc):
    pg = vread.read(edge_doc).pages[0]
    e = next(s for s in pg.shapes.values() if s.master == "WaveEdge" and s.data.get("Role") != "WaveLeader")
    c = _cell(_shape_xml(edge_doc, e.id), "TxtWidth")
    assert "TEXTWIDTH(TheText)" in c.get("F", ""), c
    assert float(c["V"]) >= textw.text_w("WRITE_MEM handshake", build.label_font()) + PAD, c


# ---------------------------------------------------------------- 2: the leader is glued
def _leaders(doc):
    pg = vread.read(doc).pages[0]
    return pg, [s for s in pg.shapes.values() if s.data.get("Role") == "WaveLeader"]


@pytest.mark.parametrize("which", ["leader_doc", "crowded_doc"])
def test_a_leader_is_a_1d_line_glued_to_the_label_and_the_span(which, request):
    doc = request.getfixturevalue(which)
    pg, leaders = _leaders(doc)
    assert len(leaders) == 1
    ld = leaders[0]
    assert ld.one_d, ld
    span = next(s for s in pg.shapes.values() if s.master == "WaveSpan")
    lab = span_label_shape(pg, span)
    ends = {c.end: c for c in pg.connects if c.connector_id == ld.id}
    assert set(ends) == {"begin", "end"}, ends
    assert ends["begin"].to_id == lab.id, (ends, lab.id)
    cell = pg.shapes[ends["end"].to_id]
    assert "Mat" in cell.user, cell                       # a waveform cell
    xml = _shape_xml(doc, ld.id)
    assert f"Sheet.{lab.id}!Connections." in _cell(xml, "BeginX").get("F", "")
    assert f"Sheet.{cell.id}!Connections." in _cell(xml, "EndX").get("F", "")
    # drawn from the label's box to the span's rows (page inches)
    bx = lab.bbox()
    b = (float(_cell(xml, "BeginX")["V"]), float(_cell(xml, "BeginY")["V"]))
    e = (float(_cell(xml, "EndX")["V"]), float(_cell(xml, "EndY")["V"]))
    assert bx[0] - 0.01 <= b[0] <= bx[2] + 0.01 and bx[1] - 0.02 <= b[1] <= bx[3] + 0.02, (b, bx)
    r = C._span_rect(span)
    assert r[0] - 0.01 <= e[0] <= r[2] + 0.01 and r[1] - 0.01 <= e[1] <= r[3] + 0.01, (e, r)
    # no line of its own besides the 1-D line: not an arrow, not an arrow label
    assert not (ld.text or "").strip()
    assert C.d010(vread.read(doc)) == []
    assert _errors(doc, "D021") == []
    assert any(i.get("tag") == "leader" and i.get("sid") == ld.id for i in pv.scene(doc, 1).items)
    assert not any(i.get("tag") == "edge" and i.get("sid") == ld.id for i in pv.scene(doc, 1).items)


def test_moving_the_label_moves_the_leader(leader_doc, tmp_path):
    doc = str(tmp_path / "moved.vsdx")
    with open(leader_doc, "rb") as f, open(doc, "wb") as g:
        g.write(f.read())
    pg, (ld,) = _leaders(doc)
    lab = span_label_shape(pg, next(s for s in pg.shapes.values() if s.master == "WaveSpan"))
    b0 = (float(_cell(_shape_xml(doc, ld.id), "BeginX")["V"]), float(_cell(_shape_xml(doc, ld.id), "BeginY")["V"]))
    e0 = (float(_cell(_shape_xml(doc, ld.id), "EndX")["V"]), float(_cell(_shape_xml(doc, ld.id), "EndY")["V"]))
    _tamper(doc, lab.id, "PinX", lab.pin[0] + 0.5)
    _tamper(doc, lab.id, "PinY", lab.pin[1] + 0.25)
    # evaluate the leader's stored glue formulas against the page as it now stands (what Visio does when a glued shape moves)
    import types
    import xml.etree.ElementTree as ET
    from visiowork.vsdx.recalc import Stats, _Eval, _Page
    from visiowork.vsdx.xml import V
    d = Doc(doc, existing=True)
    pg_ = d.pages[0]
    root = ET.fromstring(d.parts[pg_.part])
    ev = _Eval(_Page(d, types.SimpleNamespace(shapes=root.find(V + "Shapes").findall(V + "Shape")), pg_.sheet), Stats())
    sid = str(ld.id)
    b1 = (float(ev.cell(sid, "BeginX")), float(ev.cell(sid, "BeginY")))
    e1 = (float(ev.cell(sid, "EndX")), float(ev.cell(sid, "EndY")))
    assert math.isclose(b1[0] - b0[0], 0.5, abs_tol=1e-6) and math.isclose(b1[1] - b0[1], 0.25, abs_tol=1e-6), (b0, b1)
    assert math.dist(e0, e1) < 1e-6, (e0, e1)            # its span end stays on the span


def test_a_text_shape_leader_of_an_old_page_still_joins(leader_doc, tmp_path):
    """A page built before 0.6.12: its leader a Text shape (Role WaveLeader) with its ends in Shape Data X0..Y1, not glued."""
    doc = str(tmp_path / "old.vsdx")
    with open(leader_doc, "rb") as f, open(doc, "wb") as g:
        g.write(f.read())
    pg, (ld,) = _leaders(doc)
    xml = _shape_xml(doc, ld.id)
    x0, y0 = float(_cell(xml, "BeginX")["V"]), float(_cell(xml, "BeginY")["V"])
    x1, y1 = float(_cell(xml, "EndX")["V"]), float(_cell(xml, "EndY")["V"])
    with zipfile.ZipFile(doc) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    x = parts["visio/pages/page1.xml"].decode()
    lab = span_label_shape(pg, next(s for s in pg.shapes.values() if s.master == "WaveSpan"))
    text_master = re.search(r'Master="(\d+)"', _shape_xml(doc, lab.id)).group(1)
    w, h = max(abs(x1 - x0), 0.01), max(abs(y1 - y0), 0.01)
    data = "".join(f'<Row N="{k}"><Cell N="Value" V="{v}" U="STR"/><Cell N="Type" V="0"/></Row>'
                   for k, v in (("Role", "WaveLeader"), ("X0", x0), ("Y0", y0), ("X1", x1), ("Y1", y1)))
    old = (f'<Shape ID="{ld.id}" Type="Shape" Master="{text_master}"><Cell N="PinX" V="{(x0 + x1) / 2}"/>'
           f'<Cell N="PinY" V="{(y0 + y1) / 2}"/><Cell N="Width" V="{w}"/><Cell N="Height" V="{h}"/>'
           f'<Cell N="LocPinX" V="{w / 2}"/><Cell N="LocPinY" V="{h / 2}"/><Cell N="LinePattern" V="1"/>'
           f'<Section N="Property">{data}</Section><Text></Text></Shape>')
    x = x.replace(xml, old)
    x = re.sub(rf'<Connect FromSheet="{ld.id}"[^>]*/>', "", x)
    parts["visio/pages/page1.xml"] = x.encode()
    with zipfile.ZipFile(doc, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in parts.items():
            z.writestr(n, b)
    pg2, leaders = _leaders(doc)
    assert len(leaders) == 1 and not leaders[0].one_d
    assert _errors(doc, "D021") == []
    assert any(i.get("tag") == "leader" for i in pv.scene(doc, 1).items)
