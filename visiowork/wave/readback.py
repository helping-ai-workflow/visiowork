"""Model JSON (Page) -> WaveDoc: the inverse of build.wave_ops, tolerant of hand edits in Visio. Reads the list-based wave structure: the lanes
and their order come from the diagram's live registry, a lane's name is its own text, its cells are its members with User.Mat."""
from __future__ import annotations

import json
from typing import Optional

from visiowork.model import Page, Shape, is_leader, wave_label

from . import struct as st
from .color import norm_color, theme
from .model import Cell, Edge, Lane, Span, WaveDoc, cell_spans, span_lane_index, span_lane_names

GAP = "|"


def _int(v, default=0):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return int(f) if f.is_integer() else f


def _lane_role(v):
    """A lane's Shape Data Role (stored only when the source set one): a known role, else None (a hand-typed unknown role is ignored)."""
    from .style import ROLES
    r = str(v or "").strip().lower()
    return r if r in ROLES else None


def _json_list(v) -> list:
    try:
        x = json.loads(v) if v else []
    except (TypeError, ValueError):
        return []
    return [str(i) for i in x] if isinstance(x, list) else []


def _weight(v):
    w = _int(v, None)
    return None if w is None or w <= 0 or w == theme()["weight"] else w


def block_value(b: Shape) -> tuple:
    """(value, label) a block shows, by the WaveBlock's own formulas (User.UseTx / Val / Lbl): typed text wins over Prop.Value unless it
    is the remembered ignored text (User.Ign) or just the displayed label; else Prop.Value (+ Prop.Label for data). Computed here, not
    read from the cached User.Val: a generated file that Visio has not recalculated yet still carries the copied cells' stale cache."""
    d = b.data
    pv = d.get("Value") or ""
    flab = (d.get("Label") or "") if pv[:1] == "=" else ""
    tx = (b.text or "").strip() or str(b.user.get("Tx", "") or "").strip()
    ign = str(b.user.get("Ign", "") or "").strip().strip('"')
    if tx and tx != ign and tx != flab:
        if len(tx) == 1 and tx.lower() in "01xzpn|":
            value, label = tx.lower(), ""
        else:
            value, label = "=", tx[1:] if tx.startswith("=") else tx
    else:
        value = pv[:1]
        label = d.get("Label", "") if value == "=" else ""
    return (value if len(value) == 1 else "x"), (label or None)


def _cells(blocks: list) -> list:
    cells, level, level_label = [], None, None
    for b in blocks:
        value, label = block_value(b)
        if value != "=":
            label = None
        cont = value != GAP and value == level and label == level_label
        cells.append(Cell(value, label, b.data.get("Node") or None, cont))
        if value != GAP:
            level, level_label = value, label
    return cells


TOL = 0.05


def _extent(page: Page, d: Shape, lanes: list) -> tuple:
    """(top, bottom) y of a diagram: its lanes' vertical extent, topped by D's own top-left pin."""
    tops = [d.pin[1]] + [ln.pin[1] + ln.size[1] / 2 for ln in lanes]
    bots = [ln.pin[1] - ln.size[1] / 2 for ln in lanes] or [d.pin[1] - d.size[1]]
    return max(tops), min(bots)


def _owner(page: Page, ext: dict, y: float, above: bool):
    """The diagram a title (above=True: the nearest diagram whose top lies below it) or a note (the nearest whose bottom lies above it)
    belongs to: the builder places a title just above its diagram and a note just below its last lane."""
    best, gap = None, None
    for did, (top, bot) in ext.items():
        g = (y - top) if above else (bot - y)
        if g >= -TOL and (gap is None or g < gap):
            best, gap = did, g
    return best


