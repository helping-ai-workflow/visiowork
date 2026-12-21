"""Stored routes for the edges of a block diagram (`routes: fixed`): orthogonal paths on a 0.05 in grid that pass through no block.

A maze search (A*) per edge, shortest first: a step costs 1, a bend BEND, crossing another edge CROSS, running on top of another
edge OVER (so two edges share a track only when nothing else is possible), running right beside one NEAR, crossing text (a
container title, a strip label) TEXT. An edge leaves and enters a block at right angles, anywhere along a side (the middle is
cheapest); a data edge prefers the sides that face its direction of flow (left / right), so a data path stays one horizontal line.
Block bodies, grown by CLEAR, are never entered.

This is the `maze` router. The `ports` router (ports.py) plans every end first and calls `Router.route` with both ports
given; the search between them is the same."""
from __future__ import annotations

import heapq

STEP = 0.05
CLEAR = 3            # cells kept free around a block (0.15 in): the stub an edge leaves / enters by
BEND, CROSS, OVER, NEAR, TEXT = 14, 6, 80, 5, 20
SIDE, CTL_SIDE, OFF = 40, 25, 1.5  # a data edge on a side that does not face its flow; cells off the middle of the side
DIRS = ((1, 0), (0, 1), (-1, 0), (0, -1))     # E, N, W, S


def _c(v: float) -> int:
    return int(round(v / STEP))


