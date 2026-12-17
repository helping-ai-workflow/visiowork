"""Reviewer findings P6-P9: arrow anchors, span labels / z-order, junction dots, the docked stencil window."""
import json
import zipfile
import xml.etree.ElementTree as ET

import pytest

from tests.unit.fake_apply import FakeVisio
from visiowork import __main__ as cli
from visiowork import check as C
from visiowork.model import Connect, Document, Page, Shape
from visiowork.vsdx import read as vread
from visiowork.vsdx.package import Doc, STENCIL_MIN_WIDTH
from visiowork.vsdx.route import route
from visiowork.vsdx.xml import V
from visiowork.wave import build
from visiowork.wave.codec import parse_wavedrom


def sh(i, master, x, y, w, h, data=None, one_d=False, verts=None):
    s = Shape(i, f"S{i}", master, "", dict(data or {}), {}, (x, y), (w, h), one_d, 1)
    s.verts = verts
    return s


# ---- P6: an arrow ends at its mark time inside the lane's row
EDGE = {"signal": [{"name": "a", "wave": "01..", "node": ".a.."}, {"name": "b", "wave": "0.1.", "node": "..b."}], "edge": ["a~>b"]}


def test_p6_arrow_glued_mid_row_at_the_mark():
    f = FakeVisio()
    f.apply(build.page_ops(parse_wavedrom(json.dumps(EDGE)), 1, (1.0, 7.0), 0.5))
    assert C.d010(f.doc) == []
    ops = build.page_ops(parse_wavedrom(json.dumps(EDGE)), 1, (1.0, 7.0), 0.5).ops
    cps = [o for o in ops if o["kind"] == "cp_add" and o["name"] == build.NODE_CP]
    assert len(cps) == 2 and all(o["fx"] == 0 and o["fy"] == 0.5 for o in cps)
    pg = f.doc.pages[0]
    edge = next(s for s in pg.shapes.values() if s.master == "WaveEdge")
    bad = Document("x", [Page(1, "P", 20, 10, dict(pg.shapes), [Connect(edge.id, "begin", 5, "lt")], {})])
    assert len(C.d010(bad)) == 1 and "cell corner" in C.d010(bad)[0].message       # the old corner glue is reported


# ---- P7: span labels and z-order
def spans_doc(spans):
    from visiowork.wave.model import Span
    d = parse_wavedrom(json.dumps({"signal": [{"name": "a", "wave": "0101010101"}, {"name": "b", "wave": "1010101010"}]}))
    d.spans = [Span(*x) for x in spans]
    return d


def test_p7_small_span_is_never_under_a_larger_one():
    d = spans_doc([(["a", "b"], 0, 8, "outer", "#fcc"), (["a"], 2, 4, "inner", "#ccf")])
    ops = build.page_ops(d, 1, (1.0, 7.0), 0.5).ops
    drops = [o for o in ops if o["kind"] == "drop" and o["master"].endswith("WaveSpan")]
    backs = [o["shape"] for o in ops if o["kind"] == "send_to_back"]
    label = {o["ref"]: o["data"]["Label"] for o in drops}
    assert [label[r] for r in backs] == ["inner", "outer"]          # the larger one is sent to the back last: it ends up behind


def test_p7_long_label_shrinks_then_stays_on_one_line():
    d = spans_doc([(["a"], 0, 1, "rst", "#fcc"), (["b"], 2, 3, "a very long reset window label", "#fcc")])
    ops = build.page_ops(d, 1, (1.0, 7.0), 0.5).ops
    by = {o["data"]["Label"]: o for o in ops if o["kind"] == "drop" and o["master"].endswith("WaveSpan")}
    rst = by["rst"]["cells"]                     # fits a flat stretch of its lane: placed there, as wide as itself, at 9 pt (R3-6)
    #                                            (0.6.12: its text block as wide as its text plus its 4 pt margins: build.shape_w)
    assert rst["Char.Size"] == "9 pt" and rst["TxtWidth"] == f"{build._num(round(build.shape_w(build._label_wh('rst')[0]), 4))} in"
    cells = by["a very long reset window label"]["cells"]       # round 6: one size per page (9 pt), in its own lane past its span
    assert cells["Char.Size"] == "9 pt" and "MAX(" not in cells["TxtWidth"]


def test_p7_check_reports_a_hidden_span_and_a_wide_label():
    small = sh(1, "WaveSpan", 2, 2, 1, 1, {"Label": "inner"}, True, [(1.5, 1.5), (2.5, 1.5), (2.5, 2.5), (1.5, 2.5)])
    big = sh(2, "WaveSpan", 2, 2, 4, 4, {"Label": "outer"}, True, [(0, 0), (4, 0), (4, 4), (0, 4)])
    narrow = sh(3, "WaveSpan", 9, 2, 0.2, 1, {"Label": "a label much wider than its span"}, True, [(9, 1), (9.2, 1), (9.2, 2), (9, 2)])
    doc = Document("x", [Page(1, "P", 20, 10, {1: small, 2: big, 3: narrow}, [], {})])   # the big one is in front: hides the small
    msgs = [(v.severity, v.message) for v in C.d011(doc)]
    assert ("error", "span 'inner' is hidden under span 'outer'") in msgs
    assert any(s == "warn" and "wider than its span" in m for s, m in msgs)