def to_wavedoc(page: Page, diagram: Optional[int] = None) -> WaveDoc:
    """Read one diagram back. A page with several diagrams needs `diagram` (D's shape id); title / note / group colours then come from
    the shapes nearest that diagram. With a single diagram the whole page is read as before (title / note: last one wins)."""
    ds = st.diagrams(page)
    if diagram is not None and not any(d.id == diagram for d in ds):
        raise ValueError(f"shape {diagram} is not a wave diagram (ids: {[d.id for d in ds]})")
    if diagram is None and len(ds) > 1 and _one_import(ds):
        return _merge(page, ds)
    if diagram is None and len(ds) > 1:
        raise ValueError(f"the page has {len(ds)} wave diagrams: name one with --diagram <id> (ids: {[d.id for d in ds]})")
    multi = len(ds) > 1
    pick = [d for d in ds if diagram is None or d.id == diagram]
    lanes_s = [ln for d in pick for ln in st.live_lanes(page, d)]
    ext = {d.id: _extent(page, d, st.live_lanes(page, d)) for d in ds} if multi else {}
    mine = pick[0].id if multi else None
    doc = WaveDoc()
    owner: dict = {}                                   # block id -> (lane index, cell index)
    for li, ls in enumerate(lanes_s):
        d = ls.data
        blocks = st.lane_cells(page, ls)
        lead = d.get("Lead") or None
        lane = Lane(name=ls.text or d.get("Lane", ""),
                    period=_int(d.get("Period"), 1), phase=_int(d.get("Phase"), 0),
                    group=_json_list(d.get("Group")), src=d.get("Src") or None,
                    async_=str(d.get("Async", "")).strip().lower() in ("1", "true"), lead=lead,
                    color=norm_color(d.get("Color")), weight=_weight(d.get("Weight")),
                    alias=str(d.get("Alias", "")).strip().lower() in ("1", "1.0", "true"), role=_lane_role(d.get("Role")))
        lane.cells = _cells(blocks)
        lane.runs = str(d.get("Runs", "")).strip() == "1"   # a run lane: every cell keeps its own duration
        for c, b in zip(lane.cells, blocks):
            dur = _float(b.data.get("Dur"))
            if dur is not None and (lane.runs or dur != lane.period):    # a grid lane: only a clipped cell keeps its own
                c.dur = int(dur) if float(dur).is_integer() else dur
        doc.lanes.append(lane)
        for ci, b in enumerate(blocks):
            owner[b.id] = (li, ci)
        if doc.unit_ns is None and d.get("UnitNs"):
            doc.unit_ns = float(d["UnitNs"])
    for dd in pick:
        if dd.data.get("Vcd") and not doc.vcd:
            doc.vcd = dd.data["Vcd"]
        if doc.window_ns is None and dd.data.get("TStartNs") and dd.data.get("TEndNs"):
            doc.window_ns = (float(dd.data["TStartNs"]), float(dd.data["TEndNs"]))
    glue: dict = {}
    for c in page.connects:
        glue.setdefault(c.connector_id, {})[c.end] = c
    for sid in sorted(page.shapes):
        s = page.shapes[sid]
        g = glue.get(sid, {})
        if s.master == "WaveEdge" and not is_leader(s) and "begin" in g and g["begin"].to_id in owner:
            src = _mark(doc, owner, g["begin"].to_id, s.data.get("N0"), s.data.get("T0")) or _node(doc, owner, g["begin"].to_id)
            dst = ""
            if "end" in g and g["end"].to_id in owner:
                dst = _mark(doc, owner, g["end"].to_id, s.data.get("N1"), s.data.get("T1")) or _node(doc, owner, g["end"].to_id)
            if dst and g["end"].to_id == g["begin"].to_id and not s.data.get("Arrow"):
                dst = ""                    # a single-node note: both ends sit on its node's cell, no arrow
            if src:
                doc.edges.append(Edge(src, dst or "", wave_label(s, page), s.data.get("Arrow", "") if dst else ""))
        elif s.master == "WaveHeader" and s.data.get("Title") and norm_color(s.data.get("Color")):
            if multi and not (ext[mine][1] - TOL <= s.pin[1] <= ext[mine][0] + TOL):
                continue
            doc.group_colors.setdefault(s.data["Title"], norm_color(s.data["Color"]))
        elif s.master == "Text" and s.data.get("Role") == "WaveBlockTitle" and norm_color(s.data.get("Color")):
            doc.group_colors.setdefault(s.data.get("Block") or s.text, norm_color(s.data["Color"]))
        elif s.master == "Text" and s.data.get("Role") == "WaveTitle":
            if not multi or _owner(page, ext, s.pin[1], True) == mine:
                doc.title = s.text
        elif s.master == "Text" and s.data.get("Role") == "WaveNote":
            if not multi or _owner(page, ext, s.pin[1], False) == mine:
                doc.note = s.text
        elif s.master == "WaveSpan" and "begin" in g and "end" in g \
                and g["begin"].to_id in owner and g["end"].to_id in owner:
            (l0, c0), (l1, c1) = owner[g["begin"].to_id], owner[g["end"].to_id]
            lane, last = doc.lanes[l0], doc.lanes[l1]
            # the glued cells' own times (a run lane's cells have their own durations)
            a0, b0 = cell_spans(lane)[c0]
            a1, b1 = cell_spans(last)[c1]
            start, end = _int(a0, a0) if float(a0).is_integer() else a0, _int(b1, b1) if float(b1).is_integer() else b1
            # exact times (Shape Data Start / End, written when an end sits inside a cell) win while they still fall in the glued cells
            t0, t1 = _float(s.data.get("Start")), _float(s.data.get("End"))
            if t0 is not None and (0 if c0 == 0 else a0) - 1e-9 <= t0 < b0:   # the first cell: its lane's lead before it too
                start = _int(t0, start) if float(t0).is_integer() else t0
            if t1 is not None and a1 < t1 <= b1:
                end = _int(t1, end) if float(t1).is_integer() else t1
            lo, hi = min(l0, l1), max(l0, l1)          # the span covers every lane between its two glued ends
            doc.spans.append(Span(span_lane_names(doc, lo, hi), start, end, wave_label(s, page),
                                  s.data.get("Color", "")))
    return doc