class Router:
    def __init__(self, page: tuple, blocks: dict, texts=(), solid=(), walls=(), loose=()) -> None:
        """page (W, H); blocks id -> (x, y, w, h); texts: rects better not crossed; solid: rects never entered that are no box of an
        edge (a port's symbol, stub and text), a wire keeps 0.1 in off them; walls: vertical lines (x, y0, y1) no wire runs along
        (a boundary: crossed at right angles only); loose: ids of boxes whose given port may be reached sideways (a port's plug on a
        container edge: the room behind the edge can be too narrow to arrive head-on). Such a plug is no obstacle of its own
        (it lies in its port's solid): grown like a block it would push a wire that passes the edge beside it off its track."""
        self.loose = set(loose)
        self.W, self.H = _c(page[0]) + 1, _c(page[1]) + 1
        self.blocks = {k: (_c(x), _c(y), _c(x + w), _c(y + h)) for k, (x, y, w, h) in blocks.items()}
        self.hard = bytearray(self.W * self.H)
        for k, (x0, y0, x1, y1) in self.blocks.items():
            if k in self.loose:
                continue
            for y in range(max(0, y0 - CLEAR + 1), min(self.H, y1 + CLEAR)):
                a, b = max(0, x0 - CLEAR + 1), min(self.W, x1 + CLEAR)
                self.hard[y * self.W + a:y * self.W + b] = b"\x01" * (b - a)
        self.soft = bytearray(self.W * self.H)
        for x, y, w, h in texts:
            for yy in range(max(0, _c(y)), min(self.H, _c(y + h) + 1)):
                a, b = max(0, _c(x)), min(self.W, _c(x + w) + 1)
                self.soft[yy * self.W + a:yy * self.W + b] = b"\x01" * (b - a)
        self.used = (bytearray(self.W * self.H), bytearray(self.W * self.H))      # horizontal, vertical wire cells
        for x, y, w, h in solid:
            for yy in range(max(0, _c(y) - 1), min(self.H, _c(y + h) + 2)):
                a, b = max(0, _c(x) - 1), min(self.W, _c(x + w) + 2)
                if b > a:
                    self.hard[yy * self.W + a:yy * self.W + b] = b"\x01" * (b - a)
        self.wall = bytearray(self.W * self.H) if walls else None                  # no vertical step into these cells
        for x, y0, y1 in walls:
            for yy in range(max(0, _c(min(y0, y1))), min(self.H, _c(max(y0, y1)) + 1)):
                for xx in range(max(0, _c(x) - 2), min(self.W, _c(x) + 3)):
                    self.wall[yy * self.W + xx] = 1

    def _ports(self, rect, flow_dx: int, data: bool, out: bool) -> list:
        """(cell x, cell y, direction index of travel, cost, perimeter point) for every way out of (out) / into a block."""
        x0, y0, x1, y1 = rect
        res = []
        for d, (dx, dy) in enumerate(DIRS):
            horiz = dx != 0
            lo, hi = (y0, y1) if horiz else (x0, x1)
            mid = (lo + hi) / 2
            want = (dx == flow_dx) if out else (dx == -flow_dx)          # travel direction on leaving; the side entered is opposite
            if data:
                side = 0 if (flow_dx == 0 or (horiz and want)) else SIDE
            else:               # a control edge keeps off the sides the data path uses: it leaves / enters at the top or bottom
                side = CTL_SIDE if horiz else 0
            for t in range(lo + 2, hi - 1):
                px, py = ((x1 if dx > 0 else x0), t) if horiz else (t, (y1 if dy > 0 else y0))
                cx, cy = px + dx * CLEAR, py + dy * CLEAR
                if not (0 <= cx < self.W and 0 <= cy < self.H) or self.hard[cy * self.W + cx]:
                    continue
                cost = side + OFF * abs(t - mid)
                if self.used[0][cy * self.W + cx] or self.used[1][cy * self.W + cx]:
                    cost += OVER                       # another edge already leaves / enters here
                # an edge ENTERS travelling against the side's outward direction
                res.append((cx, cy, d if out else (d + 2) % 4, cost, (px, py)))
        return res

    def _port(self, port, out: bool) -> list:
        """The one way out of / into a block through a given port: (perimeter cell x, y, side index into DIRS)."""
        px, py, s = port
        dx, dy = DIRS[s]
        cx, cy = px + dx * CLEAR, py + dy * CLEAR
        if not (0 <= cx < self.W and 0 <= cy < self.H) or self.hard[cy * self.W + cx]:
            return []
        return [(cx, cy, s if out else (s + 2) % 4, 0, (px, py))]

    def route(self, src: str, dst: str, data: bool = True, a_port=None, z_port=None, a_side=None, z_side=None, avoid=(),
              max_len: float = 0.0) -> list:
        """Page points src -> dst, or [] when no path exists. `a_port` / `z_port`: the end is given (perimeter cell x, y, side index
        into DIRS = the side's outward direction) instead of chosen along the way. For an end that is chosen: `a_side` / `z_side`
        (index into DIRS) keeps it on that side of its box; `avoid` [(cell x, cell y)]: other wires' ends, from which it keeps
        two cells (0.1 in) along its side. `max_len` (inches): no route longer than this (the search drops a way as soon as it
        cannot end within it; among the ways it keeps to a cell only the cheapest is followed, so a way within the length
        can be missed where a cheaper, longer one reaches the same cell first)."""
        a, z = self.blocks[src], self.blocks[dst]
        acx, zcx = (a[0] + a[2]) / 2, (z[0] + z[2]) / 2
        flow = 0 if (a[0] < z[2] and z[0] < a[2]) else (1 if zcx > acx else -1)       # overlapping in x: a vertical hop
        starts = self._port(a_port, True) if a_port else self._ports(a, flow, data, True)
        goals: dict = {}
        ends = self._port(z_port, False) if z_port else self._ports(z, flow, data, False)

        def free(t) -> bool:
            px, py = t[4]
            return not any((px == qx and abs(py - qy) < 2) or (py == qy and abs(px - qx) < 2) for qx, qy in avoid)
        if not a_port:
            starts = [t for t in starts if (a_side is None or t[2] == a_side) and free(t)]
        if not z_port:
            ends = [t for t in ends if (z_side is None or (t[2] + 2) % 4 == z_side) and free(t)]
        if z_port and dst in self.loose:
            ends = [(cx, cy, dd, cost, p) for cx, cy, d, cost, p in ends for dd in (d, (d + 1) % 4, (d + 3) % 4)]
        for cx, cy, d, cost, p in ends:
            k = (cy * self.W + cx) * 4 + d
            if k not in goals or cost < goals[k][0]:
                goals[k] = (cost, p)
        if not starts or not goals:
            return []
        gx0, gy0, gx1, gy1 = z[0] - CLEAR, z[1] - CLEAR, z[2] + CLEAR, z[3] + CLEAR

        def h(x, y):
            return max(gx0 - x, 0, x - gx1) + max(gy0 - y, 0, y - gy1)
        W, hard, soft, (uh, uv) = self.W, self.hard, self.soft, self.used
        wall = self.wall
        best, prev, heap = {}, {}, []
        room = int(max_len / STEP + 1e-6) - 2 * CLEAR if max_len else 0       # cells between the two stubs
        steps: dict = {}
        for cx, cy, d, cost, p in starts:
            k = (cy * W + cx) * 4 + d
            if cost < best.get(k, 1e18):
                best[k] = cost
                prev[k] = ("start", p)
                steps[k] = 0
                heapq.heappush(heap, (cost + h(cx, cy), cost, k))
        end = None
        while heap:
            f, g, k = heapq.heappop(heap)
            if k == -1:
                end = g
                break
            if g > best.get(k, 1e18):
                continue
            if k in goals:
                gc = g + goals[k][0]
                if gc < best.get(-1, 1e18):
                    best[-1] = gc
                    prev[-1] = k
                    heapq.heappush(heap, (gc, gc, -1))
            cell, d = divmod(k, 4)
            y, x = divmod(cell, W)
            for nd in (d, (d + 1) % 4, (d + 3) % 4):
                dx, dy = DIRS[nd]
                nx, ny = x + dx, y + dy
                if not (0 <= nx < W and 0 <= ny < self.H):
                    continue
                nc = ny * W + nx
                if hard[nc]:
                    continue
                horiz = dx != 0
                if wall is not None and not horiz and wall[nc]:
                    continue
                if max_len and steps[k] + 1 + h(nx, ny) > room:
                    continue
                same, cross = (uh, uv) if horiz else (uv, uh)
                c = g + 1 + (BEND if nd != d else 0)
                if same[nc]:
                    c += OVER
                elif cross[nc]:
                    c += CROSS
                else:
                    o = W if horiz else 1
                    if (nc - o >= 0 and same[nc - o]) or (nc + o < len(same) and same[nc + o]):
                        c += NEAR
                if soft[nc]:
                    c += TEXT
                nk = nc * 4 + nd
                if c < best.get(nk, 1e18):
                    best[nk] = c
                    prev[nk] = k
                    if max_len:
                        steps[nk] = steps[k] + 1
                    heapq.heappush(heap, (c + h(nx, ny), c, nk))
        if end is None:
            return []
        k = prev[-1]
        cells = [goals[k][1]]
        while True:
            cell, _ = divmod(k, 4)
            y, x = divmod(cell, W)
            cells.append((x, y))
            p = prev[k]
            if isinstance(p, tuple):
                cells.append(p[1])
                break
            k = p
        cells.reverse()
        pts = [cells[0]]
        for i in range(1, len(cells) - 1):
            (ax, ay), (bx, by), (cx, cy) = cells[i - 1], cells[i], cells[i + 1]
            if (bx - ax, by - ay) == (0, 0):
                continue
            if (ax == bx == cx) or (ay == by == cy):
                continue
            pts.append(cells[i])
        pts.append(cells[-1])
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):           # this edge's cells are taken
            if ay == by:
                for x in range(min(ax, bx), max(ax, bx) + 1):
                    uh[ay * W + x] = 1
            else:
                for y in range(min(ay, by), max(ay, by) + 1):
                    uv[y * W + ax] = 1
        return [(round(x * STEP, 4), round(y * STEP, 4)) for x, y in pts]


