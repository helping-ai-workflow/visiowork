"""WaveSpan / WaveEdge labels are plain text (0.6.6): double-clicking one edits it in place, as any Visio text box.

The builder writes the label as plain text (no <fld> showing Prop.Label: a field is one atomic object, typing into it did nothing
useful) and still stores Prop.Label: an arrow's as its own text, a span's (0.6.8) as the text of its label shape, a text-only shape in
front of the page (test_wave_label_front.py). The text is the label everywhere (readback, check, preview), so an edit in Visio wins;
an empty text falls back to Prop.Label (pages built before 0.6.6 show the label through the master's field)."""
import json
import re
import zipfile

import pytest

from visiowork import __main__ as cli
from visiowork import check
from visiowork import com
from visiowork import preview as pv
from visiowork.model import Shape, wave_label
from visiowork.vsdx.read import read
from visiowork.wave import build, readback
from visiowork.wave.codec import parse_wavedrom

COM_CALLS = ("apply", "read", "export_png", "page_names", "attach")
SRC = {"signal": [{"name": "clk", "wave": "p.........."},
                  {"name": "d", "wave": "0101010101.", "node": "..a...b"},
                  {"name": "q", "wave": "0..1......."}],
       "edge": ["a~>b setup"],
       "visiowork": {"spans": [{"lanes": ["d"], "start": 4, "end": 6, "label": "rst", "color": "red"}]}}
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
    assert cli.main(["page", "add", "--doc", d, "--name", "w", "--width", "12", "--height", "4"]) == 0
    assert cli.main(["wave", "import", "--doc", d, "--page", "1", "--wavedrom", str(w)]) == 0
    return d


def _ids(path):
    """The shape holding each label's text: the arrow itself, the span's label shape (0.6.8); "span": the WaveSpan."""
    pg = read(path).pages[0]
    out = {s.master: s.id for s in pg.shapes.values() if s.master in ("WaveSpan", "WaveEdge")}
    out["span"] = out["WaveSpan"]
    out["WaveSpan"] = next(s.id for s in pg.shapes.values() if s.data.get("Role") == "WaveSpanLabel")
    return out


def _shape_xml(path, sid) -> str:
    with zipfile.ZipFile(path) as z:
        x = z.read("visio/pages/page1.xml").decode("utf-8")
    m = re.search(r'<Shape ID="%d"[^>]*>.*?(?=<Shape ID=|</Shapes>)' % sid, x, re.S)
    return m.group(0)


def _retext(src, dst, sid, text):
    """A copy of `src` whose shape `sid` shows `text` as its own plain text (what typing into it in Visio saves)."""
    with zipfile.ZipFile(src) as z:
        items = [(i, z.read(i.filename)) for i in z.infolist()]
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for i, b in items:
            if i.filename == "visio/pages/page1.xml":
                x = b.decode("utf-8")
                m = re.search(r'(<Shape ID="%d"[^>]*>)(.*?)(?=<Shape ID=|</Shapes>)' % sid, x, re.S)
                body = re.sub(r"<Text>.*?</Text>|<Text\s*/>", "", m.group(2), flags=re.S)
                body = re.sub(r"(</Shape>\s*)$", f"<Text>{text}\n</Text>\\1", body) if text is not None else body
                x = x[:m.start()] + m.group(1) + body + x[m.end():]
                b = x.encode("utf-8")
            z.writestr(i, b)
    return dst


def test_built_labels_are_plain_text_without_a_field(doc):
    ids = _ids(doc)
    for master, label in (("WaveSpan", "rst"), ("WaveEdge", "setup")):
        x = _shape_xml(doc, ids[master])
        t = re.search(r"<Text>(.*?)</Text>", x, re.S)
        assert t is not None, f"{master}: no text of its own"
        assert "<fld" not in t.group(1) and t.group(1).strip() == label
    pg = read(doc).pages[0]
    assert {s.master: (s.text, s.data["Label"]) for s in pg.shapes.values() if s.master in ids} == \
        {"WaveSpan": ("", "rst"), "WaveEdge": ("setup", "setup")}
    assert pg.shapes[ids["WaveSpan"]].text == "rst"


def test_build_ops_set_the_label_text():
    o = build.wave_ops(parse_wavedrom(json.dumps(SRC)), 1, (1.0, 5.0), 0.3).ops
    drops = {x["ref"]: x["master"].split("!")[-1] + (":label" if (x.get("data") or {}).get("Role") == "WaveSpanLabel" else "")
             for x in o if x["kind"] == "drop"}
    texts = {drops.get(x["shape"]): x["text"] for x in o
             if x["kind"] == "set_text" and drops.get(x["shape"]) in ("WaveSpan", "WaveEdge", "Text:label")}
    assert texts == {"WaveSpan": "", "Text:label": "rst", "WaveEdge": "setup"}


def test_readback_and_preview_read_the_edited_text(doc, tmp_path):
    ids = _ids(doc)
    a = _retext(doc, str(tmp_path / "e1.vsdx"), ids["WaveSpan"], "reset window")
    b = _retext(a, str(tmp_path / "e2.vsdx"), ids["WaveEdge"], "hold")
    back = readback.to_wavedoc(read(b).pages[0])
    assert [s.label for s in back.spans] == ["reset window"]
    assert [e.label for e in back.edges] == ["hold"]
    sc = pv.shared_scene(b, 1)
    got = {t["tag"]: t.get("label") for t in sc.items if t.get("tag") in ("txt_span", "txt_edge")}
    assert got == {"txt_span": "reset window", "txt_edge": "hold"}


def test_check_judges_the_edited_text(doc, tmp_path):
    def d011(p):
        return [v.message for v in check.check(p).violations if v.rule == "D011"]
    assert not [m for m in d011(doc) if "rst" in m]
    e = _retext(doc, str(tmp_path / "long.vsdx"), _ids(doc)["WaveSpan"], LONG)
    assert [m for m in d011(e) if LONG in m], d011(e)


def test_empty_text_falls_back_to_prop_label(doc, tmp_path):
    ids = _ids(doc)
    nolab = _retext(doc, str(tmp_path / "nolab.vsdx"), ids["WaveSpan"], "")       # the label shape without text: ignored
    old = _retext(nolab, str(tmp_path / "old.vsdx"), ids["span"], None)   # no text of its own: the master's field (pre-0.6.6)
    assert "<Text" not in _shape_xml(old, ids["span"])
    assert [s.label for s in readback.to_wavedoc(read(old).pages[0]).spans] == ["rst"]
    s = Shape(1, "WaveSpan.1", "WaveSpan", "", {"Label": "rst"}, {}, (0, 0), (1, 1), True, 1)
    assert wave_label(s) == "rst"
    s.text = "  edited \n"
    assert wave_label(s) == "edited"


def test_a_field_text_reads_its_shown_value(doc, tmp_path):
    """A label saved as the master's field (pages built before 0.6.6) reads as the value the field shows."""
    ids = _ids(doc)
    f = _retext(doc, str(tmp_path / "f.vsdx"), ids["WaveEdge"], '<cp IX="0"/><fld IX="0">setup</fld>')
    assert "<fld" in _shape_xml(f, ids["WaveEdge"])
    assert [e.label for e in readback.to_wavedoc(read(f).pages[0]).edges] == ["setup"]
