"""`visiowork check --doc X.vsdx [--vcd-root DIR]`: the document checker. It reads the FINISHED .vsdx (the drawn shapes, never the spec)
and reports every defect that must not reach the user. Each rule here comes from a defect an end user found in a delivered document:

  D001 waveform truth (error): every wave lane with a Src (VCD path) of a diagram whose VCD window is known is read back (cells, period, phase, lead, 'p' / 'n' clocks) and compared with the VCD at every
       VCD transition and every cell boundary (and every clock mid-cell): a level / bus value that differs is an error naming lane, time,
       expected and drawn value. A lane whose VCD cannot be found is a warning. The window: `--vcd PAGE=FILE:T0_NS:T1_NS` for that page,
       else the diagram's Shape Data Vcd / TStartNs / TEndNs, which `wave import` writes from `--vcd --t-start --t-end`, or from the
       WaveDrom extension `"visiowork": {"vcd": FILE, "window_ns": [T0, T1]}` (a JSON from quantize + hand edits).
  D002 visual glitch (error): a cell boundary where the WaveBlock draws an edge the level does not have (a clock cell whose starting
       edge goes to the level already drawn: 'p' after high, 'n' after low, the lead included), or draws none where the level changes
       (a level cell after a clock cell: Visio derives no edge from a clock cell).
  D003 connectivity (error / warn): every input pin a part draws is glued to a connector (or a net label stub), every output drives
       something, unless the part's Shape Data Open names the pin; a black-box input port with no wire; a connector end that is not
       glued (lint S021 / S022 / C001 on the drawn shapes).
  D004 overlap (error / warn), schematic pages: a text block (instance name, tag, port label, title, region / module title, note)
       over another text block or over a part body (error); a wire through a part body (error) or through a text block (warn). Text
       extents are estimated as the preview draws them.
  D005 stencil (error): visio/windows.xml docks visiowork.vssx in the Shapes pane and masters.xml holds every master of the shipped
       stencil.
  D006 waveform layout (error): two top-level IP blocks (top-level groups holding nested groups) in one diagram (no gap / header), two
       block diagrams without the gap or the header between them, a span (reset shading) whose ends sit in two blocks.
  D007 pages (error / warn): every page has a name, names are unique (error); a schematic / waveform page without a title, two pages
       with the same title (warn / error).
  D008 edge count (error): a lane draws as many edges in the window as its VCD signal has (a short pulse swallowed by quantising, or an
       edge snapped away, changes the count).
  D010 arrows (error): a WaveEdge end glued to a cell corner (on the boundary between two lanes) instead of its mark, mid-row.
  D011 spans (error / warn; block pages: an edge label on a block = error, under another wire = warn): a span fully hidden under a span drawn in front of it; a span / arrow label in the lane-name column; a span
       label running past its span over a signal edge (errors); a label over another one, or closer than 0.1 in in one row (warn);
       block diagrams: an edge label lying on a block (error).
  D012 junction dots (error): a dot on a wire of another net (reads as a connection); three or more branches of one net meeting
       without a dot (a T, at a bend, a wire end or a pin with two wires alike); a wire ending / turning on a wire of another net.
  D013 arrow direction (warn): an arrow whose target is earlier than its source.
  D014 wave labels (warn): a span or arrow label drawn over, or within 0.03 in of, a lane's waveform line, or crossed by an arrow; a
       span / arrow label, group tag or lane name under 8 pt, as drawn or at print scale (the page printed PRINT_WIDTH in wide); span
       labels of one page in more than one size.
  D015 wire routes (error): a wire turning back over its own line (U-turn), or two wires of one net drawn over each other.
  D016 page fit (warn): a page much larger than its figure (under 60% of its width or height used, over 2 in empty).
  D017 stored part look (error): a part's geometry section, label visibility or label text as stored disagrees with its props.
  D018 dropped arrows (error): an edge of the source that the page does not draw (its node is on no cell).
  D019 net spacing (error / warn): two different nets' parallel wires closer than 0.05 in (one doubled wire) / 0.1 in.
  D020 arrow time (error): an arrow end drawn more than 0.02 in away from its mark time (Shape Data T0 / T1: the node's cell start, or
       an exact `marks` time inside the cell), or glued to a cell that does not hold that time.
  D021 label attachment (error): a span label outside the vertical extent of its span's rows (unless placed right above / below them,
       Shape Data LabelAt, or joined to it by a leader), centred outside its span's time range, or running more than 0.15 in past
       either end of the span over a row whose lane changes value there; an arrow label more than 0.25 in from its arrow, or inside a
       span holding neither of its ends.
  D022 ruler (warn): a diagram with exact times (run lanes / a VCD window) and a time base but no ns ruler (unless built with it off).
  D023 arrows read as waveform (error / warn): a level leg within 0.06 in of a trace for over 0.3 in, a vertical leg within 0.03 in of
       another lane's edge (errors); a level leg inside a lane's level band within 0.12 in of its trace for over 0.3 in, a vertical leg
       within 0.05 in of a trace's edge, an arrow in a lane trace's colour (warn).
  D024 span z-order (error): a span drawn in front of a waveform cell it covers.
  D025 hidden label (error): a span label under the fill of another span drawn in front of it.
  D026 span rows (error): a span whose stored box does not cover exactly the rows of its lanes (Shape Data Lanes), or a reset span
       widened over more than one clock-domain group.
  D027 span label lane (warn): a span label that is neither on its span's rows nor reaching the lane row right above / below them
       (unless joined by a leader and on rows of its span's own lane group): it reads as a note on a lane the span does not cover;
       or one drawn on a row of another lane group than its span's (more than 0.02 in into it), leader or not: it reads as an event
       of that group.
  D009 causality (error): in a span that marks a reset (it covers a reset lane), no other lane (clocks aside) changes after the span
       starts but before the reset lane's edge in it (a response drawn before its cause).

Pages a person drew (nothing on them comes from visiowork: lint/hand.py `is_foreign`) are recognised by themselves and named in the
report. Of the rules above only D004 (as lint/hand.py `d004` judges it) and D007's page names run there, and D005 not when every page is
such a page; the common rules C001, C004, C005 and C008 - C013 judge the drawing itself.
On every page C014 (error) names a master its shapes use and the document lacks or holds without a shape in it: the file is damaged.

It also runs `audit --via xml` (every kind's rules, on the cached values as stored) and keeps its violations under their own rule ids.
The report is the audit's YAML (status, counts, violations); `check` exits 1 when any error is reported."""
from __future__ import annotations

import json
import math
import pathlib
import re
import zipfile
import xml.etree.ElementTree as ET
from bisect import bisect_right
from typing import Optional

from visiowork.lint.common import _v
from visiowork.model import is_leader, wave_label
from visiowork.textw import line_w
from visiowork.vsdx.package import STENCIL_MIN_WIDTH
from visiowork.lint.runner import LintCtx, Report

V = "{http://schemas.microsoft.com/office/visio/2012/main}"
SHIPPED_STENCIL = pathlib.Path(__file__).resolve().parents[1] / "stencil" / "visiowork.vssx"
MAX_PER_LANE = 5            # mismatches listed per lane (the rest are counted)


# ---------------------------------------------------------------- waveforms: what a lane draws, as a function of time
def _norm(v: str) -> str:
    v = (v or "x").strip()
    if v.startswith("="):
        try:
            return "=" + format(int(v[1:], 16), "x")
        except ValueError:
            return v.lower()
    low = v.lower()
    return {"h": "1", "u": "1", "l": "0", "d": "0"}.get(low, low[:1])


def v_is_clock(c) -> bool:
    return c.value in "pPnN"


def drawn_value(lane, t: float) -> Optional[str]:
    """The level / bus value lane `lane` (a wave.model.Lane) draws at time t (base units from the window start; a cell holds [start,
    end)): the lead before the first cell, 'p' = 1 then 0 at mid-cell, 'n' = 0 then 1, '=' = '=<label>', a gap / no lead = None.
    A run lane's cells have their own durations."""
    from visiowork.wave.model import cell_spans
    if t < lane.phase:
        return _norm(lane.lead) if lane.lead else None
    spans = cell_spans(lane)
    k = bisect_right([a for a, _ in spans], t) - 1
    if k < 0 or k >= len(spans) or t >= spans[k][1]:
        return None
    c = lane.cells[k]
    a, b = spans[k]
    from visiowork.wave.model import clock_half
    half = clock_half(lane, k) if v_is_clock(c) else 0           # a clipped clock cell keeps its edge half a period in
    v = c.value
    if v in "pP":
        return "1" if t - a < half else "0"
    if v in "nN":
        return "0" if t - a < half else "1"
    if v == "|":
        return None
    if v == "=" or v in "23456789":
        return _norm("=" + (c.label or ""))
    return _norm(v)


def _vcd_value(times: list, vals: list, init: Optional[str], t: float) -> Optional[str]:
    i = bisect_right(times, t) - 1
    return _norm(vals[i]) if i >= 0 else (None if init is None else _norm(init))


def _find_vcd(rec: str, doc_path: pathlib.Path, vcd_root) -> Optional[pathlib.Path]:
    cands = [pathlib.Path(rec)]
    name = pathlib.PurePath(rec.replace("\\", "/")).name
    if vcd_root:
        cands.append(pathlib.Path(vcd_root) / name)
    cands.append(doc_path.parent / name)
    return next((c for c in cands if c.is_file()), None)


def parse_vcd_arg(spec: str) -> tuple:
    """`--vcd PAGE=FILE:T_START_NS:T_END_NS` -> (page, file, t0, t1); PAGE is a page number or name."""
    page, eq, rest = spec.partition("=")
    m = re.fullmatch(r"(.+):(-?[0-9.eE+]+):(-?[0-9.eE+]+)", rest)
    if not eq or not page or not m:
        raise ValueError(f"--vcd {spec!r}: expected PAGE=FILE:T_START_NS:T_END_NS")
    return page, m.group(1), float(m.group(2)), float(m.group(3))


def _windows(doc, overrides) -> dict:
    """{(page index, diagram id): (vcd path text, t0 ns, t1 ns)}: an override for the page (`--vcd`) wins over the diagram's own record
    (Shape Data Vcd / TStartNs / TEndNs, written by `wave import` from `--vcd` or from the WaveDrom `visiowork.vcd` / `window_ns`)."""
    from visiowork.wave import struct as st
    out = {}
    for p in doc.pages:
        ov = next(((f, t0, t1) for pg, f, t0, t1 in overrides or [] if pg in (str(p.index), p.name)), None)
        for d in st.diagrams(p):
            if ov is not None:
                out[(p.index, d.id)] = ov
                continue
            rec = (d.data.get("Vcd") or "").strip()
            try:
                t0 = float(d.data.get("TStartNs")) if d.data.get("TStartNs") else None
                t1 = float(d.data.get("TEndNs")) if d.data.get("TEndNs") else None
            except ValueError:
                t0 = t1 = None
            if rec:
                out[(p.index, d.id)] = (rec, t0, t1)
    return out


def _lane_sources(doc, path, vcd_root=None, overrides=None):
    """Yield (page, D, warning or None, [(lane, times_ns, values, init)]) for every diagram with a VCD: each lane with a Src, its VCD
    changes as times in ns from the window start (t0)."""
    from visiowork.wave import readback, struct as st, vcd
    cache: dict = {}
    win = _windows(doc, overrides)
    for p in doc.pages:
        for d in st.diagrams(p):
            if (p.index, d.id) not in win:
                continue
            rec, t0, t1 = win[(p.index, d.id)]
            f = _find_vcd(rec, path, vcd_root)
            if f is None:
                yield p, d, f"its VCD {rec!r} is not found (give --vcd-root DIR): the lanes are not checked against it", [], None, None
                continue
            wd = readback.to_wavedoc(p, d.id)
            lanes = [ln for ln in wd.lanes if ln.src]
            if f not in cache:
                cache[f] = (vcd.vcd_timescale_ns(str(f)), {})
            ts, traces = cache[f]
            need = [ln.src for ln in lanes if ln.src not in traces]
            if need:
                try:
                    traces.update(vcd.read_vcd(str(f), need))
                except (KeyError, ValueError) as e:
                    yield p, d, str(e), [], None, None
                    continue
            if not wd.unit_ns:
                yield p, d, "the diagram has no time unit (UnitNs): the lanes are not checked against the VCD", [], None, None
                continue
            t0 = 0.0 if t0 is None else t0
            out = []
            for ln in lanes:
                init, times, vals = None, [], []
                for t, v in traces[ln.src]:
                    tn = t * ts
                    if round(tn - t0, 9) <= 0:
                        init = str(v)
                    else:
                        times.append(round((tn - t0) / wd.unit_ns, 6))  # base units from the window start (ns / unit is inexact)
                        vals.append(str(v))
                from visiowork.wave.model import lane_end
                end = lane_end(ln)
                if t1 is not None:              # compared up to the WINDOW end: a lane that stops early is seen (D001 warns)
                    end = round((t1 - t0) / wd.unit_ns, 6)
                out.append((ln, times, vals, init, end))
            yield p, d, None, out, t0, wd.unit_ns


