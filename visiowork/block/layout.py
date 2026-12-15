"""Grid layout for block diagrams (pure; inches, page y up). R10-R12, R14, R15."""
from __future__ import annotations

from dataclasses import dataclass, field

from .spec import BlockSpec, SpecError, validate

BLOCK_W, BLOCK_H = 2.1, 1.25
OUT_W, OUT_H = 2.2, 0.7
GRAND_W, GRAND_H = 1.4, 0.6
GAP = 0.6            # between sub-blocks (small) / child boxes
GGAP = 0.3           # between grandchildren
MARGIN = 0.4         # inside a frame / container
TITLE = 0.4          # header strip of frame / container
PAGE_M = 0.5
BAND_LABEL_W = 1.0
BAND_PAD = 0.3
OUT_GAP = 0.8        # frame <-> outside column
LEGEND_W, LEGEND_H = 2.6, 1.4


@dataclass
class Layout:
    rect: dict = field(default_factory=dict)     # id -> (x, y, w, h)
    page: tuple = (0.0, 0.0)
    legend_rect: tuple = (0.0, 0.0, LEGEND_W, LEGEND_H)
    pitch: dict = field(default_factory=dict)    # container id -> (column pitch, row pitch) incl. gap (uniform per container)


def place(sp: BlockSpec) -> Layout:
    validate(sp)
    return _small(sp) if sp.kind == "small" else _large(sp)


def _small(sp: BlockSpec) -> Layout:
    top = {}  # id -> (x, ty, w, h) with ty measured downward from page top
    rows = [b.cell[0] for b in sp.blocks] or [1]
    cols = [b.cell[1] for b in sp.blocks] or [0]
    main = 1 if 1 in rows else min(rows)
    r0, r1, ncols = min(rows + [main]), max(rows + [main]), max(cols) + 1
    ups = [o for o in sp.outside if o.side == "upstream"]
    downs = [o for o in sp.outside if o.side == "downstream"]
    tl = [o for o in sp.outside if o.side == "topleft"]
    svc = [o for o in sp.outside if o.side == "service"]
    fw = 2 * MARGIN + ncols * BLOCK_W + (ncols - 1) * GAP
    fh = TITLE + 2 * MARGIN + (r1 - r0 + 1) * BLOCK_H + (r1 - r0) * GAP
    left_w = OUT_W + OUT_GAP if (ups or tl) else 0.0
    fx = PAGE_M + left_w
    fy = PAGE_M
    # top-left services sit above the upstream stack, outside the frame, to the left
    main_cy = fy + TITLE + MARGIN + (main - r0) * (BLOCK_H + GAP) + BLOCK_H / 2
    for i, o in enumerate(ups):
        top[o.id] = (PAGE_M, main_cy - OUT_H / 2 + i * (OUT_H + 0.3), OUT_W, OUT_H)
    for i, o in enumerate(tl):
        top[o.id] = (PAGE_M, main_cy - OUT_H / 2 - (i + 1) * (OUT_H + 0.3), OUT_W, OUT_H)
    rx = fx + fw + OUT_GAP
    for i, o in enumerate(downs):
        top[o.id] = (rx, main_cy - OUT_H / 2 + i * (OUT_H + 0.3), OUT_W, OUT_H)
    start = main_cy - OUT_H / 2 + max(len(downs), 1) * (OUT_H + 0.3)
    for i, o in enumerate(svc):
        top[o.id] = (rx, start + i * (OUT_H + 0.3), OUT_W, OUT_H)
    for b in sp.blocks:
        r, c = b.cell
        top[b.id] = (fx + MARGIN + c * (BLOCK_W + GAP),
                     fy + TITLE + MARGIN + (r - r0) * (BLOCK_H + GAP), BLOCK_W, BLOCK_H)
    top[sp.frame["id"]] = (fx, fy, fw, fh)
    # shift down if top-left stack rose above the page margin
    miny = min(v[1] for v in top.values())
    shift = PAGE_M - miny
    top = {k: (x, y + shift, w, h) for k, (x, y, w, h) in top.items()}
    right = rx + (OUT_W if (downs or svc) else 0)
    W = max(right, fx + fw) + PAGE_M
    bottom = max(y + h for _, y, _, h in top.values())
    H = bottom + PAGE_M + LEGEND_H + 0.3
    return _finish(top, W, H)


