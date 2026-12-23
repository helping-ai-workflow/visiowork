"""Where a connector glued to a whole shape (walking glue: BeginX = _WALKGLUE(...)) is stored until Visio walks it.

Visio picks the side of the shape and routes the connector when it opens the file; the formulas stay as they are. A reader that
evaluates nothing needs stored end points: `walk(a, z, ...)` gives an orthogonal path between the outlines of two boxes. Two boxes
level with each other are joined by one straight piece through the middle of the smaller one (where Visio puts it too), others from
the middle of one side to the middle of another with one or two bends; a spot beside the middle is used where the middle would run
through a box or along another connector. Where one or two bends do not get there, three or four through the gaps beside the boxes do.
A box joined to itself gets a loop beside one side; a box joined to one inside it is left from its inside. Fewest pieces through a box
first, then the other faults (visiowork.vsdx.route._faults), crossings, bends, length."""
from __future__ import annotations

from visiowork.vsdx.route import EPS, MARGIN, NET_GAP, OVERLAP, _clean, _enters_right, _reverses, _seg_cuts

SPOTS = (0.5, 0.25, 0.75)       # where along a side an end may stand, the middle first
SIDES = ((1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0))
CLEAR = 0.15                    # inches beside a box at which a middle piece may run
MIN_PIECE = 0.1                 # inches: a shorter piece reads as a jog (or leaves no room for the arrow head)
MIN_FACE = 0.1                  # two boxes face each other when their sides overlap by this much
LOOP = 0.25                     # how far a loop stands off its box (half a one-line label and some air); LOOP_SIDE at the left / right
LOOP_SIDE = 0.5
LOOP_AT = (0.65, 0.9)           # where along the side a loop leaves and enters (the middle is the other connectors')


def _inside(b, q) -> bool:
    """End q (a box or a fixed point) stands inside box b, off its outline on one side at least."""
    if len(b) != 4:
        return False
    r = q if len(q) == 4 else (*q[0], *q[0])
    if len(q) == 2:
        return b[0] + EPS < r[0] < b[2] - EPS and b[1] + EPS < r[1] < b[3] - EPS
    return b[0] - EPS <= r[0] and b[1] - EPS <= r[1] and b[2] + EPS >= r[2] and b[3] + EPS >= r[3] and tuple(b) != tuple(r)


def _ends(end, f: float, inner: bool = False) -> list:
    """[(point, direction it is left in)] of an end: a fixed point ((x, y), direction), or a box's four sides at fraction f (`inner`: left
    towards its inside)."""
    if len(end) == 2:
        return [(tuple(end[0]), tuple(end[1]))]
    x0, y0, x1, y1 = end
    return [((x1 if d[0] > 0 else x0 if d[0] < 0 else x0 + (x1 - x0) * f, y1 if d[1] > 0 else y0 if d[1] < 0 else y0 + (y1 - y0) * f),
             (-d[0], -d[1]) if inner else d) for d in SIDES]


def _straight(a, z):
    """One straight piece between two boxes (or a box and a fixed point) that face each other, the best spot first."""
    ba, bz = (tuple(e) if len(e) == 4 else (*e[0], *e[0]) for e in (a, z))
    fixed = [e for e in (a, z) if len(e) == 2]
    for i in (0, 1):                                    # 0: vertical piece (x ranges overlap), 1: horizontal
        lo, hi = max(ba[i], bz[i]), min(ba[i + 2], bz[i + 2])
        j = 1 - i
        if _inside(a, z) or _inside(z, a):              # from the box inside to the two sides of the one around it
            (out, q) = (ba, bz) if _inside(a, z) else (bz, ba)
            c = fixed[0][0][i] if fixed else (q[i] + q[i + 2]) / 2
            for p, r in sorted(((out[j], q[j]), (out[j + 2], q[j + 2])), key=lambda e: abs(e[0] - e[1])):
                if out is bz:
                    p, r = r, p
                yield [(c, p), (c, r)] if i == 0 else [(p, c), (r, c)]
            continue
        if bz[j] >= ba[j + 2] - EPS:
            p, q = ba[j + 2], bz[j]
        elif ba[j] >= bz[j + 2] - EPS:
            p, q = ba[j], bz[j + 2]
        else:
            continue
        if fixed:
            at = [fixed[0][0][i]] if lo <= hi + EPS else []
        elif hi - lo < MIN_FACE:
            continue
        else:
            small = min((ba, bz), key=lambda b: b[i + 2] - b[i])
            mid = min(max((small[i] + small[i + 2]) / 2, lo), hi)
            at = [mid] + [lo + (hi - lo) * f for f in SPOTS[1:]]
        for c in at:
            yield [(c, p), (c, q)] if i == 0 else [(p, c), (q, c)]