def take(r: Router, lines) -> None:
    """Mark the cells of drawn pieces [(a, b)] as used."""
    for a, b in lines:
        (ax, ay), (bx, by) = (_c(a[0]), _c(a[1])), (_c(b[0]), _c(b[1]))
        if ay == by and 0 <= ay < r.H:
            for x in range(max(0, min(ax, bx)), min(r.W - 1, max(ax, bx)) + 1):
                r.used[0][ay * r.W + x] = 1
        elif ax == bx and 0 <= ax < r.W:
            for y in range(max(0, min(ay, by)), min(r.H - 1, max(ay, by)) + 1):
                r.used[1][y * r.W + ax] = 1


def fence(r: Router, rect: tuple) -> None:
    """No wire outside rect (x, y, w, h) or on its outline: a route that is searched again stays in its container."""
    x0, y0, x1, y1 = _c(rect[0]), _c(rect[1]), _c(rect[0] + rect[2]), _c(rect[1] + rect[3])
    for y in range(r.H):
        if y <= y0 or y >= y1:
            r.hard[y * r.W:(y + 1) * r.W] = b"\x01" * r.W
            continue
        a, b = max(0, min(r.W, x0 + 1)), max(0, min(r.W, x1))
        r.hard[y * r.W:y * r.W + a] = b"\x01" * a
        r.hard[y * r.W + b:(y + 1) * r.W] = b"\x01" * (r.W - b)


