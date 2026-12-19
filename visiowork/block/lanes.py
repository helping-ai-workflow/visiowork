"""`layout: lanes` for a large block diagram (pure; inches). Columns are the hierarchy, rows are the lanes.

Every lane (a global horizontal row: a transmit path, a receive path, a row of services) sits at ONE height across the whole page,
so a data path whose blocks are in one lane row is one straight horizontal line whatever containers it crosses. A container is a
column: it spans the lanes its blocks (and its descendants' blocks) use, its children are laid left to right by `cell[1]` (the
slot: a child container, or the blocks of that slot stacked by lane / row and centred on one vertical axis). A block is as wide as
its text, so no text wraps. Everything lands on a 0.05 in grid (the router's).
"""
from __future__ import annotations

import math

from visiowork import textw

from .layout import LEGEND_H, LEGEND_W, PAGE_M, Layout, _finish
from .spec import BlockSpec

ROW_GAP = 0.5        # between block rows of one lane (a routing channel)
LANE_PAD = 0.3       # above the first / below the last row of a lane (inside the lane's strip)
LANE_GAP = 0.4       # between two lanes (a routing channel), on top of the title / foot stacks
STRIP_T = 0.3        # label room on top of a lane's rows when a strip of that lane has a label
TITLE_H = 0.4        # a container's title strip
FOOT_H = 0.2         # under a container's last lane
PAD_X = 0.3          # container side padding
SLOT_GAP = 0.6       # between two slots of a container
TOP_GAP = 0.5        # between depth-0 containers
MIN_W = 1.0          # narrowest block
TEXT_PAD = 0.3       # a block is its text plus this
FONT_PT, TITLE_PT, LABEL_PT = 8.0, 10.0, 7.0


def up(v: float, step: float = 0.1) -> float:
    return round(math.ceil(v / step - 1e-9) * step, 4)


def block_text(sp: BlockSpec, blk) -> str:
    return "\n".join([*([blk.id] if sp.show_id else []), *blk.name.split("\n"), *([blk.note] if blk.note else [])])


def font_pt(sp: BlockSpec) -> float:
    return float(sp.style.get("font_size") or FONT_PT)


