"""`visiowork check`: the document checker reads the FINISHED .vsdx (drawn shapes, never the spec). Each test reproduces a defect an end
user found in a delivered document and shows the rule that now catches it."""
import json
import pathlib
import zipfile

import pytest
import yaml

from tests.unit.fake_apply import FakeVisio
from tests.unit.schem_open import open_unwired
from visiowork import __main__ as cli
from visiowork import check as C
from visiowork.model import Connect, Document, Page
from visiowork.ops import Ops
from visiowork.schem import build as sbuild
from visiowork.schem.spec import SchemSpec
from visiowork.wave import build as wbuild
from visiowork.wave import struct as st
from visiowork.wave.codec import parse_wavedrom
from visiowork.wave.model import Cell, Lane, WaveDoc

ROOT = pathlib.Path(__file__).resolve().parents[2]
SKILLS = ROOT / "skills" / "drawing-logic-schematic"


def write_vcd(path, changes: dict, timescale="1ns"):
    """changes: {name: [(t, v)]} of 1-bit signals in module tb."""
    ids = {n: chr(33 + i) for i, n in enumerate(changes)}
    lines = [f"$timescale {timescale} $end", "$scope module tb $end"]
    lines += [f"$var wire 1 {ids[n]} {n} $end" for n in changes]
    lines += ["$upscope $end", "$enddefinitions $end"]
    ev = sorted({t for ch in changes.values() for t, _ in ch})
    for t in ev:
        lines.append(f"#{t}")
        lines += [f"{v}{ids[n]}" for n, ch in changes.items() for tt, v in ch if tt == t]
    path.write_text("\n".join(lines) + "\n")


def clk100(t_end=1200):
    out, t = [(0, 0)], 77
    while t <= t_end:
        out += [(t, 1), (t + 50, 0)]
        t += 100
    return out


def wave_page(doc: WaveDoc, vcd: pathlib.Path, t0: int, t1: int):
    """The page `wave import` draws; the doc records its VCD and window (ns; the test VCDs have a 1 ns timescale)."""
    doc.vcd, doc.window_ns = str(vcd), (t0, t1)
    f = FakeVisio()
    f.apply(wbuild.page_ops(doc, 1, (1.0, 9.0), 0.3))
    return f.doc


def old_glitch_lane():
    """What the importer drew before the fix for a window starting in the clock's high phase: 'p' cells on the first RISE (phase 77),
    lead 1 over the falling edge at 27."""
    return Lane("clk", period=100, phase=77, lead="1", src="tb.clk", cells=[Cell("p") for _ in range(6)])


# ---- D001 waveform truth / D002 glitch: the reported clock-lead glitch
def test_d001_d002_catch_the_old_clock_lead_glitch(tmp_path):
    v = tmp_path / "t.vcd"
    write_vcd(v, {"clk": clk100()})
    doc = wave_page(WaveDoc(lanes=[old_glitch_lane()], unit_ns=1.0), v, 100, 700)
    truth = C.d001(doc, tmp_path / "x.vsdx")
    assert len(truth) == 1 and "lane 'clk'" in truth[0].message and "t=127 ns" in truth[0].message
    assert "VCD '0', drawn '1'" in truth[0].message
    gl = C.d002(doc)
    assert len(gl) == 1 and "spike" in gl[0].message and "time 77" in gl[0].message


def test_d001_d002_pass_the_fixed_import(tmp_path):
    from visiowork.wave.vcd import quantize, read_vcd
    v = tmp_path / "t.vcd"
    write_vcd(v, {"clk": clk100(), "d": [(0, 0), (227, 1), (427, 0)]})
    wd = quantize(read_vcd(str(v), ["tb.clk", "tb.d"]), 700, ["tb.clk"], t_start=100)
    doc = wave_page(wd, v, 100, 700)
    assert C.d001(doc, tmp_path / "x.vsdx") == [] and C.d002(doc) == [] and C.d008(doc, tmp_path / "x.vsdx") == []