def harden(r: Router, boxes) -> None:
    """No wire through the inside of these boxes (x0, y0, x1, y1): texts a route that is searched again must not cross."""
    for x0, y0, x1, y1 in boxes:
        xs = [x for x in range(max(0, _c(x0) - 1), min(r.W, _c(x1) + 2)) if x0 + 0.005 < x * STEP < x1 - 0.005]
        for y in range(max(0, _c(y0) - 1), min(r.H, _c(y1) + 2)):
            if y0 + 0.005 < y * STEP < y1 - 0.005:
                for x in xs:
                    r.hard[y * r.W + x] = 1


def route_all(page: tuple, blocks: dict, edges: list, texts=(), solid=(), walls=(), lines=(), held=None, loose=()) -> dict:
    """edges: [(key, src id, dst id, is data)] -> {key: [page points]} (a key is missing when no path was found).
    Data edges first, short before long, so the data paths get the straight tracks.
    `held`: {(key, box id): (side N|E|S|W, x, y)} an end that is given (a port's plug on its edge); `lines`: pieces drawn already."""
    r = Router(page, blocks, texts, solid, walls, loose)
    take(r, lines)
    held = held or {}

    def port(e, bid):
        if (e[0], bid) not in held:
            return None
        side, x, y = held[(e[0], bid)]
        return (_c(x), _c(y), "ENWS".index(side))

    def length(e):
        a, z = blocks[e[1]], blocks[e[2]]
        return abs(a[0] + a[2] / 2 - z[0] - z[2] / 2) + abs(a[1] + a[3] / 2 - z[1] - z[3] / 2)
    out = {}
    for e in sorted(edges, key=lambda e: (not e[3], length(e))):
        pts = r.route(e[1], e[2], e[3], port(e, e[1]), port(e, e[2]))
        if pts:
            out[e[0]] = pts
    return out


def _seg_hits(a, b, r) -> bool:
    """Does the axis-parallel segment a-b enter rect r = (x, y, w, h)?"""
    x0, y0, x1, y1 = r[0], r[1], r[0] + r[2], r[1] + r[3]
    return min(a[0], b[0]) < x1 and max(a[0], b[0]) > x0 and min(a[1], b[1]) < y1 and max(a[1], b[1]) > y0


LONG = 6.0           # a route longer than this (inches) carries its label at the sink end ...
HEAD = 1.5           # ... no part of the label farther than this from the arrow head (straight-line distance)
LABEL_OFF = 0.03     # label <-> its wire (a label is never farther than 0.3 in from its own wire)


