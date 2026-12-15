"""`visiowork preview`: an approximate SVG / PNG of a page drawn from the document model, without Visio or LibreOffice (issue #26
item 7). A file generated with --via vsdx carries the masters' cached geometry (Visio recalculates on open), so the preview recomputes
what it needs: wave cells from the lane's Period / Phase and the diagram's Unit / NameCol, connector routes from their glue points,
module / region tints from DomainColor. The preview of a generated page must match the preview of the same page saved by Visio."""
import json
import pathlib
import re

import pytest
from visiowork import __main__ as cli
from visiowork import com
from visiowork import preview as pv
from visiowork.schem import build as sbuild
from visiowork.schem.spec import load_spec
from visiowork.vsdx.interp import generate_from_ops_json

ROOT = pathlib.Path(__file__).resolve().parents[2]
REF = ROOT / "tests" / "fixtures" / "vsdx_ref"
PULSE = ROOT / "skills" / "drawing-logic-schematic" / "example-blackbox-pulse_sync.yaml"
VCD = ROOT / "tests" / "fixtures" / "vcd" / "example_p1.vcd"


def _gen(name):
    return generate_from_ops_json(str(REF / name / "ops.json")).to_bytes()


def _scene(src, page=1):
    return pv.scene(src, page)


def of(scene, tag):
    return [p for p in scene.items if p.get("tag", "").startswith(tag)]


# ---------------- schematic: generated page
@pytest.fixture(scope="module")
def pulse(tmp_path_factory):
    """example-blackbox-pulse_sync.yaml generated with --via vsdx (no Visio): neutral module, two regions."""
    tmp = tmp_path_factory.mktemp("pulse")
    mp = pytest.MonkeyPatch()
    mp.setenv("VISIOWORK_NO_VISIO", "1")
    mp.setattr(cli, "OUT_DIR", str(tmp / "out"))
    doc = str(tmp / "ps.vsdx")
    try:
        assert cli.main(["page", "add", "--doc", doc, "--name", "pulse_sync", "--width", "18", "--height", "7.5"]) == 0
        assert cli.main(["schem", "build", "--doc", doc, "--spec", str(PULSE), "--page", "1"]) == 0
    finally:
        mp.undo()
    return load_spec(str(PULSE)), _scene(doc)


def test_module_and_region_tints(pulse):
    _sp, sc = pulse
    (mod,) = of(sc, "module")
    assert mod["fill"] == "#f5f5f5" and mod["dash"]                        # neutral: two domains
    regs = {r["label"]: r for r in of(sc, "region")}
    assert regs["source side (clk_s)"]["fill"] == "#ebf3ff" and regs["source side (clk_s)"]["stroke"] == "#1450be"
    assert regs["destination side (clk_d)"]["fill"] == "#ecfaee" and regs["destination side (clk_d)"]["stroke"] == "#14823c"
    texts = {t["s"]: t for t in sc.items if t["k"] == "text"}
    assert texts["source side (clk_s)"]["color"] == "#1450be" and texts["pulse_sync"]["color"] == "#000000"
    # drawing order: module, then regions, then the parts on top
    idx = {id(p): i for i, p in enumerate(sc.items)}
    part = of(sc, "part")[0]
    assert idx[id(mod)] < min(idx[id(r)] for r in regs.values()) < idx[id(part)]


def test_ports_and_parts_in_their_domain_colour(pulse):
    _sp, sc = pulse
    ports = {p["label"]: p for p in of(sc, "port")}
    assert ports["pulse_s"]["stroke"] == "#1450be" and ports["pulse_d"]["stroke"] == "#14823c" and ports["rst_s_n"]["stroke"] == "#000000"
    parts = {p["label"]: p for p in of(sc, "part")}
    assert parts["u_sync1"]["stroke"] == "#14823c" and parts["xor_toggle"]["stroke"] == "#1450be"


