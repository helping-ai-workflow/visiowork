"""Waveform lint rules W003-W014 (list-based structure: lanes / cells are found by their User cells and a diagram's lanes by its live
registry; edges are derived live, so there is no Entry to check; 400-block limit, Src names, diagram lane lengths,
slot / value agreement, soft-deleted lanes the tool has not swept yet)."""
from __future__ import annotations

import re

from visiowork.wave import struct as st
from visiowork.model import is_leader

from visiowork.ops import Ops

from .common import _v
from .runner import LintCtx

MAX_BLOCKS = 400


def _g(s, key: str, default: str = "") -> str:
    k = key.lower()
    for n, v in s.data.items():
        if n.lower() == k:
            return (v or "").strip()
    return default


def _lanes(p):
    """Every lane on the page that is alive (in a diagram's registry), top diagram first."""
    return [ln for d in st.diagrams(p) for ln in st.live_lanes(p, d)]


def _blocks(p, lane):
    return st.lane_cells(p, lane)


def _annotations(p):
    ends: dict = {}
    for c in p.connects:
        ends.setdefault(c.connector_id, {})[c.end] = c
    return [(s, ends.get(s.id, {})) for s in p.shapes.values() if s.master in ("WaveEdge", "WaveSpan") and not is_leader(s)]