def _loop(b):
    """A box joined to itself: out of one side and back into it, the label's place (half way) clear of the box."""
    x0, y0, x1, y1 = b
    u, v = (x0 + (x1 - x0) * f for f in LOOP_AT)
    s, t = (y0 + (y1 - y0) * f for f in LOOP_AT)
    for y, o in ((y1, y1 + LOOP), (y0, y0 - LOOP)):
        yield [(u, y), (u, o), (v, o), (v, y)]
    for x, o in ((x1, x1 + LOOP_SIDE), (x0, x0 - LOOP_SIDE)):
        yield [(x, s), (o, s), (o, t), (x, t)]


def _around(a, z, f: float, boxes):
    """Paths of three and four bends through the gaps beside the boxes, for ends that one or two bends do not join. Only legs that run
    through no box are put together."""
    lines = (sorted({c for b in boxes for c in (b[0] - CLEAR, b[2] + CLEAR)}), sorted({c for b in boxes for c in (b[1] - CLEAR, b[3] + CLEAR)}))

    def free(p, q):
        return not any(_seg_cuts(p, q, b) for b in boxes)

    def at(axis, c, d):                                # the point with coordinate c on `axis`, d on the other
        return (c, d) if axis == 0 else (d, c)

    def legs(p, d):                                    # (axis, [coordinates the first leg out of p may stop at])
        i = 0 if d[0] else 1
        return i, [c for c in lines[i] if (c - p[i]) * d[i] > EPS and free(p, at(i, c, p[1 - i]))]
    ends = [[(p, d, *legs(p, d)) for p, d in _ends(e, f, _inside(e, o)) if d[0] or d[1]] for e, o in ((a, z), (z, a))]
    for p, da, i, first in ends[0]:
        for q, dz, k, last in ends[1]:
            for c in first:
                for e in last:
                    if i != k:                         # out along x, in along y (or the other way): one corner in the gaps
                        m = at(i, c, e)
                        if free(at(i, c, p[1 - i]), m) and free(m, at(k, e, q[1 - k])):
                            yield [p, at(i, c, p[1 - i]), m, at(k, e, q[1 - k]), q], da, dz
                        continue
                    for g in lines[1 - i]:             # both along one axis: a row (column) between two columns (rows)
                        m, n = at(i, c, g), at(i, e, g)
                        if free(m, n) and free(at(i, c, p[1 - i]), m) and free(n, at(i, e, q[1 - i])):
                            yield [p, at(i, c, p[1 - i]), m, n, at(i, e, q[1 - i]), q], da, dz


def _bent(a, z, f: float, boxes):
    """L and Z paths between the sides of a and z at fraction f, with their directions."""
    xs = list(dict.fromkeys(x for b in boxes for x in (b[0] - CLEAR, b[2] + CLEAR)))      # a grid repeats its columns and rows
    ys = list(dict.fromkeys(y for b in boxes for y in (b[1] - CLEAR, b[3] + CLEAR)))
    for p, da in _ends(a, f, _inside(a, z)):
        for q, dz in _ends(z, f, _inside(z, a)):
            yield [p, (q[0], p[1]), q], da, dz
            yield [p, (p[0], q[1]), q], da, dz
            if da[1] == 0 and dz[1] == 0:
                for x in [(p[0] + q[0]) / 2] + xs:
                    yield [p, (x, p[1]), (x, q[1]), q], da, dz
            if da[0] == 0 and dz[0] == 0:
                for y in [(p[1] + q[1]) / 2] + ys:
                    yield [p, (p[0], y), (q[0], y), q], da, dz