def route_len(pts: list) -> float:
    return sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(pts, pts[1:]))


def _spots(seg, w: float, h: float, step: float = 0.1):
    """Label centres beside one piece a -> b, from b backwards: above / below a horizontal piece, right / left of a vertical one."""
    (ax, ay), (bx, by) = seg
    horiz = abs(ay - by) < 1e-9
    size = abs(ax - bx) + abs(ay - by)
    along = w if horiz else h
    k = 0
    while size > 1e-9:
        d = 0.1 + along / 2 + step * k                 # centre <-> the piece's head-side end, along the piece
        k += 1
        if d + along / 2 > size + 1e-9:
            break
        mx = bx + (ax - bx) / size * d
        my = by + (ay - by) / size * d
        if horiz:
            yield mx, my + h / 2 + LABEL_OFF
            yield mx, my - h / 2 - LABEL_OFF
        else:
            yield mx + w / 2 + 0.05, my
            yield mx - w / 2 - 0.05, my


def _head_spots(pts: list, w: float, h: float):
    """Label centres beside the last pieces of a route, walking back from the arrow head, the whole label within HEAD of the head."""
    hx, hy = pts[-1]
    back = list(zip(pts, pts[1:]))[::-1]
    flat = [s for s in back if abs(s[0][1] - s[1][1]) < 1e-9]
    for seg in flat + [s for s in back if s not in flat]:       # text lies along a horizontal piece: those first
        for cx, cy in _spots(seg, w, h):
            if ((abs(cx - hx) + w / 2) ** 2 + (abs(cy - hy) + h / 2) ** 2) ** 0.5 <= HEAD:      # the label's farthest corner
                yield cx, cy


def _wire_hits(r, wires, close=()) -> int:
    """Pieces of `wires` that enter rect r, plus pieces of `close` that come within 0.05 in of it sideways (the text block's margin)."""
    pad = (r[0] - 0.05, r[1], r[2] + 0.1, r[3])
    return sum(1 for a, b in wires if _seg_hits(a, b, r)) + sum(1 for a, b in close if _seg_hits(a, b, pad))


