"""`layout: flow` for a small block diagram (pure; inches): the picture follows the wiring, not a hand-filled grid.

What a reader needs from one module's inside, and what this layout does about it:
* the data path reads left to right on one line  -> columns are the longest-path layers of the data edges; the longest data chain
  is the main row;
* a block sits next to what it talks to             -> a block off the data path takes the column of its neighbours (their mean);
  a parallel data branch sits right under the main row, control above it, the safety collector on a row of its own at the bottom
  (many blocks report to it, so every report is a short drop);
* a neighbour stands at the height of its peer       -> an outside box is placed level with the blocks it is wired to (inputs on the
  left, outputs on the right), so its wire is one straight piece; boxes wired to the frame only fill the remaining room;
* no text wraps                                       -> a column is as wide as its widest text, a gap as wide as the labels it carries.
The wires are then routed (`routes: fixed`; `router`: ports.py gives every end its own port, route.py searches the way).
Everything lands on a 0.1 in grid.
"""
from __future__ import annotations

from visiowork import textw

from . import extra as X
from .lanes import block_text, font_pt, up
from .layout import LEGEND_H, LEGEND_W, MARGIN, PAGE_M, TITLE, Layout, _finish
from .spec import BlockSpec, SpecError

ROW_GAP = 0.6
COL_GAP = 0.8
OUT_PITCH = 0.3          # between two outside boxes of one side
OUT_GAP = 1.0            # outside column <-> frame
MIN_W, MIN_OUT_W = 1.4, 1.4
LABEL_PT = 7.0


def _label_pt(sp: BlockSpec) -> float:
    return float(sp.style.get("label_size") or LABEL_PT)


def auto_cells(sp: BlockSpec) -> dict:
    """block id -> (row, col), from the edges (see the module docstring). Rows are consecutive from 0 (top)."""
    ids = [b.id for b in sp.blocks]
    role = {b.id: b.role for b in sp.blocks}
    data = [(e.src, e.dst) for e in sp.edges if e.flow == "data" and e.src in role and e.dst in role and e.src != e.dst]
    anyb = [(e.src, e.dst) for e in sp.edges if e.src in role and e.dst in role and e.src != e.dst]
    # ---- drop the data edges that close a cycle (depth-first from the declaration order)
    succ: dict = {i: [] for i in ids}
    for s, d in data:
        if d not in succ[s]:
            succ[s].append(d)
    state, dag = {}, []

    def visit(n):
        state[n] = 1
        for m in succ[n]:
            if state.get(m) == 1:
                continue                      # a back edge: left out of the layering
            dag.append((n, m))
            if m not in state:
                visit(m)
        state[n] = 2
    for i in ids:
        if i not in state:
            visit(i)
    preds: dict = {i: [] for i in ids}
    nexts: dict = {i: [] for i in ids}
    for s, d in dag:
        preds[d].append(s)
        nexts[s].append(d)
    on_data = {x for e in dag for x in e}
    # ---- columns: longest path from a source, along the data edges
    col: dict = {}

    def depth(n):
        if n not in col:
            col[n] = 1 + max((depth(p) for p in preds[n]), default=-1)
        return col[n]
    for i in ids:
        if i in on_data:
            depth(i)
    # ---- the main row: the longest data chain (first declared wins a tie)
    best: dict = {}

    def chain(n):
        if n not in best:
            tails = [chain(m) for m in nexts[n]]
            best[n] = [n] + (max(tails, key=len) if tails else [])
        return best[n]
    main = max((chain(i) for i in ids if i in on_data and not preds[i]), key=len, default=[])
    for k, n in enumerate(main):               # a main-row block is never left of its predecessor on the row
        col[n] = max(col[n], (col[main[k - 1]] + 1) if k else 0)
    # ---- a block off the data path: the column of its neighbours
    nb: dict = {i: [] for i in ids}
    for s, d in anyb:
        nb[s].append(d)
        nb[d].append(s)
    rest = [i for i in ids if i not in col]
    for _ in range(len(rest) + 1):
        for i in rest:
            known = [col[n] for n in nb[i] if n in col]
            if known and i not in col:
                col[i] = int(round(sum(known) / len(known)))
    for i in rest:
        col.setdefault(i, 0)
    # ---- rows: control above the main row, a parallel data branch under it, the collectors at the bottom
    taken: dict = {}
    cell: dict = {}

    def put(i, r, c):
        step, k = (1 if r >= 0 else -1), 0
        while (r, c) in taken:                 # the spot is taken: the next row away from the main row
            r += step
            k += 1
        taken[(r, c)] = i
        cell[i] = (r, c)
    for n in main:
        put(n, 0, col[n])
    for i in ids:
        if i in cell or role[i] == "safety":
            continue
        put(i, 1 if i in on_data else -1, col[i])
    floor = max((r for r, _ in taken), default=0) + 1
    for i in ids:
        if i not in cell:
            c = col[i]
            while (floor, c) in taken:         # two collectors: side by side on the bottom row
                c += 1
            taken[(floor, c)] = i
            cell[i] = (floor, c)
    top = min(r for r, _ in cell.values())
    return {i: (r - top, c) for i, (r, c) in cell.items()}