def test_d001_reports_a_bus_value_and_a_missing_edge(tmp_path):
    from visiowork.wave.vcd import quantize, read_vcd
    v = tmp_path / "t.vcd"
    write_vcd(v, {"clk": clk100(), "d": [(0, 0), (227, 1), (427, 0)]})
    wd = quantize(read_vcd(str(v), ["tb.clk", "tb.d"]), 700, ["tb.clk"], t_start=100)
    d = next(ln for ln in wd.lanes if ln.name == "d")
    k = next(i for i, c in enumerate(d.cells) if c.value == "1")
    d.cells[k] = Cell("0")                                   # an edge drawn one cycle late
    out = C.d001(wave_page(wd, v, 100, 700), tmp_path / "x.vsdx")
    assert len(out) == 1 and "lane 'd'" in out[0].message and "VCD '1', drawn '0'" in out[0].message


def test_d001_missing_vcd_is_a_warning(tmp_path):
    doc = wave_page(WaveDoc(lanes=[old_glitch_lane()], unit_ns=1.0), tmp_path / "gone.vcd", 100, 700)
    out = C.d001(doc, tmp_path / "x.vsdx")
    assert len(out) == 1 and out[0].severity == "warn" and "--vcd-root" in out[0].message


def test_d002_level_after_a_clock_draws_no_edge():
    ln = Lane("c", period=2, cells=[Cell("p"), Cell("1")])
    assert [k for k, _ in C.lane_glitches(ln)] == [1]
    assert C.lane_glitches(Lane("c", period=2, phase=1, lead="1", cells=[Cell("n"), Cell("n"), Cell("1")])) == []


# ---- D003 connectivity: "the FF's D pin is empty"
def ff_spec(**extra):
    return {"modules": [{"inst": "m", "rect": [0.5, 0.5, 9.0, 5.0],
                         "ports": [{"port": "clk", "dir": "in", "side": "left", "pos": 2.7},
                                   {"port": "dout", "dir": "out", "side": "right", "pos": 3.3}]}],
            "instances": [{"inst": "u_q", "master": "DFF", "at": [5.0, 3.0], "module": "m", **extra}],
            "nets": [{"net": "clk", "driver": "m.clk", "sinks": ["u_q.clk"]}, {"net": "dout", "driver": "u_q.q", "sinks": ["m.dout"]}]}


def schem_doc(d):
    f = FakeVisio()
    f.apply(sbuild.schem_ops(SchemSpec.from_dict(d)))
    return f.doc


def test_d003_empty_d_pin_is_an_error_unless_open():
    out = C.d003(schem_doc(ff_spec()))
    assert [(v.severity, v.message.split(":")[0]) for v in out] == [("error", "u_q.d")]
    assert C.d003(schem_doc(ff_spec(open={"d": "next-state logic not drawn"}))) == []


def test_d003_black_box_input_port_without_wire():
    from visiowork.model import Shape
    port = Shape(7, "S7", "PortIn", "a", {"Port": "a", "Dir": "in", "Box": "u_x"}, {}, (1, 1), (0.7, 0.2), False, 1)
    doc = Document("x", [Page(1, "P", 10, 10, {7: port}, [], {})])
    out = C.d003(doc)
    assert len(out) == 1 and "black box u_x" in out[0].message


# ---- D004 overlap, D005 stencil, D007 pages: on generated files
@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def gen_schem(env, d, name="S"):
    p = env / f"{name}.yaml"
    p.write_text(yaml.safe_dump(d))
    doc = str(env / f"{name}.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", name, "--width", "11", "--height", "7"]) == 0
    rc = cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"])
    return doc, rc


def test_shipped_example_passes_the_whole_check(env, capsys):
    d = yaml.safe_load((SKILLS / "example-sync2.yaml").read_text())
    doc, rc = gen_schem(env, d)
    out = capsys.readouterr().out
    assert rc == 0 and "check:" in out
    rep = C.check(doc)
    assert rep.status == "PASS", rep.to_yaml()


def test_d004_a_label_over_an_instance_name(env):
    d = ff_spec(open={"d": "not drawn"})
    d["labels"] = [{"text": "OVERLAPPING NOTE", "at": [5.0, 2.2]}]        # right where u_q's name sits, below the box
    doc, rc = gen_schem(env, d)
    out = C.d004(C_doc(doc), doc)
    assert rc == 1 and any(v.severity == "error" and "OVERLAPPING NOTE" in v.message for v in out)


def C_doc(path):
    from visiowork.vsdx import read
    return read.read(path)


