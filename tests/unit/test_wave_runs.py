"""P10: run lanes. A lane whose changes are on no clock grid (an async reset clearing a register at 217.0 ns while it otherwise changes
on clk edges at 85.3 + k*10 ns, a TB input 0.5 ns after an edge) is drawn with one cell per value, each with its exact duration: exact
VCD timing at a cell count bounded by the number of changes. JSON: lane `runs: [[t, v], ...]` (+ optional `end`), base units."""
import json
import pathlib

import pytest

from tests.unit.fake_apply import FakeVisio
from tests.unit.test_check import write_vcd
from visiowork import __main__ as cli
from visiowork import check as C
from visiowork.vsdx import read as vread
from visiowork.wave import build, readback
from visiowork.wave import struct as st
from visiowork.wave.codec import emit_wavedrom, parse_wavedrom
from visiowork.wave.model import cell_spans
from visiowork.wave.vcd import quantize, read_vcd

RUNS_JSON = {"signal": [{"name": "clk", "wave": "p.............................", "period": 100, "src": "tb.clk"},
                        {"name": "q", "src": "tb.q", "runs": [[0, "x"], [853, "0"], [2170, "1"], [2200, "=a5"]], "end": 3000}],
             "visiowork": {"unit_ns": 0.1}}


def test_codec_round_trip_and_end_defaults():
    j = json.loads(json.dumps(RUNS_JSON))
    j["signal"][1]["runs"] = [[0, "x"], [853, "0"]]
    j["signal"][1]["end"] = 1000
    d = parse_wavedrom(json.dumps(j))
    q = d.lanes[1]
    assert q.runs and [(c.value, c.dur) for c in q.cells] == [("x", 853), ("0", 147)]
    assert json.loads(emit_wavedrom(d))["signal"][1] == {"name": "q", "runs": [[0, "x"], [853, "0"]], "end": 1000, "src": "tb.q"}
    del j["signal"][1]["end"]                                   # no end: where the other lanes end (here the clock: 30 x 100)
    assert cell_spans(parse_wavedrom(json.dumps(j)).lanes[1])[-1][1] == 3000
    j["visiowork"]["window_ns"] = [0, 120]                      # ... or at the window end (120 ns = 1200 units of 0.1 ns)
    assert cell_spans(parse_wavedrom(json.dumps(j)).lanes[1])[-1][1] == 1200
    for bad in ([[0, "x"], [0, "1"]], [[0, "xx"]], [], [[0]]):
        j["signal"][1]["runs"] = bad
        with pytest.raises(ValueError):
            parse_wavedrom(json.dumps(j))


def scenario(tmp_path):
    """clk 10 ns (edges at 85.3 + k*10, in 0.1 ns ticks), q changes on edges but is cleared by an async reset at 217.0; tb input `din`
    changes 0.5 ns after an edge; a 2 ns reset pulse."""
    v = tmp_path / "s.vcd"
    clk = [(0, 0)] + [x for k in range(0, 40) for x in ((853 + k * 100, 1), (853 + k * 100 + 50, 0))]
    write_vcd(v, {"clk": clk, "q": [(0, 0), (1153, 1), (1453, 0), (1653, 1), (2170, 0), (2453, 1)],
                  "din": [(0, 0), (958, 1), (1373, 0)], "rst": [(0, 0), (2150, 1), (2170, 0)]}, timescale="100ps")
    return v


def test_quantize_gives_exact_runs_without_rounding(tmp_path):
    v = scenario(tmp_path)
    tr = read_vcd(str(v), ["tb.clk", "tb.q", "tb.din", "tb.rst"])
    d = quantize(tr, 3000, ["tb.clk"], timescale_ns=0.1)
    by = {ln.name: ln for ln in d.lanes}
    assert not by["clk"].runs
    for name in ("q", "din", "rst"):
        ln = by[name]
        assert ln.runs, name
        changes = [((t * 0.1) / d.unit_ns, v_) for t, v_ in tr[f"tb.{name}"] if 0 < t <= 3000]
        starts = [(a, c.value) for c, (a, _) in zip(ln.cells, cell_spans(ln))][1:]
        assert starts == [(pytest.approx(t), v_) for t, v_ in changes], name       # every change at its exact time
        assert len(ln.cells) == len(changes) + 1                                    # one cell per run, not per gcd step
        assert cell_spans(ln)[-1][1] == pytest.approx(3000 * 0.1 / d.unit_ns)       # ends at the window end


def test_vsdx_build_readback_and_zero_tolerance_check(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    v = scenario(tmp_path)
    doc = str(tmp_path / "r.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "R", "--width", "12", "--height", "5"]) == 0
    rc = cli.main(["wave", "import", "--doc", doc, "--page", "1", "--vcd", str(v), "--signals", "tb.q", "tb.din", "tb.rst",
                   "--clocks", "tb.clk", "--t-end", "3000", "--plain", "--unit-in", "0.01"])
    out = capsys.readouterr().out
    assert rc == 0, out
    rep = C.check(doc)
    assert not [x for x in rep.violations if x.rule in ("D001", "D008", "D002")], rep.to_yaml()
    from visiowork.lint import wave_rules
    assert len(wave_rules.w012(vread.read(doc), None)) == 3                         # run lanes are marked not cycle-editable (info)
    p = vread.read(doc).pages[0]
    (d,) = st.diagrams(p)
    unit = float(d.data["Unit"])
    for ln in st.live_lanes(p, d):
        if ln.data.get("Runs") != "1":
            continue
        cells = st.lane_cells(p, ln)
        for a, b in zip(cells, cells[1:]):                       # stored: each cell its duration wide, abutting the next one
            assert a.size[0] == pytest.approx(float(a.data["Dur"]) * unit)
            assert a.bbox()[2] == pytest.approx(b.bbox()[0], abs=1e-6)
    back = readback.to_wavedoc(p)
    q = next(ln for ln in back.lanes if ln.name == "q")
    assert q.runs and json.loads(emit_wavedrom(back))["signal"][[ln.name for ln in back.lanes].index("q")]["runs"][1][1] == "1"


def test_fake_visio_round_trip():
    d = parse_wavedrom(json.dumps(RUNS_JSON))
    f = FakeVisio()
    f.apply(build.page_ops(d, 1, (1.0, 7.0), 0.003))
    back = readback.to_wavedoc(f.doc.pages[0])
    assert emit_wavedrom(back) == emit_wavedrom(d)


def test_com_path_refuses_run_lanes(tmp_path, capsys):
    j = tmp_path / "r.json"
    j.write_text(json.dumps(RUNS_JSON))
    assert cli.main(["wave", "import", "--doc", str(tmp_path / "x.vsdx"), "--via", "com", "--page", "1", "--wavedrom", str(j)]) == 2
    assert "--via vsdx only" in capsys.readouterr().err
