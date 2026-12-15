"""A span starting in a clock lane's lead (before the clock's first edge, after the window start) keeps its exact start: the writer
glues it left of the lane's first cell (fx < 0) and readback takes the Start it records. It used to read back at the first edge, so
D009 missed the reset's fall at the span start and blamed every change up to the release."""
import json

import pytest

from tests.unit.test_check import write_vcd
from visiowork import __main__ as cli
from visiowork import check as C
from visiowork.vsdx import read as vread
from visiowork.wave import codec, readback
from visiowork.wave.model import Span, cell_spans
from visiowork.wave.vcd import quantize, read_vcd


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def test_reset_span_starting_in_a_clock_lead(env):
    clk, t = [(0, 0)], 6053                                     # 100 ps ticks: the clock's first rise 6.0 ns after the window start
    while t < 8300:
        clk += [(t, 1), (t + 70, 0)]
        t += 140
    v = env / "t.vcd"
    write_vcd(v, {"clk_pop": clk, "rst_n": [(0, 1), (6030, 0), (6553, 1)], "rd_ptr": [(0, 0), (6123, 1), (6300, 0), (7000, 1)]},
              timescale="100ps")
    wd = quantize(read_vcd(str(v), ["tb.clk_pop", "tb.rst_n", "tb.rd_ptr"]), 8233, ["tb.clk_pop"], t_start=5993)
    clk_lane = wd.lanes[0]
    assert cell_spans(clk_lane)[0][0] == 60                      # the lead [0, 60) is no cell
    wd.spans = [Span([ln.name for ln in wd.lanes], 37, 560, "rst_n = 0", "#fcc", exact=True)]   # glued on the clock lane
    src = env / "s.json"
    src.write_text(codec.emit_wavedrom(wd))
    doc = str(env / "s.vsdx")
    assert cli.main(["wave", "import", "--doc", doc, "--wavedrom", str(src), "--plain", "--unit-in", "0.005", "--page", "1"]) == 0
    d = vread.read(doc)
    (sp,) = readback.to_wavedoc(d.pages[0]).spans
    assert (sp.start, sp.end) == (37, 560)
    assert C.d009(d) == []
    span = next(s for s in d.pages[0].shapes.values() if s.master == "WaveSpan")
    lane = next(s for s in d.pages[0].shapes.values() if s.data.get("Lane") == "clk_pop")
    x_name = lane.bbox()[0] + 1.5
    assert min(x for x, _ in span.verts) == pytest.approx(x_name + 37 * 0.005, abs=1e-3)   # drawn from 37, not from the first edge


def test_d016_keeps_a_small_figure_s_margins(env):
    from tests.unit.test_p6_p9 import sh
    from visiowork.model import Document, Page
    small = Document("x", [Page(1, "P", 6, 2.1, {1: sh(1, "Text", 3, 1.05, 5, 1.2)}, [], {})])
    assert C.d016(small) == []
