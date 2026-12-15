"""Reviewer findings P2-P5 on VCD imports: clocks that stop / restart, a bus lead without its label, a page title above the page top,
lanes running past the window end."""
import json
import pathlib

import pytest

from tests.unit.test_check import write_vcd
from visiowork import __main__ as cli
from visiowork import check as C
from visiowork.vsdx import read as vread
from visiowork.wave import build
from visiowork.wave.model import cell_spans, lane_end
from visiowork.wave.vcd import quantize, read_vcd


def stop_restart(restart=667):
    """10 ns clock rising at 5 + k*10; it stops low after the fall at 600 and restarts with a rise at `restart` (667: another phase)."""
    out, t = [(0, 0)], 5
    while t < 600:
        out += [(t, 1), (t + 5, 0)]
        t += 10
    t = restart
    while t < 900:
        out += [(t, 1), (t + 5, 0)]
        t += 10
    return out


def test_p2_clock_stop_and_restart_is_exact(tmp_path):
    v = tmp_path / "c.vcd"
    write_vcd(v, {"clk": stop_restart()})
    note = []
    d = quantize(read_vcd(str(v), ["tb.clk"]), 900, ["tb.clk"], report=note)
    ln = d.lanes[0]
    assert ln.runs and any("drawn as runs" in n for n in note)
    g = d.unit_ns
    starts = {round(a * g, 6): c.value for c, (a, _) in zip(ln.cells, cell_spans(ln))}
    assert starts[595] == "p" and starts[605] == "0" and starts[667] == "p"     # last cycle, the stop (a level), the restart at 667
    assert not any(595 < t < 667 and val in "p1" for t, val in starts.items())   # no phantom pulse while stopped
    assert len(ln.cells) < 120                                  # full cycles stay one cell each


def test_p2_restart_on_the_same_grid_stays_a_cycle_lane(tmp_path):
    v = tmp_path / "c.vcd"
    write_vcd(v, {"clk": stop_restart(665)})                   # 665 = 5 + 66 * 10: back on the grid
    d = quantize(read_vcd(str(v), ["tb.clk"]), 900, ["tb.clk"])
    ln = d.lanes[0]
    t = {round(a * d.unit_ns, 6): c.value for c, (a, _) in zip(ln.cells, cell_spans(ln))}
    assert not ln.runs and t[605] == "0" and t[655] == "0" and t[665] == "p"


def test_p2_check_passes_the_restarted_clock(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    v = tmp_path / "c.vcd"
    write_vcd(v, {"clk": stop_restart(), "d": [(0, 0), (305, 1), (705, 0)]})
    doc = str(tmp_path / "c.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "C", "--width", "12", "--height", "5"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--vcd", str(v), "--signals", "tb.d", "--clocks", "tb.clk",
                     "--t-end", "900", "--plain", "--unit-in", "0.02"]) == 0
    rep = C.check(doc)
    assert not [x for x in rep.violations if x.rule in ("D001", "D002", "D008")], rep.to_yaml()


def test_p3_bus_value_at_window_start_keeps_its_label(tmp_path):
    p = tmp_path / "b.vcd"
    p.write_text("$timescale 1ns $end\n$scope module t $end\n$var wire 8 ! v [7:0] $end\n$var wire 1 # c $end\n$upscope $end\n"
                 "$enddefinitions $end\n#0\nb1010 !\n0#\n#10\n1#\n#15\n0#\n#20\n1#\n#25\n0#\n#30\n1#\nb11 !\n#35\n0#\n#40\n1#\n"
                 "#45\n0#\n#50\n1#\n")
    d = quantize(read_vcd(str(p), ["t.v", "t.c"]), 50, ["t.c"], t_start=5)
    v = next(ln for ln in d.lanes if ln.name == "v")
    assert v.runs and (v.cells[0].value, v.cells[0].label) == ("=", "0a")      # the value before the first change, labelled
    assert all(a.label != b.label for a, b in zip(v.cells, v.cells[1:]))      # no transition between two equal values


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def test_p4_title_and_content_from_the_page_top(env):
    src = env / "w.json"
    src.write_text(json.dumps({"signal": [{"name": f"s{i}", "wave": "01.0"} for i in range(4)], "visiowork": {"title": "T"}}))
    doc = str(env / "w.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "W", "--width", "12", "--height", "9"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--plain"]) == 0
    p = vread.read(doc).pages[0]
    boxes = [s.bbox() for s in p.shapes.values() if not s.one_d]
    top = max(b[3] for b in boxes)
    assert p.height < 9 and p.height - 0.6 < top <= p.height                 # just below the top edge, the page sized to the content (R8)
    assert 0.25 <= min(b[1] for b in boxes) <= 1.0                           # and ends a margin above the bottom: no empty half page
    assert C.d016(vread.read(doc)) == []


def test_p4_a_page_too_short_grows(env):
    src = env / "t.json"
    src.write_text(json.dumps({"signal": [{"name": f"s{i}", "wave": "01"} for i in range(30)], "visiowork": {"title": "T"}}))
    doc = str(env / "t.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "W", "--width", "12", "--height", "5"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--plain"]) == 0
    p = vread.read(doc).pages[0]
    assert p.height > 12 and all(0 <= s.bbox()[1] and s.bbox()[3] <= p.height for s in p.shapes.values() if not s.one_d)


def test_p5_no_lane_past_the_window_end():
    ROOT = pathlib.Path(__file__).resolve().parents[2]
    F = ROOT / "tests" / "fixtures" / "vcd" / "example_p1.vcd"
    sigs = ["tb.clk_a", "tb.clk_b", "tb.pulse_a", "tb.u_dut.toggle_a", "tb.u_dut.u_rx.toggle_b", "tb.pulse_b", "tb.rst_b_n"]
    from visiowork.wave.vcd import vcd_timescale_ns
    tr = read_vcd(str(F), sigs)
    t0, t1 = 1000, 60000
    d = quantize(tr, t1, sigs[:2], timescale_ns=vcd_timescale_ns(str(F)), t_start=t0)
    end = (t1 - t0) * vcd_timescale_ns(str(F)) / d.unit_ns
    for ln in d.lanes:
        e = lane_end(ln)
        assert e <= end + 1e-9, ln.name
        if not any(c.value in "pn" for c in ln.cells):
            assert e == pytest.approx(end), ln.name                         # a data lane ends exactly at the window end
        else:
            assert e > end - ln.period - 1e-9, ln.name                       # a clock: at its last whole cycle


def test_p2_clock_that_stops_high_is_drawn_with_every_edge(tmp_path, monkeypatch):
    """A clock that stops HIGH: the WaveBlock draws no edge from a clock cell into a level, so that stretch is drawn as levels."""
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    out, t = [(0, 0)], 5
    while t < 300:
        out += [(t, 1), (t + 5, 0)]
        t += 10
    out += [(305, 1), (407, 0)]                          # rises at 305, stays high, falls at 407
    t = 417
    while t < 600:
        out += [(t, 1), (t + 5, 0)]
        t += 10
    v = tmp_path / "h.vcd"
    write_vcd(v, {"clk": out, "d": [(0, 0), (155, 1)]})
    doc = str(tmp_path / "h.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "H", "--width", "12", "--height", "5"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--vcd", str(v), "--signals", "tb.d", "--clocks", "tb.clk",
                     "--t-end", "600", "--plain", "--unit-in", "0.02"]) == 0
    rep = C.check(doc)
    assert not [x for x in rep.violations if x.rule in ("D001", "D002", "D008")], rep.to_yaml()