def place_flow(sp: BlockSpec) -> Layout:
    fs, lp = font_pt(sp), _label_pt(sp)
    cells = auto_cells(sp)
    blocks = {b.id: b for b in sp.blocks}
    fid = sp.frame["id"]
    out_text = (lambda o: f"{o.id}\n{o.name}") if sp.show_id is True else (lambda o: o.name)
    nrows = max((r for r, _ in cells.values()), default=0) + 1
    ncols = max((c for _, c in cells.values()), default=0) + 1
    # ---- sizes
    nlines = max((len(block_text(sp, b).split("\n")) for b in sp.blocks), default=1)
    row_h = max(0.7, up(nlines * fs * 1.2 / 72 + 0.2))
    bw = {b.id: max(MIN_W, up(textw.text_w(block_text(sp, b), fs) + 0.3)) for b in sp.blocks}
    rm = X.rooms(sp)                        # ports: (at id, side) -> room outside that side

    def room(i, side) -> float:
        return rm.get((i, side), 0.0)
    for bid, (nw, nh) in X.need(sp).items():        # a side long enough for its ports
        bw[bid] = max(bw[bid], up(nw))
        row_h = max(row_h, up(nh))
    col_w = [max([bw[i] for i, (_, c) in cells.items() if c == k], default=MIN_W) for k in range(ncols)]
    gaps = [COL_GAP] * max(ncols - 1, 0)

    def col_room(k: int, side: str) -> float:
        return max([room(i, side) for i, (_, c) in cells.items() if c == k], default=0.0)
    above = [max([room(i, "top") for i, (r, _) in cells.items() if r == k], default=0.0) for k in range(nrows)]
    below = [max([room(i, "bottom") for i, (r, _) in cells.items() if r == k], default=0.0) for k in range(nrows)]

    def lack(v: float, have: float) -> float:
        """A port reuses the room that is there (the frame's margin, the row gap): the rows move by what is missing."""
        return round(max(0.0, v - have), 4) if v else 0.0

    def before(r: int) -> float:
        return lack(above[0], MARGIN) + sum(lack(below[q] + above[q + 1], ROW_GAP) for q in range(r))
    cuts: dict = {}                         # column k -> [boundary] in the gap after it
    for x in sp.boundaries:
        if x.after is not None:
            k = x.after
            if k + 1 >= ncols:
                raise SpecError(f"boundary {x.id}: no column after {k}")
        else:
            k, k2 = sorted(cells[i][1] for i in x.between)
            if k2 != k + 1:
                raise SpecError(f"boundary {x.id}: {x.between[0]} and {x.between[1]} are not in neighbouring columns")
        cuts.setdefault(k, []).append(x)
    lgap = rgap = OUT_GAP
    left = [o for o in sp.outside if o.side in ("upstream", "topleft")]
    right = [o for o in sp.outside if o.side in ("downstream", "service")]
    lids, rids = {o.id for o in left}, {o.id for o in right}
    for e in sp.edges:
        need = up(textw.text_w(e.label, lp) + 0.5)
        ends = {e.src, e.dst}
        if ends & lids:
            lgap = max(lgap, need)
        elif ends & rids:
            rgap = max(rgap, need)
        elif e.src in cells and e.dst in cells:
            (ra, ca), (rb, cb) = cells[e.src], cells[e.dst]
            if ra == rb and abs(ca - cb) == 1:                 # a label on a straight hop between two neighbours
                gaps[min(ca, cb)] = max(gaps[min(ca, cb)], need)
    for k in range(len(gaps)):
        ports = col_room(k, "right") + col_room(k + 1, "left")
        cut = max((X.boundary_gap(sp, x) for x in cuts.get(k, [])), default=0.0)
        if ports or cut:
            gaps[k] = max(gaps[k], up(ports + (cut or 0.3)))
    pad_l, pad_r = (col_room(0, "left"), col_room(ncols - 1, "right")) if sp.ports else (0.0, 0.0)
    if room(fid, "left"):
        lgap = max(lgap, up(room(fid, "left") + 0.3))
    if room(fid, "right"):
        rgap = max(rgap, up(room(fid, "right") + 0.3))
    ow = max([MIN_OUT_W] + [up(textw.text_w(out_text(o), fs) + 0.3) for o in sp.outside])
    oh = max(0.7, up(max((len(out_text(o).split("\n")) for o in sp.outside), default=1) * fs * 1.2 / 72 + 0.2))
    # ---- the frame and its blocks (ty: down from the page top)
    fx = PAGE_M + ((ow + lgap) if left else room(fid, "left"))
    fy = PAGE_M + (0.6 if sp.title else 0.0) + room(fid, "top")
    fw = up(max(2 * MARGIN + sum(col_w) + sum(gaps) + pad_l + pad_r, textw.text_w(sp.frame["name"], 10) + 0.4))
    fh = TITLE + 2 * MARGIN + nrows * row_h + (nrows - 1) * ROW_GAP + before(nrows - 1) + lack(below[nrows - 1], MARGIN)
    xs = []
    x = fx + MARGIN + pad_l
    for k in range(ncols):
        xs.append(x)
        x += col_w[k] + (gaps[k] if k < len(gaps) else 0.0)
    top: dict = {fid: (round(fx, 4), round(fy, 4), fw, round(fh, 4))}
    for i, (r, c) in cells.items():
        top[i] = (round(xs[c] + (col_w[c] - bw[i]) / 2, 4), round(fy + TITLE + MARGIN + r * (row_h + ROW_GAP) + before(r), 4), bw[i], row_h)
    for k, bxs in cuts.items():
        ra, rb = col_room(k, "right"), col_room(k + 1, "left")
        lx = round(round((xs[k] + col_w[k] + ra + (gaps[k] - ra - rb) / 2) / 0.05) * 0.05, 4)
        for bx in bxs:
            top[bx.id] = (lx, round(fy + TITLE, 4), 0.0, round(fh - TITLE - 0.1, 4))
    # ---- outside boxes: level with their peers
    peers: dict = {o.id: [] for o in sp.outside}
    for e in sp.edges:
        for a, z in ((e.src, e.dst), (e.dst, e.src)):
            if a in peers and z in cells:
                peers[a].append(top[z][1] + row_h / 2)

    def stack(boxes, x0) -> float:
        want = []
        free = fy + TITLE                          # boxes wired to the frame only: from the frame's top down
        for o in boxes:
            if peers[o.id]:
                want.append((sum(peers[o.id]) / len(peers[o.id]) - oh / 2, 0, o))
        used = sorted(w for w, _, _ in want)
        for o in boxes:
            if not peers[o.id]:
                while any(abs(free - u) < oh + OUT_PITCH for u in used):
                    free += 0.1
                want.append((free, 1, o))
                used.append(free)
                free += oh + OUT_PITCH
        y, low = None, fy
        for w, _, o in sorted(want, key=lambda t: (t[0], t[1])):
            y = up(w) if y is None else max(up(w), y + oh + OUT_PITCH)
            top[o.id] = (round(x0, 4), round(y, 4), ow, oh)
            low = max(low, y + oh)
        return low
    low = max(fy + fh + room(fid, "bottom"), stack(left, PAGE_M), stack(right, fx + fw + rgap))
    shift = max(0.0, PAGE_M - min(v[1] for v in top.values()))
    top = {k: (x, round(y + shift, 4), w, h) for k, (x, y, w, h) in top.items()}
    W = up(max(fx + fw + ((rgap + ow) if right else room(fid, "right")) + PAGE_M, LEGEND_W + 2 * PAGE_M))
    H = up(low + shift + 0.3 + LEGEND_H + PAGE_M)
    lay = _finish(top, W, H)
    lay.cells = cells
    lay.row_h = row_h
    lay.bounds = {x.id: [round(lay.rect[x.id][1] + lay.rect[x.id][3], 4)] for x in sp.boundaries}
    return lay


def frame_route(frame: tuple, box: tuple, to_frame: bool) -> list:
    """Page points of an edge between an outside box and the frame's own edge: one horizontal piece at the box's height when the frame
    reaches that height, else a Z through the gap. `to_frame`: the edge runs box -> frame."""
    fx, fy, fw, fh = frame
    x, y, w, h = box
    cy = round(y + h / 2, 4)
    is_left = x + w / 2 < fx
    bx = (x + w) if is_left else x
    ex = fx if is_left else fx + fw
    ty = min(max(cy, fy + 0.2), fy + fh - 0.2)
    ty = round(round(ty / 0.05) * 0.05, 4)
    if abs(ty - cy) < 1e-6:
        pts = [(bx, cy), (ex, cy)]
    else:
        mx = round(round((bx + ex) / 2 / 0.05) * 0.05, 4)
        pts = [(bx, cy), (mx, cy), (mx, ty), (ex, ty)]
    return pts if to_frame else pts[::-1]
