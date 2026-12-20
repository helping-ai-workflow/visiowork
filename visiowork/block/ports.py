"""Ports for the stored routes of a block diagram: every edge end gets its OWN point on its block, before any edge is routed.

The maze router (`route.py`) on its own lets each edge take any free spot of a side, one edge at a time: several edges bunch on one
spot. Here the ends are planned first, side by side:
* the side: two boxes in one column (their x ranges overlap) are joined top to bottom, every other pair left to right, out of the
  side that faces the other box. A control edge keeps off the sides the data path uses: it is one straight piece between two
  boxes level with each other, else it ends on the top / bottom (always so on a box with a data edge on its left / right);
* the order along a side: by where each edge goes, the far end's position (an edge
  that goes up leaves above one that goes down);
* the spot: a straight hop between two facing sides keeps one height on both (the data path stays one line: it goes through the
  middle of the side); the other ends are spread evenly over the room between those and the corners, MINC cells (0.1 in) apart
  at least;
* a full side: a box is never made bigger, so when a side cannot hold its ends that way the least important one (control before
  data, the longest first) moves to the top or bottom side (towards its far end; level with it: control up, data down).
Then every edge is routed between its two ports by the maze search. Two edges of one side whose routes still cross change places
(a few rounds), so the order on a side makes no crossing. The boxes are never moved."""
from __future__ import annotations

from .route import CLEAR, DIRS, STEP, Router, _c

MINC = 2             # cells between two ports of one side, and between a port and a corner (0.1 in)
SIDE = {"E": 0, "N": 1, "W": 2, "S": 3}          # index into route.DIRS: the side's outward direction
REACH = 0.6          # a text this near in front of a side (inches) takes its part of the side from the ports
ROUNDS = 12          # tries to undo a crossing between two edges of one side


def sides(a: tuple, z: tuple) -> tuple:
    """(side of the source, side of the sink) for an edge a -> z; boxes are (x, y, w, h), y up."""
    if a[0] < z[0] + z[2] - 1e-9 and z[0] < a[0] + a[2] - 1e-9:           # one column: a vertical hop
        return ("N", "S") if z[1] + z[3] / 2 > a[1] + a[3] / 2 else ("S", "N")
    return ("E", "W") if z[0] + z[2] / 2 > a[0] + a[2] / 2 else ("W", "E")


def _span(rect: tuple, side: str) -> tuple:
    """(first, last) cell along a side: y for E / W, x for N / S."""
    x, y, w, h = rect
    return (_c(y), _c(y + h)) if side in "EW" else (_c(x), _c(x + w))


def _spread(lo: int, hi: int, n: int, fixed: dict):
    """Cells of n ports in order along lo..hi, `fixed` {index: cell} kept, the others evenly between their neighbours; None when
    two would be closer than MINC (to each other, to a corner)."""
    marks = [(-1, lo)] + sorted(fixed.items()) + [(n, hi)]
    pos = [0] * n
    for (i0, c0), (i1, c1) in zip(marks, marks[1:]):
        k = i1 - i0 - 1
        if c1 - c0 < (k + 1) * MINC:
            return None
        for j in range(k):
            pos[i0 + 1 + j] = c0 + ((c1 - c0) * (j + 1)) // (k + 1)
    for i, c in fixed.items():
        pos[i] = c
    return pos