def d001(doc, path: pathlib.Path, vcd_root=None, overrides=None) -> list:
    from visiowork.wave.model import lane_end
    out = []
    for p, d, warn, lanes, t0, unit in _lane_sources(doc, path, vcd_root, overrides):
        if warn:
            v = _v(f"diagram {d.id}: {warn}", [d.id], p.index)
            v.severity = "warn"
            out.append(v)
            continue
        for ln, times, vals, init, end in lanes:
            out += _lane_truth(p, d, ln, times, vals, init, min(end, lane_end(ln)), t0, unit)
            if lane_end(ln) < end - 1e-6:
                v = _v(f"lane {ln.name!r} ends at {t0 + lane_end(ln) * unit:g} ns, before the window end {t0 + end * unit:g} ns: it looks "
                       "stopped there", [d.id], p.index)
                v.severity = "warn"
                out.append(v)
    return out


def _boundaries(ln) -> set:
    from visiowork.wave.model import cell_spans
    pts = set()
    from visiowork.wave.model import clock_half
    for k, (c, (a, b)) in enumerate(zip(ln.cells, cell_spans(ln))):
        pts.add(a)
        if c.value in "pPnN":
            m = a + clock_half(ln, k)
            if m < b:
                pts.add(m)
    return pts


def _sample_points(ln, times: list, end: float) -> list:
    pts = {0.0} | _boundaries(ln)
    pts.update(t for t in times if t < end)
    return sorted(x for x in pts if 0 <= x < end)


def _lane_truth(p, d, ln, times, vals, init, end, t0, unit) -> list:
    bad = []
    for t in _sample_points(ln, times, end):
        want = _vcd_value(times, vals, init, t)
        got = drawn_value(ln, t)
        if want is None or got is None or want == got:
            continue
        bad.append((t, want, got))
    if not bad:
        return []
    lst = ", ".join(f"t={t0 + t * unit:g} ns (unit {t:g}): VCD {w!r}, drawn {h!r}" for t, w, h in bad[:MAX_PER_LANE])
    more = f" (+{len(bad) - MAX_PER_LANE} more)" if len(bad) > MAX_PER_LANE else ""
    return [_v(f"lane {ln.name!r} ({ln.src}) differs from the VCD: {lst}{more}", [d.id], p.index)]


def drawn_edges(ln, end: float, extra=()) -> list:
    """[(time, value after)] of every change the lane draws in [0, end) (clock mid-cell edges included)."""
    pts = {0.0, *extra} | _boundaries(ln)
    out, prev = [], None
    for t in sorted(x for x in pts if 0 <= x < end):
        v = drawn_value(ln, t)
        if v is None:
            continue
        if prev is not None and v != prev:
            out.append((t, v))
        prev = v
    return out


def d008(doc, path: pathlib.Path, vcd_root=None, overrides=None) -> list:
    """The number of edges a lane draws in the window equals the number of value changes of its VCD signal there: a short pulse swallowed
    by quantising (or an edge snapped away) changes the count even where every sampled level happens to agree."""
    out = []
    for p, d, warn, lanes, t0, unit in _lane_sources(doc, path, vcd_root, overrides):
        if warn:
            continue
        for ln, times, vals, init, end in lanes:
            prev, n_vcd = (_norm(init) if init is not None else None), 0
            for t, v in zip(times, vals):
                if t >= end:
                    break
                v = _norm(v)
                if prev is not None and v != prev and t > 0:
                    n_vcd += 1
                prev = v
            n_drawn = len([e for e in drawn_edges(ln, end) if e[0] > 0])
            if n_drawn != n_vcd:
                out.append(_v(f"lane {ln.name!r} ({ln.src}): {n_drawn} edges drawn in the window, the VCD has {n_vcd} (a pulse swallowed or an "
                              "edge added by quantising?)", [d.id], p.index))
    return out


# ---------------------------------------------------------------- waveforms: glitches at cell boundaries
_BASE = {"p": "0", "P": "0", "n": "1", "N": "1"}          # where a clock cell's drawn edge starts from
_END = {"p": "0", "P": "0", "n": "1", "N": "1"}           # the level a clock cell ends on


def lane_glitches(ln) -> list:
    """[(boundary index, what)]: 0 = the lead -> first cell boundary, k = between cell k-1 and cell k."""
    out = []
    prev = _norm(ln.lead) if (ln.lead and ln.phase > 0) else None
    prev_clock = False
    for k, c in enumerate(ln.cells):
        v = c.value
        if v in _BASE:
            if prev in ("0", "1") and prev != _BASE[v]:
                out.append((k, f"a {v!r} cell starts with an edge from {_BASE[v]!r} but the level before it is {prev!r} (a spike)"))
            prev, prev_clock = _END[v], True
            continue
        lvl = _norm(v) if v not in "=|23456789" else None
        if prev_clock and lvl in ("0", "1") and prev != lvl:
            out.append((k, f"a {lvl!r} level after a clock cell ending at {prev!r}: no edge is drawn there"))
        prev, prev_clock = lvl, False
    return out


def d002(doc) -> list:
    from visiowork.wave import readback, struct as st
    out = []
    for p in doc.pages:
        for d in st.diagrams(p):
            for ln in readback.to_wavedoc(p, d.id).lanes:
                from visiowork.wave.model import cell_spans
                for k, what in lane_glitches(ln):
                    t = cell_spans(ln)[k][0]
                    out.append(_v(f"lane {ln.name!r}: at time {t:g} (cell {k + 1}) {what}", [d.id], p.index))
    return out


# ---------------------------------------------------------------- schematics: connectivity
def d003(doc) -> list:
    from visiowork.lint import common, schem_rules as S
    ctx = LintCtx()
    out = []
    for v in S.s021(doc, ctx):
        v.severity = "error"
        out.append(v)
    for v in S.s022(doc, ctx):
        v.severity = "warn"
        out.append(v)
    for v in common.c001(doc, ctx):
        v.severity = "error"
        out.append(v)
    for p in doc.pages:
        glued = {c.to_id for c in p.connects}
        for s in p.shapes.values():
            if s.data.get("Box") and (s.data.get("Dir") or "").lower() == "in" and s.id not in glued:
                out.append(_v(f"black box {s.data['Box']}: input port {s.data.get('Port', s.id)!r} has no wire", [s.id], p.index))
                out[-1].severity = "error"
    return out


# ---------------------------------------------------------------- schematics: overlap of the drawn geometry
_TEXT_TAGS = ("txt_inst", "txt_textbox", "txt_port", "txt_module", "txt_region", "txt_span")


def _text_box(t: dict) -> tuple:
    lines = str(t.get("s", "")).split("\n")
    size = float(t.get("size", 8)) / 72.0
    w = max(line_w(x, size * 72) for x in lines)
    h = size * 1.2 * len(lines)
    x, y = t["x"], t["y"]
    a = t.get("anchor", "start")
    x0 = x if a == "start" else x - w / 2 if a == "middle" else x - w
    va = t.get("valign", "middle")
    y0 = y - h if va == "top" else y - h / 2 if va == "middle" else y
    return x0, y0, x0 + w, y0 + h


def _bb(it: dict) -> tuple:
    if "pts" in it and it["pts"]:
        xs, ys = [q[0] for q in it["pts"]], [q[1] for q in it["pts"]]
        return min(xs), min(ys), max(xs), max(ys)
    return it["x0"], it["y0"], it["x1"], it["y1"]


def _hit(a: tuple, b: tuple, eps: float = 0.01) -> bool:
    return a[0] < b[2] - eps and a[2] > b[0] + eps and a[1] < b[3] - eps and a[3] > b[1] + eps


def _seg_hits(p0, p1, box, eps=0.02) -> bool:
    """An axis-parallel (or any) segment p0-p1 passes through the INSIDE of box (shrunk by eps)."""
    x0, y0, x1, y1 = box[0] + eps, box[1] + eps, box[2] - eps, box[3] - eps
    if x0 >= x1 or y0 >= y1:
        return False
    (ax, ay), (bx, by) = p0, p1
    t0, t1 = 0.0, 1.0
    for p_, q_ in ((-(bx - ax), ax - x0), (bx - ax, x1 - ax), (-(by - ay), ay - y0), (by - ay, y1 - ay)):
        if p_ == 0:
            if q_ < 0:
                return False
            continue
        r = q_ / p_
        if p_ < 0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
        if t0 > t1:
            return False
    return True


def d004(doc, src) -> list:
    from visiowork import preview as pv
    from visiowork.block import judge as J             # the predicates `block build` judges a re-routed wire with
    from visiowork.wave import struct as st
    out = []
    for p in doc.pages:
        if st.diagrams(p):
            continue                                   # waveform pages: D006 / D002 judge them
        try:
            sc = pv.shared_scene(src, p.index)
        except Exception:                              # noqa: BLE001 - a page the preview cannot draw is not checked here
            continue
        texts = [t for t in sc.items if t.get("k") == "text" and t.get("tag") in _TEXT_TAGS and str(t.get("s", "")).strip()]
        boxes = [(t, _text_box(t)) for t in texts]
        parts = [_bb(i) for i in sc.items if i.get("tag") == "part" and (i.get("k") == "rect" or i.get("pts"))]
        # only a route Visio draws as the preview does (its own saved route, or a straight run; `hop`: a straight one it has not walked
        # yet): a guessed route of a dynamic connector is not judged (Visio re-routes it around the parts when it opens the file)
        wires = [i for i in sc.items if i.get("tag") == "wire" and i.get("pts") and (i.get("routed", True) or i.get("hop"))]
        for i, (a, ba) in enumerate(boxes):
            for b, bb in boxes[i + 1:]:
                if _hit(ba, bb):
                    out.append(_v(f"text {a['s']!r} overlaps text {b['s']!r} near ({ba[0]:.2f}, {ba[1]:.2f})", [], p.index))
            if a.get("tag") in ("txt_inst", "txt_textbox") and any(_hit(ba, pb, 0.02) for pb in parts):
                out.append(_v(f"text {a['s']!r} sits on a part body near ({ba[0]:.2f}, {ba[1]:.2f})", [], p.index))
        judged = [(t, bt) for t, bt in boxes if t.get("tag") in ("txt_inst", "txt_textbox", "txt_region", "txt_module")]
        for w in wires:
            pts = w["pts"]
            # the pieces that run through each text (none for the text the wire's own end stands in: a block glued at its
            # centre, where its label is)
            cut = [(t, bt, J.through_text(pts, bt)) for t, bt in judged]
            cut = [c for c in cut if c[2]]
            for q0, q1 in zip(pts, pts[1:]):
                for pb in parts:
                    if _seg_hits(q0, q1, pb):
                        out.append(_v(f"a wire runs through a part body at ({q0[0]:.2f}, {q0[1]:.2f})-({q1[0]:.2f}, {q1[1]:.2f})",
                                      [], p.index))
                for t, bt, pieces in cut:
                    if (q0, q1) in pieces:
                        v = _v(f"a wire runs through text {t['s']!r} at ({q0[0]:.2f}, {q0[1]:.2f})-({q1[0]:.2f}, {q1[1]:.2f})",
                               [], p.index)
                        v.severity = "warn"
                        out.append(v)
    for v in out:
        v.severity = getattr(v, "severity", None) or "error"
    return out