def _scorer(solid, others):
    """score(p, q) -> (boxes the piece runs through, faults against `others` as route._faults counts them, crossings), each piece once."""
    boxes = [b for b in ((b[0] + MARGIN, b[1] + MARGIN, b[2] - MARGIN, b[3] - MARGIN) for b in solid) if b[0] < b[2] and b[1] < b[3]]
    lines: tuple = ([], [])                             # the horizontal and the vertical pieces: (where, from, to)
    for (ax, ay), (bx, by) in others:
        if abs(ay - by) < EPS:
            lines[0].append((ay, min(ax, bx), max(ax, bx)))
        else:
            lines[1].append((ax, min(ay, by), max(ay, by)))
    known: dict = {}

    def score(p, q):
        got = known.get((p, q))
        if got is not None:
            return got
        i = 0 if abs(p[1] - q[1]) < EPS else 1          # 0: a horizontal piece at height c, 1: a vertical one at x = c
        j = 1 - i
        c, lo, hi = p[j], min(p[i], q[i]), max(p[i], q[i])
        through = sum(1 for b in boxes if b[j] < c < b[j + 2] and lo < b[i + 2] and hi > b[i])
        faults = sum(1 for d, u, v in lines[i] if abs(d - c) < NET_GAP and min(hi, v) - max(lo, u) > OVERLAP)
        cross = 0
        for d, u, v in lines[j]:
            if lo - EPS <= d <= hi + EPS and u - EPS <= c <= v + EPS:
                cross += 1
                if min(abs(d - lo), abs(d - hi), abs(c - u), abs(c - v)) < 1e-4:
                    faults += 1                         # it touches at an end or a corner: reads as a connection
        known[(p, q)] = got = (through, faults, cross)
        return got
    return score


def walk(a, z, obstacles=(), others=()) -> list:
    """The stored path [(x, y), ...] from end a to end z. An end is a box (x0, y0, x1, y1) or a fixed ((x, y), (dx, dy)).
    `obstacles`: boxes it must not cross; `others`: the pieces of the connectors placed before (not run along)."""
    own = [e for e, o in ((a, z), (z, a)) if len(e) == 4 and not _inside(e, o)]         # a box around the other end is crossed inside
    solid = list(obstacles) + own
    score = _scorer(solid, others)
    best = None

    def offer(pts, da=(0.0, 0.0), dz=(0.0, 0.0)):
        nonlocal best
        pts = _clean(pts)
        if len(pts) < 2 or not _enters_right(pts, da, dz) or _reverses(pts):
            return
        seg = [abs(p[0] - q[0]) + abs(p[1] - q[1]) for p, q in zip(pts, pts[1:])]
        jogs = sum(1 for n in seg if n < MIN_PIECE) if len(seg) > 1 else 0
        rest = (len(pts), round(sum(seg), 6))
        if best is not None and best[0][:2] == (0, 0) and rest >= best[0][3:] and best[0][2] == 0:
            return                                      # a clean path at least as short is there already
        through = faults = cross = 0
        for p, q in zip(pts, pts[1:]):
            n, f, c = score(p, q)
            through, faults, cross = through + n, faults + f, cross + c
            if best is not None and (through, faults) > best[0][:2]:
                return
        key = (through, faults + jogs, cross, *rest)
        if best is None or key < best[0]:
            best = (key, pts)
    if len(a) == 4 and tuple(a) == tuple(z):
        for pts in _loop(a):
            offer(pts)
            if best[0][:3] == (0, 0, 0):
                break
        return best[1]
    if len(a) == 4 or len(z) == 4:
        for pts in _straight(a, z):
            offer(pts, *[e[1] if len(e) == 2 else (0.0, 0.0) for e in (a, z)])
            if best is not None and best[0][:2] == (0, 0):
                return best[1]
    for f in SPOTS:
        for pts, da, dz in _bent(a, z, f, solid):
            offer(pts, da, dz)
        if best is not None and best[0][:2] == (0, 0):
            return best[1]
    if best is None or best[0][0]:                       # only through a box so far
        for f in SPOTS:
            for pts, da, dz in _around(a, z, f, solid):
                offer(pts, da, dz)
            if best is not None and best[0][:2] == (0, 0):
                break
    if best is None:                                    # boxes on top of each other: centre to centre is all there is to say
        c = [((e[0] + e[2]) / 2, (e[1] + e[3]) / 2) if len(e) == 4 else tuple(e[0]) for e in (a, z)]
        return [c[0], (c[1][0], c[0][1]), c[1]]
    return best[1]


def straight(a, z) -> bool:
    """Whether one straight piece can join the two ends."""
    return next(_straight(a, z), None) is not None


def middle(pts) -> tuple:
    """The point half way along a path (where Visio puts a connector's label)."""
    seg = [abs(p[0] - q[0]) + abs(p[1] - q[1]) for p, q in zip(pts, pts[1:])]
    left = sum(seg) / 2
    for (p, q), n in zip(zip(pts, pts[1:]), seg):
        if left <= n and n > 0:
            return p[0] + (q[0] - p[0]) * left / n, p[1] + (q[1] - p[1]) * left / n
        left -= n
    return pts[-1]
