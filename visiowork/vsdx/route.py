"""Orthogonal connector routes for a generated page (what the file stores until Visio re-routes its dynamic connectors).

`route(a, z, da, dz, obstacles, taken)`: a path a -> z of horizontal / vertical pieces that
* leaves `a` along its pin direction `da` and enters `z` against `dz` (a side pin horizontally, a top / bottom pin vertically),
* passes through no obstacle (part bodies, shrunk by a margin; the bodies holding a or z are obstacles too, except for the pin's own
  lead, so a route never cuts through its own part),
* does not run on top of a segment of the same net already routed (`taken`),
with the fewest bends, then the shortest. Candidates: straight, one bend, a Z through a free column / row, a U around. Without a free
candidate the straight / Z preview route is returned (the lint then reports it)."""
from __future__ import annotations

EPS = 1e-6
STUB = 0.15          # the first / last piece runs at least this far along the pin direction
MARGIN = 0.03        # an obstacle is the part body shrunk by this (a wire may touch an edge, not cross the inside)
OVERLAP = 0.05       # collinear overlap with a same-net segment longer than this is refused
NET_GAP = 0.1        # two different nets' parallel pieces closer than this (over more than OVERLAP) read as one doubled wire


def _seg_cuts(p, q, box) -> bool:
    x0, y0, x1, y1 = box[0] + MARGIN, box[1] + MARGIN, box[2] - MARGIN, box[3] - MARGIN
    if x0 >= x1 or y0 >= y1:
        return False
    (ax, ay), (bx, by) = p, q
    if abs(ay - by) < EPS:                     # horizontal
        return y0 < ay < y1 and min(ax, bx) < x1 and max(ax, bx) > x0
    if abs(ax - bx) < EPS:                     # vertical
        return x0 < ax < x1 and min(ay, by) < y1 and max(ay, by) > y0
    return True


def _overlap(p, q, r, s) -> float:
    (ax, ay), (bx, by), (cx, cy), (dx, dy) = p, q, r, s
    if abs(ay - by) < EPS and abs(cy - dy) < EPS and abs(ay - cy) < EPS:
        return min(max(ax, bx), max(cx, dx)) - max(min(ax, bx), min(cx, dx))
    if abs(ax - bx) < EPS and abs(cx - dx) < EPS and abs(ax - cx) < EPS:
        return min(max(ay, by), max(cy, dy)) - max(min(ay, by), min(cy, dy))
    return 0.0


def _clean(pts) -> list:
    out = []
    for p in pts:
        p = (round(p[0], 6), round(p[1], 6))
        if out and abs(out[-1][0] - p[0]) < EPS and abs(out[-1][1] - p[1]) < EPS:
            continue
        out.append(p)
    # drop collinear middle points
    i = 1
    while i < len(out) - 1:
        (ax, ay), (bx, by), (cx, cy) = out[i - 1], out[i], out[i + 1]
        if (abs(ax - bx) < EPS and abs(bx - cx) < EPS) or (abs(ay - by) < EPS and abs(by - cy) < EPS):
            out.pop(i)
        else:
            i += 1
    return out


def _touch(p, q, r, s):
    """The point where axis-parallel segments p-q and r-s meet (cross or touch), else None (collinear overlaps are _overlap's)."""
    ph, rh = abs(p[1] - q[1]) < EPS, abs(r[1] - s[1]) < EPS
    if ph == rh:
        return None
    (h0, h1), (v0, v1) = ((p, q), (r, s)) if ph else ((r, s), (p, q))
    x, y = v0[0], h0[1]
    if min(h0[0], h1[0]) - EPS <= x <= max(h0[0], h1[0]) + EPS and min(v0[1], v1[1]) - EPS <= y <= max(v0[1], v1[1]) + EPS:
        return x, y
    return None


def near_parallel(p, q, r, s, gap: float = NET_GAP) -> float:
    """Length over which axis-parallel pieces p-q and r-s run side by side closer than `gap` (0 when they do not)."""
    ph, rh = abs(p[1] - q[1]) < EPS, abs(r[1] - s[1]) < EPS
    pv, rv = abs(p[0] - q[0]) < EPS, abs(r[0] - s[0]) < EPS
    if ph and rh and not (pv or rv) and abs(p[1] - r[1]) < gap:
        return min(max(p[0], q[0]), max(r[0], s[0])) - max(min(p[0], q[0]), min(r[0], s[0]))
    if pv and rv and not (ph or rh) and abs(p[0] - r[0]) < gap:
        return min(max(p[1], q[1]), max(r[1], s[1])) - max(min(p[1], q[1]), min(r[1], s[1]))
    return 0.0


def _contact(pts, i, r, s) -> bool:
    """Piece i of route pts touches segment r-s at one of the route's own corners / ends, or at r-s's ends: a contact that reads as
    a T (a proper crossing of two straight runs reads as a crossing and is fine)."""
    p, q = pts[i], pts[i + 1]
    t = _touch(p, q, r, s)
    if t is None:
        return False

    def at(u, v):
        return abs(u[0] - v[0]) + abs(u[1] - v[1]) < 1e-4
    return at(t, p) or at(t, q) or at(t, r) or at(t, s)