# ---------------------------------------------------------------- stencil
def d005(path) -> list:
    out = []
    with zipfile.ZipFile(SHIPPED_STENCIL) as z:
        want = {m.get("NameU") for m in ET.fromstring(z.read("visio/masters/masters.xml")).findall(V + "Master")}
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        have = set()
        if "visio/masters/masters.xml" in names:
            have = {m.get("NameU") for m in ET.fromstring(z.read("visio/masters/masters.xml")).findall(V + "Master")}
        wins = ET.fromstring(z.read("visio/windows.xml")).findall(V + "Window") if "visio/windows.xml" in names else []
    miss = sorted(want - have)
    if miss:
        out.append(_v(f"the document stencil lacks {len(miss)} visiowork master(s): {', '.join(miss)} (regenerate the page with "
                      "--via vsdx, which embeds every master)", [], 1))
    dock = [w for w in wins if w.get("WindowType") == "Stencil"
            and pathlib.PurePath((w.get("Document") or "").replace("\\", "/")).name.lower() == "visiowork.vssx"]
    if not dock:
        out.append(_v("visio/windows.xml docks no visiowork.vssx in the Shapes pane (the user sees no visiowork parts)", [], 1))
    elif any(float(w.get("WindowWidth") or 0) < STENCIL_MIN_WIDTH or float(w.get("WindowLeft") or 0) < 0 for w in dock):
        out.append(_v("the docked visiowork.vssx window is collapsed / off-screen (width < 150 px or left < 0): it may open hidden", [], 1))
    elif any(re.match(r"^[a-zA-Z]:|^/|^\\\\", w.get("Document") or "") for w in dock):
        out.append(_v("visio/windows.xml docks visiowork.vssx by an absolute path of another machine: dock it by file name", [], 1))
    return out


# ---------------------------------------------------------------- waveform layout: IP blocks
def d006(doc) -> list:
    from visiowork.wave import build, readback, struct as st
    out = []
    for p in doc.pages:
        ds = sorted(st.diagrams(p), key=lambda d: -d.pin[1])
        if not ds:
            continue
        docs = {d.id: readback.to_wavedoc(p, d.id) for d in ds}
        for d in ds:
            parts = build.blocks(docs[d.id])
            if len(parts) > 1:
                out.append(_v(f"diagram {d.id}: {len(parts)} IP blocks ({', '.join(str(t) for t, _ in parts)}) in one diagram: no gap or "
                              "header between them (regenerate with `wave import`)", [d.id], p.index))
        titles = [s for s in p.shapes.values() if s.data.get("Role") == "WaveBlockTitle"]
        extent = {}
        for d in ds:
            lanes = st.live_lanes(p, d)
            if lanes:
                extent[d.id] = (max(ln.bbox()[3] for ln in lanes), min(ln.bbox()[1] for ln in lanes))
        for d in ds:
            parts = build.blocks(docs[d.id])
            top = extent.get(d.id, (None,))[0]
            if len(parts) == 1 and parts[0][0] and top is not None and not any(
                    top < t.pin[1] < top + build.BLOCK_TITLE_H + build.TITLE_H and t.text == parts[0][0] for t in titles):
                out.append(_v(f"IP block {parts[0][0]!r} has no header above its first lane (its title is drawn beside its groups)",
                              [d.id], p.index))
        blocks = [d for d in ds if d.data.get("BlockOf") and d.id in extent]
        for a, b in zip(blocks, blocks[1:]):
            gap = extent[a.id][1] - extent[b.id][0]
            if gap < build.LANE_PITCH + build.BLOCK_TITLE_H - 1e-3:
                out.append(_v(f"IP blocks {a.data.get('Block')!r} and {b.data.get('Block')!r}: only {gap:.2f} in between them "
                              f"(needs {build.LANE_PITCH + build.BLOCK_TITLE_H:g})", [a.id, b.id], p.index))
            if b.data.get("Block") and not any(extent[b.id][0] < t.pin[1] < extent[a.id][1] and t.text == b.data["Block"]
                                               for t in titles):
                out.append(_v(f"IP block {b.data['Block']!r} has no header above it", [b.id], p.index))
        owner = {}
        for d in ds:
            for ln in st.live_lanes(p, d):
                for c in st.lane_cells(p, ln):
                    owner[c.id] = (d.id, (json.loads(ln.data["Group"])[0] if ln.data.get("Group") else None))
        ends: dict = {}
        for c in p.connects:
            ends.setdefault(c.connector_id, {})[c.end] = c.to_id
        for s in p.shapes.values():
            if s.master != "WaveSpan":
                continue
            e = ends.get(s.id, {})
            a, b = owner.get(e.get("begin")), owner.get(e.get("end"))
            if a and b and (a[0] != b[0] or (a[1] != b[1] and any(len(build.blocks(docs[a[0]])) > 1 for _ in [0]))):
                out.append(_v(f"span {wave_label(s, p) or s.id!r} runs across two IP blocks (shading bridges the gap)", [s.id], p.index))
    return out


# ---------------------------------------------------------------- pages
def d007(doc, foreign=frozenset()) -> list:
    """`foreign`: indexes of the hand-drawn pages; a title is a convention of visiowork's own pages."""
    from visiowork.wave import struct as st
    out = []
    names = [p.name or "" for p in doc.pages]
    for p in doc.pages:
        if not (p.name or "").strip():
            out.append(_v(f"page {p.index} has no name", [], p.index))
        elif names.count(p.name) > 1:
            out.append(_v(f"page name {p.name!r} is used by {names.count(p.name)} pages", [], p.index))
    titles: dict = {}
    for p in doc.pages:
        wave = bool(st.diagrams(p))
        schem = any((s.master or "") == "Module" for s in p.shapes.values())
        if not (wave or schem) or p.index in foreign:
            continue
        t = [s.text.strip() for s in p.shapes.values() if s.data.get("Role") in ("WaveTitle", "PageTitle") and (s.text or "").strip()]
        if not t:
            v = _v(f"page {p.name!r} has no title", [], p.index)
            v.severity = "warn"
            out.append(v)
        for x in t:
            titles.setdefault(x, []).append(p.name)
    for x, pages in titles.items():
        if len(pages) > 1:
            out.append(_v(f"title {x!r} appears on pages {pages}", [], 1))
    for v in out:
        v.severity = getattr(v, "severity", None) or "error"
    return out


# ---------------------------------------------------------------- waveforms: causality around a reset span
def _active_low(ln) -> bool:
    import re as _re
    return bool(_re.search(r"(_n|_b|n)$", (ln.name or "").split(".")[-1], _re.I))


def d009(doc) -> list:
    """A span that marks a reset (it covers a reset lane) is the cause of what its lanes do: no lane of the span (clocks and the reset
    itself aside) may be drawn changing after the span starts but BEFORE the reset lane's edge in the span (a response before its
    cause)."""
    from visiowork.wave import readback, struct as st
    from visiowork.wave.model import span_lane_index
    from visiowork.wave.style import is_clock, is_reset
    out = []
    for p in doc.pages:
        for d in st.diagrams(p):
            wd = readback.to_wavedoc(p, d.id)
            for sp in wd.spans:
                try:
                    idx = span_lane_index(wd, sp)
                except ValueError:
                    continue
                lanes = [wd.lanes[i] for i in idx]
                resets = [ln for ln in lanes if is_reset(ln)]
                if not resets:
                    continue
                from visiowork.wave.model import lane_end
                end = max(lane_end(ln) for ln in wd.lanes)
                # the reset edge the span is attributed to: its ASSERTION (falling for an active-low reset) inside the span, an edge
                # on the span start included (within one unit: a window start in ns over the unit is rarely exact); else any edge
                edges = [(t, v, r) for r in resets for t, v in drawn_edges(r, end) if sp.start - 1 <= t <= sp.end + 1e-9]
                asserting = [t for t, v, r in edges if v == ("0" if _active_low(r) else "1")]
                causes = asserting or [t for t, _, _ in edges]
                cause = min(causes) if causes else None
                if cause is None or cause <= sp.start + 1:
                    continue
                for ln in lanes:
                    if is_clock(ln) or is_reset(ln):
                        continue
                    early = [t for t, _ in drawn_edges(ln, end) if sp.start <= t < cause]
                    if early:
                        out.append(_v(f"lane {ln.name!r} changes at {early[0]:g}, before the reset edge at {cause:g} that span "
                                      f"{sp.label!r} attributes it to (response before its cause)", [d.id], p.index))
    return out


# ---------------------------------------------------------------- waveforms: arrows, spans; schematics: junction dots
_CORNERS = ("lt", "lb", "rt", "rb")


def d010(doc) -> list:
    """A WaveEdge end must sit at its mark INSIDE its lane's row: glued to a cell corner (lt / lb / rt / rb) the arrow head lands on the
    boundary with the next lane and reads as pointing at the wrong signal."""
    out = []
    for p in doc.pages:
        for c in p.connects:
            s = p.shapes.get(c.connector_id)
            if s is None or s.master != "WaveEdge" or is_leader(s):
                continue
            if (c.to_cp or "").lower() in _CORNERS:
                out.append(_v(f"arrow {wave_label(s, p) or s.id!r}: its {c.end} end is glued to a cell corner ({c.to_cp}), on the boundary "
                              "between two lanes: glue it at the mark time, mid-row", [s.id], p.index))
                continue
            # what is DRAWN: the stored line's end must lie inside the target cell, within its level band (between the low and the high
            # line), else it reads as pointing at the lane above / below (a stale stored geometry does that too)
            cell = p.shapes.get(c.to_id)
            if not s.verts or cell is None:
                continue
            x, y = s.verts[0] if c.end == "begin" else s.verts[-1]
            x0, y0, x1, y1 = cell.bbox()
            h = y1 - y0
            if not (x0 - 0.01 <= x <= x1 + 0.01 and y0 + 0.2 * h - 0.01 <= y <= y0 + 0.8 * h + 0.01):
                out.append(_v(f"arrow {wave_label(s, p) or s.id!r}: its {c.end} end is drawn at ({x:.2f}, {y:.2f}), outside its lane's level "
                              f"band ({y0 + 0.2 * h:.2f}..{y0 + 0.8 * h:.2f}): it reads as pointing at another signal", [s.id], p.index))
    return out


LABEL_MIN_PT, LANE_NAME_PT = 8.0, 10.0   # D014: span / arrow labels readable next to the lane names
LABEL_CLEARANCE = 0.03                   # D014: inches between a label's glyphs and a waveform line
PRINT_WIDTH = 17.0                       # D014: inches a wider page is printed at (tabloid / ledger landscape; A3 16.5)