def _one_import(ds: list) -> bool:
    """The page's diagrams are the IP blocks of ONE `wave import` (build.page_ops): each D says how many blocks there are."""
    return all(str(d.data.get("BlockOf", "")).strip() == str(len(ds)) for d in ds)


def _merge(page: Page, ds: list) -> WaveDoc:
    """The blocks of one import read back as one waveform (top block first): lanes keep their groups, spans / edges / group colours
    come from each block, title from the top, note from the bottom."""
    out, spans = WaveDoc(), []
    for k, d in enumerate(sorted(ds, key=lambda d: -d.pin[1])):
        part = to_wavedoc(page, d.id)
        base = len(out.lanes)
        out.lanes += part.lanes
        out.edges += part.edges
        for sp in part.spans:
            idx = span_lane_index(part, sp)
            spans.append((sp, base + min(idx), base + max(idx)))
        for kk, v in part.group_colors.items():
            out.group_colors.setdefault(kk, v)
        if out.unit_ns is None:
            out.unit_ns = part.unit_ns
        out.vcd = out.vcd or part.vcd
        out.window_ns = out.window_ns or part.window_ns
        if k == 0:
            out.title = part.title
        out.note = part.note or out.note
    for sp, lo, hi in spans:          # names qualified against the whole page (a lane name may repeat in another block)
        sp.lanes = span_lane_names(out, lo, hi)
        out.spans.append(sp)
    return out


def _float(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _node(doc: WaveDoc, owner: dict, block_id: int) -> str:
    li, ci = owner[block_id]
    return doc.lanes[li].cells[ci].node or ""


def _mark(doc: WaveDoc, owner: dict, block_id: int, node, t) -> str:
    """An arrow end at a `marks` node (Shape Data N0 / N1 + T0 / T1 on the arrow): the node, recorded as a mark of the glued cell's lane."""
    t = _float(t)
    if not node or t is None:
        return ""
    li, _ = owner[block_id]
    doc.lanes[li].marks[node] = int(t) if float(t).is_integer() else t
    return node