def _faults(pts, obstacles, taken, others=()) -> int:
    """How wrong a route is: pieces through an obstacle, pieces on top of a same-net wire, and points where it touches / crosses a
    same-net wire away from its own two ends (an implicit T without a dot). 0 = a clean route."""
    a, z = pts[0], pts[-1]
    n = 0
    for p, q in zip(pts, pts[1:]):
        if abs(p[0] - q[0]) > EPS and abs(p[1] - q[1]) > EPS:
            return 10 ** 6
        n += sum(1 for b in obstacles if _seg_cuts(p, q, b))
        n += sum(1 for r, s in taken if _overlap(p, q, r, s) > OVERLAP)
        for r, s in taken:
            t = _touch(p, q, r, s)
            if t is not None and abs(t[0] - a[0]) + abs(t[1] - a[1]) > EPS and abs(t[0] - z[0]) + abs(t[1] - z[1]) > EPS:
                n += 1
    for i, (p, q) in enumerate(zip(pts, pts[1:])):       # other nets: no doubled line, no contact that reads as a connection
        for r, s in others:
            if near_parallel(p, q, r, s) > OVERLAP:
                n += 1
            elif _contact(pts, i, r, s):
                n += 1
    return n


def _ok(pts, obstacles, taken) -> bool:
    return _faults(pts, obstacles, taken) == 0


def _horizontal(d) -> bool:
    return abs(d[0]) >= abs(d[1])


def _candidates(a, z, da, dz, obstacles, others=()):
    (ax, ay), (zx, zy) = a, z
    lo_x, hi_x, lo_y, hi_y = min(ax, zx) - 1, max(ax, zx) + 1, min(ay, zy) - 1, max(ay, zy) + 1
    # columns / rows a clear gap beside the other nets' pieces nearby (a route can step aside instead of running along one)
    side_x = {round(r[0] + d, 4) for r, s in others if abs(r[0] - s[0]) < EPS and lo_x <= r[0] <= hi_x for d in (-0.15, 0.15)}
    side_y = {round(r[1] + d, 4) for r, s in others if abs(r[1] - s[1]) < EPS and lo_y <= r[1] <= hi_y for d in (-0.15, 0.15)}
    xs = sorted({round(x, 4) for b in obstacles for x in (b[0] - 0.1, b[2] + 0.1)} | {round((ax + zx) / 2, 4), round(ax, 4), round(zx, 4)}
                | side_x)
    ys = sorted({round(y, 4) for b in obstacles for y in (b[1] - 0.1, b[3] + 0.1)} | {round((ay + zy) / 2, 4), round(ay, 4), round(zy, 4)}
                | side_y)
    sa = (ax + (da[0] or 0) * STUB, ay + (da[1] or 0) * STUB)
    sz = (zx + (dz[0] or 0) * STUB, zy + (dz[1] or 0) * STUB)
    yield [a, z]
    yield [a, (zx, ay), z]
    yield [a, (ax, zy), z]
    mid = (ax + zx) / 2
    for mx in sorted(xs, key=lambda x: abs(x - mid)):          # a Z through a column
        yield [a, (mx, ay), (mx, zy), z]
    midy = (ay + zy) / 2
    for my in sorted(ys, key=lambda y: abs(y - midy)):         # a Z through a row (with the pin stubs)
        yield [a, sa, (sa[0], my), (sz[0], my), sz, z]
        yield [a, (ax, my), (zx, my), z]
    for mx in xs:                                              # a U: out of a, along a row, down a column, into z
        for my in ys:
            yield [a, sa, (sa[0], my), (mx, my), (mx, sz[1]), sz, z]


def _enters_right(pts, da, dz) -> bool:
    """The first piece leaves a along da, the last enters z against dz (for a pin with a direction)."""
    def along(p, q, d):
        if not (d[0] or d[1]):
            return True
        if _horizontal(d):
            return abs(p[1] - q[1]) < EPS and (q[0] - p[0]) * d[0] > 0
        return abs(p[0] - q[0]) < EPS and (q[1] - p[1]) * d[1] > 0
    if len(pts) < 2:
        return True
    return along(pts[0], pts[1], da) and along(pts[-1], pts[-2], dz)


def _reverses(pts) -> bool:
    """A piece that runs back along the previous one (a U-turn on the spot)."""
    for p, q, r in zip(pts, pts[1:], pts[2:]):
        d1, d2 = (q[0] - p[0], q[1] - p[1]), (r[0] - q[0], r[1] - q[1])
        if (abs(d1[1]) < EPS and abs(d2[1]) < EPS and d1[0] * d2[0] < 0) or (abs(d1[0]) < EPS and abs(d2[0]) < EPS and d1[1] * d2[1] < 0):
            return True
    return False


def route(a, z, da, dz, obstacles, taken=(), others=()) -> list:
    """The clean route with the fewest bends, then the shortest; without a clean one, the candidate with the fewest faults (never the
    preview's blind guess). `taken`: the pieces of this net routed so far; `others`: those of the other nets (kept NET_GAP away)."""
    best = fallback = None
    for c in _candidates(a, z, da, dz, obstacles, others):
        pts = _clean(c)
        if len(pts) < 2 or not _enters_right(pts, da, dz) or _reverses(pts):
            continue
        f = _faults(pts, obstacles, taken, others)
        key = (len(pts), sum(abs(p[0] - q[0]) + abs(p[1] - q[1]) for p, q in zip(pts, pts[1:])))
        if f == 0:
            if best is None or key < best[0]:
                best = (key, pts)
                if len(pts) <= 3:
                    break
        elif fallback is None or (f, key) < fallback[0]:
            fallback = ((f, key), pts)
    if best is not None:
        return best[1]
    if fallback is not None:
        return fallback[1]
    from visiowork.preview import _route as blind
    return _clean(blind(a, z, da, dz))