def d014(doc, src) -> list:
    """A span or arrow label drawn over a lane's waveform line (warn): the label and the trace read as one smudge. Judged on the stored
    label geometry (TxtPin in the shape's frame) against the traces the preview draws (the WaveBlock master's lines)."""
    from visiowork import preview as pv
    from visiowork.wave import struct as st
    out = []
    for p in doc.pages:
        if not st.diagrams(p):
            continue
        try:
            sc = pv.shared_scene(src, p.index)
        except Exception:                              # noqa: BLE001 - a page the preview cannot draw is not checked here
            continue
        traces = [list(i["pts"]) + (list(i["pts"][:1]) if i.get("closed") else []) for i in sc.items
                  if i.get("k") == "poly" and i.get("tag") in ("cell", "bus", "lead", "xhatch") and i.get("pts")]
        arrows = [i["pts"] for i in sc.items if i.get("k") == "poly" and i.get("tag") == "edge" and len(i.get("pts") or []) >= 2]
        k_print = min(1.0, PRINT_WIDTH / p.width) if p.width > 0 else 1.0
        for t in sc.items:
            if t.get("k") == "text" and t.get("tag") == "group" and str(t.get("s", "")).strip() and \
                    t.get("size", 8) * k_print < LABEL_MIN_PT - 0.05:
                v = _v(f"group label {t['s']!r} is {t['size']:.3g} pt: {t['size'] * k_print:.3g} pt at print scale (the {p.width:.3g} in "
                       f"page printed {PRINT_WIDTH:g} in wide); at least {LABEL_MIN_PT:g} pt", [t.get("sid")] if t.get("sid") else [],
                       p.index)
                v.severity = "warn"
                out.append(v)
        for t in sc.items:
            if t.get("tag") == "lanename" and t.get("size", 10) * k_print < LABEL_MIN_PT - 0.05:
                v = _v(f"lane name {t.get('label') or t['s']!r} is {t['size']:.3g} pt: {t['size'] * k_print:.3g} pt at print scale (the "
                       f"{p.width:.3g} in page printed {PRINT_WIDTH:g} in wide); at least {LABEL_MIN_PT:g} pt",
                       [t.get("sid")] if t.get("sid") else [], p.index)
                v.severity = "warn"
                out.append(v)
        sizes = sorted({round(float(t["size"]), 1) for t in sc.items if t.get("k") == "text" and t.get("tag") == "txt_span" and
                        "box" in t and t.get("size")})
        if len(sizes) > 1:
            v = _v(f"span labels on page {p.name!r} are set in {len(sizes)} sizes ({', '.join(f'{x:g}' for x in sizes)} pt): use one span-label "
                   "size per page (shrink them all, or wrap)", [], p.index)
            v.severity = "warn"
            out.append(v)
        for t in sc.items:
            if t.get("k") != "text" or t.get("tag") not in ("txt_span", "txt_edge") or "box" not in t:
                continue
            bx = t["box"]
            kind = "span" if t["tag"] == "txt_span" else "arrow"
            size = float(t.get("size") or (bx[3] - bx[1]) / 1.2 * 72)
            t = {**t, "s": t.get("label") or t["s"]}
            if size >= LABEL_MIN_PT - 1e-6 and size * k_print < LABEL_MIN_PT - 0.05:
                v = _v(f"{kind} label {t['s']!r} is {size:.3g} pt: {size * k_print:.3g} pt at print scale (the {p.width:.3g} in page printed "
                       f"{PRINT_WIDTH:g} in wide); at least {LABEL_MIN_PT:g} pt", [t.get("sid")] if t.get("sid") else [], p.index)
                v.severity = "warn"
                out.append(v)
            if any(_seg_hits(a, b, bx, 0.0) for pts in arrows for a, b in zip(pts, pts[1:])):
                v = _v(f"{kind} label {t['s']!r} is crossed by an arrow near ({bx[0]:.2f}, {bx[1]:.2f})",
                       [t.get("sid")] if t.get("sid") else [], p.index)
                v.severity = "warn"
                out.append(v)
            if size < LABEL_MIN_PT - 1e-6:
                v = _v(f"{kind} label {t['s']!r} is {size:.3g} pt: too small to read next to the {LANE_NAME_PT:g} pt lane names (at least "
                       f"{LABEL_MIN_PT:g} pt)", [t.get("sid")] if t.get("sid") else [], p.index)
                v.severity = "warn"
                out.append(v)
            # the label's glyphs (its box less the line spacing) must keep LABEL_CLEARANCE from every waveform line
            g = (bx[0] - LABEL_CLEARANCE, bx[1] + 0.1 * (bx[3] - bx[1]) - LABEL_CLEARANCE, bx[2] + LABEL_CLEARANCE,
                 bx[3] - 0.1 * (bx[3] - bx[1]) + LABEL_CLEARANCE)
            hit = next((pts for pts in traces if any(_seg_hits(a, b, g, 0.0) for a, b in zip(pts, pts[1:]))), None)
            if hit is not None:
                v = _v(f"{kind} label {t['s']!r} is drawn over (or within {LABEL_CLEARANCE:g} in of) a waveform line near "
                       f"({bx[0]:.2f}, {bx[1]:.2f})", [t.get("sid")] if t.get("sid") else [],
                       p.index)
                v.severity = "warn"
                out.append(v)
    return out


FILL_MIN = 0.6           # D016: the share of the page's width and height the figure should use
FILL_SLACK = 2.0         # D016: ... unless the unused part is no more than this (inches): a small figure keeps its margins


def d016(doc) -> list:
    """A page much larger than its figure (warn): it opens and prints with the figure in a corner and the rest of the sheet empty."""
    out = []
    for p in doc.pages:
        xs, ys = [], []
        for s in p.shapes.values():
            if s.hidden:
                continue
            if s.one_d and s.verts:
                xs += [v[0] for v in s.verts]
                ys += [v[1] for v in s.verts]
            elif not s.one_d and s.size[0] > 0 and s.size[1] > 0:
                x0, y0, x1, y1 = s.bbox()
                xs += [x0, x1]
                ys += [y0, y1]
        if not xs or p.width <= 0 or p.height <= 0:
            continue
        uw, uh = max(xs) - min(xs), max(ys) - min(ys)
        fw, fh = uw / p.width, uh / p.height
        # a small figure keeps its margins: only a large empty area counts (over FILL_SLACK inches unused as well)
        if (fw < FILL_MIN and p.width - uw > FILL_SLACK) or (fh < FILL_MIN and p.height - uh > FILL_SLACK):
            v = _v(f"page {p.name!r} is {p.width:g} x {p.height:g} in but its figure uses only {fw:.0%} of its width and {fh:.0%} of its "
                   "height: size the page to the content", [], p.index)
            v.severity = "warn"
            out.append(v)
    return out


def d022(doc) -> list:
    """A diagram in simulated time (a run lane, or a recorded VCD window) with a time base (UnitNs) but no ns ruler under it (warn): its
    exact times cannot be read off the page, while the other diagrams of the document have one. A diagram built with the ruler turned
    off (Shape Data Ruler = 0) is not reported."""
    from visiowork.wave import struct as st
    out = []
    for p in doc.pages:
        rulers = [s for s in p.shapes.values() if s.data.get("Role") == "WaveRuler"]
        for d in st.diagrams(p):
            if str(d.data.get("Ruler", "")).strip() in ("0", "0.0"):
                continue
            lanes = st.live_lanes(p, d)
            if not lanes or not any(_f(ln.data.get("UnitNs"), 0.0) > 0 for ln in lanes):
                continue
            if not (any(str(ln.data.get("Runs", "")).strip() in ("1", "1.0") for ln in lanes) or d.data.get("TStartNs") not in (None, "")):
                continue
            boxes = [ln.bbox() for ln in lanes]
            x0, x1 = min(b[0] for b in boxes), max(b[2] for b in boxes)
            y_bot = min(b[1] for b in boxes)
            if any(r.bbox()[2] > x0 and r.bbox()[0] < x1 and y_bot - 0.6 <= r.bbox()[3] <= y_bot + 0.01 for r in rulers):
                continue
            v = _v(f"diagram {d.data.get('Block') or d.id!r} has exact times (run lanes / a VCD window) but is without a time ruler: "
                   "rebuild with the ruler (wave import --ruler auto|on)", [d.id], p.index)
            v.severity = "warn"
            out.append(v)
    return out


_TRACE_MASTERS = ("WaveBlock", "WaveBlockPhase", "WaveTail", "WaveName")


def d024(doc) -> list:
    """A span drawn in front of a waveform trace it covers (error): its fill hides or tints the line (a red span over a high line read as
    no high line). Page order is z order; a span must come before every lane cell it overlaps."""
    out = []
    for p in doc.pages:
        z = {sid: k for k, sid in enumerate(p.shapes)}
        cells = [s for s in p.shapes.values() if s.master in _TRACE_MASTERS]
        for s in p.shapes.values():
            if s.master != "WaveSpan":
                continue
            r = _span_rect(s)
            if r is None:
                continue
            over = [c for c in cells if z[c.id] < z[s.id] and _hit(c.bbox(), r)]
            if over:
                out.append(_v(f"span {wave_label(s, p) or s.id!r} is drawn in front of {len(over)} waveform cell(s) it covers: send it "
                              "to the back so the traces show", [s.id], p.index))
    return out


ROW_TOL = 0.02           # D026: inches a span's stored box may differ from its lanes' rows


def _lane_paths(p) -> dict:
    """{lane path ("<group>/.../<lane>", as `wave import` records it): [row (y0, y1)]} of every live lane on the page (a path repeats
    when two diagrams hold the same lanes)."""
    from visiowork.wave import struct as st
    out: dict = {}
    for d in st.diagrams(p):
        for ln in st.live_lanes(p, d):
            try:
                g = json.loads(ln.data.get("Group") or "[]")
            except ValueError:
                g = []
            b = ln.bbox()
            out.setdefault("/".join([*g, ln.data.get("Lane") or st.lane_name(p, ln)]), []).append((b[1], b[3]))
    return out


def d026(doc) -> list:
    """A span whose stored box does not cover exactly the rows of its lanes (error): `wave import` records the lanes a span covers
    (Shape Data Lanes, group-qualified); its box (the glued ends as stored) must run from the top of the first to the bottom of the last
    (a span glued to the block's first and last lanes shades every lane of the block). A span widened to a reset's domain (Widened = 1)
    must stay inside one clock-domain group. A recorded lane the page no longer draws (renamed by hand) is a warning."""
    out = []
    for p in doc.pages:
        rows = None
        for s in p.shapes.values():
            if s.master != "WaveSpan" or not s.data.get("Lanes"):
                continue
            r = _span_rect(s)
            try:
                lanes = json.loads(s.data["Lanes"])
            except ValueError:
                continue
            if r is None or not lanes:
                continue
            rows = rows if rows is not None else _lane_paths(p)
            name = wave_label(s, p) or s.id
            # the lanes' rows in the diagram the span sits in (the copy whose rows overlap the box, when two diagrams share lane paths)
            cand = [rows.get(x, []) for x in lanes]
            if not all(cand):
                v = _v(f"span {name!r} records lane(s) {', '.join(repr(x) for x, c in zip(lanes, cand) if not c)} that the page does "
                       "not draw (renamed or deleted by hand?): its rows are not checked; re-import to record them", [s.id], p.index)
                v.severity = "warn"
                out.append(v)
                continue
            near = [min(c, key=lambda y: abs((y[0] + y[1]) / 2 - (r[1] + r[3]) / 2)) for c in cand]
            y0, y1 = min(y[0] for y in near), max(y[1] for y in near)
            if abs(r[1] - y0) > ROW_TOL or abs(r[3] - y1) > ROW_TOL:
                out.append(_v(f"span {name!r} covers {r[1]:.2f}..{r[3]:.2f} in but its lanes ({', '.join(lanes)}) are the rows "
                              f"{y0:.2f}..{y1:.2f} in: it shades lanes that are not its own; glue its ends to its own lanes' cells",
                              [s.id], p.index))
            elif str(s.data.get("Widened", "")).strip() in ("1", "1.0") and len({x.rpartition("/")[0] for x in lanes}) > 1:
                out.append(_v(f"span {name!r} is a reset span widened over {len({x.rpartition('/')[0] for x in lanes})} groups "
                              f"({', '.join(sorted({x.rpartition('/')[0] for x in lanes}))}): a reset covers its own clock-domain group only",
                              [s.id], p.index))
    return out


EDGE_LABEL_NEAR = 0.25   # D021: inches an arrow label may sit from its own arrow
SPAN_OVERHANG = 0.15     # D021: inches a span label may run past either end of its span over a row whose lane changes value there
SPAN_ADJ = 0.15          # D021: inches between a span's rows and a label placed right above / below them (Shape Data LabelAt)


def _box_pt_dist(box, q) -> float:
    return math.hypot(max(box[0] - q[0], 0.0, q[0] - box[2]), max(box[1] - q[1], 0.0, q[1] - box[3]))


def _box_seg_dist(box, p0, p1) -> float:
    from visiowork.wave.build import _box_seg_dist as f
    return f(box, p0, p1)


def _scene(src, p):
    from visiowork import preview as pv
    try:
        return pv.shared_scene(src, p.index)
    except Exception:                              # noqa: BLE001 - a page the preview cannot draw is not checked here
        return None