def test_d005_pruned_stencil_and_no_docked_window(env):
    from visiowork.vsdx.package import Doc
    doc = Doc()
    doc.prune_masters = True
    raw = env / "raw.vsdx"
    doc.save(raw)
    bad = env / "bad.vsdx"                   # an older visiowork file: pruned masters, only the Drawing window
    with zipfile.ZipFile(raw) as zi, zipfile.ZipFile(bad, "w") as zo:
        for it in zi.infolist():
            data = zi.read(it.filename)
            if it.filename == "visio/windows.xml":
                data = data.split(b"<Window ID=\"1\"")[0] + b"</Windows>"
            zo.writestr(it, data)
    msgs = [v.message for v in C.d005(bad)]
    assert len(msgs) == 2 and "lacks" in msgs[0] and "docks no visiowork.vssx" in msgs[1]
    good = env / "good.vsdx"
    Doc().save(good)
    assert C.d005(good) == []


def test_d007_page_names_and_titles():
    from visiowork.model import Shape
    t = lambda i, txt: Shape(i, f"S{i}", "Text", txt, {"Role": "PageTitle"}, {}, (1, 1), (2, 0.4), False, 1)
    mod = lambda i: Shape(i, f"S{i}", "Module", "", {"Inst": "m"}, {}, (5, 5), (4, 4), False, 1)
    doc = Document("x", [Page(1, "A", 10, 10, {1: t(1, "same"), 2: mod(2)}, [], {}),
                         Page(2, "A", 10, 10, {1: t(1, "same"), 2: mod(2)}, [], {}),
                         Page(3, "", 10, 10, {2: mod(2)}, [], {})])
    msgs = sorted((v.severity, v.message) for v in C.d007(doc))
    assert ("error", "page 3 has no name") in msgs
    assert sum("page name 'A'" in m for _, m in msgs) == 2
    assert any(s == "warn" and "has no title" in m for s, m in msgs)
    assert any(s == "error" and "title 'same'" in m for s, m in msgs)


# ---- D006 IP-block layout (item 3): two blocks stuck together / shading across blocks
SRC = {"signal": [["A", ["m", {"name": "c", "wave": "p..."}, {"name": "r", "wave": "0.1."}]],
                  ["B", ["m", {"name": "c", "wave": "p..."}, {"name": "r", "wave": "0..1"}]]]}


def test_d006_two_blocks_in_one_diagram_is_an_error():
    f = FakeVisio()
    f.apply(wbuild.wave_ops(parse_wavedrom(json.dumps(SRC)), 1, (1.0, 9.0), 0.3))       # the old builder: one diagram
    out = C.d006(f.doc)
    assert len(out) == 1 and "2 IP blocks" in out[0].message


def test_d006_blocks_with_gap_pass_and_a_bridging_span_fails():
    f = FakeVisio()
    f.apply(wbuild.page_ops(parse_wavedrom(json.dumps(SRC)), 1, (1.0, 9.0), 0.3))
    assert C.d006(f.doc) == []
    pg = f.doc.pages[0]
    up, down = sorted(st.diagrams(pg), key=lambda d: -d.pin[1])
    c_up = st.lane_cells(pg, st.live_lanes(pg, up)[0])[0]
    c_dn = st.lane_cells(pg, st.live_lanes(pg, down)[-1])[-1]
    o = Ops()
    sp = o.add("drop", master="visiowork.vssx!WaveSpan", page=1, x=2, y=5, data={"Label": "reset", "Color": "#fcc"})
    o.add("glue", connector=sp, end="begin", shape=c_up.id, cp="lt")
    o.add("glue", connector=sp, end="end", shape=c_dn.id, cp="rb")
    f.apply(o)
    out = C.d006(f.doc)
    assert len(out) == 1 and "across two IP blocks" in out[0].message


# ---- the command
def test_check_command_exit_code_and_report(env, capsys):
    v = env / "t.vcd"
    write_vcd(v, {"clk": clk100(), "d": [(0, 0), (227, 1), (427, 0)]})
    doc = str(env / "w.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "W", "--width", "12", "--height", "5"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--vcd", str(v), "--signals", "tb.d", "--clocks", "tb.clk",
                     "--t-start", "100", "--t-end", "700", "--plain"]) == 0
    capsys.readouterr()
    rep_path = env / "r.yaml"
    assert cli.main(["check", "--doc", doc, "--report", str(rep_path)]) == 0
    rep = yaml.safe_load(rep_path.read_text())
    assert rep["status"] == "PASS" and not [x for x in rep["violations"] if x["rule"] in ("D001", "D002")]
    # the VCD moved: found again through --vcd-root, by file name
    moved = env / "vcds"
    moved.mkdir()
    v.rename(moved / "t.vcd")
    assert cli.main(["check", "--doc", doc]) == 0
    assert "is not found" in capsys.readouterr().out
    assert cli.main(["check", "--doc", doc, "--vcd-root", str(moved)]) == 0
    assert "is not found" not in capsys.readouterr().out