def test_connectors_are_routed_between_their_glue_points(pulse):
    """A generated connector has no route yet: the preview routes it orthogonally from pin to pin, in its role colour."""
    sp, sc = pulse
    wires = {}
    for w in of(sc, "wire"):
        wires.setdefault(w["label"], []).append(w)
    (w,) = wires["pulse_s"]
    assert w["stroke"] == "#d26e00"
    assert w["pts"][0] == pytest.approx(sbuild.pin_xy(sp, "pulse_sync.pulse_s"), abs=1e-3)
    assert w["pts"][-1] == pytest.approx(sbuild.pin_xy(sp, "xor_toggle.in2"), abs=1e-3)
    for w in of(sc, "wire"):                    # orthogonal
        for (x0, y0), (x1, y1) in zip(w["pts"], w["pts"][1:]):
            assert abs(x0 - x1) < 1e-6 or abs(y0 - y1) < 1e-6
    assert len(of(sc, "junction")) == 5


# ---------------- generated vs Visio-saved: the same picture
def _wires(sc):
    return sorted((w["label"], tuple(round(v, 2) for v in w["pts"][0]), tuple(round(v, 2) for v in w["pts"][-1])) for w in of(sc, "wire"))


def test_schematic_preview_of_generated_matches_visio_saved():
    gen, ref = _scene(_gen("schem_sync2")), _scene(str(REF / "schem_sync2" / "ref.vsdx"))
    assert _wires(gen) == _wires(ref)
    for tag in ("module", "port", "part", "junction"):
        a = sorted((p.get("label"), p["stroke"], round(p.get("x0", p.get("cx", 0)), 2), round(p.get("y0", p.get("cy", 0)), 2)) for p in of(gen, tag))
        b = sorted((p.get("label"), p["stroke"], round(p.get("x0", p.get("cx", 0)), 2), round(p.get("y0", p.get("cy", 0)), 2)) for p in of(ref, tag))
        assert a == b, tag


def _cells(sc):
    return sorted((c["lane"], c["v"], c.get("text") or "", round(c["x0"], 3), round(c["x1"], 3), round(c["y0"], 3)) for c in of(sc, "cell"))


@pytest.mark.parametrize("name", ["wave_small", "wave_two", "wave_p2ph1"])
def test_wave_preview_of_generated_matches_visio_saved(name):
    gen, ref = _scene(_gen(name)), _scene(str(REF / name / "ref.vsdx"))
    assert _cells(gen) == _cells(ref)
    for tag in ("span", "edge", "lanename"):
        a = sorted((p.get("label"), round(p.get("x0", 0), 2), round(p.get("y0", 0), 2)) for p in of(gen, tag))
        b = sorted((p.get("label"), round(p.get("x0", 0), 2), round(p.get("y0", 0), 2)) for p in of(ref, tag))
        assert a == b, tag


def test_wave_cells_follow_period_phase_and_unit():
    sc = _scene(str(REF / "wave_small" / "ref.vsdx"))
    ctl = sorted((c for c in of(sc, "cell") if c["lane"] == "ctl"), key=lambda c: c["x0"])
    data = sorted((c for c in of(sc, "cell") if c["lane"] == "data"), key=lambda c: c["x0"])
    unit = ctl[1]["x0"] - ctl[0]["x0"]
    assert ctl[0]["x0"] - data[0]["x0"] == pytest.approx(3 * unit, abs=1e-3)          # phase 3
    assert of(sc, "lead")                                                   # lead drawn before the first ctl cell


