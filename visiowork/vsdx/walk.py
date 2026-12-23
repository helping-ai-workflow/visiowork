"""Where a connector glued to a whole shape (walking glue: BeginX = _WALKGLUE(...)) is stored until Visio walks it.

Visio picks the side of the shape and routes the connector when it opens the file; the formulas stay as they are. A reader that
evaluates nothing needs stored end points: `walk(a, z, ...)` gives an orthogonal path between the outlines of two boxes. Two boxes
level with each other are joined by one straight piece through the middle of the smaller one (where Visio puts it too), others from
the middle of one side to the middle of another with one or two bends; a spot beside the middle is used where the middle would run
through a box or along another connector. Fewest faults first (visiowork.vsdx.route._faults), then crossings, bends, length."""
from __future__ import annotations

from visiowork.vsdx.route import EPS, _clean, _enters_right, _faults, _reverses, _touch

SPOTS = (0.5, 0.25, 0.75)       # where along a side an end may stand, the middle first
SIDES = ((1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0))
CLEAR = 0.15                    # inches beside a box at which a middle piece may run
MIN_PIECE = 0.1                 # inches: a shorter piece reads as a jog (or leaves no room for the arrow head)
MIN_FACE = 0.1                  # two boxes face each other when their sides overlap by this much


def _ends(end, f: float) -> list:
    """[(point, outward direction)] of an end: a fixed point ((x, y), direction), or a box's four sides at fraction f."""
    if len(end) == 2:
        return [(tuple(end[0]), tuple(end[1]))]
    x0, y0, x1, y1 = end
    return [((x1 if d[0] > 0 else x0 if d[0] < 0 else x0 + (x1 - x0) * f, y1 if d[1] > 0 else y0 if d[1] < 0 else y0 + (y1 - y0) * f), d)
            for d in SIDES]


def _straight(a, z):
    """One straight piece between two boxes (or a box and a fixed point) that face each other, the best spot first."""
    ba, bz = (tuple(e) if len(e) == 4 else (*e[0], *e[0]) for e in (a, z))
    fixed = [e for e in (a, z) if len(e) == 2]
    for i in (0, 1):                                    # 0: vertical piece (x ranges overlap), 1: horizontal
        lo, hi = max(ba[i], bz[i]), min(ba[i + 2], bz[i + 2])
        j = 1 - i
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


def _bent(a, z, f: float, boxes):
    """L and Z paths between the sides of a and z at fraction f, with their directions."""
    xs = [x for b in boxes for x in (b[0] - CLEAR, b[2] + CLEAR)]
    ys = [y for b in boxes for y in (b[1] - CLEAR, b[3] + CLEAR)]
    for p, da in _ends(a, f):
        for q, dz in _ends(z, f):
            yield [p, (q[0], p[1]), q], da, dz
            yield [p, (p[0], q[1]), q], da, dz
            if da[1] == 0 and dz[1] == 0:
                for x in [(p[0] + q[0]) / 2] + xs:
                    yield [p, (x, p[1]), (x, q[1]), q], da, dz
            if da[0] == 0 and dz[0] == 0:
                for y in [(p[1] + q[1]) / 2] + ys:
                    yield [p, (p[0], y), (q[0], y), q], da, dz


def walk(a, z, obstacles=(), others=()) -> list:
    """The stored path [(x, y), ...] from end a to end z. An end is a box (x0, y0, x1, y1) or a fixed ((x, y), (dx, dy)).
    `obstacles`: boxes it must not cross; `others`: the pieces of the connectors placed before (not run along)."""
    own = [e for e in (a, z) if len(e) == 4]
    solid = list(obstacles) + own
    best = None

    def offer(pts, da=(0.0, 0.0), dz=(0.0, 0.0)):
        nonlocal best
        pts = _clean(pts)
        if len(pts) < 2 or not _enters_right(pts, da, dz) or _reverses(pts):
            return
        seg = [abs(p[0] - q[0]) + abs(p[1] - q[1]) for p, q in zip(pts, pts[1:])]
        jogs = sum(1 for n in seg if n < MIN_PIECE) if len(seg) > 1 else 0
        rest = (len(pts), round(sum(seg), 6))
        if best is not None and best[0][:2] == (0, 0) and rest >= best[0][2:]:
            return                                      # a clean path at least as short is there already
        cross = sum(1 for p, q in zip(pts, pts[1:]) for u, v in others if _touch(p, q, u, v) is not None)
        key = (_faults(pts, solid, (), others) + jogs, cross, *rest)
        if best is None or key < best[0]:
            best = (key, pts)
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