def w003(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        for s, e in _annotations(p):
            need = ["begin", "end"] if (s.master == "WaveSpan" or _g(s, "Arrow")) else ["begin"]
            for end in need:
                c = e.get(end)
                t = p.shapes.get(c.to_id) if c else None
                if t is None or not st.is_cell(t):
                    out.append(_v(f"{s.master} {s.id}: {end} end is not glued to a block", [s.id], p.index))
    return out


def _x(block, cp):
    cp = (cp or "").lower()
    x, w = block.pin[0], block.size[0]
    return x - w / 2 if cp.startswith("l") else x + w / 2 if cp.startswith("r") else x


def w004(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        for s, e in _annotations(p):
            if s.master != "WaveSpan" or "begin" not in e or "end" not in e:
                continue
            b, t = p.shapes.get(e["begin"].to_id), p.shapes.get(e["end"].to_id)
            if b is None or t is None:
                continue
            t0, t1 = _g(s, "Start"), _g(s, "End")
            if t0 and t1:                              # exact times (an end inside a cell): compare them, not the cells
                try:
                    if float(t0) >= float(t1):
                        out.append(_v(f"span {s.id}: start is not before its end", [s.id], p.index))
                    continue
                except ValueError:
                    pass
            if _x(b, e["begin"].to_cp) >= _x(t, e["end"].to_cp):
                out.append(_v(f"span {s.id}: start is not before its end", [s.id], p.index))
    return out


def w005(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        for lane in _lanes(p):
            n = len(_blocks(p, lane))
            if n > MAX_BLOCKS:
                out.append(_v(f"lane {lane.id} has {n} blocks (> {MAX_BLOCKS}): stop and ask the user; "
                              "pick a coarser base unit / shorter window", [lane.id], p.index))
    return out


def _norm(n: str) -> str:
    return re.sub(r"\s*\[.*\]$", "", n.strip())


def _alias(lane) -> bool:
    return _g(lane, "Alias").lower() in ("1", "1.0", "true")


def w006(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        for lane in _lanes(p):
            src = _g(lane, "Src")
            if not src or _alias(lane):
                continue
            name = lane.text or _g(lane, "Lane")
            last = _norm(src.split(".")[-1])
            if _norm(name) != last:
                out.append(_v(f"lane {name!r} does not match the last segment of Src {src!r} (renamed signal?)",
                              [lane.id], p.index))
    return out


def w013(doc, ctx: LintCtx):
    """A lane marked as an intentional rename (Alias = 1) whose name equals the last segment of its Src anyway: the mark is unneeded,
    and it keeps W006 from reporting the lane once the signal is renamed."""
    out = []
    for p in doc.pages:
        for lane in _lanes(p):
            src = _g(lane, "Src")
            if not src or not _alias(lane):
                continue
            name = lane.text or _g(lane, "Lane")
            if _norm(name) == _norm(src.split(".")[-1]):
                out.append(_v(f"lane {name!r} is marked alias but matches the last segment of Src {src!r}: drop the alias",
                              [lane.id], p.index))
    return out


def w007(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        for lane in _lanes(p):
            if _g(lane, "Async").lower() in ("1", "true"):
                out.append(_v(f"lane {_g(lane, 'Lane') or lane.id} is async (not on a clock grid)", [lane.id], p.index))
    return out


def _num_of(lane, key: str, default: float) -> float:
    try:
        return float(_g(lane, key) or default)
    except ValueError:
        return default


def w008(doc, ctx: LintCtx):
    """Within one diagram every live lane should span the same time (phase + sum of the cell periods, in base units): the columns
    are time, so lanes with different Periods are aligned when their time lengths agree."""
    out = []
    for p in doc.pages:
        for d in st.diagrams(p):
            lanes = st.live_lanes(p, d)
            spans = {ln.id: _lane_time(p, ln) for ln in lanes}
            longest = max(spans.values(), default=0.0)
            # a clock lane ends at its last whole cycle inside the window: up to one period short is not a difference
            short = [ln for ln in lanes if longest - spans[ln.id] > _clock_cycle(p, ln) + 1e-6]
            if spans and short:
                names = ", ".join(f"{_lane_name(p, ln)!r}={spans[ln.id]:g}" for ln in lanes)
                out.append(_v(f"diagram {d.id}: lanes differ in time length ({names}; phase + sum of periods, base units)",
                              [d.id] + [ln.id for ln in lanes], p.index))
    return out


def _lane_time(p, ln) -> float:
    """Phase + the cells' durations (a run lane: each cell's Dur; else the lane's Period each)."""
    per = _num_of(ln, "Period", 1.0)
    return _num_of(ln, "Phase", 0.0) + sum(_num_of(b, "Dur", per) for b in _blocks(p, ln))


def _clock_cycle(p, ln) -> float:
    """How much shorter a lane may be: a clock lane ends at its last whole cycle inside the window, so up to one cycle (a run lane's
    clock cells carry their own Dur); 0 for any other lane."""
    per = _num_of(ln, "Period", 1.0)
    cyc = [_num_of(b, "Dur", per) for b in _blocks(p, ln) if (b.data.get("Value") or "")[:1] in "pPnN"]
    return max(cyc, default=0.0)


def _lane_name(p, lane) -> str:
    return st.lane_name(p, lane)


def w009(doc, ctx: LintCtx):
    """A lane's slot Sl<i> must hold what cell i shows (User.Sig), and a lane may not run past its Cap slots."""
    out = []
    for p in doc.pages:
        for lane in _lanes(p):
            try:
                cap = int(float(lane.user.get("Cap", MAX_BLOCKS)))
            except (TypeError, ValueError):
                cap = MAX_BLOCKS
            bl = _blocks(p, lane)
            if len(bl) > cap:
                out.append(_v(f"lane {_lane_name(p, lane)!r}: {len(bl)} cycles exceed its {cap} slots (cycles past {cap} are never published)",
                              [lane.id], p.index))
            for i, b in enumerate(bl[:cap], 1):
                sig = b.user.get("Sig")
                slot = lane.user.get(f"Sl{i}")
                if not sig or slot is None:
                    continue            # nothing published yet (empty cell) / a document without slots
                if slot != sig:
                    out.append(_v(f"lane {_lane_name(p, lane)!r} cycle {i}: slot holds {slot!r} but the cell shows {sig!r}",
                                  [b.id, lane.id], p.index))
    return out


def w010(doc, ctx: LintCtx):
    """A soft-deleted lane (a signal removed from its right-click menu) is invisible but still on the page until the tool sweeps it."""
    out = []
    for p in doc.pages:
        dead = st.dead_lanes(p)
        if dead:
            names = ", ".join(repr(_lane_name(p, ln)) for ln in dead)
            out.append(_v(f"{len(dead)} soft-deleted lane(s) left over ({names}): `wave delete-lane` / `wave sweep` removes them",
                          [ln.id for ln in dead], p.index))
    return out


_EDGE_TO = {"p": "1", "P": "1", "n": "0", "N": "0"}     # a cell that ALWAYS draws an edge at its start (clock_p / clock_n), and its target level


def w011(doc, ctx: LintCtx):
    """The lead (the level over the phase spacer) must not hide an edge. A clock cell always draws its starting edge from its own base
    level (p rises from low, n falls from high), so a first cell whose edge goes to the level the lead already has shows a glitch: the
    lead is drawn straight over an edge the trace had (e.g. 'p' after lead 1 lost the falling edge before it). For a clock (50% duty) a
    lead longer than half a period must contain an edge too. Fix: anchor the lane on the first edge (`wave import` does: 'n' cells when
    the first edge is a fall)."""
    from visiowork.wave.readback import block_value
    out = []
    for p in doc.pages:
        for lane in _lanes(p):
            phase, period = _num_of(lane, "Phase", 0.0), _num_of(lane, "Period", 1.0)
            lead = _g(lane, "Lead")
            bl = _blocks(p, lane)
            if phase <= 0 or len(lead) != 1 or not bl:
                continue
            v = block_value(bl[0])[0]
            if v not in _EDGE_TO:
                continue                  # a level / data first cell derives its edge from the lead: nothing is hidden
            name = _lane_name(p, lane)
            if lead == _EDGE_TO[v]:
                out.append(_v(f"lane {name!r}: lead {lead!r} then a {v!r} cell whose edge goes to {lead!r} (a glitch; the edge before it is "
                              f"lost in the lead): start the lane with {'n' if v in 'pP' else 'p'!r} cells on the first edge", [lane.id], p.index))
            elif 2 * phase > period:
                out.append(_v(f"lane {name!r}: phase {phase:g} is more than half its clock period {period:g}: the lead hides an edge "
                              "(anchor the lane on the first edge in the window)", [lane.id], p.index))
    return out


def w012(doc, ctx: LintCtx):
    """A run lane (exact VCD times: each cell its own duration) is drawn right, but its cells are not cycles: the right-click "insert
    cycle" / retype actions assume one Period per cell. Edit its source (the WaveDrom `runs`) and re-import instead."""
    out = []
    for p in doc.pages:
        for lane in _lanes(p):
            if _g(lane, "Runs") == "1":
                out.append(_v(f"lane {_lane_name(p, lane)!r} is a run lane (exact times): not cycle-editable in Visio; edit its `runs` and "
                              "re-import", [lane.id], p.index))
    return out


_LEVEL = {"l": "0", "L": "0", "h": "1", "H": "1", "P": "p", "N": "n"}


def _active(p, lane) -> bool:
    """The lane shows an edge inside the drawn window: a clock cell, a change of value (or data label) between two cells, or a lead
    whose level differs from the first cell's."""
    from visiowork.wave.readback import block_value
    vals = []
    for b in _blocks(p, lane):
        v, lab = block_value(b)
        v = _LEVEL.get(v, v)
        if v in ("p", "n"):
            return True
        vals.append((v, lab if v == "=" else ""))
    lead = _g(lane, "Lead")
    if vals and _num_of(lane, "Phase", 0.0) > 0 and len(lead) == 1 and _LEVEL.get(lead, lead) != vals[0][0]:
        return True
    return any(a != b for a, b in zip(vals, vals[1:]))


def w014(doc, ctx: LintCtx):
    """A page that explains an event shows its cause: a page with spans (the effect being explained) whose request lanes (Shape Data
    Role = request, WaveDrom `"role": "request"`) all stay idle in the drawn window shows the effect but not the request that caused
    it (a window cut too late, or the wrong page)."""
    out = []
    for p in doc.pages:
        if not any(s.master == "WaveSpan" for s in p.shapes.values()):
            continue
        req = [ln for ln in _lanes(p) if _g(ln, "Role").lower() == "request"]
        if req and not any(_active(p, ln) for ln in req):
            names = ", ".join(repr(_lane_name(p, ln)) for ln in req)
            out.append(_v(f"the page shows effects but no request: request lane(s) {names} have no edge in the drawn window (widen the "
                          "window to the request, or mark the lane that is the cause)", [ln.id for ln in req], p.index))
    return out
