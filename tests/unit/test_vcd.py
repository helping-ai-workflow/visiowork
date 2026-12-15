from pathlib import Path

import pytest

from visiowork.wave.codec import emit_wavedrom
from visiowork.wave.vcd import LaneTooLong, quantize, read_vcd, vcd_timescale_ns

FIX = Path(__file__).resolve().parent.parent / "fixtures" / "vcd" / "example_p1.vcd"


def clk(period, t_end, start=4):
    out, t = [(0, 0)], start
    while t <= t_end:
        out += [(t, 1), (t + period // 2, 0)]
        t += period
    return out


def toggles(times, v0=0):
    out, v = [(0, v0)], v0
    for t in times:
        v ^= 1
        out.append((t, v))
    return out


def clock_edges(lane):
    """Every edge a clock lane draws, as [(units from t_start, level after)]: 'p' = rise at the cell start, fall at mid-cell;
    'n' = fall at the start, rise at mid-cell; a level cell = that level; the lead = the level before the first cell."""
    from visiowork.wave.model import cell_spans
    out, prev = [], (lane.lead if lane.phase > 0 else None)
    for k, (c, (a, b)) in enumerate(zip(lane.cells, cell_spans(lane))):
        t, half = a, (lane.period / 2 if not lane.runs else (b - a) / 2)     # a clipped clock cell: its edge half a period in
        seq = {"p": [(t, "1"), (t + half, "0")], "n": [(t, "0"), (t + half, "1")]}.get(c.value, [(t, c.value)])
        for tt, v in seq:
            if v != prev:
                out.append((tt, v))
            prev = v
    return out


def expand(lane):
    """Full lane back to [(time_units_from_t_start, value)] changes, lead included
    (clock lanes: rising edges only)."""
    if lane.runs:                    # a run lane: each cell is a value at its exact start
        from visiowork.wave.model import cell_spans
        out, prev = [], None
        for c, (a, _) in zip(lane.cells, cell_spans(lane)):
            v = "=" + c.label if c.value == "=" else c.value
            if v != prev:
                out.append((int(a), v))
            prev = v
        return out
    out = []
    if lane.lead is not None and lane.phase > 0 and lane.cells[0].value != "p" and not any(c.value == "p" for c in lane.cells):
        out.append((0, lane.lead))
    prev = out[-1][1] if out else None
    for k, c in enumerate(lane.cells):
        t = lane.phase + k * lane.period
        if c.value == "p":
            out.append((t, "1"))
        elif c.value != prev:
            out.append((t, c.value))
        prev = c.value
    return out


def changes(trace, g, t_end=None, t_start=0):
    """Original trace as [(units from t_start, value)]: level at t_start, then changes."""
    init, prev, out = "x", None, []
    for t, v in trace:
        v = str(v)
        if t <= t_start:
            init, prev = v, v
        elif v != prev and (t_end is None or t <= t_end):
            out.append(((t - t_start) // g, v))
            prev = v
        elif v != prev:
            prev = v
    return [(0, init)] + out


def squash(seq):
    out = []
    for t, v in seq:
        if not out or out[-1][1] != v:
            out.append((t, v))
    return out


def base_traces():
    return {"tb.clk_s": clk(10, 200), "tb.clk_d": clk(12, 200),
            "tb.u.stage_d": toggles([20, 30, 60]),
            "tb.dly": toggles([18, 28, 48])}


def test_sync_lane_gets_clock_period():
    d = quantize(base_traces(), 200, ["tb.clk_s", "tb.clk_d"], timescale_ns=1.0)
    assert d.unit_ns == 2
    by = {ln.name: ln for ln in d.lanes}
    assert by["clk_s"].period == 5 and by["clk_d"].period == 6
    assert by["clk_s"].cells[0].value == "p"
    assert by["stage_d"].period == 5 and not by["stage_d"].async_
    assert by["stage_d"].src == "tb.u.stage_d"


def test_delayed_line_gets_phase():
    d = quantize(base_traces(), 200, ["tb.clk_s", "tb.clk_d"], timescale_ns=1.0)
    dly = {ln.name: ln for ln in d.lanes}["dly"]
    assert (dly.period, dly.phase, dly.async_, dly.lead) == (5, 4, False, "0")


def test_async_lane_falls_back_only_itself():
    tr = base_traces()
    tr = {k: [(t * 2, v) for t, v in s] for k, s in tr.items()}  # ticks of 0.5 ns
    tr["tb.rst"] = [(0, 0), (1, 1), (111, 0)]
    d = quantize(tr, 390, ["tb.clk_s", "tb.clk_d"], timescale_ns=0.5)
    by = {ln.name: ln for ln in d.lanes}
    assert d.unit_ns == 0.5
    # off every clock grid: a run lane with the exact times (0 until 1, 1 until 111, then 0 to the window end)
    assert by["rst"].runs and [(c.value, c.dur) for c in by["rst"].cells] == [("0", 1), ("1", 110), ("0", 279)]
    old = {ln.name: ln for ln in quantize(tr, 390, ["tb.clk_s", "tb.clk_d"], timescale_ns=0.5, runs=False).lanes}
    assert old["rst"].async_ and (old["rst"].period, old["rst"].phase) == (110, 1)
    assert not by["stage_d"].async_ and by["stage_d"].period == 20
    assert not by["dly"].async_ and by["dly"].period == 20
    assert not by["clk_s"].async_


def test_no_transition_moved():
    tr = base_traces()
    d = quantize(tr, 200, ["tb.clk_s", "tb.clk_d"], timescale_ns=1.0)
    by = {ln.name: ln for ln in d.lanes}
    for path in ("tb.u.stage_d", "tb.dly"):
        assert expand(by[path.split(".")[-1]]) == squash(changes(tr[path], 2))


def test_clock_stopped_cycles_are_low():
    rises = [10, 20, 50, 60]
    tr = {"tb.c": [(0, 0)] + [x for r in rises for x in ((r, 1), (r + 5, 0))]}
    d = quantize(tr, 60, ["tb.c"], timescale_ns=1.0)
    ln = d.lanes[0]
    # the rise at 60 is the window end itself: the lane ends there (P5: every lane is clipped at the window end)
    assert d.unit_ns == 10 and ln.period == 1 and ln.phase == 0 and [c.value for c in ln.cells] == list("0pp00p")


def test_repeated_cells_are_cont_and_emit_dots():
    d = quantize(base_traces(), 200, ["tb.clk_s", "tb.clk_d"], timescale_ns=1.0)
    clk_s = {ln.name: ln for ln in d.lanes}["clk_s"]
    assert all(c.cont for c in clk_s.cells[1:] if c.dur is None) and not clk_s.cells[0].cont
    end = sum(c.dur or clk_s.period for c in clk_s.cells) + clk_s.phase              # a clock: its last whole cycle in the window
    assert 100 - clk_s.period < end <= 100
    assert "p......" in emit_wavedrom(d).replace("\n", "")


def test_lane_too_long_raises():
    tr = {"tb.a": [(0, 0), (1, 1), (2, 0)]}
    with pytest.raises(LaneTooLong) as e:
        quantize(tr, 1000, [], runs=False)
    assert e.value.lane == "a" and e.value.count == 1001
    assert len(quantize(tr, 1000, []).lanes[0].cells) == 3          # the same lane as runs: three cells


def test_clock_with_one_edge_names_clock():
    with pytest.raises(ValueError, match="tb.c"):
        quantize({"tb.c": [(0, 0), (5, 1)]}, 20, ["tb.c"])


def test_vector_signal_is_a_bus(tmp_path):
    p = tmp_path / "v.vcd"
    # id '1' of the vector would read as a scalar change if the id token after a 'b' value were not consumed
    p.write_text("$scope module t $end\n$var wire 8 1 v [7:0] $end\n$var wire 1 # c $end\n$var real 64 % r $end\n"
                 "$upscope $end\n$enddefinitions $end\n#0\nb1 1\n0#\nr0.5 %\n#10\nb111110 1\n1#\n#20\nbx 1\n0#\n"
                 "#30\nb111110 1\n1#\n#40\nb1 1\n0#\n")
    tr = read_vcd(str(p), ["t.v", "t.c"])
    assert tr["t.v"] == [(0, "=01"), (10, "=3e"), (20, "x"), (30, "=3e"), (40, "=01")]
    d = quantize(tr, 50, ["t.c"], runs=False)
    v = {ln.name: ln for ln in d.lanes}["v"]
    assert [(c.value, c.label) for c in v.cells] == [("=", "01"), ("=", "3e"), ("x", None), ("=", "3e"), ("=", "01")]
    d = quantize(tr, 50, ["t.c"], t_start=5, runs=False)            # phase 5: the level before it is a bus
    assert {ln.name: ln for ln in d.lanes}["v"].lead == "="
    with pytest.raises(ValueError, match="real.*t.r"):
        read_vcd(str(p), ["t.r"])
    with pytest.raises(KeyError):
        read_vcd(str(p), ["t.nope"])


def test_t_start_folds_early_transitions():
    tr = {"tb.c": clk(10, 100, 10), "tb.r": [(0, 1), (1, 0), (35, 1), (55, 0)]}
    d = quantize(tr, 100, ["tb.c"], t_start=2)
    r = {ln.name: ln for ln in d.lanes}["r"]
    assert d.unit_ns == 1 and not r.async_ and r.period == 10
    assert (r.phase, r.lead) == (3, "0")  # (35-2) mod 10; level at t_start, not the t=0 one
    assert expand(r) == squash(changes(tr["tb.r"], 1, 100, 2))


def test_rename_map():
    tr = {"tb.a": [(0, 0), (1, 1)]}
    d = quantize(tr, 3, [], names={"tb.a": "Alpha"})
    assert d.lanes[0].name == "Alpha" and d.lanes[0].src == "tb.a"


def test_parser_ignores_vectors(tmp_path):
    p = tmp_path / "x.vcd"
    p.write_text("$timescale 10 ns $end\n$scope module t $end\n$var wire 1 ! a $end\n"
                 "$var wire 8 \" v [7:0] $end\n$upscope $end\n$enddefinitions $end\n"
                 "#0\n0!\nb101 \"\n#5\n1!\nb11 \"\nr1.5 !\n#9\nX!\n")
    assert read_vcd(str(p), ["t.a"]) == {"t.a": [(0, "0"), (5, "1"), (9, "x")]}
    assert vcd_timescale_ns(str(p)) == 10.0


SIGS = ["tb.clk_a", "tb.clk_b", "tb.pulse_a", "tb.u_dut.toggle_a",
        "tb.u_dut.u_rx.toggle_b", "tb.u_dut.u_rx.toggle_b_q", "tb.pulse_b", "tb.rst_b_n"]


def test_async_lane_period_is_gcd_of_its_spacing():
    tr = base_traces()
    tr["tb.rst"] = [(0, 1), (33, 0), (68, 1), (103, 0)]  # off every clock grid, 35 apart
    d = quantize(tr, 195, ["tb.clk_s", "tb.clk_d"], runs=False)
    rst = {ln.name: ln for ln in d.lanes}["rst"]
    assert rst.async_ and (rst.period, rst.phase, rst.lead) == (35, 33, "1")
    assert [c.value for c in rst.cells][:3] == ["0", "1", "0"]


def test_real_fixture_exact():
    tr = read_vcd(str(FIX), SIGS)
    ns = vcd_timescale_ns(str(FIX))
    d = quantize(tr, 150000, SIGS[:2], timescale_ns=ns)
    by = {ln.name: ln for ln in d.lanes}
    assert d.unit_ns == 0.5
    assert by["clk_a"].period * 14 == by["clk_b"].period * 10
    # the 0.5 ns reset-assert edge is not on any clock grid: the reset lane is a run lane (exact times)
    assert by["rst_b_n"].runs
    assert not any(ln.async_ or ln.runs for n, ln in by.items() if n not in ("rst_b_n", "rst_a_n"))
    g = round(d.unit_ns / ns)
    for p in SIGS[2:]:
        assert squash(expand(by[p.split(".")[-1]])) == squash(changes(tr[p], g, 150000)), p


def test_real_fixture_full_page_with_t_start():
    tr = read_vcd(str(FIX), SIGS)
    ns = vcd_timescale_ns(str(FIX))
    t0, t1 = 1000, 400000
    d = quantize(tr, t1, SIGS[:2], timescale_ns=ns, t_start=t0)
    by = {ln.name: ln for ln in d.lanes}
    assert d.unit_ns >= 1.0
    for n in ("toggle_b", "toggle_b_q", "pulse_b"):
        assert not by[n].async_, n
    assert all(len(ln.cells) <= 400 for ln in d.lanes)
    assert by["clk_a"].cells[0].value in "p0" and by["clk_a"].period * 14 == by["clk_b"].period * 10
    g = round(d.unit_ns / ns)
    for p in SIGS[2:]:
        ln = by[p.split(".")[-1]]
        assert squash(expand(ln)) == squash(changes(tr[p], g, t1, t0)), p
    # clock rising edges survive exactly
    for c in SIGS[:2]:
        ln = by[c.split(".")[-1]]
        from visiowork.wave.model import lane_end
        stop = lane_end(ln) * g + t0                 # a clock ends at its last whole cycle inside the window
        rises = [(t - t0) // g for t, v in tr[c] if v == "1" and t0 < t < stop]
        assert [t for t, _ in expand(ln)] == rises and t1 - ln.period * g < stop <= t1


def test_vcd_colors_option_by_name_or_path():
    from visiowork.wave import vcd
    from visiowork.wave.model import Lane, WaveDoc
    doc = WaveDoc(lanes=[Lane("a", src="tb.a"), Lane("b", src="tb.b"), Lane("c", src="tb.c")])
    vcd.apply_colors(doc, ["a=#1450be", "tb.b=green"])
    assert [l.color for l in doc.lanes] == ["#1450be", "#14823c", None]
    with pytest.raises(ValueError, match="nope"):
        vcd.apply_colors(doc, ["nope=#fff"])
    with pytest.raises(ValueError, match="name=#hex"):
        vcd.apply_colors(doc, ["a"])


# ---- clock lanes anchored on the first edge in the window (no edge hidden in the lead) ----
def clk100(t_end=1200):
    """period 100, 50% duty: rises at 77 + k*100, falls at 27 + k*100 (k >= 1) / 127 ..."""
    return clk(100, t_end, start=77)


def true_edges(trace, t_start, t_end):
    init, ch = None, []
    for t, v in trace:
        v = str(v)
        if t <= t_start:
            init = v
        elif t <= t_end:
            ch.append((t - t_start, v))
    return init, ch


@pytest.mark.parametrize("t_start,mode,phase,lead", [
    (100, "n", 27, "1"),        # window starts in the HIGH phase, first rise at 0.77 period: 'n' cells on the fall at 0.27
    (150, "p", 27, "0"),        # window starts in the LOW phase: 'p' cells on the first rise
    (177, "p", 0, None),        # window starts exactly on a rise
    (127, "n", 0, None),        # window starts exactly on a fall
])
def test_clock_lane_anchored_on_first_edge(t_start, mode, phase, lead):
    tr = {"tb.clk": clk100()}
    t_end = t_start + 600
    d = quantize(tr, t_end, ["tb.clk"], t_start=t_start)
    from visiowork.wave.model import lane_end
    ln, g = d.lanes[0], int(d.unit_ns)
    assert (ln.period * g, ln.phase * g, ln.lead, ln.cells[0].value) == (100, phase, lead, mode)
    assert all(c.value == mode for c in ln.cells)
    assert lane_end(ln) * g == 600                                             # exactly to the window end
    assert 2 * ln.phase < ln.period
    init, ch = true_edges(tr["tb.clk"], t_start, t_end)
    drawn = [(t * g, v) for t, v in clock_edges(ln) if t < lane_end(ln)]
    ch = [(t, v) for t, v in ch if t < lane_end(ln) * g]                 # the clock ends at its last whole cycle in the window
    if lead is None:            # an edge exactly at t_start: the first cell draws it at 0
        assert drawn[0] == (0, init)
        drawn = drawn[1:]
    assert drawn == ch          # every edge at its true time, none lost in the lead


def test_clock_high_phase_start_has_no_glitch():
    """The reported defect: window starts while the clock is high, first rise > half a period away. The old importer drew the lead
    high over the falling edge and a 'p' cell rising from high; the lead must be the opposite of the first cell's starting edge."""
    ln = quantize({"tb.clk": clk100()}, 700, ["tb.clk"], t_start=100).lanes[0]
    assert ln.cells[0].value == "n" and ln.lead == "1"


def test_clock_n_lane_roundtrips_codec_and_readback():
    from tests.unit.test_wave_build import built
    from visiowork.wave import readback
    from visiowork.wave.codec import parse_wavedrom
    tr = {"tb.clk": clk100(), "tb.d": [(0, 0), (227, 1), (427, 0)]}
    d = quantize(tr, 700, ["tb.clk"], t_start=100)
    text = emit_wavedrom(d)
    assert '"wave": "n' in text.replace("'", '"') or "n....." in text
    back = parse_wavedrom(text)
    assert [(ln.phase, ln.lead, [c.value for c in ln.cells]) for ln in back.lanes] == \
           [(ln.phase, ln.lead, [c.value for c in ln.cells]) for ln in d.lanes]
    f = built(d)
    rb = readback.to_wavedoc(f.doc.pages[0])
    assert emit_wavedrom(rb) == text
    clk_rb = rb.lanes[0]
    assert (clk_rb.phase, clk_rb.lead, clk_rb.cells[0].value) == (27, "1", "n")


def test_clock_n_duty_note_names_n():
    # high 30, low 70; window starts high: anchored on the fall
    tr = {"tb.c": [(0, 0)] + [x for r in range(10, 600, 100) for x in ((r, 1), (r + 30, 0))]}
    note = []
    d = quantize(tr, 500, ["tb.c"], t_start=20, report=note)
    ln = d.lanes[0]
    assert note and "not 50%" in note[0] and "'n'" in note[0] and "30/100" in note[0]
    # a 50% clock cell would put the rise at mid-cell: the clock is drawn as runs instead, every edge exact
    assert ln.runs and "drawn as runs" in note[-1]
    from visiowork.wave.model import cell_spans
    starts = [(a * d.unit_ns + 20, c.value) for c, (a, _) in zip(ln.cells, cell_spans(ln))]
    assert starts[:4] == [(20, "1"), (40, "0"), (110, "1"), (140, "0")]