def _crowded(lo: int, hi: int, n: int) -> list:
    """More ports than the side holds at MINC: as far apart as it allows (a cell apart at least while there are cells)."""
    if hi - lo >= n + 1:
        return [lo + ((hi - lo) * (j + 1)) // (n + 1) for j in range(n)]
    return [min(hi, lo + j) for j in range(n)]


class Plan:
    """The ends of every edge on their sides, in order. `pins`: [(box id, side, coordinate along the side in inches, far
    coordinate)] an end that is already drawn there (an edge to the frame itself)."""

    def __init__(self, blocks: dict, edges: list, pins=(), texts=(), held=None) -> None:
        """`held`: {(edge key, box id): (side, x, y)} an end whose side and spot are given (a port's plug on its edge)."""
        self.blocks = blocks
        self.held = {e: (s, _c(y if s in "EW" else x)) for e, (s, x, y) in (held or {}).items()}
        self.texts = list(texts)
        self.edges = {e[0]: e for e in edges}
        self.index = {k: i for i, k in enumerate(self.edges)}
        self.side: dict = {}                    # (edge key, box id) -> side
        self.want: dict = {}                    # edge key -> the cell both ends take when the edge is one straight piece
        self.face: dict = {}                    # edge key -> (first, last) cell a straight piece between its two sides can take
        self.order: dict = {}                   # (box id, side) -> [end] ascending along the side; end = (edge key, box id) | ("pin", n)
        self.pin: dict = {}
        self.far: dict = {}                     # end -> where its edge goes, along the side (the far box's centre)
        groups: dict = {}
        self.data_lr = {b for k, src, dst, *rest in edges if (not rest or rest[0]) and sides(blocks[src], blocks[dst])[0] in "EW"
                        for b in (src, dst)}                  # boxes with a data edge on their left / right side
        for k, src, dst, *rest in sorted(edges, key=lambda e: not (len(e) < 4 or e[3])):      # the data edges first: they say which sides are theirs
            a, z = blocks[src], blocks[dst]
            sa, sz = sides(a, z) if (not rest or rest[0]) else self._control(src, dst, groups)
            if (k, src) in self.held:
                sa = self.held[(k, src)][0]
            if (k, dst) in self.held:
                sz = self.held[(k, dst)][0]
            self.side[(k, src)], self.side[(k, dst)] = sa, sz
            vert = sa in "NS"
            self.far[(k, src)] = (z[0] + z[2] / 2) if sa in "NS" else (z[1] + z[3] / 2)
            self.far[(k, dst)] = (a[0] + a[2] / 2) if sz in "NS" else (a[1] + a[3] / 2)
            groups.setdefault((src, sa), []).append((k, src))
            groups.setdefault((dst, sz), []).append((k, dst))
            (alo, ahi), (zlo, zhi) = self.span(src, sa), self.span(dst, sz)
            lo, hi = max(alo, zlo), min(ahi, zhi)
            if (sa, sz) == sides(a, z) and hi - lo >= 2 * MINC:       # the two sides face each other: one straight piece is possible
                self.want[k] = self._clear_cell(a, z, vert, lo, hi)
                self.face[k] = (lo + MINC, hi - MINC)
            for end, olo, ohi in (((k, src), zlo, zhi), ((k, dst), alo, ahi)):
                if end in self.held:                                  # the given spot, straight on when the other side reaches it
                    self.want.pop(k, None)
                    self.face.pop(k, None)
                    c = self.held[end][1]
                    if (sa, sz) in (("E", "W"), ("W", "E"), ("N", "S"), ("S", "N")) and olo + MINC <= c <= ohi - MINC:
                        self.want[k] = c
        self._control_sides(groups)
        for n, (bid, side, at, away) in enumerate(pins):
            end = ("pin", n)
            self.pin[end] = _c(at)
            self.far[end] = away
            groups.setdefault((bid, side), []).append(end)
        for key in [k for k in groups if k[1] in "EW"]:
            groups[key] = self._sorted(groups[key])
            self._overflow(key, groups)
        for key, ends in groups.items():
            if ends:
                self.order[key] = self._sorted(ends) if key[1] in "NS" else ends

    def _control(self, src: str, dst: str, groups: dict) -> tuple:
        """(side of the source, side of the sink) of a control edge. One column: the facing sides. Level with each other and nothing
        between them: the facing sides too (one straight piece). Else it leaves and enters at the top or bottom, each end towards
        the other box (two boxes level with something between them: over the top, or under when a text lies on top), while that
        side has room."""
        a, z = self.blocks[src], self.blocks[dst]
        sa, sz = sides(a, z)
        if sa in "NS":
            return sa, sz
        lo, hi = max(a[1], z[1]), min(a[1] + a[3], z[1] + z[3])
        level = hi - lo >= 2 * MINC * STEP
        if level:
            x0, x1 = min(a[0] + a[2], z[0] + z[2]), max(a[0], z[0])
            if not any(b is not a and b is not z and b[0] < x1 and b[0] + b[2] > x0 and b[1] < hi and b[1] + b[3] > lo
                       for b in self.blocks.values()):
                return sa, sz

        def clear(p, q) -> bool:
            """No third box on the straight piece p - q."""
            x0, x1, y0, y1 = min(p[0], q[0]), max(p[0], q[0]), min(p[1], q[1]), max(p[1], q[1])
            return not any(b is not a and b is not z and b[0] < x1 + 0.1 and b[0] + b[2] > x0 - 0.1 and b[1] < y1 + 0.1 and b[1] + b[3] > y0 - 0.1
                           for b in self.blocks.values())

        def pick(bid: str, me: tuple, other: tuple, flat: str) -> str:
            mc, oc = (me[0] + me[2] / 2, me[1] + me[3] / 2), (other[0] + other[2] / 2, other[1] + other[3] / 2)
            if not level and bid not in self.data_lr and clear(mc, (oc[0], mc[1])) and clear((oc[0], mc[1]), oc):
                return flat                    # one bend: out of this box sideways, into the other from above / below
            if level:
                up = all(self.span(i, "N") == _span(self.blocks[i], "N") for i in (src, dst))       # no text on top of either
            else:
                up = other[1] + other[3] / 2 > me[1] + me[3] / 2
            for to in (("N", "S") if up else ("S", "N")):
                s0, s1 = self.span(bid, to)
                if len(groups.get((bid, to), [])) < max(1, (s1 - s0) // MINC - 1):
                    return to
            return flat
        return pick(src, a, z, sa), pick(dst, z, a, sz)

    def _control_sides(self, groups: dict) -> None:
        """A control edge keeps off the sides the data path uses: on a box with a data edge on its left / right side it ends on the
        top or bottom (towards its far end; level with it: the top), unless both are full."""
        busy = {bid for (bid, side), ends in groups.items() if side in "EW" and any(self.edges[e[0]][3] for e in ends)}
        for key in [k for k in groups if k[1] in "EW" and k[0] in busy]:
            bid = key[0]
            x, y, w, h = self.blocks[bid]
            for e in [e for e in groups[key] if not self.edges[e[0]][3] and e not in self.held]:
                k = e[0]
                other = self.blocks[self.edges[k][2] if self.edges[k][1] == bid else self.edges[k][1]]
                up = other[1] + other[3] / 2 >= y + h / 2 - 1e-6
                for to in (("N", "S") if up else ("S", "N")):
                    lo, hi = self.span(bid, to)
                    if len(groups.get((bid, to), [])) < max(1, (hi - lo) // MINC - 1):
                        groups[key].remove(e)
                        groups.setdefault((bid, to), []).append(e)
                        self.side[e] = to
                        self.far[e] = other[0] + other[2] / 2
                        self.want.pop(k, None)
                        self.face.pop(k, None)
                        break

    def span(self, bid: str, side: str) -> tuple:
        """(first, last) cell of a side that ports may use: the side, less the part a text lies in front of within REACH (a gated
        block's condition tag on its top edge, a strip label or a container title just above it: the edge would have to run
        through the text to get to the port); the longer free part is kept."""
        x, y, w, h = self.blocks[bid]
        lo, hi = _span(self.blocks[bid], side)
        for tx, ty, tw, th in self.texts:
            if side in "NS":
                edge = y + h if side == "N" else y
                near = (ty - REACH <= edge <= ty + th + 0.1) if side == "N" else (ty - 0.1 <= edge <= ty + th + REACH)
                if not (near and tx < x + w and tx + tw > x):
                    continue
                a, b = _c(tx), _c(tx + tw)
            else:
                edge = x + w if side == "E" else x
                near = (tx - REACH <= edge <= tx + tw + 0.1) if side == "E" else (tx - 0.1 <= edge <= tx + tw + REACH)
                if not (near and ty < y + h and ty + th > y):
                    continue
                a, b = _c(ty), _c(ty + th)
            if a <= lo and b >= hi:
                continue                                   # the text covers the whole side: nothing to choose
            if a - lo >= hi - b:
                hi = min(hi, a)
            else:
                lo = max(lo, b)
        return lo, hi

    def _clear_cell(self, a: tuple, z: tuple, vert: bool, lo: int, hi: int) -> int:
        """Where a straight piece between two facing sides runs: the middle of what they share, or the nearest spot to it from where
        the piece crosses no text (a container title, a strip label)."""
        mid = (lo + hi) // 2
        if vert:
            p0, p1 = sorted((a[1] + a[3] / 2, z[1] + z[3] / 2))
        else:
            p0, p1 = sorted((a[0] + a[2] / 2, z[0] + z[2] / 2))

        def hits(c: int) -> int:
            v = c * STEP
            if vert:
                return sum(1 for tx, ty, tw, th in self.texts if tx - 0.05 < v < tx + tw + 0.05 and ty < p1 and ty + th > p0)
            return sum(1 for tx, ty, tw, th in self.texts if ty - 0.05 < v < ty + th + 0.05 and tx < p1 and tx + tw > p0)
        return min(range(lo + MINC, hi - MINC + 1), key=lambda c: (hits(c), abs(c - mid), c))

    def _tie(self, end) -> int:
        return self.index.get(end[0], -1) if end[0] != "pin" else -1

    def _sorted(self, ends: list) -> list:
        """The ends of one side, ascending along it: by where their edge goes (the far box's centre), as declared among equals.
        Ends that go to one height keep the straight one in their middle."""
        far = self.far
        rest = sorted(ends, key=lambda e: (far[e], self._tie(e)))
        level: dict = {}
        for e in rest:
            level.setdefault(round(far[e], 4), []).append(e)
        rest = []
        for _, grp in sorted(level.items()):
            mid = next((e for e in sorted(grp, key=self._prio_end) if e[0] in self.want), None)
            if mid is not None and len(grp) > 2:
                others = [e for e in grp if e != mid]
                grp = others[:len(others) // 2] + [mid] + others[len(others) // 2:]
            rest += grp
        return rest

    def _prio_end(self, end) -> tuple:
        return (0,) if end[0] == "pin" else self._prio(end)

    def _prio(self, end) -> tuple:
        """Sorts the ends of a side, most important first: data before control, short before long, as declared."""
        k, src, dst, data = self.edges[end[0]][:4]
        a, z = self.blocks[src], self.blocks[dst]
        return (not data, abs(a[0] + a[2] / 2 - z[0] - z[2] / 2) + abs(a[1] + a[3] / 2 - z[1] - z[3] / 2), self.index[k])

    def _overflow(self, key: tuple, groups: dict) -> None:
        """A left / right side that cannot hold its ends MINC apart around its straight piece gives its least important ends to the
        top or bottom side."""
        bid, side = key
        x, y, w, h = self.blocks[bid]
        lo, hi = self.span(bid, side)
        while True:
            ends = groups[key]
            movable = sorted((e for e in ends if e[0] != "pin" and e not in self.held), key=self._prio)
            keep = next((e for e in movable if e[0] in self.want), None)
            fixed = {i: self.pin[e] for i, e in enumerate(ends) if e in self.pin}
            fixed.update({i: self.held[e][1] for i, e in enumerate(ends) if e in self.held})
            if keep is not None:
                fixed[ends.index(keep)] = self.want[keep[0]]
            if _spread(lo, hi, len(ends), fixed) is not None or len(movable) < 2:
                return
            pool = [e for e in movable if e != keep]
            if keep is not None:                                # from the half that is too full
                c, at = self.want[keep[0]], ends.index(keep)
                below = [e for e in pool if ends.index(e) < at]
                above = [e for e in pool if ends.index(e) > at]
                if len(below) > max(0, (c - lo) // MINC - 1):
                    pool = below
                elif len(above) > max(0, (hi - c) // MINC - 1):
                    pool = above
            e = pool[-1]
            k = e[0]
            other = self.blocks[self.edges[k][2] if self.edges[k][1] == bid else self.edges[k][1]]
            dy = other[1] + other[3] / 2 - (y + h / 2)
            to = "N" if dy > 1e-6 else "S" if dy < -1e-6 else ("S" if self.edges[k][3] else "N")
            ends.remove(e)
            groups.setdefault((bid, to), []).append(e)
            self.side[e] = to
            self.far[e] = other[0] + other[2] / 2
            self.want.pop(k, None)
            self.face.pop(k, None)

    def _side_cells(self, key, want: dict):
        """(cells of the ends of one side in order, the edge keys whose straight spot was kept)."""
        ends = self.order[key]
        lo, hi = self.span(key[0], key[1])
        fixed, kept = {}, set()
        for i, e in enumerate(ends):
            if e in self.pin:
                fixed[i] = self.pin[e]
            elif e in self.held:
                fixed[i] = self.held[e][1]
        if _spread(lo, hi, len(ends), fixed) is None:
            fixed = {i: c for i, c in fixed.items() if lo <= c <= hi or ends[i] in self.held}
        cands = [(i, e) for i, e in enumerate(ends) if e not in self.pin and e[0] in want]
        cands.sort(key=lambda t: self._prio(t[1]))
        for i, e in cands:
            trial = {**fixed, i: want[e[0]]}
            if _spread(lo, hi, len(ends), trial) is not None:
                fixed = trial
                kept.add(e[0])
        pos = _spread(lo, hi, len(ends), fixed) or _spread(lo, hi, len(ends), {}) or _crowded(lo, hi, len(ends))
        if self.held:                 # a held end stays where it is given, whatever a text in front of its side takes from the side
            pos = [self.held[e][1] if e in self.held else c for e, c in zip(ends, pos)]
        return pos, kept

    def _settle(self, want: dict) -> dict:
        """Cells of every side for these straight wishes; a wish only one of its two sides can keep is dropped (from `want`)."""
        while True:
            placed, kept_at = {}, {}
            for key in self.order:
                pos, kept = self._side_cells(key, want)
                placed[key] = pos
                for k in kept:
                    kept_at[k] = kept_at.get(k, 0) + 1
            drop = [k for k in want if kept_at.get(k, 0) < 2]         # straight only when both of its sides agree
            if not drop:
                return placed
            for k in drop:
                del want[k]

    def cells(self) -> dict:
        """end (edge key, box id) -> (cell x, cell y, side index): where the edge meets its box."""
        want = dict(self.want)
        placed = self._settle(want)
        where = {e: c for key, ends in self.order.items() for e, c in zip(ends, placed[key])}
        for k in sorted((k for k in self.face if k not in want), key=lambda k: self._prio((k, None))):
            # a second edge between two facing sides: straight too, at the spot one of its ends has, when both sides can keep it
            lo, hi = self.face[k]
            for c in (where[(k, self.edges[k][1])], where[(k, self.edges[k][2])]):
                trial = {**want, k: c}
                if lo <= c <= hi and set(self._settle(trial)) and set(trial) == set(want) | {k}:
                    want = trial
                    placed = self._settle(want)
                    where = {e: c for key, ends in self.order.items() for e, c in zip(ends, placed[key])}
                    break
        self.straight = set(want)
        out = {}
        for (bid, side), ends in self.order.items():
            x, y, w, h = self.blocks[bid]
            for e, c in zip(ends, placed[(bid, side)]):
                if e in self.pin:
                    continue
                if side in "EW":
                    out[e] = (_c(x + w) if side == "E" else _c(x), c, SIDE[side])
                else:
                    out[e] = (c, _c(y + h) if side == "N" else _c(y), SIDE[side])
        return out


def assign(blocks: dict, edges: list, pins=(), texts=(), held=None) -> dict:
    """end (edge key, box id) -> (x, y) in inches of the edge's port on that box. edges: [(key, src id, dst id, is data)]."""
    return {e: (round(cx * STEP, 4), round(cy * STEP, 4)) for e, (cx, cy, _) in Plan(blocks, edges, pins, texts, held).cells().items()}


def _cross(p: list, q: list) -> int:
    """Proper crossings of two orthogonal routes."""
    n = 0
    for a, b in zip(p, p[1:]):
        for c, d in zip(q, q[1:]):
            for (h0, h1), (v0, v1) in (((a, b), (c, d)), ((c, d), (a, b))):
                if h0[1] == h1[1] and v0[0] == v1[0] and h0[0] != h1[0] and v0[1] != v1[1]:
                    if min(h0[0], h1[0]) < v0[0] < max(h0[0], h1[0]) and min(v0[1], v1[1]) < h0[1] < max(v0[1], v1[1]):
                        n += 1
    return n


def _sequence(blocks: dict, edges: list, plan: Plan) -> list:
    """The order the edges are routed in: the straight pieces first (their track is theirs), data before control, short before long."""
    plan.cells()

    def length(e):
        a, z = blocks[e[1]], blocks[e[2]]
        return abs(a[0] + a[2] / 2 - z[0] - z[2] / 2) + abs(a[1] + a[3] / 2 - z[1] - z[3] / 2)
    return sorted(edges, key=lambda e: (e[0] not in plan.straight, not e[3], length(e)))


def _take(r: Router, lines) -> None:
    """Mark the cells of drawn pieces [(a, b)] as used."""
    for a, b in lines:
        (ax, ay), (bx, by) = (_c(a[0]), _c(a[1])), (_c(b[0]), _c(b[1]))
        if ay == by and 0 <= ay < r.H:
            for x in range(max(0, min(ax, bx)), min(r.W - 1, max(ax, bx)) + 1):
                r.used[0][ay * r.W + x] = 1
        elif ax == bx and 0 <= ax < r.W:
            for y in range(max(0, min(ay, by)), min(r.H - 1, max(ay, by)) + 1):
                r.used[1][y * r.W + ax] = 1


def _route(page, blocks, seq, texts, plan: Plan, lines=(), solid=(), walls=(), loose=()) -> dict:
    cells = plan.cells()
    r = Router(page, blocks, texts, solid, walls, loose)
    _take(r, lines)                                  # routes drawn elsewhere (an edge to the frame itself): their track is taken
    out = {}
    for e in seq:
        pts = r.route(e[1], e[2], e[3], cells[(e[0], e[1])], cells[(e[0], e[2])])
        if not pts:                                  # a port walled in by a neighbour: let the search pick the ends (a held one stays)
            pts = r.route(e[1], e[2], e[3], cells[(e[0], e[1])] if (e[0], e[1]) in plan.held else None,
                          cells[(e[0], e[2])] if (e[0], e[2]) in plan.held else None)
        if pts:
            out[e[0]] = pts
    return out


def _clashes(plan: Plan, routes: dict) -> list:
    """[(side key, i, j)]: two ends of one side (places i < j in its order) whose edges cross."""
    found = []
    for key, ends in plan.order.items():
        for i in range(len(ends)):
            for j in range(i + 1, len(ends)):
                a, b = ends[i], ends[j]
                if a in plan.pin or b in plan.pin or a[0] == b[0]:
                    continue
                if a[0] in routes and b[0] in routes and _cross(routes[a[0]], routes[b[0]]):
                    found.append((key, i, j))
    return found


def route_ports(page: tuple, blocks: dict, edges: list, texts=(), pins=(), lines=(), solid=(), walls=(), held=None, loose=()) -> dict:
    """edges: [(key, src id, dst id, is data)] -> {key: [page points]}, every end on its own port (see the module docstring).
    `solid` / `walls`: see route.Router; `held`: see Plan."""
    edges = [e for e in edges if e[1] != e[2]]
    plan = Plan(blocks, edges, pins, texts, held)
    seq = _sequence(blocks, edges, plan)

    def go(order) -> dict:
        return _route(page, blocks, order, texts, plan, lines, solid, walls, loose)
    routes = go(seq)
    bad = _clashes(plan, routes)
    tried = set()
    for _ in range(ROUNDS):
        pick = next((c for c in bad if c not in tried), None)
        if pick is None:
            break
        tried.add(pick)
        key, i, j = pick
        ends = plan.order[key]
        # 1. the two change places on the side
        ends[i], ends[j] = ends[j], ends[i]
        seq2 = _sequence(blocks, edges, plan)
        again = go(seq2)
        now = _clashes(plan, again)
        if len(now) < len(bad) and len(again) >= len(routes):
            routes, bad, seq, tried = again, now, seq2, set()
            continue
        ends[i], ends[j] = ends[j], ends[i]
        # 2. the same ports, the later-routed of the two first (it took what was left and had to cross)
        ka, kb = ends[i][0], ends[j][0]
        at = sorted((n for n, e in enumerate(seq) if e[0] in (ka, kb)))
        seq2 = list(seq)
        seq2.insert(at[0], seq2.pop(at[1]))
        again = go(seq2)
        now = _clashes(plan, again)
        if len(now) < len(bad) and len(again) >= len(routes):
            routes, bad, seq, tried = again, now, seq2, set()
    plan.cells()
    return routes


__all__ = ["assign", "route_ports", "sides", "Plan", "CLEAR", "DIRS"]
