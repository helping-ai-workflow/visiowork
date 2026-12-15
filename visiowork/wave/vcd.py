"""VCD import -> WaveDoc with exact per-lane period/phase. Pure Python, stdlib only.

Contract: a transition is never moved. Times are taken relative to ``t_start``; cell k of a
lane starts at ``phase + k*period`` (base units) and holds the value at that instant; every
transition in (t_start, t_end] must fall exactly on a cell boundary, otherwise the lane is marked
``async_=True`` and its period is the gcd of the spacing between its own transitions (1 base unit
at worst), which still puts every transition on a cell boundary. Samples at or before ``t_start`` are folded
into each lane's initial level. ``phase = (first transition - t_start) mod period``; the level
over [t_start, phase) is stored in ``Lane.lead`` (None when phase == 0), so the full trace is
recoverable from t_start.

Clock lanes (``clocks``) are anchored on their FIRST edge in the window: a rise gives 'p' cells, a fall 'n' cells (WaveDrom 'n'
= falling edge at the cell start, rising at mid-cell), with ``phase`` = that edge (mod the period). So the lead before the first
cell is always constant (the level before that edge) and never hides an edge: anchoring on the first RISE when the window starts
in the high phase would draw the lead high straight over the falling edge and then a 'p' cell rising from an already-high level (a
glitch in Visio). An edge exactly at ``t_start`` (the level at t_start differs from the one before) counts as the first edge, at 0.

Candidate periods (the lane's own clock period): each clock's period at
1x, plus the base unit. Integer multiples are deliberately not tried: one block stays exactly
one cycle of that lane's clock domain, and a lane with few transitions cannot silently pick an
arbitrarily coarse period. Of the fitting candidates the largest wins.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from functools import reduce
from math import gcd
from typing import Optional

from .color import norm_color
from .model import Cell, Lane, WaveDoc

MAX_CELLS = 400
_SCALAR = {"0": "0", "1": "1", "x": "x", "X": "x", "z": "z", "Z": "z"}
_UNITS_NS = {"s": 1e9, "ms": 1e6, "us": 1e3, "ns": 1.0, "ps": 1e-3, "fs": 1e-6}


class LaneTooLong(Exception):
    def __init__(self, lane: str, count: int):
        super().__init__(f"lane '{lane}' needs {count} cells (max {MAX_CELLS})")
        self.lane, self.count = lane, count


def vcd_timescale_ns(path: str) -> float:
    """VCD $timescale converted to nanoseconds (1.0 if absent)."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = ""
        for line in f:
            text += line
            if "$timescale" in text and "$end" in text.split("$timescale", 1)[1]:
                break
            if "$enddefinitions" in text:
                break
    m = re.search(r"\$timescale\s+(\d+)\s*([a-z]+)\s*\$end", text)
    if not m:
        return 1.0
    return int(m.group(1)) * _UNITS_NS[m.group(2)]