def d021(doc, src) -> list:
    """A span label not attached to its span (error): its box leaves the vertical extent of the span's own rows (it reads as a note
    on another lane: a reset label on another group's lane) unless `wave import` placed it right above / below them (Shape Data LabelAt)
    or a leader line (Role WaveLeader) joins it to the span; its centre lies outside the span's time range (the x axis is time: a label
    beside its span reads as a note on another time), or it runs more than SPAN_OVERHANG past either end of the span over a row whose
    lane changes value there. An arrow label farther than EDGE_LABEL_NEAR from its own arrow, or drawn inside a span that
    holds neither of the arrow's ends, likewise. Judged where the stored cells put the labels."""
    from visiowork.wave import struct as st
    out = []
    for p in doc.pages:
        if not st.diagrams(p):
            continue
        sc = _scene(src, p)
        if sc is None:
            continue
        paths = {i.get("sid"): i["pts"] for i in sc.items if i.get("k") == "poly" and i.get("tag") == "edge" and i.get("sid") is not None}
        # every leader as drawn (0.6.12: a 1-D line glued to the label and the span; before, a Text shape, its ends in Shape Data)
        leaders = [(*i["pts"][0], *i["pts"][-1]) for i in sc.items if i.get("k") == "poly" and i.get("tag") == "leader"]
        spans = {x.id: _span_rect(x) for x in p.shapes.values() if x.master == "WaveSpan"}
        lane_rows = [y for ys in _lane_paths(p).values() for y in ys]
        edges = [(a, b) for i in sc.items if i.get("k") == "poly" and i.get("tag") in ("cell", "bus", "lead")
                 for a, b in zip(i["pts"], i["pts"][1:]) if abs(a[1] - b[1]) > 1e-6]
        for t in sc.items:
            if t.get("k") != "text" or "box" not in t or t.get("sid") is None:
                continue
            bx, name = t["box"], t.get("label") or t["s"]
            if t.get("tag") == "txt_span":
                s = p.shapes.get(t["sid"])
                r = spans.get(t["sid"])
                if r is None:
                    continue
                joined = str(s.data.get("Leader", "")).strip() in ("1", "1.0") and any(
                    _box_pt_dist(bx, (q[0], q[1])) <= 0.03 and _box_pt_dist(r, (q[2], q[3])) <= 0.03 for q in leaders)
                if joined:
                    continue
                at = str(s.data.get("LabelAt", "")).strip()
                if at == "above":
                    rows_ok = r[3] - 0.01 <= bx[1] <= r[3] + SPAN_ADJ
                elif at == "below":
                    rows_ok = r[1] - SPAN_ADJ <= bx[3] <= r[1] + 0.01
                else:
                    rows_ok = bx[1] >= r[1] - 0.01 and bx[3] <= r[3] + 0.01
                if not rows_ok:
                    where = {"above": "right above its span's rows", "below": "right below its span's rows"}.get(at, "inside its span's rows")
                    out.append(_v(f"span label {name!r} is drawn outside its span's rows ({bx[1]:.2f}..{bx[3]:.2f} in, the span's rows "
                                  f"{r[1]:.2f}..{r[3]:.2f} in; placed {where}): it reads as a note on another lane; put it inside the "
                                  "span, centred right above / below it, or join it with a leader", [t["sid"]], p.index))
                    continue
                xc = (bx[0] + bx[2]) / 2
                if not r[0] - 0.005 <= xc <= r[2] + 0.005:
                    out.append(_v(f"span label {name!r} is centred at x {xc:.2f} in, outside its span's time range ({r[0]:.2f}..{r[2]:.2f} "
                                  "in): the x axis is time, so it reads as a note on another time; centre it on its span (wrap it, or "
                                  "put it above / below the span)", [t["sid"]], p.index))
                    continue
                if bx[0] < r[0] - SPAN_OVERHANG or bx[2] > r[2] + SPAN_OVERHANG:
                    band = [y for y in lane_rows if min(bx[3], y[1]) - max(bx[1], y[0]) > 0.005]
                    ya, yb = min((y[0] for y in band), default=bx[1]), max((y[1] for y in band), default=bx[3])
                    hit = [a[0] for a, b in edges if min(a[1], b[1]) < yb and max(a[1], b[1]) > ya
                           and ((bx[0] < a[0] < r[0] - 1e-6) or (r[2] + 1e-6 < a[0] < bx[2]))]
                    if hit:
                        out.append(_v(f"span label {name!r} runs {max(r[0] - bx[0], bx[2] - r[2]):.2f} in past its span "
                                      f"({bx[0]:.2f}..{bx[2]:.2f} in, the span {r[0]:.2f}..{r[2]:.2f} in) over a row whose lane changes "
                                      f"value there (x {hit[0]:.2f} in): it reads as a note on that change; keep it within "
                                      f"{SPAN_OVERHANG:g} in of the span's ends", [t["sid"]], p.index))
            elif t.get("tag") == "txt_edge" and len(paths.get(t["sid"]) or []) >= 2:
                pts = paths[t["sid"]]
                d = min(_box_seg_dist(bx, a, b) for a, b in zip(pts, pts[1:]))
                if d > EDGE_LABEL_NEAR + 0.02:
                    out.append(_v(f"arrow label {name!r} is drawn {d:.2f} in away from its arrow: put it next to the arrow", [t["sid"]],
                                  p.index))
                for sid, r in spans.items():
                    if r is None or any(r[0] - 0.01 <= x <= r[2] + 0.01 and r[1] - 0.01 <= y <= r[3] + 0.01 for x, y in (pts[0], pts[-1])):
                        continue
                    if _hit(bx, r):
                        out.append(_v(f"arrow label {name!r} is drawn inside span {wave_label(p.shapes[sid], p) or sid!r}, which is not "
                                      "the arrow's: it reads as that span's note; keep it next to its arrow, outside the span",
                                      [t["sid"], sid], p.index))
    return out


def d027(doc, src) -> list:
    """A span label away from its span's lanes (warn): its box neither overlaps the span's own rows nor reaches the lane row right
    above or below them, unless it is joined to the span by a leader (Shape Data Leader) and lies on rows of the span's own lane
    group only (0.6.11: the nearest free spot of a crowded group; the group tag says whose event it is). The adjacent row is one lane
    pitch (the span's box height over its lane count, Shape Data Lanes; else the page's smallest lane row). Also, leader or not, a
    label more than GROUP_ROW_TOL into a row of another lane group (its tag names another group: the label reads as an event of it)."""
    from visiowork.wave import struct as st
    out = []
    for p in doc.pages:
        if not st.diagrams(p):
            continue
        spans = {x.id: x for x in p.shapes.values() if x.master == "WaveSpan"}
        if not spans:
            continue
        sc = _scene(src, p)
        if sc is None:
            continue
        rows = [y1 - y0 for ys in _lane_paths(p).values() for y0, y1 in ys if y1 - y0 > 1e-6]
        page_pitch = min(rows, default=0.4)
        for t in sc.items:
            if t.get("k") != "text" or t.get("tag") != "txt_span" or "box" not in t or t.get("sid") not in spans:
                continue
            s = spans[t["sid"]]
            r = _span_rect(s)
            if r is None:
                continue
            try:
                n = len(json.loads(s.data.get("Lanes") or "[]"))
            except ValueError:
                n = 0
            pitch = (r[3] - r[1]) / n if n else page_pitch
            bx = t["box"]
            gap = max(r[1] - bx[3], bx[1] - r[3])          # between the label's box and the span's rows (y up)
            # the lane groups of the span's lanes; the rows of the diagram it sits in
            try:
                own = {tuple(x.split("/")[:-1]) for x in json.loads(s.data.get("Lanes") or "[]")}
            except ValueError:
                own = set()
            hit, in_own = [], False
            for d in (st.diagrams(p) if own else []):
                ls = [(ln.bbox(), _lane_group(ln)) for ln in st.live_lanes(p, d)]
                if not any(g in own and b[1] - 1e-3 <= (r[1] + r[3]) / 2 <= b[3] + 1e-3 for b, g in ls):
                    continue                                # not the diagram the span sits in
                ov = [(b, g) for b, g in ls if min(bx[3], b[3]) - max(bx[1], b[1]) > GROUP_ROW_TOL
                      and min(bx[2], b[2]) - max(bx[0], b[0]) > 0.01]
                hit = [(b, g) for b, g in ov if g not in own]
                in_own = any(g in own for b, g in ov)
                break
            if hit:
                # on a row of another lane group (0.6.10): the group tag left of that row names another group, and the label reads
                # as an event of it
                b, g = hit[0]
                v = _v(f"span label {t.get('label') or t['s']!r} is drawn on a row of lane group {'/'.join(g) or '(top level)'!r} "
                       f"({bx[1]:.2f}..{bx[3]:.2f} in, that row {b[1]:.2f}..{b[3]:.2f} in), not of its span's group "
                       f"{', '.join(repr('/'.join(x) or '(top level)') for x in sorted(own))}: it reads as an event of the other "
                       "group; keep it on its own group's rows", [t["sid"]], p.index)
                v.severity = "warn"
                out.append(v)
                continue
            # lanes away, joined by a leader, on rows of its own group only (0.6.11: a crowded group's nearest free spot): accepted
            leadered = str(s.data.get("Leader", "")).strip() in ("1", "1.0") and in_own
            if gap > pitch + 0.01 and not leadered:
                v = _v(f"span label {t.get('label') or t['s']!r} is drawn {gap / pitch:.1f} lane(s) away from its span's rows "
                       f"({bx[1]:.2f}..{bx[3]:.2f} in, the span {r[1]:.2f}..{r[3]:.2f} in): it reads as a note on a lane the span does "
                       "not cover; put it inside the span or on the lane right above / below it (or, joined by a leader, on a free "
                       "row of its own lane group)", [t["sid"]], p.index)
                v.severity = "warn"
                out.append(v)
    return out


GROUP_ROW_TOL = 0.02               # D027: inches a span label may reach into a row of another lane group (a border touch)


def _lane_group(ln) -> tuple:
    try:
        return tuple(json.loads(ln.data.get("Group") or "[]"))
    except ValueError:
        return ()


def d025(doc, src) -> list:
    """A span label hidden under another span's fill (error): a span's label is its own text, drawn with the span; a span drawn in front
    of it (later in page order) whose box overlaps the label tints or hides it (a reset label half covered by a span drawn after it at
    the same time). Judged where the stored cells put the labels."""
    from visiowork.wave import struct as st
    out = []
    for p in doc.pages:
        if not st.diagrams(p):
            continue
        spans = [x for x in p.shapes.values() if x.master == "WaveSpan"]
        if len(spans) < 2:
            continue
        sc = _scene(src, p)
        if sc is None:
            continue
        z = {sid: k for k, sid in enumerate(p.shapes)}
        rects = {x.id: _span_rect(x) for x in spans}
        for t in sc.items:
            if t.get("k") != "text" or t.get("tag") != "txt_span" or "box" not in t or t.get("sid") not in z:
                continue
            bx = t["box"]
            zl = z.get(t.get("lid", t["sid"]), z[t["sid"]])     # the label's own shape (0.6.8: in front of the page), else its span
            over = [o for o in spans if o.id != t["sid"] and z[o.id] > zl and rects[o.id] is not None
                    and min(bx[2], rects[o.id][2]) - max(bx[0], rects[o.id][0]) > 0.01
                    and min(bx[3], rects[o.id][3]) - max(bx[1], rects[o.id][1]) > 0.01]
            if over:
                out.append(_v(f"span label {t.get('label') or t['s']!r} is covered by the fill of span(s) "
                              f"{', '.join(repr(wave_label(o, p) or o.id) for o in over)} drawn in front of it: move the label off them",
                              [t["sid"]] + [o.id for o in over], p.index))
    return out


LEG_NEAR, LEG_RUN = 0.12, 0.3      # D023: a level leg inside a lane's level band this close to its trace, for longer than this
VLEG_NEAR, VLEG_RUN = 0.05, 0.1    # D023: a steep leg this close to a trace's edge, for longer than this
COLOR_NEAR = 80.0                  # D023: RGB distance under which an arrow and a lane read as one colour
HLEG_ERR, HLEG_RUN = 0.06, 0.3     # D023 error: a level leg this close to a level trace, for longer than this
VLEG_ERR = 0.03                    # D023 error: a vertical leg this close to a trace's edge (another lane's), at all


