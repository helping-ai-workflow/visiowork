"""Stored routes for the edges of a block diagram (`routes: fixed`): orthogonal paths on a 0.05 in grid that pass through no block.

A maze search (A*) per edge, shortest first: a step costs 1, a bend BEND, crossing another edge CROSS, running on top of another
edge OVER (so two edges share a track only when nothing else is possible), running right beside one NEAR, crossing text (a
container title, a strip label) TEXT. An edge leaves and enters a block at right angles, anywhere along a side (the middle is
cheapest); a data edge prefers the sides that face its direction of flow (left / right), so a data path stays one horizontal line.
Block bodies, grown by CLEAR, are never entered."""
from __future__ import annotations

import heapq

STEP = 0.05
CLEAR = 3            # cells kept free around a block (0.15 in): the stub an edge leaves / enters by
BEND, CROSS, OVER, NEAR, TEXT = 14, 6, 80, 5, 4
SIDE, OFF = 40, 1.5  # a data edge on a side that does not face its flow; cells off the middle of the side
DIRS = ((1, 0), (0, 1), (-1, 0), (0, -1))     # E, N, W, S


def _c(v: float) -> int:
    return int(round(v / STEP))


class Router:
    def __init__(self, page: tuple, blocks: dict, texts=()) -> None:
        """page (W, H); blocks id -> (x, y, w, h); texts: rects better not crossed."""
        self.W, self.H = _c(page[0]) + 1, _c(page[1]) + 1
        self.blocks = {k: (_c(x), _c(y), _c(x + w), _c(y + h)) for k, (x, y, w, h) in blocks.items()}
        self.hard = bytearray(self.W * self.H)
        for x0, y0, x1, y1 in self.blocks.values():
            for y in range(max(0, y0 - CLEAR + 1), min(self.H, y1 + CLEAR)):
                a, b = max(0, x0 - CLEAR + 1), min(self.W, x1 + CLEAR)
                self.hard[y * self.W + a:y * self.W + b] = b"\x01" * (b - a)
        self.soft = bytearray(self.W * self.H)
        for x, y, w, h in texts:
            for yy in range(max(0, _c(y)), min(self.H, _c(y + h) + 1)):
                a, b = max(0, _c(x)), min(self.W, _c(x + w) + 1)
                self.soft[yy * self.W + a:yy * self.W + b] = b"\x01" * (b - a)
        self.used = (bytearray(self.W * self.H), bytearray(self.W * self.H))      # horizontal, vertical wire cells

    def _ports(self, rect, flow_dx: int, data: bool, out: bool) -> list:
        """(cell x, cell y, direction index of travel, cost, perimeter point) for every way out of (out) / into a block."""
        x0, y0, x1, y1 = rect
        res = []
        for d, (dx, dy) in enumerate(DIRS):
            horiz = dx != 0
            lo, hi = (y0, y1) if horiz else (x0, x1)
            mid = (lo + hi) / 2
            want = (dx == flow_dx) if out else (dx == -flow_dx)          # travel direction on leaving; the side entered is opposite
            side = 0 if (not data or flow_dx == 0 or (horiz and want)) else SIDE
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

    def route(self, src: str, dst: str, data: bool = True) -> list:
        """Page points src -> dst, or [] when no path exists."""
        a, z = self.blocks[src], self.blocks[dst]
        acx, zcx = (a[0] + a[2]) / 2, (z[0] + z[2]) / 2
        flow = 0 if (a[0] < z[2] and z[0] < a[2]) else (1 if zcx > acx else -1)       # overlapping in x: a vertical hop
        starts = self._ports(a, flow, data, True)
        goals: dict = {}
        for cx, cy, d, cost, p in self._ports(z, flow, data, False):
            k = (cy * self.W + cx) * 4 + d
            if k not in goals or cost < goals[k][0]:
                goals[k] = (cost, p)
        if not starts or not goals:
            return []
        gx0, gy0, gx1, gy1 = z[0] - CLEAR, z[1] - CLEAR, z[2] + CLEAR, z[3] + CLEAR

        def h(x, y):
            return max(gx0 - x, 0, x - gx1) + max(gy0 - y, 0, y - gy1)
        W, hard, soft, (uh, uv) = self.W, self.hard, self.soft, self.used
        best, prev, heap = {}, {}, []
        for cx, cy, d, cost, p in starts:
            k = (cy * W + cx) * 4 + d
            if cost < best.get(k, 1e18):
                best[k] = cost
                prev[k] = ("start", p)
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


def route_all(page: tuple, blocks: dict, edges: list, texts=()) -> dict:
    """edges: [(key, src id, dst id, is data)] -> {key: [page points]} (a key is missing when no path was found).
    Data edges first, short before long, so the data paths get the straight tracks."""
    r = Router(page, blocks, texts)

    def length(e):
        a, z = blocks[e[1]], blocks[e[2]]
        return abs(a[0] + a[2] / 2 - z[0] - z[2] / 2) + abs(a[1] + a[3] / 2 - z[1] - z[3] / 2)
    out = {}
    for e in sorted(edges, key=lambda e: (not e[3], length(e))):
        pts = r.route(e[1], e[2], e[3])
        if pts:
            out[e[0]] = pts
    return out


def label_spot(pts: list, w: float, h: float, blocks: list, taken: list) -> tuple:
    """Centre of a w x h label beside the route: above a horizontal piece, right of a vertical one, on the longest piece where the
    label overlaps no block and no label placed before; else the middle of the longest piece."""
    segs = sorted(zip(pts, pts[1:]), key=lambda s: -(abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1])))

    def clash(r):
        return any(r[0] < b[0] + b[2] and b[0] < r[0] + r[2] and r[1] < b[1] + b[3] and b[1] < r[1] + r[3] for b in list(blocks) + taken)
    cands = []
    for (ax, ay), (bx, by) in segs:
        for f in (0.5, 0.3, 0.7, 0.15, 0.85):
            mx, my = ax + (bx - ax) * f, ay + (by - ay) * f
            if abs(ay - by) < 1e-9:
                cands += [(mx, my + h / 2 + 0.04), (mx, my - h / 2 - 0.04)]
            else:
                cands += [(mx + w / 2 + 0.06, my), (mx - w / 2 - 0.06, my)]
    for cx, cy in cands:
        r = (cx - w / 2, cy - h / 2, w, h)
        if not clash(r):
            taken.append(r)
            return (round(cx, 4), round(cy, 4))
    cx, cy = cands[0]
    taken.append((cx - w / 2, cy - h / 2, w, h))
    return (round(cx, 4), round(cy, 4))