def place_lanes(sp: BlockSpec) -> Layout:
    fs = font_pt(sp)
    title_pt = max(TITLE_PT, fs)
    lane_ix = {ln.id: i for i, ln in enumerate(sp.lanes)}
    kids: dict = {}
    for c in sorted(sp.containers, key=lambda c: c.cell[1]):
        kids.setdefault(c.parent, []).append(c)
    own: dict = {}
    for b in sp.blocks:
        own.setdefault(b.parent, []).append(b)

    # ---- sizes
    nlines = max((len(block_text(sp, b).split("\n")) for b in sp.blocks), default=1)
    row_h = max(0.5, up(nlines * fs * 1.2 / 72 + 0.1))
    bw = {b.id: max(MIN_W, up(textw.text_w(block_text(sp, b), fs) + TEXT_PAD)) for b in sp.blocks}

    # ---- lane span of every container (first .. last lane index it reaches)
    span: dict = {}

    def reach(c):
        ix = [lane_ix[b.lane] for b in own.get(c.id, [])] + [lane_ix[str(k)] for k in c.lanes]
        for ch in kids.get(c.id, []):
            ix += list(reach(ch))
        span[c.id] = (min(ix), max(ix)) if ix else None
        return span[c.id] or ()
    for c in kids.get(None, []):
        reach(c)
    for c in sp.containers:                 # an empty container spans what its parent spans (the whole page at depth 0)
        p = c
        while span.get(p.id) is None:
            par = next((x for x in sp.containers if x.id == p.parent), None)
            if par is None:
                span[c.id] = (0, len(sp.lanes) - 1)
                break
            if span.get(par.id) is not None:
                span[c.id] = span[par.id]
                break
            p = par

    # ---- vertical: title / foot stacks, then the lanes top to bottom
    top_stack, bot_stack = {}, {}

    def stacks(c):
        for ch in kids.get(c.id, []):
            stacks(ch)
        top_stack[c.id] = TITLE_H + max((top_stack[ch.id] for ch in kids.get(c.id, []) if span[ch.id][0] == span[c.id][0]), default=0.0)
        bot_stack[c.id] = FOOT_H + max((bot_stack[ch.id] for ch in kids.get(c.id, []) if span[ch.id][1] == span[c.id][1]), default=0.0)
    for c in kids.get(None, []):
        stacks(c)
    rows = [0] * len(sp.lanes)
    for b in sp.blocks:
        rows[lane_ix[b.lane]] = max(rows[lane_ix[b.lane]], b.cell[0] + b.rowspan)
    labelled = [any(str(c.lanes.get(ln.id) or c.lanes.get(i) or "") for c in sp.containers if ln.id in {str(k) for k in c.lanes})
                for i, ln in enumerate(sp.lanes)]
    lane_top, lane_bot = [], []
    y = PAGE_M + (0.6 if sp.title else 0.0)
    for i in range(len(sp.lanes)):
        y += max((top_stack[c.id] for c in sp.containers if span[c.id][0] == i), default=0.0)
        lane_top.append(round(y, 4))
        n = max(rows[i], 1)
        y += LANE_PAD + (STRIP_T if labelled[i] else 0.0) + n * row_h + (n - 1) * ROW_GAP + LANE_PAD
        lane_bot.append(round(y, 4))
        y += max((bot_stack[c.id] for c in sp.containers if span[c.id][1] == i), default=0.0) + LANE_GAP
    bottom = y - LANE_GAP

    # ---- horizontal: widths bottom-up, positions top-down
    width, slots = {}, {}

    def gap_after(c, a, b) -> float:
        """Room between slots a and b of container c: the widest label of an edge that runs straight between two of their blocks."""
        need = SLOT_GAP
        ba = {x.id: x for x in own.get(c.id, []) if x.cell[1] == a}
        bb = {x.id: x for x in own.get(c.id, []) if x.cell[1] == b}
        for e in sp.edges:
            for s, d in ((e.src, e.dst), (e.dst, e.src)):
                if s in ba and d in bb and ba[s].lane == bb[d].lane and ba[s].cell[0] == bb[d].cell[0]:
                    need = max(need, up(textw.text_w(e.label, float(sp.style.get("label_size") or LABEL_PT)) + 0.35))
        return need

    def measure(c) -> float:
        sl = {}
        for ch in kids.get(c.id, []):
            sl[ch.cell[1]] = ("c", ch, measure(ch))
        for b in own.get(c.id, []):
            k = b.cell[1]
            sl[k] = ("b", None, max(sl[k][2] if k in sl else 0.0, bw[b.id]))
        order = sorted(sl)
        gaps = [gap_after(c, a, b) for a, b in zip(order, order[1:])]
        slots[c.id] = (order, sl, gaps)
        inner = sum(sl[k][2] for k in order) + sum(gaps)
        texts = [c.name] + [str(v) for v in c.lanes.values()]
        need = max(textw.text_w(t, title_pt) for t in texts) + 0.3
        width[c.id] = up(max(inner + 2 * PAD_X, need, 1.6))
        return width[c.id]

    top: dict = {}
    strips = []

    def put(c, x0: float) -> None:
        s, e = span[c.id]
        ty = lane_top[s] - top_stack[c.id]
        top[c.id] = (round(x0, 4), round(ty, 4), width[c.id], round(lane_bot[e] + bot_stack[c.id] - ty, 4))
        for k, label in c.lanes.items():
            i = lane_ix[str(k)]
            sid = f"{c.id}.{k}"
            top[sid] = (round(x0 + 0.1, 4), lane_top[i], round(width[c.id] - 0.2, 4), round(lane_bot[i] - lane_top[i], 4))
            strips.append((sid, c.id, str(k), str(label or "")))
        order, sl, gaps = slots[c.id]
        x = x0 + PAD_X
        for n, k in enumerate(order):
            kind, ch, w = sl[k]
            if kind == "c":
                put(ch, x)
            for b in own.get(c.id, []):
                if b.cell[1] != k:
                    continue
                i = lane_ix[b.lane]
                by = lane_top[i] + LANE_PAD + (STRIP_T if labelled[i] else 0.0) + b.cell[0] * (row_h + ROW_GAP)
                h = b.rowspan * row_h + (b.rowspan - 1) * ROW_GAP
                top[b.id] = (round(x + (w - bw[b.id]) / 2, 4), round(by, 4), bw[b.id], round(h, 4))
            x += w + (gaps[n] if n < len(gaps) else 0.0)

    x = PAGE_M
    for c in kids.get(None, []):
        measure(c)
        put(c, x)
        x += width[c.id] + TOP_GAP
    W = up(max(x - TOP_GAP + PAGE_M, LEGEND_W + 2 * PAGE_M))
    n_legend = max(len({b.cls for b in sp.blocks if b.cls} | {c.cls for c in sp.containers if c.cls}), 6)
    lh = up(0.45 + n_legend * 0.17)
    H = up(bottom + 0.3 + lh + PAGE_M)
    lay = _finish(top, W, H)
    lay.legend_rect = (round(W - PAGE_M - LEGEND_W, 4), PAGE_M, LEGEND_W, lh)
    lay.strips = strips
    lay.row_h = row_h
    return lay