# ---- D001 for a page drawn from a WaveDrom JSON (quantize + hand edits): the JSON names its VCD and window, or `check --vcd`
def _wavedrom_with(env, v, json_obj, name="j"):
    src = env / f"{name}.json"
    src.write_text(json.dumps(json_obj))
    doc = str(env / f"{name}.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "W", "--width", "12", "--height", "5"]) == 0
    rc = cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--plain"])
    return doc, rc


GLITCH_JSON = {"signal": [{"name": "clk", "wave": "p.....", "period": 100, "phase": 77, "lead": "1", "src": "tb.clk"},
                          {"name": "d", "wave": "0.....", "period": 100, "phase": 77, "lead": "0", "src": "tb.d"}],
               "visiowork": {"unit_ns": 1}}


def test_d001_on_a_wavedrom_import_that_names_its_vcd(env, capsys):
    v = env / "t.vcd"
    write_vcd(v, {"clk": clk100(), "d": [(0, 0)]})
    j = json.loads(json.dumps(GLITCH_JSON))
    j["visiowork"].update(vcd=str(v), window_ns=[100, 700])
    doc, rc = _wavedrom_with(env, v, j)
    out = capsys.readouterr().out
    assert any(ln.startswith("check: FAIL ") and " D001 error x" in ln for ln in out.splitlines())    # the one-line summary
    body = "\n".join(ln for ln in out.splitlines() if not ln.startswith("check: "))
    rep = yaml.safe_load(body[body.index("check:") + len("check:"):].replace("\n  ", "\n"))
    assert rc == 1 and any(x["rule"] == "D001" and "lane 'clk'" in x["message"] for x in rep["violations"]), out
    from visiowork.wave import readback
    back = readback.to_wavedoc(C_doc(doc).pages[0])
    assert (back.vcd, back.window_ns) == (str(v), (100.0, 700.0))             # recorded on the diagram, read back into the JSON


def test_check_vcd_option_for_a_wavedrom_import_without_a_record(env, capsys):
    v = env / "t.vcd"
    write_vcd(v, {"clk": clk100(), "d": [(0, 0)]})
    doc, _ = _wavedrom_with(env, v, GLITCH_JSON)
    capsys.readouterr()
    rep = C.check(doc)
    assert not [x for x in rep.violations if x.rule == "D001"]                 # nothing says which VCD: not compared
    assert cli.main(["check", "--doc", doc, "--vcd", f"W={v}:100:700"]) == 1
    rep = yaml.safe_load("\n".join(ln for ln in capsys.readouterr().out.splitlines() if not ln.startswith("check: ")))
    assert any(x["rule"] == "D001" and "lane 'clk'" in x["message"] for x in rep["violations"])
    assert cli.main(["check", "--doc", doc, "--vcd", "W=nope"]) == 2


# ---- D008: a short pulse swallowed by quantising
def test_d008_swallowed_pulse(tmp_path):
    v = tmp_path / "t.vcd"
    write_vcd(v, {"clk": clk100(), "d": [(0, 0), (230, 1), (240, 0)]})        # a 10 ns pulse inside one 100 ns cycle
    lanes = [Lane("d", period=100, phase=27, lead="0", src="tb.d", cells=[Cell("0") for _ in range(6)])]
    doc = wave_page(WaveDoc(lanes=lanes, unit_ns=1.0), v, 100, 700)
    out = C.d008(doc, tmp_path / "x.vsdx")
    assert len(out) == 1 and "0 edges drawn" in out[0].message and "the VCD has 2" in out[0].message
    lanes[0].cells[1] = Cell("1")                                              # an edge drawn that the VCD does not have
    lanes[0].cells[2] = Cell("0")
    ok = Lane("d", period=10, phase=0, lead=None, src="tb.d", cells=[Cell("1" if k == 13 else "0") for k in range(60)])
    assert C.d008(wave_page(WaveDoc(lanes=[ok], unit_ns=1.0), v, 100, 700), tmp_path / "x.vsdx") == []


# ---- D009: a response drawn before the reset edge that causes it
def reset_doc(q_wave: str):
    from visiowork.wave.model import Span
    d = parse_wavedrom(json.dumps({"signal": [{"name": "clk", "wave": "p......."}, {"name": "rst_n", "wave": "1.0..1.."},
                                              {"name": "q", "wave": q_wave}]}))
    d.spans = [Span(["rst_n", "q"], 0, 6, "reset", "#fcc", exact=True)]
    f = FakeVisio()
    f.apply(wbuild.page_ops(d, 1, (1.0, 9.0), 0.3))
    return f.doc


def test_d009_response_before_its_reset():
    out = C.d009(reset_doc("1.0....."))                   # q falls at 2, with the reset edge: fine
    assert out == []
    out = C.d009(reset_doc("10......"))                   # q falls at 1, before rst_n falls at 2
    assert len(out) == 1 and "lane 'q' changes at 1" in out[0].message and "reset edge at 2" in out[0].message


# ---- a span on run lanes: its times read back exactly; D009 only judges changes inside the span
def _runs_reset_doc():
    from visiowork.wave.model import Span
    d = parse_wavedrom(json.dumps({"signal": [
        {"name": "rst_n", "runs": [[0, "1"], [302, "0"], [400, "1"]], "end": 2940},
        {"name": "data_in", "runs": [[0, "=00"], [7, "=01"], [350, "=02"], [500, "=03"]], "end": 2940}],
        "visiowork": {"unit_ns": 0.1}}))
    d.spans = [Span(["rst_n", "data_in"], 302, 400, "rst_n = 0: whole FIFO in reset", "#fcc", exact=True)]
    f = FakeVisio()
    f.apply(wbuild.page_ops(d, 1, (1.0, 9.0), 0.003))
    return f.doc


def test_span_on_run_lanes_reads_back_its_exact_times():
    from visiowork.wave import readback
    (sp,) = readback.to_wavedoc(_runs_reset_doc().pages[0]).spans
    assert (sp.start, sp.end) == (302, 400)


def test_d009_ignores_a_change_before_the_span_starts():
    assert C.d009(_runs_reset_doc()) == []          # data_in changes at 7 (before the span) and at 350 (after the reset edge)


# ---- two spans with the same label close together: the second label moves to the span's bottom edge (R6: both in a free band)
def test_close_span_labels_are_stacked():
    from visiowork.wave.model import Span
    d = parse_wavedrom(json.dumps({"signal": [{"name": "rst_n", "wave": "1010101010"}, {"name": "q", "wave": "0101010101"}]}))
    d.spans = [Span(["rst_n", "q"], 1, 2, "reset", "#fcc", exact=True), Span(["rst_n", "q"], 2, 3, "reset", "#fcc", exact=True)]
    ops = wbuild.page_ops(d, 1, (1.0, 9.0), 0.3).ops
    # round 6: no band labels on the spans' edges any more: each label at its own place relative to its span's begin, never both at one
    pins = [(o["cells"]["TxtPinX"], o["cells"]["TxtPinY"]) for o in ops if o["kind"] == "drop" and o["master"].endswith("WaveSpan")]
    assert len(pins) == 2 and all("BeginX" in x and "BeginY" in y for x, y in pins)
    from visiowork.model import Shape
    def span(i, x0, lr):
        s = Shape(i, f"S{i}", "WaveSpan", "", {"Label": "reset", **({"LabelRow": lr} if lr else {})}, {}, (0, 0), (0, 0), True, 1)
        s.verts = [(x0, 1), (x0 + 0.3, 1), (x0 + 0.3, 2), (x0, 2)]
        return s
    clash = Document("x", [Page(1, "P", 20, 10, {1: span(1, 1.0, None), 2: span(2, 1.1, None)}, [], {})])
    assert any("overlap" in v.message for v in C.d011(clash))
    stacked = Document("x", [Page(1, "P", 20, 10, {1: span(1, 1.0, None), 2: span(2, 1.1, "1")}, [], {})])
    assert not any("overlap" in v.message for v in C.d011(stacked))