# ---------------- the default-style wave page (role colours, groups, reset spans)
def test_default_style_wave_page(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    doc = str(tmp_path / "w.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "W", "--width", "20", "--height", "9"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--vcd", str(VCD), "--signals", "tb.pulse_a", "tb.rst_a_n",
                     "tb.u_dut.toggle_a", "tb.rst_b_n", "tb.u_dut.u_rx.toggle_b", "tb.pulse_b", "--clocks", "tb.clk_a", "tb.clk_b",
                     "--t-end", "60000"]) == 0
    sc = _scene(doc)
    strokes = {c["lane"]: c["stroke"] for c in of(sc, "cell")}
    assert strokes["pulse_a"] == "#d26e00" and strokes["toggle_a"] == "#1450be" and strokes["pulse_b"] == "#c81e1e"
    assert {g["label"]: g["color"] for g in of(sc, "group")} == {"source": "#1450be", "destination": "#14823c"}
    spans = of(sc, "span")
    assert len(spans) == 2 and all(s["fill"] == "#ffe1e1" for s in spans)
    src_lanes = [c for c in of(sc, "cell") if c["lane"] in ("clk_a", "rst_a_n", "pulse_a", "toggle_a")]
    top = max(c["y1"] for c in src_lanes)
    bot = min(c["y0"] for c in src_lanes)
    assert any(s["y1"] == pytest.approx(top, abs=0.01) and s["y0"] == pytest.approx(bot, abs=0.01) for s in spans)


# ---------------- output
def test_svg_is_labelled_an_approximation(pulse):
    svg = pulse[1].to_svg()
    assert svg.startswith("<svg") and "approximation" in svg and "source side (clk_s)" in svg
    assert re.search(r'fill="#ebf3ff"', svg)


@pytest.fixture
def nocom(monkeypatch, tmp_path):
    for n in ("read", "apply", "export_png", "attach"):
        monkeypatch.setattr(com, n, lambda *a, **k: pytest.fail("COM touched"))
    return tmp_path


def test_cli_writes_svg(nocom, capsys):
    out = nocom / "p.svg"
    assert cli.main(["preview", "--doc", str(REF / "wave_small" / "ref.vsdx"), "--page", "1", "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("<svg") and str(out) in capsys.readouterr().out


def test_cli_png(nocom, capsys):
    out = nocom / "p.png"
    try:
        import PIL  # noqa: F401
    except ImportError:
        assert cli.main(["preview", "--doc", str(REF / "wave_small" / "ref.vsdx"), "--out", str(out)]) == 2
        assert "Pillow" in capsys.readouterr().err
        return
    assert cli.main(["preview", "--doc", str(REF / "wave_small" / "ref.vsdx"), "--out", str(out)]) == 0
    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_cli_bad_page(nocom, capsys):
    assert cli.main(["preview", "--doc", str(REF / "wave_small" / "ref.vsdx"), "--page", "9", "--out", str(nocom / "x.svg")]) == 2


# ---------------- a clock cell after a lead: the preview draws exactly what the WaveBlock draws (its starting edge, always)
@pytest.mark.parametrize("first,lead,glitch", [("p", "1", True), ("n", "1", False), ("p", "0", False), ("n", "0", True)])
def test_clock_cell_after_lead_shows_the_visio_edge(tmp_path, monkeypatch, capsys, first, lead, glitch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "clk", "wave": first + "...", "period": 2, "phase": 1, "lead": lead},
                                         {"name": "d", "wave": "0.1.0.10"}]}))
    doc = str(tmp_path / "w.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "W", "--width", "12", "--height", "5"]) == 0
    # the document check run at the end of the build fails the glitch (D002) and passes the clean lead
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(wd), "--plain"]) == (1 if glitch else 0)
    assert ("rule: D002" in capsys.readouterr().out) == glitch
    sc = _scene(doc)
    (ld,) = of(sc, "lead")
    c0 = min((c for c in of(sc, "cell") if c["lane"] == "clk"), key=lambda c: c["x0"])
    y_lead = ld["pts"][-1][1]
    (x, y_start), (_, y_edge) = c0["pts"][0], c0["pts"][1]
    assert x == pytest.approx(c0["x0"]) and ld["pts"][-1][0] == pytest.approx(x)
    hi_target = y_edge > y_start                    # p rises (low -> high), n falls
    assert hi_target == (first == "p")
    # a glitch: the lead already sits at the edge's target level, so the cell's vertical edge spikes away from it and back
    assert (y_lead == pytest.approx(y_edge)) == glitch
    assert (y_lead == pytest.approx(y_start)) == (not glitch)