def _color_dist(a: str, b: str) -> float:
    def rgb(c):
        c = c.lstrip("#")
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return math.dist(rgb(a), rgb(b))


def _parallel_len(leg, trace, near) -> float:
    """Length along which the level leg runs within `near` of a level segment of `trace`."""
    (ax, ay), (bx, by) = leg
    tot = 0.0
    for (cx, cy), (dx, dy) in zip(trace, trace[1:]):
        if abs(cy - dy) < 1e-6 and abs(cy - ay) <= near + 1e-6:
            tot += max(0.0, min(max(ax, bx), max(cx, dx)) - max(min(ax, bx), min(cx, dx)))
    return tot


def d023(doc, src) -> list:
    """An arrow that reads as waveform. Error: a level leg within HLEG_ERR of a level trace for more than HLEG_RUN, a vertical leg within
    VLEG_ERR of an edge of a lane other than its own ends'. Warn: a level leg inside a lane's level band (between its 0.2 and 0.8
    lines) within LEG_NEAR of that lane's trace for more than LEG_RUN (it reads as the signal stepping); a steep leg within VLEG_NEAR
    of a trace's edge for more than VLEG_RUN, the rows of its own ends aside (it reads as that edge); an arrow in a lane trace's
    colour."""
    from visiowork.wave import struct as st
    out = []
    for p in doc.pages:
        if not st.diagrams(p):
            continue
        sc = _scene(src, p)
        if sc is None:
            continue
        traces = [(list(i["pts"]), (i.get("stroke") or "").lower()) for i in sc.items
                  if i.get("k") == "poly" and i.get("tag") in ("cell", "bus", "lead") and i.get("pts")]
        cells = [s.bbox() for s in p.shapes.values() if s.master == "WaveBlock"]
        ends: dict = {}
        for c in p.connects:
            cs = p.shapes.get(c.to_id)
            if cs is not None:
                ends.setdefault(c.connector_id, []).append(cs.bbox())
        for e in sc.items:
            if e.get("k") != "poly" or e.get("tag") != "edge" or len(e.get("pts") or []) < 2:
                continue
            name = e.get("label") or e.get("sid")
            pts = e["pts"]
            along = 0.0
            steep = 0.0
            on_trace, on_edge = 0.0, 0.0
            rows = ends.get(e.get("sid"), [])
            for a, b in zip(pts, pts[1:]):
                if abs(a[1] - b[1]) < 1e-6 and abs(a[0] - b[0]) > 1e-6:
                    on_trace += sum(_parallel_len((a, b), tr, HLEG_ERR) for tr, _ in traces)
                elif abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) > 1e-6:
                    y0_, y1_ = min(a[1], b[1]), max(a[1], b[1])
                    for tr, _ in traces:
                        for (cx, cy), (dx, dy) in zip(tr, tr[1:]):
                            if abs(cx - dx) < 1e-6 and abs(cx - a[0]) <= VLEG_ERR + 1e-6:
                                lo, hi = max(y0_, min(cy, dy)), min(y1_, max(cy, dy))
                                if hi - lo > 0.005 and not any(r[1] - 1e-6 <= (lo + hi) / 2 <= r[3] + 1e-6 for r in rows):
                                    on_edge += hi - lo
            if on_trace > HLEG_RUN:
                out.append(_v(f"arrow {name!r}: a level leg lies on a waveform line for {on_trace:.2f} in (within {HLEG_ERR:g} in of it): it reads "
                              "as the signal; route it in the band between two lanes", [e.get("sid")], p.index))
            if on_edge > 0.0:
                out.append(_v(f"arrow {name!r}: a vertical leg lies on a trace's edge ({on_edge:.2f} in within {VLEG_ERR:g} in of it): it reads "
                              "as that edge; move the leg off the edge", [e.get("sid")], p.index))
            for a, b in zip(pts, pts[1:]):
                if abs(a[1] - b[1]) < 1e-6 and abs(a[0] - b[0]) > 1e-6:
                    y = a[1]
                    for c in cells:
                        h = c[3] - c[1]
                        ov = min(max(a[0], b[0]), c[2]) - max(min(a[0], b[0]), c[0])
                        if ov <= 0 or not (c[1] + 0.2 * h - 0.005 <= y <= c[1] + 0.8 * h + 0.005):
                            continue
                        x0, x1 = max(min(a[0], b[0]), c[0]), min(max(a[0], b[0]), c[2])
                        along += sum(_parallel_len(((x0, y), (x1, y)), [q for q in tr], LEG_NEAR) for tr, _ in traces
                                     if all(c[1] - 1e-6 <= q[1] <= c[3] + 1e-6 for q in tr))
                elif abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) > 1e-6:
                    x, y0, y1 = a[0], min(a[1], b[1]), max(a[1], b[1])
                    for tr, _ in traces:
                        for (cx, cy), (dx, dy) in zip(tr, tr[1:]):
                            if abs(cx - dx) < 1e-6 and abs(cx - x) <= VLEG_NEAR + 1e-6:
                                lo, hi = max(y0, min(cy, dy)), min(y1, max(cy, dy))
                                if hi - lo > 0 and not any(r[1] - 1e-6 <= (lo + hi) / 2 <= r[3] + 1e-6 for r in rows):
                                    steep += hi - lo
            if along > LEG_RUN and on_trace <= HLEG_RUN:
                v = _v(f"arrow {name!r} runs along a waveform line for {along:.2f} in (a level leg inside a lane's level band, within "
                       f"{LEG_NEAR:g} in of its trace): it reads as the signal; put the leg in the gap between two lanes", [e.get("sid")],
                       p.index)
                v.severity = "warn"
                out.append(v)
            if steep > VLEG_RUN and on_edge <= 0.0:
                v = _v(f"arrow {name!r}: a vertical leg runs within {VLEG_NEAR:g} in of a trace's edge for {steep:.2f} in: it reads as "
                       "that edge", [e.get("sid")], p.index)
                v.severity = "warn"
                out.append(v)
            col = (e.get("stroke") or "").lower()
            same = sorted({c for _, c in traces if c.startswith("#") and col.startswith("#") and _color_dist(col, c) <= COLOR_NEAR})
            if same:
                v = _v(f"arrow {name!r} is drawn in {col}, the same colour as lane trace(s) {', '.join(same)}: draw annotations in a "
                       "colour no lane uses", [e.get("sid")], p.index)
                v.severity = "warn"
                out.append(v)
    return out


MARK_TOL = 0.02          # D020: inches an arrow end may sit from its mark time


def _cell_times(p) -> dict:
    """cell shape id -> (start, end) in lane time (base units): phase + each cell's own duration (Shape Data Dur) or the lane's period."""
    from visiowork.wave import struct as st
    out = {}
    for d in st.diagrams(p):
        for ln in st.live_lanes(p, d):
            per = _f(ln.data.get("Period"), 1.0)
            t = _f(ln.data.get("Phase"), 0.0)
            for b in st.lane_cells(p, ln):
                dur = _f(b.data.get("Dur"), per)
                out[b.id] = (t, t + dur)
                t += dur
    return out


