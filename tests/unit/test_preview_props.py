"""The preview draws a part from what the file stores (geometry sections by NoShow, label sub-shapes by HideText / field text), so it
shows what Visio shows and what the props say: a DFFE's EN pin and QN output, a gate's input bubble, a SYNC2 with ResetValue=1 as SET.
D017 reports a part whose stored look disagrees with its props."""
import io
import re
import zipfile

import pytest
import yaml

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork import preview as pv

SPEC = {
    "modules": [{"inst": "top", "title": "top", "rect": [0.5, 0.5, 11, 5.5], "ports": [
        {"port": "d", "dir": "in", "side": "left", "pos": 4.8, "domain": "clk"},
        {"port": "en", "dir": "in", "side": "left", "pos": 4.2, "domain": "clk"},
        {"port": "clk", "dir": "in", "side": "left", "pos": 3.4, "domain": "clk"},
        {"port": "rst_n", "dir": "in", "side": "left", "pos": 1.0},
        {"port": "a", "dir": "in", "side": "left", "pos": 2.4, "domain": "clk"},
        {"port": "b", "dir": "in", "side": "left", "pos": 1.8, "domain": "clk"},
        {"port": "qn_o", "dir": "out", "side": "right", "pos": 4.2, "domain": "clk"},
        {"port": "y", "dir": "out", "side": "right", "pos": 2.2, "domain": "clk"},
        {"port": "s_o", "dir": "out", "side": "right", "pos": 5.0, "domain": "clk"}]}],
    "instances": [
        {"inst": "u_ff", "master": "DFFE", "props": {"Reset": "ACLR", "Outputs": "QQN"}, "at": [3.5, 4.5], "domain": "clk", "module": "top",
         "open": {"q": "unused"}},
        {"inst": "u_and", "master": "AND2", "props": {"InvertIn": "01000000"}, "at": [3.5, 2.2], "domain": "clk", "module": "top"},
        {"inst": "u_sy", "master": "SYNC2", "props": {"ResetValue": 1}, "at": [8.0, 4.8], "domain": "clk", "module": "top"},
        {"inst": "u_inv", "master": "INV", "at": [6.5, 2.2], "domain": "clk", "module": "top"}],
    "nets": [
        {"net": "d", "driver": "top.d", "sinks": ["u_ff.d"]}, {"net": "en", "driver": "top.en", "sinks": ["u_ff.en"]},
        {"net": "clk", "driver": "top.clk", "sinks": ["u_ff.clk", "u_sy.clk"]},
        {"net": "rst_n", "driver": "top.rst_n", "sinks": ["u_ff.clr", "u_sy.rst"]},
        {"net": "qn", "driver": "u_ff.qn", "sinks": ["u_sy.d", "top.qn_o"]}, {"net": "a", "driver": "top.a", "sinks": ["u_and.in1"]},
        {"net": "b", "driver": "top.b", "sinks": ["u_and.in2"]}, {"net": "y0", "driver": "u_and.out", "sinks": ["u_inv.in1"]},
        {"net": "y", "driver": "u_inv.out", "sinks": ["top.y"]},
        {"net": "s_o", "driver": "u_sy.q", "sinks": ["top.s_o"]}]}


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    env = tmp_path_factory.mktemp("props")
    mp = pytest.MonkeyPatch()
    mp.setenv("VISIOWORK_NO_VISIO", "1")
    mp.setattr(cli, "OUT_DIR", str(env / "out"))
    spec = env / "s.yaml"
    spec.write_text(yaml.safe_dump(SPEC))
    doc = str(env / "s.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", "12", "--height", "6.5"]) == 0
    cli.main(["schem", "build", "--doc", doc, "--spec", str(spec), "--page", "1", "--check", "warn"])
    mp.undo()
    return doc


def _part(sc, P, inst):
    sid = next(i for i, s in P.pg.shapes.items() if s.data.get("Inst") == inst and s.master)
    x0, y0, x1, y1 = P.pg.shapes[sid].bbox()
    inside = [it for it in sc.items if it.get("pts") and all(x0 - 1e-6 <= x <= x1 + 1e-6 and y0 - 1e-6 <= y <= y1 + 1e-6 for x, y in it["pts"])]
    texts = [it["s"] for it in sc.items if it.get("k") == "text" and it.get("tag") == "txt_pin" and x0 <= it["x"] <= x1 and y0 <= it["y"] <= y1]
    return P.pg.shapes[sid], inside, texts