def _vec_value(bits: str, width: int) -> str:
    """A VCD vector value ('b' digits, MSB first, left-extended) -> '=<hex>' (bus cell), 'x' or 'z'."""
    b = bits.lower()
    if "x" in b:
        return "x"
    if "z" in b:
        return "z" if set(b) == {"z"} else "x"
    return "=" + format(int(b, 2), "0{}x".format((width + 3) // 4))


def read_vcd(path: str, signals: list) -> dict:
    """Value changes of the given hierarchical paths, in VCD timescale ticks.

    Returns {path: [(t, v)]} with repeated values dropped: v is '0'|'1'|'x'|'z' for a 1-bit
    variable, '=<hex>' (zero-padded to the width) / 'x' / 'z' for a vector, which quantize
    draws as a bus ('=' cells labelled with the hex value). Reals are not supported.
    Raises KeyError for a path that is not in the VCD.
    """
    widths: dict = {}  # path -> width of a wanted vector
    ids: dict = {}  # id code -> [paths]
    vectors: dict = {}  # path -> width (non-scalar vars)
    want = set(signals)
    scope: list = []
    out = {s: [] for s in signals}
    found: set = set()
    t = 0
    vec_val = None  # the digits of a 'b' token, waiting for its id token
    in_defs = True
    toks_iter = None
    with open(path, encoding="utf-8", errors="replace") as f:
        pending: list = []
        for line in f:
            if in_defs:
                pending += line.split()
                while "$end" in pending:
                    i = pending.index("$end")
                    cmd, pending = pending[:i], pending[i + 1:]
                    if not cmd:
                        continue
                    if cmd[0] == "$scope" and len(cmd) >= 3:
                        scope.append(cmd[2])
                    elif cmd[0] == "$upscope":
                        if scope:
                            scope.pop()
                    elif cmd[0] == "$var" and len(cmd) >= 5:
                        full = ".".join(scope + [cmd[4]])
                        if cmd[2] != "1" and (cmd[1] == "real" or full not in want):
                            vectors.setdefault(full, cmd[2])
                        elif full in want:
                            if cmd[2] != "1":
                                widths[full] = int(cmd[2])
                            ids.setdefault(cmd[3], []).append(full)
                            found.add(full)
                    elif cmd[0] == "$enddefinitions":
                        in_defs = False
                if in_defs and not pending:
                    continue
                if in_defs:
                    continue
                # enddefinitions reached; any remaining tokens belong to the body
                line = " ".join(pending)
                pending = []
            for tok in line.split():
                if vec_val is not None:          # the id token after a 'b' / 'r' value
                    for p in ids.get(tok, ()):
                        if p in widths and vec_val[0] in "bB":
                            tr = out[p]
                            v = _vec_value(vec_val[1:], widths[p])
                            if not tr or tr[-1][1] != v:
                                tr.append((t, v))
                    vec_val = None
                    continue
                c = tok[0]
                if c == "#":
                    try:
                        t = int(tok[1:])
                    except ValueError:
                        pass
                elif c == "$":
                    continue
                elif c in "bBrR":
                    vec_val = tok
                elif c in _SCALAR and len(tok) > 1:
                    for p in ids.get(tok[1:], ()):
                        tr = out[p]
                        v = _SCALAR[c]
                        if not tr or tr[-1][1] != v:
                            tr.append((t, v))
    missing = want - found
    vec = sorted(m for m in missing if m in vectors)
    if vec:
        raise ValueError("real variables are not supported: " + ", ".join(vec))
    if missing:
        raise KeyError(f"signals not found in VCD: {sorted(missing)}")
    return out


def _changes(trace, t_start: int, t_end: int) -> tuple:
    """(level at t_start or None, [(t_start < t <= t_end, v)] value changes)."""
    init, prev, ch = None, None, []
    for t, v in trace:
        v = str(v)
        if t <= t_start:
            init, prev = v, v
        elif v != prev:
            prev = v
            if t <= t_end:
                ch.append((t, v))
    return init, ch


def _edge_at_start(trace, t_start: int) -> bool:
    """True when the trace changes level exactly at t_start (a 0/1 sample at t_start after a different earlier value)."""
    before = at = None
    for t, v in trace:
        v = str(v)
        if t < t_start:
            before = v
        elif t == t_start:
            at = v
        else:
            break
    return before is not None and at is not None and at != before and at in "01" and before in "01"


def _cells(values: list) -> list:
    out, prev = [], None
    for v in values:
        if v.startswith("="):
            out.append(Cell("=", label=v[1:], cont=(v == prev)))
        else:
            out.append(Cell(v, cont=(v == prev)))
        prev = v
    return out


def quantize(traces: dict, t_end: int, clocks: list, names: Optional[dict] = None,
             timescale_ns: float = 1.0, report: Optional[list] = None,
             t_start: int = 0, runs: Optional[bool] = None) -> WaveDoc:
    """Build a WaveDoc from traces without moving any transition (see module docstring).

    ``traces``: {hier_path: [(t, value)]} in timescale ticks; ``clocks``: paths drawn as clock
    cells ('p' or 'n', anchored on the first edge: module docstring). Window is (t_start, t_end]. Base unit = gcd of every
    non-clock transition time, each clock period and each clock anchor edge, all relative to t_start. ``report`` (optional
    list) collects notes (e.g. non-50% duty clocks).

    ``runs``: how a non-clock lane is drawn. None (default): a lane on its clock grid gets one cell per cycle (cycle-editable); a lane
    off every clock grid becomes a RUN lane: one cell per value, each with its exact duration (Lane.runs, Cell.dur), so an async reset
    or an input 0.5 ns after an edge is drawn at its exact time with as many cells as it has changes (the old fallback stepped the
    lane by the gcd of its spacing, thousands of cells). True: every non-clock lane is a run lane; False: never (the gcd fallback).
    The cap (MAX_CELLS) counts runs.
    """
    names = names or {}
    note = report if report is not None else []
    clk_info: dict = {}
    parsed: dict = {}
    g = 0
    for path, tr in traces.items():
        init, ch = _changes(tr, t_start, t_end)
        ch = [(t - t_start, v) for t, v in ch]
        parsed[path] = (init, ch)
        if path in clocks:
            edges = [(t, v) for t, v in ch if v in "01"]
            if _edge_at_start(tr, t_start):
                edges.insert(0, (0, init))
            rises = [t for t, v in edges if v == "1"]
            if len(rises) < 2:
                raise ValueError(f"clock {path} needs at least two rising edges in the window")
            period = 0
            for a, b in zip(rises, rises[1:]):
                period = gcd(period, b - a)
            spacing = Counter(b - a for a, b in zip(rises, rises[1:])).most_common(1)[0][0]
            if spacing != period and not all((b - a) % spacing == 0 for a, b in zip(rises, rises[1:])):
                period = spacing          # a restart off the grid: the clock's own period, not the gcd of every spacing
            mode = "p" if edges[0][1] == "1" else "n"
            anchor = [t for t, v in edges if v == ("1" if mode == "p" else "0")]
            other = [t for t, v in edges if v != ("1" if mode == "p" else "0") and t > anchor[0]]
            if other and 2 * (other[0] - anchor[0]) != period:
                hi = other[0] - anchor[0] if mode == "p" else period - (other[0] - anchor[0])
                note.append(f"{path}: duty {hi}/{period} ticks is not 50% (still '{mode}')")
            clk_info[path] = (period, anchor, mode, edges, init)
            g = gcd(g, period)
            target = "1" if mode == "p" else "0"
            regular = all(((t - anchor[0]) % period == 0) if v == target else (2 * ((t - anchor[0]) % period) == period)
                          for t, v in edges)
            for r, _v in (edges if not regular else [(a, None) for a in anchor]):
                g = gcd(g, r)               # an irregular clock (stop / restart off its grid, other duty): every edge on the base grid
        else:
            for t, _v in ch:
                g = gcd(g, t)
    g = g or 1
    t_end_u = (t_end - t_start) // g
    periods_u = sorted({clk_info[c][0] // g for c in clocks}, reverse=True)
    lanes = []
    for path in traces:
        name = names.get(path, path.split(".")[-1])
        init, ch = parsed[path]
        lvl = init or "x"
        if path in clk_info:
            period, anchor, mode, edges, cinit = clk_info[path]
            period_u = period // g
            edge_u = {r // g for r in anchor}
            phase = min(edge_u) % period_u
            n = (t_end_u - phase) // period_u + 1
            if n > MAX_CELLS:
                raise LaneTooLong(name, n)
            ts = [t // g for t, _ in ch]
            vals = []
            for k in range(max(n, 0)):
                b = phase + k * period_u
                if b in edge_u:
                    vals.append(mode)
                else:                       # no anchor edge here (a stopped / gated clock): the level at that instant
                    i = bisect_right(ts, b) - 1
                    vals.append((ch[i][1] if i >= 0 else lvl)[:1])
            ln = Lane(name=name, period=period_u, phase=phase, cells=_cells(vals), src=path, lead=lvl if phase > 0 else None)
            _clip(ln, t_end_u, clock=True)
            from .model import lane_end
            stop = lane_end(ln)               # the clock ends at its last whole cycle in the window: compare up to there
            want = [(int(t // g) if t % g == 0 else t / g, v) for t, v in edges if 0 < t / g < stop]
            if _drawn_changes(ln, stop) != want:
                # the grid does not reproduce the clock (it stops and restarts off the grid, its duty changes, ...): draw it as runs,
                # full cycles where the clock runs regularly and levels where it does not, every edge at its exact time
                ln = _clock_runs(name, path, [(t // g, v) for t, v in edges], lvl, period_u, t_end_u)
                note.append(f"{path}: the clock stops / restarts off its {period}-tick grid: drawn as runs (exact edges)")
            lanes.append(ln)
            continue
        ts = [t // g for t, _ in ch]
        on_grid = bool(ts) and any(all((t - ts[0]) % p == 0 for t in ts) for p in periods_u)
        if runs or (runs is None and ts and not on_grid):
            cells = []
            prev_t = 0
            vals = [(0, lvl)] + [(t // g, v) for t, v in ch]
            if len(vals) > MAX_CELLS:
                raise LaneTooLong(name, len(vals))
            for (t, v), nxt in zip(vals, vals[1:] + [(t_end_u, None)]):
                c = _cells([v])[0]
                c.cont = False
                c.dur = nxt[0] - t
                cells.append(c)
            lanes.append(Lane(name=name, period=1, phase=0, cells=[c for c in cells if c.dur > 0] or cells[:1], src=path, runs=True))
            continue
        if ts:
            fit = next((p for p in periods_u if all((t - ts[0]) % p == 0 for t in ts)), None)
            async_ = fit is None
            # an async lane steps by the gcd of its own transition spacing: still exact, far fewer cells
            period_u = (reduce(gcd, (t - ts[0] for t in ts[1:]), 0) or 1) if async_ else fit
            phase = ts[0] % period_u
        else:
            period_u = periods_u[0] if periods_u else 1
            async_, phase = not periods_u, 0
        n = (t_end_u - phase) // period_u + 1
        if n > MAX_CELLS:
            raise LaneTooLong(name, n)
        vals = []
        for k in range(max(n, 0)):
            i = bisect_right(ts, phase + k * period_u) - 1
            vals.append(ch[i][1] if i >= 0 else lvl)
        if phase > 0 and lvl.startswith("=") and runs is not False:
            # a bus whose window starts before its first change: a lead cannot carry the value's label, a run can
            lanes.append(_runs_lane(name, path, [(0, lvl)] + [(t // g, v) for t, v in ch], t_end_u))
            continue
        ln = Lane(name=name, period=period_u, phase=phase, cells=_cells(vals), src=path, async_=async_,
                  lead=(lvl[:1] if phase > 0 else None))
        _clip(ln, t_end_u)
        lanes.append(ln)
    return WaveDoc(lanes=lanes, unit_ns=g * timescale_ns)


def _runs_lane(name: str, path: str, vals: list, t_end_u: int) -> Lane:
    """[(t, value)] changes (t from 0, increasing) -> a run lane ending at t_end_u."""
    if len(vals) > MAX_CELLS:
        raise LaneTooLong(name, len(vals))
    cells = []
    for (t, v), nxt in zip(vals, vals[1:] + [(t_end_u, None)]):
        if nxt[0] <= t:
            continue
        c = _cells([v])[0]
        c.cont, c.dur = False, nxt[0] - t
        cells.append(c)
    return Lane(name=name, period=1, phase=0, cells=cells, src=path, runs=True)


def _clip(ln: Lane, t_end_u: int, clock: bool = False) -> None:
    """Every lane ends exactly at the window end: its last cell takes its own duration. A clock's last partial cycle stays a clock cell
    (its edge at half a PERIOD from the cell start, cut at the window end: the builder overrides that cell's clock geometry)."""
    from .model import cell_spans
    spans = cell_spans(ln)
    while ln.cells and spans[-1][0] >= t_end_u:
        ln.cells.pop()
        spans.pop()
    if not ln.cells or spans[-1][1] <= t_end_u:
        return
    a = spans[-1][0]
    rem = t_end_u - a
    c = ln.cells[-1]
    c.dur = rem


def _drawn_changes(ln: Lane, end: float) -> list:
    """[(t, level)] of every level change a clock lane draws in (0, end)."""
    from .model import cell_spans
    from .model import clock_half
    out, prev = [], (ln.lead if ln.phase > 0 else None)
    for k, (c, (a, b)) in enumerate(zip(ln.cells, cell_spans(ln))):
        m = a + (clock_half(ln, k) if c.value in "pPnN" else 0)        # a clock cell's edge: half a period in (a cut cell too)
        seq = {"p": [(a, "1"), (m, "0")], "n": [(a, "0"), (m, "1")]}.get(c.value, [(a, c.value)])
        seq = [(t, v) for t, v in seq if t < b]
        for t, v in seq:
            if prev is not None and v != prev and 0 < t < end:
                out.append((t, v))
            prev = v
    return [(int(t) if float(t).is_integer() else t, v) for t, v in out]


def _clock_runs(name: str, path: str, edges: list, init: str, period: int, t_end_u: int) -> Lane:
    """A clock as runs: a 'p' / 'n' cell (one period) where a full regular cycle starts (edge, opposite edge at half a period, nothing
    else before the next period), else level runs between edges."""
    times = [t for t, _ in edges]
    cells, t, lvl, i = [], 0, init or "x", 0
    half = period / 2
    while t < t_end_u:
        while i < len(edges) and edges[i][0] <= t:
            lvl = edges[i][1]
            i += 1
        at_edge = any(abs(e - t) < 1e-9 for e in times)
        if at_edge and lvl in "01" and t + period <= t_end_u:
            j = bisect_right(times, t)
            nxt = edges[j] if j < len(edges) else None
            after = edges[j + 1][0] if j + 1 < len(edges) else None
            if nxt is not None and nxt[0] == t + half and nxt[1] != lvl and (after is None or after >= t + period):
                cells.append(Cell("p" if lvl == "1" else "n", dur=period))
                t += period
                continue
        j = bisect_right(times, t)
        stop = min(times[j] if j < len(times) else t_end_u, t_end_u)
        if cells and cells[-1].value == lvl and cells[-1].value not in "pn":
            cells[-1].dur += stop - t
        else:
            cells.append(Cell(lvl, dur=stop - t))
        t = stop
    cells = _drawable(cells, period)
    if len(cells) > MAX_CELLS:
        raise LaneTooLong(name, len(cells))
    return Lane(name=name, period=1, phase=0, cells=cells, src=path, runs=True)


_END = {"p": "0", "n": "1"}


def _drawable(cells: list, period: int) -> list:
    """The WaveBlock draws no edge from a clock cell into a level cell (only the clock cell's own edges): a level that differs from the
    clock cell's end level would lose its edge. A partial cycle after the last clock cell at the window end is dropped (the lane ends
    with its last whole cycle); a run of clock cells followed by such a level (a clock that stops high) is drawn as levels."""
    # the cut last cycle at the window end: levels after the last clock cell that start like one more cycle (its first level for at most
    # half a period, then the other) become one short clock cell (cut at the window end, its edge half a period in)
    k = len(cells)
    while k > 0 and cells[k - 1].value not in _END:
        k -= 1
    if 0 < k < len(cells):
        clk, tail = cells[k - 1], cells[k:]
        first = "1" if clk.value == "p" else "0"
        rem = sum(c.dur for c in tail)
        half = period / 2
        shape_ok = (rem < period and tail[0].value == first and
                    (len(tail) == 1 and tail[0].dur <= half + 1e-9 or
                     len(tail) == 2 and abs(tail[0].dur - half) < 1e-9 and tail[1].value == _END[clk.value]))
        if shape_ok:
            cells = cells[:k] + [Cell(clk.value, dur=rem)]
    out: list = []
    for c in cells:
        if out and c.value not in _END and out[-1].value in _END and c.value != _END[out[-1].value]:
            k = len(out)
            while k > 0 and out[k - 1].value in _END:
                k -= 1
            seg = out[k:]
            del out[k:]
            for cc in seg:              # each cycle as its two levels
                first = "1" if cc.value == "p" else "0"
                out += [Cell(first, dur=cc.dur / 2), Cell(_END[cc.value], dur=cc.dur / 2)]
        if out and c.value not in _END and out[-1].value == c.value:
            out[-1].dur += c.dur
            continue
        out.append(c)
    return out


def apply_colors(doc: WaveDoc, specs: list) -> None:
    """`name=#hex` (or a theme colour name) per lane; `name` is the lane name or its full VCD path. Raises ValueError."""
    for spec in specs:
        name, sep, col = spec.partition("=")
        c = norm_color(col) if sep else None
        if not name or c is None:
            raise ValueError(f"--colors entry {spec!r}: expected name=#hex (or a colour name: blue green orange red grey black)")
        hit = [ln for ln in doc.lanes if name in (ln.name, ln.src)]
        if not hit:
            raise ValueError(f"--colors: no lane named {name!r}")
        for ln in hit:
            ln.color = c