def _f(v, default: float) -> float:
    try:
        return float(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def d020(doc) -> list:
    """An arrow end drawn away from its mark time (error): `wave import` records each end's time on the arrow (Shape Data T0 / T1: the
    node cell's start, or a `marks` time inside the cell); the stored end must sit at that time's x in the glued cell (a mark inside a
    long run drawn at the run's start reads as an event many ns earlier)."""
    out = []
    for p in doc.pages:
        times = None
        for c in p.connects:
            s = p.shapes.get(c.connector_id)
            if s is None or s.master != "WaveEdge" or is_leader(s) or not s.verts:
                continue
            want = s.data.get("T0" if c.end == "begin" else "T1")
            if want in (None, ""):
                continue
            times = times if times is not None else _cell_times(p)
            cell = p.shapes.get(c.to_id)
            if cell is None or c.to_id not in times:
                continue
            t = _f(want, 0.0)
            a, b = times[c.to_id]
            x0, _, x1, _ = cell.bbox()
            x = s.verts[0][0] if c.end == "begin" else s.verts[-1][0]
            drawn = a + (x - x0) / (x1 - x0) * (b - a) if x1 > x0 else a
            expect = x0 + (t - a) / (b - a) * (x1 - x0) if b > a else x0
            if not a - 1e-6 <= t <= b + 1e-6 or abs(x - expect) > MARK_TOL:
                out.append(_v(f"arrow {wave_label(s, p) or s.id!r}: its {c.end} end is drawn at time {drawn:.6g}, not at its mark time "
                              f"{_val_str(t)} (x {x:.2f} in, the mark at {expect:.2f} in): glue it at the mark (lane `marks`)", [s.id], p.index))
    return out


def d018(doc) -> list:
    """An arrow the source has but the page lacks (error): `wave import` records on D (`EdgesDropped`) every edge whose node no cell
    carries (a node past its lane's last cell, two marks on one cell), which WaveDrom drops without a word."""
    out = []
    from visiowork.wave import struct as st
    for p in doc.pages:
        for d in st.diagrams(p):
            for item in filter(None, (x.strip() for x in str(d.data.get("EdgesDropped") or "").split(";"))):
                out.append(_v(f"edge {item}: not drawn (fix the node string, or give the two marks one node)", [d.id], p.index))
    return out


NET_GAP_ERR, NET_GAP_WARN = 0.05, 0.1     # D019: inches between two different nets' parallel wires


def _signal(net: str) -> str:
    """The signal a net draws: `toggle_s [fb]` is a piece of `toggle_s` (one driver pin, split for the drawing)."""
    return re.sub(r"\s*\[[^\]]*\]$", "", net or "").strip()


def d019(doc) -> list:
    """Two DIFFERENT nets drawn side by side (a clk riser 0.02 in beside a reset drop): closer than 0.05 in they read as one doubled
    wire (error), closer than 0.1 in as one thick line (warn). Judged on the stored routes, over more than 0.05 in of run."""
    from visiowork.vsdx.route import near_parallel
    out = []
    for p in doc.pages:
        wires = [s for s in p.shapes.values() if s.one_d and s.verts and s.data.get("Net")]
        for i, w in enumerate(wires):
            for o in wires[i + 1:]:
                if _signal(o.data["Net"]) == _signal(w.data["Net"]):
                    continue
                worst = None
                for a, b in zip(w.verts, w.verts[1:]):
                    for c, d in zip(o.verts, o.verts[1:]):
                        if near_parallel(a, b, c, d, NET_GAP_WARN) > 0.05:
                            gap = abs(a[1] - c[1]) if abs(a[1] - b[1]) < 1e-6 else abs(a[0] - c[0])
                            if worst is None or gap < worst[0]:
                                worst = (gap, a, b)
                if worst is None:
                    continue
                gap, a, b = worst
                v = _v(f"nets {w.data['Net']!r} and {o.data['Net']!r} run side by side {gap:.2f} in apart near ({a[0]:.2f}, {a[1]:.2f})-"
                       f"({b[0]:.2f}, {b[1]:.2f}): they read as one {'doubled wire' if gap < NET_GAP_ERR else 'thick line'}", [w.id, o.id],
                       p.index)
                v.severity = "error" if gap < NET_GAP_ERR else "warn"
                out.append(v)
    return out


def _f_of(el, mel, key: str, cells=None):
    """The formula of a cell (raw_cells key): the shape's own unless it inherits (F='Inh' / none), else the master's. `cells`: the
    raw_cells function to use (a memoised one)."""
    from visiowork.vsdx.effective import raw_cells
    cells = cells or raw_cells
    for src in (el, mel):
        if src is None:
            continue
        c = cells(src).get(key)
        if c is None:
            continue
        f = c.get("F")
        if f == "Inh":
            continue
        return f if f not in (None, "No Formula") else None
    return None


def _truthy(v) -> bool:
    try:
        return float(v) != 0
    except (TypeError, ValueError):
        return str(v).upper() == "TRUE"


def d017(path, pages=None) -> list:
    """What a part shows as STORED must follow its props (error): each geometry section's NoShow (a pin lead, an inversion bubble, the
    enable / QN / set / clr pins), each label's HideText and field text (QN, EN, SET / CLR) evaluated fresh from the props must equal
    the cached value, or the file shows another circuit until Visio recalculates it (and other viewers never do)."""
    from visiowork.vsdx.effective import load, raw_cells
    from visiowork.vsdx.evaluate import EvalError, evaluate
    from visiowork.vsdx.read import _values
    from visiowork.vsdx.recalc import _funcs
    from visiowork.vsdx.view import ShapeView
    fn = _funcs(None)                                  # the string functions the masters use (LEFT / MID ...); no page context
    out = []
    try:
        pkg = load(str(path))
    except Exception:                                  # noqa: BLE001 - not a package: other rules report it
        return out
    memo: dict = {}

    def cells(e):                                      # raw_cells once per element (a shape's and its master's, many keys each)
        hit = memo.get(id(e))
        if hit is None or hit[0] is not e:
            hit = memo[id(e)] = (e, raw_cells(e))
        return hit[1]
    for pi, (_p, root) in enumerate(pkg.pages, start=1):
        if pages is not None and pi not in pages:
            continue
        box = root.find(V + "Shapes")
        for el in (box.findall(V + "Shape") if box is not None else []):
            mid = el.get("Master")
            if mid is None or mid not in pkg.masters:
                continue
            mtop, mflat = pkg.masters[mid][2], pkg.masters[mid][1]
            view = ShapeView(None, el, mtop, fn)
            vals = _values(pkg, el, mid)
            name = vals.get("Property/Inst/Value") or el.get("NameU") or el.get("ID")

            def bad(what, stored, fresh, _name=name):
                out.append(_v(f"{_name}: {what} is stored {stored} but its props make it {fresh}: the file shows another circuit "
                              "until Visio recalculates it", [int(el.get("ID"))], pi))
            ixs = sorted({k.split("]")[0][len("Geometry["):] for k in cells(mtop) if k.startswith("Geometry[")}, key=int)
            for ix in ixs:
                key = f"Geometry[{ix}]//NoShow"
                f = _f_of(el, mtop, key, cells)
                if not f or key not in vals:
                    continue
                try:
                    fresh = _truthy(evaluate(f, view.value, fn))
                except (EvalError, ValueError, TypeError, ZeroDivisionError, KeyError, RecursionError):
                    continue
                if fresh != _truthy(vals[key]):
                    bad(f"geometry section {ix}", "hidden" if _truthy(vals[key]) else "shown", "hidden" if fresh else "shown")
            subs = el.find(V + "Shapes")
            for c in (subs.findall(V + "Shape") if subs is not None else []):
                msub = mflat.get(c.get("MasterShape"))
                sview = ShapeView(None, c, msub, fn)

                def get(n, _sv=sview):
                    return view.value(n.split("!", 1)[1]) if n.startswith("Sheet.") and "!" in n else _sv.value(n)
                cv = _values(pkg, c, mid)
                lab = (msub.get("NameU") if msub is not None else None) or c.get("NameU") or c.get("ID")
                f = _f_of(c, msub, "HideText", cells)
                if f and "HideText" in cv:
                    try:
                        fresh = _truthy(evaluate(f, get, fn))
                        if fresh != _truthy(cv["HideText"]):
                            bad(f"label {lab}", "hidden" if _truthy(cv["HideText"]) else "shown", "hidden" if fresh else "shown")
                    except (EvalError, ValueError, TypeError, ZeroDivisionError, KeyError, RecursionError):
                        pass
                ff = _f_of(c, msub, "Field/0/Value", cells)
                if ff:
                    t = c.find(V + "Text")
                    if t is None and msub is not None:
                        t = msub.find(V + "Text")
                    shown = "".join(t.itertext()).strip() if t is not None else ""
                    if t is not None and t.find(V + "fld") is not None:
                        shown = str(cv.get("Field/0/Value") or shown)
                    try:
                        fresh = evaluate(ff, get, fn)
                    except (EvalError, ValueError, TypeError, ZeroDivisionError, KeyError, RecursionError):
                        continue
                    fresh = fresh if isinstance(fresh, str) else _val_str(fresh)
                    if shown != fresh:
                        bad(f"label {lab} text", repr(shown), repr(fresh))
    return out


def _val_str(v) -> str:
    f = float(v)
    return str(int(f)) if f.is_integer() else repr(f)


def d013(doc) -> list:
    """An arrow whose target is earlier than its source runs backwards in time (warn): a cause drawn after its effect."""
    out = []
    for p in doc.pages:
        ends: dict = {}
        for c in p.connects:
            ends.setdefault(c.connector_id, {})[c.end] = c
        for s in p.shapes.values():
            e = ends.get(s.id, {})
            if s.master != "WaveEdge" or is_leader(s) or "begin" not in e or "end" not in e or e["begin"].to_id == e["end"].to_id:
                continue
            b, t = p.shapes.get(e["begin"].to_id), p.shapes.get(e["end"].to_id)
            if b is not None and t is not None and t.bbox()[0] < b.bbox()[0] - 1e-6:
                v = _v(f"arrow {wave_label(s, p) or s.id!r} points back in time (its target cell starts before its source cell)",
                       [s.id], p.index)
                v.severity = "warn"
                out.append(v)
    return out


def _span_rect(s):
    if not s.verts:
        return None
    xs, ys = [v[0] for v in s.verts], [v[1] for v in s.verts]
    return min(xs), min(ys), max(xs), max(ys)


def d011(doc, src=None) -> list:
    """Spans: one fully covered by a span drawn in front of it is hidden (error); with `src` (the .vsdx) the labels are judged where
    their stored cells put them (as the preview draws them): a span / arrow label reaching into the lane-name column, a span label
    running past its span over a signal edge (errors); two labels that overlap or sit closer than LABEL_GAP in one row (warn).
    Without `src`, the old band placement's labels: wider than the span, overlapping (warn)."""
    out = []
    for p in doc.pages:
        if src is not None:
            out += _d011_labels(doc, p, src)
        spans = [s for s in sorted(p.shapes.values(), key=lambda s: s.id) if s.master == "WaveSpan"]
        z = {sid: k for k, sid in enumerate(p.shapes)}           # page order = z order (later = in front)
        rects = {s.id: _span_rect(s) for s in spans}
        for a in spans:
            ra = rects[a.id]
            if ra is None:
                continue
            for b in spans:
                rb = rects[b.id]
                if b is a or rb is None or z.get(b.id, 0) <= z.get(a.id, 0):
                    continue
                if rb[0] <= ra[0] + 1e-6 and rb[1] <= ra[1] + 1e-6 and rb[2] >= ra[2] - 1e-6 and rb[3] >= ra[3] - 1e-6:
                    out.append(_v(f"span {wave_label(a, p) or a.id!r} is hidden under span {wave_label(b, p) or b.id!r}", [a.id, b.id],
                                  p.index))
        labels = []
        for s in ([] if src is not None else spans):
            r, lab = rects[s.id], wave_label(s, p)
            if r is None or not lab:
                continue
            w = len(lab) * 6 / 72 * 0.55               # at the smallest font the builder uses
            if w > r[2] - r[0] + 0.3:
                v = _v(f"span label {lab!r} is wider than its span ({w:.2f} in > {r[2] - r[0]:.2f} in)", [s.id], p.index)
                v.severity = "warn"
                out.append(v)
            cx = (r[0] + r[2]) / 2
            row = int(float(s.data.get("LabelRow") or 0))   # where the builder put it: on the span's top edge (0), its bottom edge (1),
            cy = r[1] if row == 1 else r[3] - max(row - 1, 0) * 0.14   # else stepped down from the top (build.SPAN_LABEL_STEP)
            labels.append((s, (cx - w / 2, cy - 0.06, cx + w / 2, cy + 0.06)))
        for i, (a, ba) in enumerate(labels):
            for b, bb in labels[i + 1:]:
                if _hit(ba, bb):
                    v = _v(f"span labels {wave_label(a, p)!r} and {wave_label(b, p)!r} overlap", [a.id, b.id], p.index)
                    v.severity = "warn"
                    out.append(v)
    return out


LABEL_GAP = 0.1          # D011: inches between two labels side by side in one row (block.judge.LABEL_GAP is the same number)


def _d011_labels(doc, p, src) -> list:
    from visiowork import preview as pv
    from visiowork.block import judge as J             # the predicates `block build` judges a re-routed wire with
    out = []
    try:
        sc = pv.shared_scene(src, p.index)
    except Exception:                              # noqa: BLE001 - a page the preview cannot draw is not checked here
        return out
    rows = 0.4
    lanes = [t for t in sc.items if t.get("tag") == "lanename"]
    if lanes:
        ys = sorted(t["y"] for t in lanes)
        gaps = [b - a for a, b in zip(ys, ys[1:]) if b - a > 1e-6]
        rows = min(gaps) if gaps else rows
    labels = [t for t in sc.items if t.get("k") == "text" and t.get("tag") in ("txt_span", "txt_edge") and "box" in t]
    edges = [(a, b) for i in sc.items if i.get("k") == "poly" and i.get("tag") in ("cell", "bus", "lead", "xhatch") and i.get("pts")
             for a, b in zip(i["pts"], i["pts"][1:]) if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) > 1e-6]
    for t in labels:
        bx, name = t["box"], t.get("label") or t["s"]
        sid = [t["sid"]] if t.get("sid") is not None else []
        # the lane-name column: left of the waveform of every lane whose row the label reaches
        col = [ln["x0"] for ln in lanes if bx[1] < ln["y0"] + 2 * (ln["y"] - ln["y0"]) - 0.01 and bx[3] > ln["y0"] + 0.01]
        if col and bx[0] < max(col) - 0.01:
            out.append(_v(f"{'span' if t['tag'] == 'txt_span' else 'arrow'} label {name!r} reaches into the lane-name column "
                          f"({bx[0]:.2f} in, the waveform starts at {max(col):.2f} in): it reads as a lane name", sid, p.index))
        s = p.shapes.get(t.get("sid")) if t.get("sid") is not None else None
        if t["tag"] != "txt_span" or s is None:
            continue
        r = _span_rect(s)
        if r is None:
            continue
        # running past its span is fine only over a row free of edges (a flat stretch): an edge under it reads as crossed out
        g = (bx[0], bx[1] + 0.1 * (bx[3] - bx[1]), bx[2], bx[3] - 0.1 * (bx[3] - bx[1]))
        hit = next((a for a, b in edges if not (r[0] + 0.005 < a[0] < r[2] - 0.005) and g[0] < a[0] < g[2]
                    and min(a[1], b[1]) < g[3] and max(a[1], b[1]) > g[1]), None)
        if hit is not None:
            out.append(_v(f"span label {name!r} runs past its span over a signal edge at x {hit[0]:.2f} in: past the span it may only "
                          "lie over a flat stretch of its row", [s.id], p.index))
    # a block diagram: an edge label on top of a block (its text, its fill) cannot be read and hides the block's own text
    blocks = [(sid, s.bbox()) for sid, s in sorted(p.shapes.items())
              if not s.one_d and s.data.get("BkKind") in ("block", "outside")]
    for t in labels:
        if t["tag"] != "txt_edge" or not blocks:
            continue
        for bid, bb in blocks:
            if J.label_on_block(t["box"], bb):
                ids = [x for x in (t.get("sid"), bid) if x is not None]
                out.append(_v(f"edge label {t.get('label') or t['s']!r} lies on block {p.shapes[bid].data.get('BkId', bid)}: "
                              "a label sits beside its wire, clear of every block", ids, p.index))
                break
    # ... and a wire drawn through an edge label (another edge, or a port's wire) strikes it out
    wires = [w for w in sc.items if w.get("k") == "poly" and w.get("tag") == "wire" and w.get("routed") and (w.get("edge") or w.get("port"))]
    for t in labels:
        if t["tag"] != "txt_edge" or not blocks:
            continue
        for w in wires:
            if w.get("sid") == t.get("sid"):
                continue
            if J.label_under(t["box"], w["pts"]):          # the text itself, inside its block's margins
                whose = f"port {w['port']} ({w['edge']})" if w.get("port") else f"edge {w['edge']!r}"
                v = _v(f"edge label {t.get('label') or t['s']!r} lies under the wire of {whose}: a label stands clear of every wire",
                       [x for x in (t.get("sid"), w.get("sid")) if x is not None], p.index)
                v.severity = "warn"
                out.append(v)
                break
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            na, nb = a.get("label") or a["s"], b.get("label") or b["s"]
            ids = [x for x in (a.get("sid"), b.get("sid")) if x is not None]
            A, B = a["box"], b["box"]
            clash = J.labels_clash(A, B)
            if clash == "overlap":
                v = _v(f"labels {na!r} and {nb!r} overlap", ids, p.index)
                v.severity = "warn"
                out.append(v)
            elif clash == "close":
                v = _v(f"labels {na!r} and {nb!r} are too close in one row ({max(B[0] - A[2], A[0] - B[2]):.2f} in apart): they read as "
                       f"one text; keep {LABEL_GAP:g} in", ids, p.index)
                v.severity = "warn"
                out.append(v)
    return out