def label_spot(pts: list, w: float, h: float, blocks: list, taken: list, wires=(), close=(), strict=False) -> tuple:
    """Centre of a w x h label beside the route: above / below a horizontal piece, right / left of a vertical one.
    Never on a block or a page text (`blocks`: every rect a label must keep off) or on a label placed before (`taken`) while the
    route has a spot clear of them; among those, a spot no edge crosses (`wires`: every route's pieces), else the fewest.
    A route up to LONG: on its longest piece. A longer one: at the sink end, the whole label within HEAD of the arrow head, so a
    reader at the block sees what arrives there (one label per wire: a connector has one text, and that text is its BkLabel); where
    the head has no clear spot, the nearest clear one further back.
    `strict` (a page with ports / boundaries): a wire under the label counts like a block under it, so a label is never laid on
    one wire (its antiparallel partner's) to keep off another; `close`: wires kept off the label's whole text block (a port's wire)."""
    solid = list(blocks)

    def clashes(r) -> tuple:
        n = sum(1 for b in solid + taken if r[0] < b[0] + b[2] and b[0] < r[0] + r[2] and r[1] < b[1] + b[3] and b[1] < r[1] + r[3])
        if strict:
            return (n + _wire_hits(r, wires, close), 0)
        return (n, sum(1 for a, b in wires if _seg_hits(a, b, r)))
    best = None

    def judge(cx, cy):
        """True when the spot is clear of everything; keeps the best seen so far."""
        nonlocal best
        r = (cx - w / 2, cy - h / 2, w, h)
        n = clashes(r)
        if best is None or n < best[0]:
            best = (n, cx, cy, r)
        return n == (0, 0)

    def done():
        taken.append(best[3])
        return (round(best[1], 4), round(best[2], 4))
    if route_len(pts) > LONG:
        for cx, cy in _head_spots(pts, w, h):
            if judge(cx, cy):
                return done()
    segs = sorted(zip(pts, pts[1:]), key=lambda s: -(abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1])))
    if route_len(pts) <= LONG:
        for (ax, ay), (bx, by) in segs:
            length = abs(ax - bx) + abs(ay - by)
            horiz = abs(ay - by) < 1e-9
            if length < (w if horiz else h) * 0.6 and best is not None:
                continue                               # too short a piece to carry the label
            for f in (0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9):
                mx, my = ax + (bx - ax) * f, ay + (by - ay) * f
                for cx, cy in (((mx, my + h / 2 + LABEL_OFF), (mx, my - h / 2 - LABEL_OFF)) if horiz else ((mx + w / 2 + 0.05, my), (mx - w / 2 - 0.05, my))):
                    if judge(cx, cy):
                        return done()
    # nothing clear yet: every spot of every piece (a long route: from the head backwards; else the longest piece first)
    for seg in (list(zip(pts, pts[1:]))[::-1] if route_len(pts) > LONG else segs):
        for cx, cy in _spots(seg, w, h):
            if judge(cx, cy):
                return done()
    if best is None:                                   # every piece shorter than the label: beside the longest one
        (ax, ay), (bx, by) = segs[0]
        mx, my = (ax + bx) / 2, (ay + by) / 2
        for cx, cy in (((mx, my + h / 2 + LABEL_OFF), (mx, my - h / 2 - LABEL_OFF)) if abs(ay - by) < 1e-9 else ((mx + w / 2 + 0.05, my), (mx - w / 2 - 0.05, my))):
            judge(cx, cy)
    if sum(best[0]):
        # No spot right beside the route is clear of everything (a short vertical hop with its antiparallel partner 0.1 in beside
        # it and a busy block under it: left of the pair runs another wire, right of its own wire runs the partner). Beside a
        # vertical piece the label may stand a little further out, beyond the wire next to its own (still within FAR of its own
        # wire), so the two labels of such a pair stand one above the other on the free side, clear of both wires.
        def lies_on(r) -> int:
            return (sum(1 for b in solid + taken if r[0] < b[0] + b[2] and b[0] < r[0] + r[2] and r[1] < b[1] + b[3] and b[1] < r[1] + r[3])
                    + (_wire_hits(r, wires, close) if strict else sum(1 for a, b in wires if _seg_hits(a, b, r))))
        now = lies_on(best[3])
        for cx, cy in _far_spots(pts, w, h, list(wires) + list(close)):
            r = (cx - w / 2, cy - h / 2, w, h)
            n = lies_on(r)
            if n < now:
                now, best = n, ((n, 0), cx, cy, r)
                if not n:
                    break
        if best[0] == (0, 0) and best[3] is not None and abs(best[1] - pts[0][0]) > w / 2 + 0.05 + 1e-6:
            taken.append((best[3][0], best[3][1] - FAR_GAP, best[3][2], best[3][3] + 2 * FAR_GAP))
            return (round(best[1], 4), round(best[2], 4))
    return done()


FAR = 0.5            # a label beside a vertical hop: at most this far from its own wire (beyond the wire next to it: a pair's
                     # wires stand up to 0.3 in apart, the text block starts 0.05 in beyond the partner's)
FAR_GAP = 0.05       # kept free above / under a label placed out there: its partner's label stands at another height


