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

from . import extra as X
from .layout import LEGEND_H, LEGEND_W, PAGE_M, Layout, _finish
from .spec import BlockSpec, SpecError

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


def outside_text(sp: BlockSpec, ob) -> str:
    """An outside box shows its id line only with `show_id: true`: its id is a handle, its name is what the reader knows it by."""
    return f"{ob.id}\n{ob.name}" if sp.show_id is True else ob.name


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
    rm = X.rooms(sp)                        # ports: (at id, side) -> room outside that side

    def room(i, side) -> float:
        return rm.get((i, side), 0.0)
    for bid, (nw, nh) in X.need(sp).items():        # a side long enough for its ports
        bw[bid] = max(bw[bid], up(nw))
        row_h = max(row_h, up(nh))
    above, below = {}, {}                   # (lane index, row) -> room for the ports on top of / under the blocks of that row
    for b in sp.blocks:
        if room(b.id, "top") or room(b.id, "bottom"):
            ka, kb = (lane_ix[b.lane], b.cell[0]), (lane_ix[b.lane], b.cell[0] + b.rowspan - 1)
            above[ka] = max(above.get(ka, 0.0), room(b.id, "top"))
            below[kb] = max(below.get(kb, 0.0), room(b.id, "bottom"))

    # a port reuses the room that is there: the lane pad above the first / under the last row (never a strip label's band), the
    # gap between two rows; the lane grows by what is missing
    def lack(v: float, have: float) -> float:
        return round(max(0.0, v - have), 4) if v else 0.0

    def before(i: int, r: int) -> float:
        """What the rows of lane i down to row r are pushed down by, for the ports on top of / under their blocks."""
        return lack(above.get((i, 0), 0.0), LANE_PAD) + sum(lack(below.get((i, q), 0.0) + above.get((i, q + 1), 0.0), ROW_GAP) for q in range(r))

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
        top_stack[c.id] = (0.0 if c.frameless else TITLE_H) + max((top_stack[ch.id] + room(ch.id, "top") for ch in kids.get(c.id, []) if span[ch.id][0] == span[c.id][0]), default=0.0)
        bot_stack[c.id] = FOOT_H + max((bot_stack[ch.id] + room(ch.id, "bottom") for ch in kids.get(c.id, []) if span[ch.id][1] == span[c.id][1]), default=0.0)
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
        y += max((top_stack[c.id] + room(c.id, "top") for c in sp.containers if span[c.id][0] == i), default=0.0)
        lane_top.append(round(y, 4))
        n = max(rows[i], 1)
        y += LANE_PAD + (STRIP_T if labelled[i] else 0.0) + n * row_h + (n - 1) * ROW_GAP + LANE_PAD
        y += before(i, n - 1) + lack(below.get((i, n - 1), 0.0), LANE_PAD)
        lane_bot.append(round(y, 4))
        y += max((bot_stack[c.id] + room(c.id, "bottom") for c in sp.containers if span[c.id][1] == i), default=0.0) + LANE_GAP
    bottom = y - LANE_GAP

    # ---- horizontal: widths bottom-up, positions top-down
    width, slots, pads = {}, {}, {}
    cmap = {c.id: c for c in sp.containers}
    blk = {b.id: b for b in sp.blocks}

    def slot_room(cid, k: int, side: str) -> float:
        """Port room on one side of slot k of container cid (None: the page): its blocks' and its child containers' ports."""
        return max([room(b.id, side) for b in own.get(cid, []) if b.cell[1] == k]
                   + [room(ch.id, side) for ch in kids.get(cid, []) if ch.cell[1] == k], default=0.0)

    def slot_of(cid: str, bid: str) -> int:
        """The slot of container cid that block bid stands in (its own, or the one of the child container that holds it)."""
        if blk[bid].parent == cid:
            return blk[bid].cell[1]
        c = cmap[blk[bid].parent]
        while c.parent != cid:
            c = cmap[c.parent]
        return c.cell[1]
    cuts: dict = {}                         # container id -> {(slot a, slot b): [boundary]}

    def cut_slots(x, order: list) -> tuple:
        if x.after is not None:
            if x.after not in order or order.index(x.after) + 1 >= len(order):
                raise SpecError(f"boundary {x.id}: no slot after {x.after} in {x.host}")
            return x.after, order[order.index(x.after) + 1]
        a, b = sorted(slot_of(x.host, i) for i in x.between)
        if a == b or order.index(b) != order.index(a) + 1:
            raise SpecError(f"boundary {x.id}: {x.between[0]} and {x.between[1]} are not in neighbouring slots of {x.host}")
        return a, b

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

    def slot_map(cid) -> tuple:
        """Slots of container `cid` (None: the page): {col: [child containers]}, in order. Occupants of one slot (child containers and
        the container's own blocks) must use different lanes: they sit above one another on one vertical axis."""
        sl: dict = {}
        for ch in kids.get(cid, []):
            sl.setdefault(ch.cell[1], []).append(ch)
        for b in own.get(cid, []):
            sl.setdefault(b.cell[1], [])
        for k, cs in sl.items():
            used = []
            for ch in cs:
                used.append((span[ch.id][0], span[ch.id][1], f"container {ch.id}"))
            for b in own.get(cid, []):
                if b.cell[1] == k:
                    used.append((lane_ix[b.lane], lane_ix[b.lane], None))
            for i, (a0, a1, an) in enumerate(used):
                for b0, b1, bn in used[i + 1:]:
                    if a0 <= b1 and b0 <= a1 and (an or bn):
                        raise SpecError(f"{an or bn} shares column {k} of {cid or 'the page'} with "
                                        f"{bn if an and bn else 'a block'} in the same lane")
        return sorted(sl), sl

    def measure(c) -> float:
        order, sl = slot_map(c.id)
        sw = {}
        for k in order:
            w = max((measure(ch) for ch in sl[k]), default=0.0)
            sw[k] = max([w] + [bw[b.id] for b in own.get(c.id, []) if b.cell[1] == k])
        gaps = [gap_after(c, a, b) for a, b in zip(order, order[1:])]
        for x in sp.boundaries:
            if x.host == c.id:
                cuts.setdefault(c.id, {}).setdefault(cut_slots(x, order), []).append(x)
        for n, (a, b) in enumerate(zip(order, order[1:])):
            ports = slot_room(c.id, a, "right") + slot_room(c.id, b, "left")
            cut = max((X.boundary_gap(sp, x) for x in cuts.get(c.id, {}).get((a, b), [])), default=0.0)
            if ports or cut:
                gaps[n] = max(gaps[n], up(ports + (cut or 0.3)))
        pads[c.id] = (slot_room(c.id, order[0], "left"), slot_room(c.id, order[-1], "right")) if order else (0.0, 0.0)
        slots[c.id] = (order, sl, sw, gaps)
        inner = sum(sw.values()) + sum(gaps) + sum(pads[c.id])
        texts = [c.name] + [str(v) for v in c.lanes.values()]
        need = max(textw.text_w(t, title_pt) for t in texts) + 0.3
        width[c.id] = up(max(inner + 2 * PAD_X, need, 1.6))
        return width[c.id]

    top: dict = {}
    strips = []
    cut_tops: dict = {}

    def put(c, x0: float, w_all=None) -> None:
        """Place container c at x0; `w_all`: the slot's width when it is wider than c (c stretches to it, its slots spread out)."""
        s, e = span[c.id]
        ty = lane_top[s] - top_stack[c.id]
        order, sl, sw, gaps = slots[c.id]
        extra = 0.0
        if w_all is not None and w_all > width[c.id]:
            extra = (w_all - width[c.id]) / (len(order) + 1) if order else 0.0
            extra = math.floor(extra / 0.05 + 1e-9) * 0.05
            width[c.id] = w_all
        top[c.id] = (round(x0, 4), round(ty, 4), width[c.id], round(lane_bot[e] + bot_stack[c.id] - ty, 4))
        for k, label in c.lanes.items():
            i = lane_ix[str(k)]
            sid = f"{c.id}.{k}"
            top[sid] = (round(x0 + 0.1, 4), lane_top[i], round(width[c.id] - 0.2, 4), round(lane_bot[i] - lane_top[i], 4))
            strips.append((sid, c.id, str(k), str(label or "")))
        x = x0 + PAD_X + extra + pads[c.id][0]
        for n, k in enumerate(order):
            w = sw[k]
            for ch in sl[k]:
                put(ch, x, w)
            for b in own.get(c.id, []):
                if b.cell[1] != k:
                    continue
                i = lane_ix[b.lane]
                by = lane_top[i] + LANE_PAD + (STRIP_T if labelled[i] else 0.0) + b.cell[0] * (row_h + ROW_GAP) + before(i, b.cell[0])
                h = b.rowspan * row_h + (b.rowspan - 1) * ROW_GAP + before(i, b.cell[0] + b.rowspan - 1) - before(i, b.cell[0])
                top[b.id] = (round(x + (w - bw[b.id]) / 2, 4), round(by, 4), bw[b.id], round(h, 4))
            if n < len(gaps):
                for bx in cuts.get(c.id, {}).get((k, order[n + 1]), []):
                    ra, rb = slot_room(c.id, k, "right"), slot_room(c.id, order[n + 1], "left")
                    lx = round(round((x + w + ra + (gaps[n] + extra - ra - rb) / 2) / 0.05) * 0.05, 4)
                    ix = [lane_ix[ln] for ln in bx.lanes] or list(range(s, e + 1))
                    if min(ix) < s or max(ix) > e:
                        raise SpecError(f"boundary {bx.id}: its lanes are not all lanes of {c.id}")
                    top[bx.id] = (lx, lane_top[min(ix)], 0.0, round(lane_bot[max(ix)] - lane_top[min(ix)], 4))
                    cut_tops[bx.id] = [lane_top[i] for i in sorted(ix)]
            x += w + (gaps[n] if n < len(gaps) else 0.0) + extra

    order0, sl0 = slot_map(None)
    x = PAGE_M + (slot_room(None, order0[0], "left") if order0 else 0.0)
    gap = TOP_GAP
    for n, k in enumerate(order0):
        w = max(measure(ch) for ch in sl0[k])
        for ch in sl0[k]:
            put(ch, x, w)
        ports = slot_room(None, k, "right") + (slot_room(None, order0[n + 1], "left") if n + 1 < len(order0) else 0.0)
        gap = max(TOP_GAP, up(ports + 0.3)) if ports and n + 1 < len(order0) else TOP_GAP
        x += w + gap
    W = up(max(x - gap + PAGE_M + (slot_room(None, order0[-1], "right") if order0 else 0.0), LEGEND_W + 2 * PAGE_M))
    n_legend = max(len({b.cls for b in sp.blocks if b.cls} | {c.cls for c in sp.containers if c.cls}), 6)
    lh = up(0.45 + n_legend * 0.17)
    H = up(bottom + 0.3 + lh + PAGE_M)
    lay = _finish(top, W, H)
    lay.legend_rect = (round(W - PAGE_M - LEGEND_W, 4), PAGE_M, LEGEND_W, lh)
    lay.strips = strips
    lay.row_h = row_h
    lay.bounds = {k: [round(lay.page[1] - v, 4) for v in tops] for k, tops in cut_tops.items()}
    return lay