# ---- P8: junction dots
def test_p8_dot_on_another_nets_wire_and_a_t_without_dot():
    dot = sh(10, "junction", 5, 2, 0.06, 0.06)
    a1 = sh(20, "Dynamic connector", 0, 0, 0, 0, {"Net": "send_s"}, True, [(2, 2), (5, 2)])
    a2 = sh(21, "Dynamic connector", 0, 0, 0, 0, {"Net": "send_s"}, True, [(5, 2), (8, 2)])
    a3 = sh(22, "Dynamic connector", 0, 0, 0, 0, {"Net": "send_s"}, True, [(5, 2), (5, 4)])
    other = sh(30, "Dynamic connector", 0, 0, 0, 0, {"Net": "clk_s"}, True, [(5, 0), (5, 5)])     # clk_s crosses the dot
    t1 = sh(40, "Dynamic connector", 0, 0, 0, 0, {"Net": "d"}, True, [(1, 7), (9, 7)])
    t2 = sh(41, "Dynamic connector", 0, 0, 0, 0, {"Net": "d"}, True, [(4, 7), (4, 9)])             # a T with no dot
    shapes = {s.id: s for s in (dot, a1, a2, a3, other, t1, t2)}
    msgs = [v.message for v in C.d012(Document("x", [Page(1, "P", 20, 10, shapes, [], {})]))]
    assert any("junction 10" in m and "clk_s" in m for m in msgs)
    assert any("net 'd'" in m and "without a junction dot" in m for m in msgs)


def test_p8_router_never_runs_through_another_nets_dot():
    dot = (4.92, 1.92, 5.08, 2.08)
    pts = route((2, 2), (8, 2), (1, 0), (-1, 0), [dot])
    assert pts != [(2, 2), (8, 2)]
    assert not any(C._interior((5, 2), a, b) for a, b in zip(pts, pts[1:]))


# ---- P9: the docked stencil window is wide enough and on screen
def test_p9_docked_window_size(tmp_path):
    out = tmp_path / "w.vsdx"
    Doc().save(out)
    with zipfile.ZipFile(out) as z:
        w = next(x for x in ET.fromstring(z.read("visio/windows.xml")).findall(V + "Window") if x.get("WindowType") == "Stencil")
    assert float(w.get("WindowWidth")) >= STENCIL_MIN_WIDTH and float(w.get("WindowLeft")) >= 0
    assert C.d005(out) == []


# ---- rebuild findings: bus labels keep leading zeros; an instance name clear of a drawn clr wire; the check summary
def test_bus_labels_keep_leading_zeros(tmp_path, monkeypatch):
    from visiowork.lint import runner, wave_rules
    from visiowork.wave import readback
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    src = tmp_path / "b.json"
    src.write_text(json.dumps({"signal": [{"name": "c", "wave": "p...."}, {"name": "v", "wave": "=.=.=", "data": ["00", "0a", "0200"]}]}))
    doc = str(tmp_path / "b.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "B", "--width", "12", "--height", "5"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--plain"]) == 0
    d = vread.read(doc)
    assert wave_rules.w009(d, runner.LintCtx()) == []
    labels = [c.label for c in readback.to_wavedoc(d.pages[0]).lanes[1].cells]
    assert labels == ["00", "00", "0a", "0a", "0200"]


def test_instance_name_moves_left_of_a_drawn_clr_wire():
    from visiowork.schem import build as sb
    from visiowork.schem.spec import SchemSpec
    spec = {"modules": [{"inst": "m", "rect": [0.5, 0.5, 9, 5], "ports": [
                {"port": "rst_n", "dir": "in", "side": "left", "pos": 1.0}, {"port": "clk", "dir": "in", "side": "left", "pos": 2.7},
                {"port": "d", "dir": "in", "side": "left", "pos": 3.3}, {"port": "q", "dir": "out", "side": "right", "pos": 3.3}]}],
            "instances": [{"inst": "data_s_reg", "master": "DFF-CLR", "at": [5, 3], "module": "m"}],
            "nets": [{"net": "rst_n", "driver": "m.rst_n", "sinks": ["data_s_reg.clr"]}, {"net": "clk", "driver": "m.clk", "sinks": ["data_s_reg.clk"]},
                     {"net": "d", "driver": "m.d", "sinks": ["data_s_reg.d"]}, {"net": "q", "driver": "data_s_reg.q", "sinks": ["m.q"]}]}
    ops = sb.schem_ops(SchemSpec.from_dict(spec)).ops
    ff = next(o for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Inst") == "data_s_reg")
    assert ff["cells"]["Para.HorzAlign"] == "2"                       # right-aligned, ending just left of the clr wire
    assert any(o["kind"] == "set_user" and o["user"] == {"InstLeft": "1"} for o in ops)


def test_check_warn_mode_and_one_line_summary(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    src = tmp_path / "g.json"
    src.write_text(json.dumps({"signal": [{"name": "clk", "wave": "p...", "period": 2, "phase": 1, "lead": "1"},
                                          {"name": "d", "wave": "0.1.0.1.0", "phase": 1, "lead": "0"}]}))   # a glitch (D002)
    doc = str(tmp_path / "g.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "G", "--width", "12", "--height", "5"]) == 0
    capsys.readouterr()
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--plain", "--check", "warn"]) == 0
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("check: ")]
    assert any(ln.startswith("check: FAIL g.vsdx p1 D002 error x1: lane 'clk'") for ln in lines), lines