def _on_seg(pt, a, b, tol=0.02) -> bool:
    (x, y), (ax, ay), (bx, by) = pt, a, b
    if abs(ay - by) < 1e-6:
        return abs(y - ay) <= tol and min(ax, bx) - tol <= x <= max(ax, bx) + tol
    if abs(ax - bx) < 1e-6:
        return abs(x - ax) <= tol and min(ay, by) - tol <= y <= max(ay, by) + tol
    return False


def _interior(pt, a, b, tol=0.02) -> bool:
    return _on_seg(pt, a, b, tol) and math.dist(pt, a) > tol and math.dist(pt, b) > tol


def _net_nodes(ws, pins=()) -> list:
    """[(point, degree, wire ids)] of one net's stored routes: each wire end counts 1, a bend or a point inside a straight piece where
    another wire ends counts 2 (a wire passes through it), and a part / port pin a wire end is glued to counts 1 (its lead or port is
    a branch too: two wires on one pin read as a T). Degree >= 3 is a branch point."""
    pts: list = []
    for w in ws:
        for v in w.verts:
            if not any(math.dist(v, q) < 0.03 for q in pts):
                pts.append(tuple(v))
    out = []
    for pt in pts:
        deg, ids = 0, set()
        for w in ws:
            vs = w.verts
            if math.dist(pt, vs[0]) < 0.03:
                deg, ids = deg + 1, ids | {w.id}
            if len(vs) > 1 and math.dist(pt, vs[-1]) < 0.03 and math.dist(vs[0], vs[-1]) >= 0.03:
                deg, ids = deg + 1, ids | {w.id}
            if any(math.dist(pt, v) < 0.03 for v in vs[1:-1]) or any(_interior(pt, a, b) for a, b in zip(vs, vs[1:])):
                deg, ids = deg + 2, ids | {w.id}
        if any(math.dist(pt, q) < 0.03 for q in pins):
            deg += 1
        out.append((pt, deg, ids))
    return out


def _pieces(w) -> list:
    """The straight pieces of a stored route: [(axis 'h'/'v', fixed coordinate, lo, hi, direction sign)]."""
    out = []
    for (ax, ay), (bx, by) in zip(w.verts, w.verts[1:]):
        if abs(ay - by) < 1e-6 and abs(ax - bx) > 1e-6:
            out.append(("h", ay, min(ax, bx), max(ax, bx), 1 if bx > ax else -1))
        elif abs(ax - bx) < 1e-6 and abs(ay - by) > 1e-6:
            out.append(("v", ax, min(ay, by), max(ay, by), 1 if by > ay else -1))
    return out


def d015(doc) -> list:
    """Wire routes of one net (error): a wire that turns back on itself (a U-turn: it runs back over its own line, or two of its pieces
    run along one line), or two wires of the net drawn over each other along one line: the drawing hides where the net really goes."""
    out = []
    for p in doc.pages:
        wires = [s for s in p.shapes.values() if s.one_d and s.verts and s.data.get("Net")]
        for w in wires:
            pc = _pieces(w)
            hit = None
            for i, a in enumerate(pc):
                for b in pc[i + 1:]:
                    if a[0] == b[0] and abs(a[1] - b[1]) < 0.02 and min(a[3], b[3]) - max(a[2], b[2]) > 0.02:
                        hit = a
                        break
                if hit:
                    break
            if hit is None:
                for a, b, c in zip(pc, pc[1:], pc[2:]):
                    if a[0] == c[0] and a[4] != c[4] and b[3] - b[2] < 0.1 and min(a[3], c[3]) - max(a[2], c[2]) > 0.02:
                        hit = a                       # a hairpin: out and back a hair apart reads as one doubled line
                        break
            if hit:
                out.append(_v(f"net {w.data['Net']!r}: a wire turns back over its own line near {'y' if hit[0] == 'h' else 'x'}="
                              f"{hit[1]:.2f}", [w.id], p.index))
        by_net: dict = {}
        for w in wires:
            by_net.setdefault(w.data["Net"], []).append(w)
        for net, ws in by_net.items():
            for i, w in enumerate(ws):
                for o in ws[i + 1:]:
                    if any(a[0] == b[0] and abs(a[1] - b[1]) < 0.02 and min(a[3], b[3]) - max(a[2], b[2]) > 0.02
                           for a in _pieces(w) for b in _pieces(o)):
                        out.append(_v(f"net {net!r}: two of its wires are drawn over each other along one line", [w.id, o.id], p.index))
    return out


def d012(doc) -> list:
    """Junction dots: a dot sitting on a wire of ANOTHER net reads as a connection between the two (error); a T where a wire of a net
    ends in the middle of another wire of the same net needs a dot (error). Judged on the stored routes."""
    from visiowork.lint.common import _is_bend, _is_junction
    out = []
    for p in doc.pages:
        wires = [s for s in p.shapes.values() if s.one_d and s.verts and s.data.get("Net")]
        dots = [s for s in p.shapes.values() if _is_junction(s)]
        for d in dots:
            mine = {s.data.get("Net") for s in wires if any(math.dist(d.pin, v) < 0.03 for v in (s.verts[0], s.verts[-1]))}
            for w in wires:
                if w.data.get("Net") in mine:
                    continue
                if any(_interior(d.pin, a, b) for a, b in zip(w.verts, w.verts[1:])):
                    out.append(_v(f"junction {d.id} (net {', '.join(sorted(mine)) or '?'}) sits on a wire of net {w.data['Net']!r}: it reads as "
                                  "a connection between the two nets", [d.id, w.id], p.index))
        by_net: dict = {}
        for w in wires:
            by_net.setdefault(w.data["Net"], []).append(w)
        # the part / port pins wires are glued to: not a dot, and not a bend waypoint (`jog_x` / `via` / `branch_via`), which the net
        # passes through (wire-end + wire-begin there is a corner, not a T)
        shapes2d = {s.id for s in p.shapes.values() if not s.one_d and not _is_junction(s) and not _is_bend(s)}
        pins = {}                     # wire id -> page points of its ends glued to a part / port pin
        for c in p.connects:
            if c.to_id in shapes2d and c.x is not None:
                pins.setdefault(c.connector_id, []).append((c.x, c.y))
            elif c.to_id in shapes2d:
                w = p.shapes.get(c.connector_id)
                if w is not None and w.verts:
                    pins.setdefault(c.connector_id, []).append(tuple(w.verts[0] if c.end == "begin" else w.verts[-1]))
        for w in wires:                # a wire of one net ending / turning ON a wire of another: reads as a T between the two nets
            for v in [w.verts[0], w.verts[-1]] + list(w.verts[1:-1]):
                for o in wires:
                    if _signal(o.data["Net"]) == _signal(w.data["Net"]):
                        continue
                    if any(_on_seg(v, a, b, 0.02) for a, b in zip(o.verts, o.verts[1:])):
                        out.append(_v(f"net {w.data['Net']!r} ends or turns on a wire of net {o.data['Net']!r} at ({v[0]:.2f}, {v[1]:.2f}): "
                                      "it reads as a connection between the two nets (a T)", [w.id, o.id], p.index))
                        break
                else:
                    continue
                break
        for net, ws in by_net.items():
            for pt, deg, ids in _net_nodes(ws, [q for w in ws for q in pins.get(w.id, [])]):
                if deg >= 3 and not any(math.dist(pt, d.pin) < 0.05 for d in dots):
                    out.append(_v(f"net {net!r}: {deg} wire branches meet at ({pt[0]:.2f}, {pt[1]:.2f}) without a junction dot (a T needs a "
                                  "dot)", sorted(ids), p.index))
    return out


# ---------------------------------------------------------------- the audit, on the file as stored
def audit_xml(doc, page_names=None) -> list:
    """`audit --via xml` (the common rules and every kind's, no RTL) on the stored values: the file must read right as stored, before
    Visio recalculates it (other viewers, the preview and readback read it so). Its violations keep their rule ids. `page_names`:
    every page of the document when `doc` holds only some of them (link targets)."""
    from visiowork import audit as audit_mod
    from visiowork.lint import runner
    rep = runner.run(doc, audit_mod.default_rules(None), LintCtx(page_names=page_names))
    return [v for v in rep.violations if v.severity in ("error", "warn")]


# ---------------------------------------------------------------- the whole check
def check(path, vcd_root=None, vcd=None, pages=None) -> Report:
    """`vcd`: [(page, file, t0_ns, t1_ns)] (`--vcd`), overriding the VCD window the diagrams record. `pages`: judge only these pages
    (1-based; the pages a build just wrote) plus the document-level rules (D005 stencil, D007 page names and titles, over every page);
    None = every page. The document is parsed once (vsdx.effective.load) and each page's preview built once (preview.shared_scene)."""
    from visiowork.model import Document
    from visiowork.vsdx import read as vread
    path = pathlib.Path(path)
    full = vread.read(str(path))
    doc, names = full, None
    if pages is not None:
        pages = set(pages)
        doc, names = Document(full.path, [p for p in full.pages if p.index in pages]), {p.name for p in full.pages}
    # a hand-drawn page is judged by rules.common.yaml (`hand_drawn`) and rules.hand.yaml, D004 as lint/hand.py reads it and D007's page
    # names; every other D rule is about what visiowork draws and sees only the pages it drew
    from visiowork.lint import hand
    foreign = {p.index for p in full.pages if hand.is_foreign(p)}
    own_stencil = not foreign or any(p.shapes and p.index not in foreign for p in full.pages)       # a page to edit with the stencil
    rep = Report()
    rep.violations += audit_xml(doc, names)
    drawn_by_hand = Document(doc.path, [p for p in doc.pages if p.index in foreign])
    rep.hand_drawn = [(p.index, p.name) for p in drawn_by_hand.pages]
    if foreign:
        doc = Document(doc.path, [p for p in doc.pages if p.index not in foreign])
        pages = {p.index for p in doc.pages}
    for rule, viols in (("D001", d001(doc, path, vcd_root, vcd)), ("D002", d002(doc)), ("D003", d003(doc)),
                        ("D004", d004(doc, str(path)) + hand.d004(drawn_by_hand)), ("D005", d005(path) if own_stencil else []), ("D006", d006(doc)), ("D007", d007(full, foreign)),
                        ("D008", d008(doc, path, vcd_root, vcd)), ("D009", d009(doc)), ("D010", d010(doc)), ("D011", d011(doc, str(path))),
                        ("D012", d012(doc)), ("D013", d013(doc)), ("D014", d014(doc, str(path))), ("D015", d015(doc)), ("D016", d016(doc)), ("D017", d017(path, pages)), ("D018", d018(doc)), ("D019", d019(doc)), ("D020", d020(doc)),
                        ("D021", d021(doc, str(path))), ("D022", d022(doc)), ("D023", d023(doc, str(path))), ("D024", d024(doc)),
                        ("D025", d025(doc, str(path))), ("D026", d026(doc)), ("D027", d027(doc, str(path)))):
        for v in viols:
            v.rule = rule
            v.severity = getattr(v, "severity", None) or "error"
            rep.violations.append(v)
    return rep


__all__ = ["check", "drawn_value", "drawn_edges", "lane_glitches", "parse_vcd_arg"]