def _far_spots(pts: list, w: float, h: float, wires=()):
    """Label centres beside a route that is one straight vertical piece, further out than `_spots` puts them: 0.1 .. FAR from the
    wire, right then left, the nearest first; along the piece from its middle outwards. Only spots whose whole text block (0.05 in
    wider on each side than the text) is clear of every wire: out there the label stands beside other wires than its own."""
    if len(pts) != 2:                 # one straight vertical hop only: a longer route has other pieces to carry its label
        return
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        if abs(ax - bx) > 1e-9 or abs(ay - by) < h:
            continue
        lo, hi = min(ay, by) + h / 2 + 0.03, max(ay, by) - h / 2 - 0.03
        if hi < lo:
            lo = hi = (ay + by) / 2
        # the ends of the hop first: the partner's label, which stands right beside its own wire, takes the middle or the other end
        ys = list(dict.fromkeys(round(lo + (hi - lo) * f, 4) for f in (0.0, 1.0, 0.5, 0.25, 0.75)))
        for k in range(2, int(round(FAR / 0.05)) + 1):
            for cy in ys:
                for cx in (ax + w / 2 + 0.05 * k, ax - w / 2 - 0.05 * k):
                    if not any(_seg_hits(p, q, (cx - w / 2 - 0.05, cy - h / 2, w + 0.1, h)) for p, q in wires if (p, q) != (pts[0], pts[1])):
                        yield cx, cy


def _all_spots(pts: list, w: float, h: float, wires=()):
    """Every label centre beside a route: each piece's middle, then every 0.1 in along each piece."""
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        mx, my = (ax + bx) / 2, (ay + by) / 2
        if abs(ay - by) < 1e-9:
            yield mx, my + h / 2 + LABEL_OFF
            yield mx, my - h / 2 - LABEL_OFF
        else:
            yield mx + w / 2 + 0.05, my
            yield mx - w / 2 - 0.05, my
    for seg in zip(pts, pts[1:]):
        yield from _spots(seg, w, h)
    yield from _far_spots(pts, w, h, wires)


def place_labels(items: list, blocks: list, wires=(), close=(), strict=False) -> list:
    """Label centres for [(route points, label width, height)], in that order: each by `label_spot` with the ones before it in
    place; then every two labels that still overlap are placed again TOGETHER (two short edges side by side each want the same
    spot: one goes left of the pair, one right, or they are staggered along their wires), each still beside its own wire."""
    taken: list = []
    own = [set(zip(pts, pts[1:])) for pts, _, _ in items]

    def others(i):                                   # strict: every wire but the label's own
        return [seg for seg in wires if seg not in own[i]] if strict else wires
    at = [label_spot(pts, w, h, blocks, taken, others(i), close, strict) for i, (pts, w, h) in enumerate(items)]

    def rect(i, c):
        return (c[0] - items[i][1] / 2, c[1] - items[i][2] / 2, items[i][1], items[i][2])

    def over(a, b) -> bool:
        return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if not over(rect(i, at[i]), rect(j, at[j])):
                continue
            rest = list(blocks) + [rect(k, at[k]) for k in range(len(items)) if k not in (i, j)]

            def cost(k, c):
                r = rect(k, c)
                if strict:
                    return (sum(1 for b in rest if over(r, b)) + _wire_hits(r, others(k), close), 0, abs(c[0] - at[k][0]) + abs(c[1] - at[k][1]))
                return (sum(1 for b in rest if over(r, b)), sum(1 for p, q in wires if _seg_hits(p, q, r)),
                        abs(c[0] - at[k][0]) + abs(c[1] - at[k][1]))
            ci = sorted(((cost(i, c), c) for c in _all_spots(*items[i], list(wires) + list(close))), key=lambda t: t[0])[:40]
            cj = sorted(((cost(j, c), c) for c in _all_spots(*items[j], list(wires) + list(close))), key=lambda t: t[0])[:40]
            best = None
            for (hi, wi, di), a in ci:
                for (hj, wj, dj), b in cj:
                    ra, rb = rect(i, a), rect(j, b)
                    apart = not over((ra[0] - 0.02, ra[1] - 0.02, ra[2] + 0.04, ra[3] + 0.04), rb)      # a hair between them is no gap
                    score = (hi + hj + (not apart), wi + wj, di + dj)
                    if best is None or score < best[0]:
                        best = (score, a, b)
            if best is not None and best[0][0] == 0:
                at[i], at[j] = (round(best[1][0], 4), round(best[1][1], 4)), (round(best[2][0], 4), round(best[2][1], 4))
    return at