def test_dffe_shows_its_en_pin_and_qn_output(built):
    sc, P = pv.scene(built, 1), pv._Page(built, 1)
    s, items, texts = _part(sc, P, "u_ff")
    assert {"D", "EN", "Q", "QN", "CLR"} <= set(texts) and "SET" not in texts
    x0, y0 = s.bbox()[:2]
    en_y, qn_y = y0 + 0.8, y0 + 0.4                              # pin offsets: en (-0.55, +0.10), qn (+0.55, -0.30) of the 1.1 x 1.4 box
    leads = [it["pts"] for it in items if it["tag"] == "pinlead"]
    assert any(abs(p[0][1] - en_y) < 1e-6 and abs(p[0][0] - x0) < 1e-6 for p in leads)           # the en lead from the box edge
    assert any(abs(p[-1][1] - qn_y) < 1e-6 and abs(p[-1][0] - (x0 + 1.1)) < 1e-6 for p in leads)  # the qn lead to the right edge


def test_and2_invert_in2_has_its_bubble(built):
    sc, P = pv.scene(built, 1), pv._Page(built, 1)
    s, items, _ = _part(sc, P, "u_and")
    y0 = s.bbox()[1]
    bubbles = [it for it in items if it["tag"] == "bubble"]
    assert len(bubbles) == 1
    cy = sum(y for _, y in bubbles[0]["pts"]) / len(bubbles[0]["pts"])
    assert abs(cy - (y0 + 0.1)) < 0.02                                                            # in2 (-0.5, -0.1), not in1


def test_inv_has_one_input_and_its_output_bubble(built):
    sc, P = pv.scene(built, 1), pv._Page(built, 1)
    s, items, _ = _part(sc, P, "u_inv")
    x0, y0, x1, y1 = s.bbox()
    ym = (y0 + y1) / 2
    leads = [it["pts"] for it in items if it["tag"] == "pinlead"]
    assert len([p for p in leads if abs(p[0][0] - x0) < 1e-6]) == 1 and abs(leads[0][0][1] - ym) < 1e-6   # one input stub, mid-height
    bubbles = [it for it in items if it["tag"] == "bubble"]
    assert len(bubbles) == 1 and min(x for x, _ in bubbles[0]["pts"]) > (x0 + x1) / 2                   # the bubble on the output


def test_sync2_reset_value_1_reads_set(built):
    sc, P = pv.scene(built, 1), pv._Page(built, 1)
    _, _, texts = _part(sc, P, "u_sy")
    assert "SET" in texts and "CLR" not in texts and "SYNC×2" in texts


def test_the_built_page_passes_d017(built):
    assert C.d017(built) == []


def _tamper(src, dst, edits):
    """Rewrite page1.xml with regex substitutions (a stale cache, as a writer that skipped the recalculation would leave)."""
    with zipfile.ZipFile(src) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    name = next(n for n in parts if re.fullmatch(r"visio/pages/page\d+\.xml", n))
    xml = parts[name].decode("utf-8")
    for pat, rep in edits:
        xml, k = re.subn(pat, rep, xml, count=1, flags=re.S)
        assert k == 1, pat
    parts[name] = xml.encode("utf-8")
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in parts.items():
            z.writestr(n, b)


def test_d017_reports_a_stale_label_text(built, tmp_path):
    bad = tmp_path / "stale.vsdx"
    _tamper(built, bad, [(r'(<Cell N="Value" V=")SET(" F="Inh" U="STR" /></Row></Section><Text><cp IX="0" /><fld IX="0">)SET', r"\1CLR\2CLR")])
    msgs = [v.message for v in C.d017(bad)]
    assert any("u_sy" in m and "'CLR'" in m and "'SET'" in m for m in msgs), msgs


def test_d017_reports_a_stale_geometry_section(built, tmp_path):
    bad = tmp_path / "stale_geo.vsdx"
    # the gate's in2 bubble section (IX 13: bubble_in2) cached as hidden, as a writer that skipped the recalculation leaves it
    _tamper(built, bad, [(r'(<Shape ID="\d+" NameU="AND2"[^>]*>.*?<Section N="Geometry" IX="13"><Cell N="NoShow" V=")0(")', r"\g<1>1\2")])
    msgs = [v.message for v in C.d017(bad)]
    assert any("u_and" in m and "geometry section 13 is stored hidden" in m for m in msgs), msgs
    sc, P = pv.scene(str(bad), 1), pv._Page(str(bad), 1)          # and the preview shows the file as stored (no in2 bubble)
    _, items, _ = _part(sc, P, "u_and")
    assert not any(it["tag"] == "bubble" for it in items)