def _finish(top, W, H, legend=None) -> Layout:
    lay = Layout(page=(round(W, 4), round(H, 4)))
    for k, (x, ty, w, h) in top.items():
        lay.rect[k] = (round(x, 4), round(H - ty - h, 4), w, h)
    lay.legend_rect = (round(W - PAGE_M - LEGEND_W, 4), PAGE_M, LEGEND_W, LEGEND_H)
    return lay


def _large(sp: BlockSpec) -> Layout:
    cmap = {c.id: c for c in sp.containers}
    kids = {}  # parent id -> list of (kind, id, cell)
    for c in sp.containers:
        if c.parent:
            kids.setdefault(c.parent, []).append(("container", c.id, c.cell))
    for b in sp.blocks:
        kids.setdefault(b.parent, []).append(("block", b.id, b.cell))
    sizes = {}

    def size(cid):
        if cid in sizes:
            return sizes[cid]
        depth = 0 if cmap[cid].parent is None else 1
        gap = GAP if depth == 0 else GGAP
        items = []
        for kind, i, cell in kids.get(cid, []):
            if kind == "block":
                w, h = (BLOCK_W, BLOCK_H) if depth == 0 else (GRAND_W, GRAND_H)
            else:
                w, h = size(i)[:2]
            items.append((cell, i, w, h))
        nr = max([c[0] for c, *_ in items] + [-1]) + 1
        nc = max([c[1] for c, *_ in items] + [-1]) + 1
        # one uniform pitch per container (what BkGrid stores): every column as wide as the widest child, every row as tall as the tallest
        cw = [max([w for _, _, w, _h in items] + [0])] * nc
        rh = [max([h for _, _, _w, h in items] + [0])] * nr
        w = 2 * MARGIN + sum(cw) + gap * max(nc - 1, 0)
        h = TITLE + 2 * MARGIN + sum(rh) + gap * max(nr - 1, 0)
        sizes[cid] = (max(w, BLOCK_W + 2 * MARGIN), h, cw, rh, items, gap)
        return sizes[cid]

    top = {}

    def put(cid, x, y):
        w, h, cw, rh, items, gap = size(cid)
        top[cid] = (x, y, w, h)
        for (r, c), i, iw, ih in items:
            ix = x + MARGIN + sum(cw[:c]) + gap * c
            iy = y + TITLE + MARGIN + sum(rh[:r]) + gap * r
            if i in cmap:
                put(i, ix, iy)
            else:
                top[i] = (ix, iy, iw, ih)

    tops = [c for c in sp.containers if c.parent is None]
    bands = sp.bands or None
    groups = [(b.id, [c for c in tops if c.band == b.id]) for b in sp.bands] if bands else [(None, tops)]
    y = PAGE_M
    W = 0.0
    lx = PAGE_M + (BAND_LABEL_W if bands else 0)
    for bid, cs in groups:
        cs = sorted(cs, key=lambda c: c.cell)
        rows = {}
        for c in cs:
            rows.setdefault(c.cell[0], []).append(c)
        ry = y + BAND_PAD
        for rk in sorted(rows):
            x = lx + BAND_PAD
            for c in rows[rk]:
                put(c.id, x, ry)
                x += size(c.id)[0] + GAP
            W = max(W, x - GAP + BAND_PAD)
            ry += max(size(c.id)[1] for c in rows[rk]) + GAP
        bh = (ry - GAP - y if rows else BLOCK_H + BAND_PAD) + BAND_PAD
        if bid:
            top[bid] = (PAGE_M, y, 0.0, bh)   # width fixed below
        y += bh + (0.2 if bid else 0)
    for bid, _ in groups:
        if bid:
            _, by, _, bh = top[bid]
            top[bid] = (PAGE_M, by, W - PAGE_M, bh)
    W += PAGE_M
    H = y + PAGE_M + LEGEND_H + 0.3
    lay = _finish(top, max(W, LEGEND_W + 2 * PAGE_M), H)
    for c in sp.containers:
        _, _, cw, rh, _, gap = size(c.id)
        lay.pitch[c.id] = ((cw[0] if cw else BLOCK_W) + gap, (rh[0] if rh else BLOCK_H) + gap)
    return lay
