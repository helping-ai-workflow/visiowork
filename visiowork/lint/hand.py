"""Pages a person drew in Visio (or another program wrote), and what is checked on them.

`is_foreign(page)`: nothing on the page comes from visiowork. ONE visiowork shape makes it an ordinary page, judged by every rule as
before: a damaged generated page must not escape its rules by looking hand-drawn. What marks a shape (nested in a group or not):
  * a master of the shipped stencil. Names nobody else uses (WaveBlock, WaveLane ...) count by themselves. Names other stencils have too
    (INV, AND2, DFF, PortIn, SYNC2, Text, Module, gate ...) count with visiowork's own cell `User.One`, which every master of the stencil
    has; "Dynamic connector" is Visio's own and never counts. `User.One` on any other shape is somebody else's cell;
  * Shape Data visiowork writes: a row of MARK_BLOCK (BkKind, BkId ...) or of MARK_DATA (Net, Scope, Role, DomainColor ...), spelled exactly
    so. Its rows Box and Lane are everyday words and never stand alone, so they do not count. Net, Scope and Role are words others may use
    too: such a page is then judged as an ordinary one, the safe side;
  * the User cell IsWD (a waveform diagram's frame, which has no master), or the cells TL, Go and PX together (WAVE_CELLS: a waveform's cell);
  * the name of a master nobody else uses on the shape itself: a waveform's cells are stored without a master ("WaveBlock.35").
(tests/unit/test_lint_hand_cases.py takes each kind of mark from every generated fixture.)
A generated page that lost its master links, its Shape Data or its User cells (one of the three, on every shape) is still told by the
others. A page with no shape at all is not foreign (nothing on it was drawn by anybody).

Free pages (runner.is_free: no 2-D shape has a master) are another question: a page can be free and foreign (a state diagram of plain
shapes), free and ordinary (plain shapes and one wire with Shape Data Net), or foreign and not free (Visio's own Box, Circle ...).

The rules below run on foreign pages only: C001 / C004 / C005 through the `hand_drawn` key of rules.common.yaml, C008 - C013 from
rules.hand.yaml, D004 from check.py. C014 (rules.file.yaml: a damaged master) runs on every page.
They judge vsdx/drawn.py's page: what is shown, in paper inches. A page read through COM has no such geometry, nor the shapes
inside its groups (a generated page whose every shape was grouped is not recognised there): only C001, C004, C005 and C012 judge it, on
the audit model."""
from __future__ import annotations

import math
import re

from visiowork.vsdx.drawn import LETTERS, _at, drawn
from visiowork.vsdx.read import provisional
from visiowork.vsdx.xml import V
from .common import _v

# masters of stencil/visiowork.vssx (tests/unit/test_lint_hand.py compares the two lists)
OWN_MASTERS = {"WaveEdge", "WaveSpan", "WaveBlock", "WaveFrame", "WaveHeader", "WaveName", "WaveBlockPhase", "WaveLane", "WaveTail",
               "WaveDiagram"}
PLAIN_MASTERS = {"Text", "Module", "port", "gate", "ff", "junction", "DFF", "DFF-CLR", "DFF-SET", "DFFE", "AND2", "NAND2", "OR2", "NOR2",
                 "XOR2", "XNOR2", "INV", "BUF", "PortIn", "PortOut", "PortInOut", "SYNC2", "SYNC3", "sync_cell"}
MARK_DATA = {"Net", "Scope", "Role", "DomainColor", "BoxParent", "LabelKey", "LabelAt", "UnitNs", "BlockOf", "NetRole"}
# the Shape Data of a block figure's shapes (tests/unit/test_lint_hand_cases.py compares it with what visiowork/block writes)
MARK_BLOCK = {"BkAt", "BkBandDir", "BkBus", "BkCell", "BkClass", "BkDiagram", "BkDir", "BkEdge", "BkFill", "BkFlow", "BkGated", "BkGrid", "BkId",
              "BkIn", "BkKind", "BkLabel", "BkLane", "BkLayout", "BkLeft", "BkLink", "BkName", "BkNote", "BkOwner", "BkPeer", "BkPort", "BkRight",
              "BkRole", "BkShared", "BkShowId", "BkSide", "BkTo"}

WAVE_CELLS = {"TL", "Go", "PX"}        # User cells every cell, name and tail of a waveform has; one of them alone may be anybody's

LABEL_HIT = 0.04        # C008 / D004: inches along a line of text that may be covered (half of a shorter one)
LETTER_HIT = (0.008, 0.05, 0.15)        # C008 / D004: how much of the height of its letters may be: inches, or this share of large type, at
                                        # most that share of small type (a text between two lines of another covers 0.18)
FRAME_SHARE = 0.25      # C008: a box whose inner boxes take this share of it is a frame round them, not a block with an icon in it
FRAME_BLOCK = (0.4, 0.2)        # C008: so is a box round one of this size (longer, shorter side) that has a text or a line glued to it, unless
                                # the box is a block itself: its own text stands in the middle of it (_named_block). A wire that leaves
                                # one of this size has its label on the ground of the box round it (_own_ground)
MIDDLE = 1 / 3          # C008: the share of a box's height and width that is its middle; a text whose centre stands outside it is a heading
AT_BORDER = 0.05        # C008: an end this close to the outline of the shape it is glued to stands on its border
PIN_TOL = 0.01          # C009
GLUE_TOL = 0.02         # C010
GAP, GAP_RUN = 0.2, 0.05        # C011: closer than GAP over more than GAP_RUN
SAME_LINE = 0.01        # C011: two pieces this close lie on each other
OFF_PAGE = 0.05         # C013
NEST = 0.02             # C004: inches a box may stick out of the box it stands in, or into its neighbour


# ---------------------------------------------------------------- whose page is it
def _marked(master, data, user, called) -> bool:
    name, called = (re.sub(r"\.\d+$", "", n or "") for n in (master, called))      # Visio numbers a second one of a name: "WaveBlock.35"
    if name in OWN_MASTERS or called in OWN_MASTERS or "IsWD" in user or WAVE_CELLS <= set(user) or name in PLAIN_MASTERS and "One" in user:
        return True
    return bool((MARK_DATA | MARK_BLOCK) & set(data))


def _marked_inside(page) -> bool:
    """A visiowork shape inside a group (the audit model holds top-level shapes only)."""
    src = page.__dict__.get("_source")
    if src is None:
        return False
    pkg = src.pkg

    def rows(el, sec) -> list:
        return [r.get("N") for s in el.findall(V + "Section") if s.get("N") == sec for r in s.findall(V + "Row") if r.get("N")]
    for el, parent, mid in pkg.page_shapes(src.index):
        if parent is None:
            continue
        m = pkg.masters.get(el.get("Master"))
        src_els = [el]
        if m is not None:
            src_els.append(m[2])
        elif el.get("MasterShape") is not None and mid in pkg.masters and el.get("MasterShape") in pkg.masters[mid][1]:
            src_els.append(pkg.masters[mid][1][el.get("MasterShape")])
        if _marked(m[0] if m else None, [k for e in src_els for k in rows(e, "Property")], [k for e in src_els for k in rows(e, "User")],
                   el.get("NameU") or el.get("Name")):
            return True
    return False


def is_foreign(page) -> bool:
    """Nothing on the page comes from visiowork (see the module's text). An empty page is not foreign."""
    if not page.shapes or any(_marked(s.master, s.data, s.user, s.name) for s in page.shapes.values()):
        return False
    # a model without a file behind it (simulated, or JSON) carries no User cells: there the stencil's name has to do
    if "_source" not in page.__dict__ and any(re.sub(r"\.\d+$", "", s.master or "") in PLAIN_MASTERS and not s.user
                                              for s in page.shapes.values()):
        return False
    return not _marked_inside(page)


# ---------------------------------------------------------------- geometry
def _extent(pts) -> tuple:
    return min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts)


def _clip(pts, a, n) -> list:
    """The part of polygon `pts` on the side of the line through `a` that n points to."""
    out = []
    for i, q in enumerate(pts):
        p = pts[i - 1]
        dp, dq = ((r[0] - a[0]) * n[0] + (r[1] - a[1]) * n[1] for r in (p, q))
        if (dp >= 0) != (dq >= 0):
            t = dp / (dp - dq)
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
        if dq >= 0:
            out.append(q)
    return out


def _area(pts) -> float:
    return abs(sum(pts[i - 1][0] * q[1] - q[0] * pts[i - 1][1] for i, q in enumerate(pts))) / 2


def _hull(pts) -> list:
    pts = sorted({(round(x, 6), round(y, 6)) for x, y in pts})
    if len(pts) < 3:
        return pts

    def half(ps):
        h: list = []
        for q in ps:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (q[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(q)
        return h[:-1]
    return half(pts) + half(pts[::-1])


def _common(poly, convex) -> list:
    """The part of `poly` inside the convex polygon `convex` (counter-clockwise or not)."""
    ring = convex
    if sum(ring[i - 1][0] * q[1] - q[0] * ring[i - 1][1] for i, q in enumerate(ring)) < 0:
        ring = ring[::-1]
    out = list(poly)
    for i, b in enumerate(ring):
        a = ring[i - 1]
        out = _clip(out, a, (a[1] - b[1], b[0] - a[0]))
        if len(out) < 3:
            return []
    return out


def _covered(poly, rect):
    """What `poly` covers of the (possibly turned) rectangle `rect`: ((from, to) along its width, (from, to) up its height), None when nothing."""
    c = _common(poly, rect)
    if len(c) < 3 or _area(c) < 1e-6:
        return None
    (ax, ay), (bx, by), _, (dx, dy) = rect
    out = []
    for ux, uy in ((bx - ax, by - ay), (dx - ax, dy - ay)):
        n = math.hypot(ux, uy) or 1.0
        t = [((q[0] - ax) * ux + (q[1] - ay) * uy) / n for q in c]
        out.append((min(t), max(t)))
    return out


def _bite(poly, rect, tol: float):
    """How far `poly` reaches into `rect`, along the rectangle's sides: (width, height) when both are over `tol`, else None. Upright boxes:
    the overlap in x and in y."""
    c = _covered(poly, rect)
    if c is None:
        return None
    w, h = (q - p for p, q in c)
    return (w, h) if min(w, h) > tol else None


def _hit(polys, text, touch: bool = False):
    """((width, height), line) of the line of `text` that one of `polys` covers most; None when its letters are clear (LABEL_HIT, LETTER_HIT;
    `touch`: when nothing of them is covered). What is judged is the band the letters stand in, not the line spacing round it, at every type
    size; the size returned is what is covered of the whole line. Line by line, each as wide as its own letters; a text that lies between two
    lines covers a part of both, so what it covers counts together."""
    best, much = None, 0.0
    for (said, rect), (_, band) in zip(text.parts, text.letters):
        wide = 0.0 if touch else min(LABEL_HIT, math.dist(band[0], band[1]) / 2)
        spans = [(c, p) for c, p in ((_covered(p, band), p) for p in polys) if c and c[0][1] - c[0][0] > wide]
        if not spans:
            continue
        top, high = -math.inf, 0.0
        for lo, hi in sorted(c[1] for c, _ in spans):
            high += max(hi - max(lo, top), 0.0)
            top = max(top, hi)
        tall = math.dist(band[0], band[3])
        much += high / min(max(LETTER_HIT[0], LETTER_HIT[1] * tall), LETTER_HIT[2] * tall)              # over 1: too much
        size = max(((c[0][1] - c[0][0], c[1][1] - c[1][0]) for c in (_covered(p, rect) for _, p in spans)), key=lambda s: s[0] * s[1])
        if best is None or size[0] * size[1] > best[0][0] * best[0][1]:
            best = size, said
    return best if much > (0.0 if touch else 1.0) else None


def _ring(b) -> list:
    return [(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3])]


def _apart(a, b, tol: float = 0.0) -> bool:
    return a[2] - b[0] <= tol or b[2] - a[0] <= tol or a[3] - b[1] <= tol or b[3] - a[1] <= tol


def _within(i, o, tol: float = NEST) -> bool:
    return i[0] >= o[0] - tol and i[1] >= o[1] - tol and i[2] <= o[2] + tol and i[3] <= o[3] + tol


def _pieces(s) -> list:
    return [(a, b, st) for p in s.paths for a, b, st in zip(p.pts, p.pts[1:], p.straight)]


def _inside_len(a, b, rect) -> float:
    """Length of segment a-b inside a convex polygon."""
    ring = rect if sum(rect[i - 1][0] * q[1] - q[0] * rect[i - 1][1] for i, q in enumerate(rect)) >= 0 else rect[::-1]
    t0, t1 = 0.0, 1.0
    for i, q in enumerate(ring):
        p = ring[i - 1]
        n = (p[1] - q[1], q[0] - p[0])
        da, db = ((r[0] - p[0]) * n[0] + (r[1] - p[1]) * n[1] for r in (a, b))
        if da < 0 and db < 0:
            return 0.0
        if da < 0:
            t0 = max(t0, da / (da - db))
        elif db < 0:
            t1 = min(t1, da / (da - db))
    return max(t1 - t0, 0.0) * math.dist(a, b)


# ---------------------------------------------------------------- what a message calls a shape
def _short(text: str, n: int = 40) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= n else t[: n - 3] + "..."


def _name(s, what: str | None = None) -> str:
    what = what or ("outline shape" if s.one_d and s.outline else "line" if s.one_d else "box" if s.paths else "group" if s.kids else "text")
    return f"{what} {s.id}" + (f" {_short(s.text)!r}" if s.text else "")


def _say(pg, msg: str, ids, model_page):
    return _v(f"page {pg.name!r}: {msg}", ids, model_page.index)


def _each(doc):
    for p in doc.pages:
        yield p, drawn(p)


def _is_line(s) -> bool:
    return s.one_d and not s.outline and (s.shown or s.unrouted)


def _stray(pg, s) -> bool:
    return not s.text and not any((s.id, e) in pg.glue for e in ("begin", "end"))


def _place(s) -> str:
    """Where a line runs."""
    pts = [q for p in s.paths for q in p.pts] or list(getattr(s, "ends", ()))
    return f" from {s.at(pts[0])} to {s.at(pts[-1])}" if pts else ""


# ---------------------------------------------------------------- C001, C004, C005 on a foreign page
def c001(doc, ctx) -> list:
    """A line with an end that is not glued (one finding a line). Not a drawn outline (a block arrow has no ends to glue), not a line
    C012 reports, not a line inside a group (it moves with the group)."""
    out = []
    for p, pg in _each(doc):
        for s in pg.tops:
            if not _is_line(s) or _stray(pg, s):
                continue
            free = [e for e in ("begin", "end") if (s.id, e) not in pg.glue]
            if free:
                ends = dict(zip(("begin", "end"), getattr(s, "ends", ())))
                where = " and ".join(f"{e}" + (f" at {s.at(ends[e])}" if ends else "") for e in free)
                out.append(_say(pg, f"{_name(s)}: its {where} {'is' if len(free) == 1 else 'are'} not glued to a shape", [s.id], p))
    return out


def _solid(s) -> list:
    """The page polygons a top-level 2-D shape covers (a group: its box)."""
    return s.bodies or ([_ring(s.box)] if s.kids and s.box else [])


def _overlap(x, y):
    """(width, height) two outlines have in common, None when that is no more than NEST. Clipping needs a convex outline, so each is clipped by the
    other's hull and the smaller answer counts: right as long as one of the two is convex (a box in the notch of an L is clear of it)."""
    both = [_bite(c, _ring(_extent(c)), NEST) if len(c) > 2 else None for c in (_common(x, _hull(y)), _common(y, _hull(x)))]
    return min(both) if all(both) else None


def _copy(a, b) -> bool:
    """Two boxes of one size and one text on the same spot: C004 reports them, D004 does not repeat it."""
    if a.parent or b.parent or a.one_d or b.one_d or not a.text or a.text != b.text:
        return False
    pa, pb = ([q for r in _solid(s) for q in r] for s in (a, b))
    return bool(pa and pb) and _within(_extent(pa), _extent(pb)) and _within(_extent(pb), _extent(pa))


def c004(doc, ctx) -> list:
    """Two boxes that overlap in part. A box inside another is a drawing of nesting, not a defect; a text without a box is no box. Two of one
    size and one text on the same spot are a copy somebody left on its original."""
    out = []
    for p, pg in _each(doc):
        boxes = [(s, _solid(s)) for s in pg.tops if not s.one_d and s.shown]
        boxes = [(s, b, _extent([q for r in b for q in r])) for s, b in boxes if b]
        boxes = [x for x in boxes if max(x[2][2] - x[2][0], x[2][3] - x[2][1]) > 0.1]            # a dot on a border is a dot
        for i, (a, pa, ba) in enumerate(boxes):
            for b, pb, bb in boxes[i + 1:]:
                if not _apart(ba, bb) and _copy(a, b):
                    out.append(_say(pg, f"{_name(a)} and {_name(b)} lie on each other at {a.at(ba[:2])}: a copy left on its original?",
                                    [a.id, b.id], p))
                    continue
                if _apart(ba, bb, NEST) or _within(ba, bb) or _within(bb, ba):
                    continue
                bite = max((r for r in (_overlap(x, y) for x in pa for y in pb) if r), default=None)
                if bite:
                    x, y = max(ba[0], bb[0]), max(ba[1], bb[1])
                    out.append(_say(pg, f"{_name(a)} and {_name(b)} overlap by {bite[0]:.2f} x {bite[1]:.2f} in near {a.at((x, y))}",
                                    [a.id, b.id], p))
    return out


def c005(doc, ctx) -> list:
    """A 2-D shape drawn past the edge of the page (as drawn: turned shapes included)."""
    from .common import EPS
    out = []
    for p, pg in _each(doc):
        for s in pg.tops:
            b = s.box if not s.one_d and s.shown else None
            if b and not _within(b, (0.0, 0.0, pg.width, pg.height), EPS):
                out.append(_say(pg, f"{_name(s)} extends outside the page: it covers {s.at(b[:2])} to {s.at(b[2:])}, the page is "
                                    f"{p.width:g} x {p.height:g} in", [s.id], p))
    return out


# ---------------------------------------------------------------- C008 / D004: texts
def _named_block(s) -> bool:
    """The shape's own text stands in the middle of it, as a block's name does: whatever small things it holds, it is a block. A heading
    stands at its top, its bottom or one of its sides, a caption outside it. Measured across the lines of the text and along them."""
    if s.text_box is None or not s.bodies:
        return False
    a, b, _, d = s.text_box.rect
    for q in (b, d):
        n = math.dist(a, q) or 1.0
        ux, uy = (q[0] - a[0]) / n, (q[1] - a[1]) / n
        box, text = ([p[0] * ux + p[1] * uy for p in pts] for pts in ([p for r in s.bodies for p in r], [p for _, r in s.text_box.parts for p in r]))
        if abs(min(text) + max(text) - min(box) - max(box)) / 2 > (max(box) - min(box)) * MIDDLE / 2:
            return False
    return True


def _big(s) -> bool:
    """A block by its size on paper (FRAME_BLOCK), not a pin square, a line or a mere text."""
    short, long = sorted((s.box[2] - s.box[0], s.box[3] - s.box[1]))
    return not s.one_d and bool(s.paths or s.kids) and long >= FRAME_BLOCK[0] - 1e-6 and short >= FRAME_BLOCK[1] - 1e-6


def _own_ground(box, line) -> bool:
    """`box` is the ground this line is drawn on: both its ends are at shapes that lie in the box, or one is at a block in it (its wire
    leaves the box). An end is at the shape it is glued to, else at those it stands at. A port square counts for a block in the box that it
    lies in or on the border of; one of the box itself is no block."""
    pg, b = line.page, _extent([q for r in box.bodies for q in r])
    whole = (b[2] - b[0]) * (b[3] - b[1])
    inside = [o for o in pg.shapes.values() if o is not box and o is not line and o.shown and o.box and _within(o.box, b)
              and (o.box[2] - o.box[0]) * (o.box[3] - o.box[1]) < 0.98 * whole]
    held, block = [], False
    for end, q in zip(("begin", "end"), getattr(line, "ends", ())):
        glued = pg.shapes.get(pg.glue.get((line.id, end), (None,))[0])
        spot = (q[0] - AT_BORDER, q[1] - AT_BORDER, q[0] + AT_BORDER, q[1] + AT_BORDER)
        at = [o for o in inside if (o is glued if glued is not None else not o.one_d and not _apart(o.box, spot))]
        held.append(bool(at))
        block = block or any(_big(o) or not o.one_d and any(_big(x) and not _apart(x.box, o.box) for x in inside) for o in at)
    return block or len(held) == 2 and all(held)


def _inner(s, pg) -> tuple:
    """(is a box drawn inside the shape's outline?, is the shape a frame round such boxes: FRAME_SHARE, or FRAME_BLOCK and no block itself)."""
    block = _named_block(s)
    b = _extent([q for r in s.bodies for q in r])
    whole = (b[2] - b[0]) * (b[3] - b[1])
    size = {o.id: (o.box[2] - o.box[0]) * (o.box[3] - o.box[1]) for o in pg.shapes.values()
            if o is not s and not o.one_d and o.shown and o.bodies and _within(o.box, b) and max(o.box[2] - o.box[0], o.box[3] - o.box[1]) > 0.1}
    kept: list = []
    took = 0.0
    for i, a in sorted(size.items(), key=lambda kv: -kv[1]):
        if a >= 0.98 * whole or any(_within(pg.shapes[i].box, k) for k in kept):
            continue
        o = pg.shapes[i]
        kept.append(o.box)
        took += a
        if took >= FRAME_SHARE * whole or not block and _big(o) and (o.text or o.id in pg.glued):
            return True, True
    return bool(kept), False


def _runs_in(line, box) -> bool:
    """The line itself runs, or ends, inside the box. One glued to the box comes in from its border; one glued to its middle belongs to it as
    to any block."""
    at = [q for e, q in zip(("begin", "end"), getattr(line, "ends", ())) if line.page.glue.get((line.id, e), (None,))[0] == box.id]
    edges = [(p, q) for r in box.bodies for p, q in zip(r, r[1:])]
    if any(min(_from_edge(q, *e) for e in edges) > AT_BORDER for q in at):
        return False
    if not line.paths:                                          # not routed yet: only its ends are known
        return any(len(_common(_ring((x - 0.01, y - 0.01, x + 0.01, y + 0.01)), _hull(b))) > 2 for x, y in getattr(line, "ends", ()) for b in box.bodies)
    return any(sum(_inside_len(a, b, _hull(body)) for a, b, _ in _pieces(line)) > 0.05 for body in box.bodies)


def _from_edge(q, a, b) -> float:
    """Distance of point q from segment a - b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / (dx * dx + dy * dy or 1.0)
    t = min(max(t, 0.0), 1.0)
    return math.dist(q, (a[0] + t * dx, a[1] + t * dy))


def _background(box, line, text) -> bool:
    """A box without boxes in it that this line's label may lie on: it is behind the line, the line itself runs over it, and it has no text, or
    a heading (text at its top or bottom) clear of the label. An outlined one must hold the whole label."""
    if box.z > line.z:
        return False
    if box.text_box is not None and (_hit([r for _, r in box.text_box.letters], text, True) or int(box.num("VerticalAlign", 1)) == 1):
        return False
    if box.lined and not _within(_extent(text.rect), box.box):
        return False
    return _runs_in(line, box)


class Obstacle:
    """A shape a line's label must keep off: a block (the area it paints) and the text of any shape, wherever it stands.
    `hit(line, text)` -> (what _hit says, is it the block?) or None."""

    def __init__(self, s, pg) -> None:
        self.s, self.pg = s, pg
        self.block = bool(s.bodies) and (s.filled or s.text_box is not None)
        self.letters = [r for _, r in s.text_box.letters] if s.text_box is not None else []
        pts = [q for r in (s.bodies if self.block else []) for q in r] + [q for r in self.letters for q in r]
        self.box = _extent(pts) if pts else None
        self._inner = None

    def _free(self, line, text) -> bool:
        """The label may lie on the shape's area: a frame round other boxes (one the line runs in, too, unless it is a block with a name in the
        middle), the ground of the line's own ends, or a background."""
        if self._inner is None:
            self._inner = _inner(self.s, self.pg)
        holds, frame = self._inner
        if frame or holds and not _named_block(self.s) and not (self.s.filled and self.s.z > line.z) and _runs_in(line, self.s):
            return True
        return _own_ground(self.s, line) if holds else _background(self.s, line, text)

    def hit(self, line, text):
        h = _hit(self.s.bodies, text) if self.block else None
        if h and not self._free(line, text):
            return h, True
        h = _hit(self.letters, text) if self.letters else None
        return (h, False) if h else None


def c008(doc, ctx) -> list:
    """The text of a line, where it is drawn and wrapped as Visio wraps it, on a box it does not belong to, on a text or on another line's text."""
    out = []
    for p, pg in _each(doc):
        labels = [(s, s.text_box) for s in pg.shapes.values() if s.one_d and s.text_box is not None]
        obst = [Obstacle(s, pg) for s in pg.shapes.values() if not s.one_d and s.shown] if labels else []
        obst = [o for o in obst if o.box]
        labels = [(s, t, _extent(t.rect)) for s, t in labels]
        for i, (s, t, b) in enumerate(labels):
            hits = [(o, h) for o in obst if not _apart(b, o.box) and not _symbol(s, o.s) for h in [o.hit(s, t)] if h]
            for o, (hit, block) in hits:
                if block and not o.s.text and any(on and x is not o and _within(o.box, x.box) and not _within(x.box, o.box) for x, (_, on) in hits):
                    continue                                                  # an icon in a block that is reported
                bite = hit[0]
                what = _name(o.s) if block else f"the text {_short(o.s.text)!r} of shape {o.s.id}"
                out.append(_say(pg, f"the text {_short(s.text)!r} of line {s.id} lies on {what}: {bite[0]:.2f} x {bite[1]:.2f} in of {_which(t, hit[1])} "
                                    f"are covered; the text is drawn from {s.at(b[:2])} to {s.at(b[2:])}{_wrapped(t)}", [s.id, o.s.id], p))
            for s2, t2, b2 in labels[i + 1:]:
                if _apart(b, b2) or _symbol(s, s2):
                    continue
                hit = _hit([r for _, r in t2.letters], t)
                if hit:
                    bite = hit[0]
                    out.append(_say(pg, f"the texts {_short(s.text)!r} of line {s.id} and {_short(s2.text)!r} of line {s2.id} lie on each "
                                        f"other: {bite[0]:.2f} x {bite[1]:.2f} in of {_which(t, hit[1])} near {s.at((max(b[0], b2[0]), max(b[1], b2[1])))}{_guess(t, t2)}",
                                    [s.id, s2.id], p))
    return out


def _wrapped(t) -> str:
    return (f" in {len(t.lines)} lines" if len(t.lines) > 1 else "") + _guess(t)


def _which(text, line: str) -> str:
    """How a message names the line of a text it is about."""
    return f"its line {_short(line)!r}" if len(text.lines) > 1 else "it"


def _through(text, line):
    """The line of `text` the drawn line `line` crosses, None when it crosses none: it is among the letters (not in the line spacing, not an
    underline), more than about one character from both ends of the text. Beside a text, or at its last letter, is where people draw
    lines."""
    for said, (a, b, _, d) in text.parts:
        k = min(1.25 / len(said), 0.3)

        def at(x, y, a=a, b=b, d=d):
            return a[0] + (b[0] - a[0]) * x + (d[0] - a[0]) * y, a[1] + (b[1] - a[1]) * x + (d[1] - a[1]) * y
        lo, hi = LETTERS
        core = [at(k, lo), at(1 - k, lo), at(1 - k, hi), at(k, hi)]
        if sum(_inside_len(p, q, core) for p, q, _ in _pieces(line)) > min(0.05, 0.5 * math.dist(core[1], core[2])):
            return said
    return None


def _guess(*texts) -> str:
    """A font without a width table is measured by an estimate (on the narrow side): the reader has to know."""
    fonts = sorted({t.font for t in texts if not t.exact})
    return f" (its width is an estimate: no table for the font {', '.join(fonts)})" if fonts else ""


def _symbol(a, b) -> bool:
    """Both belong to one instance of a master (a symbol's own inside)."""
    return a.parent is not None and b.parent is not None and a.top is b.top and getattr(a.top, "mel", None) is not None


def d004(doc) -> list:
    """D004 on a foreign page: two texts of 2-D shapes drawn over each other (error); a line drawn through such a text (warn). A line that
    ends in the text (glued to the middle of its box), or runs behind the box, is not through it. A line's own text: C008."""
    out = []
    for p, pg in _each(doc):
        texts = [(s, s.text_box, _extent(s.text_box.rect)) for s in pg.shapes.values() if not s.one_d and s.text_box is not None]
        for i, (a, ta, ba) in enumerate(texts):
            for b, tb, bb in texts[i + 1:]:
                if _apart(ba, bb) or _symbol(a, b):
                    continue
                low, high = (ba, b) if a.z < b.z else (bb, a)
                if high.filled and any(_within(low, _extent(r), 0.0) for r in high.bodies):
                    continue                                                  # the lower text is wholly behind a filled box: not seen
                hit = _hit([r for _, r in tb.letters], ta)
                if hit and not _copy(a, b):
                    bite = hit[0]
                    v = _say(pg, f"the text {_short(a.text)!r} of shape {a.id} and the text {_short(b.text)!r} of shape {b.id} lie on each "
                                 f"other: {bite[0]:.2f} x {bite[1]:.2f} in of {_which(ta, hit[1])} near {a.at((max(ba[0], bb[0]), max(ba[1], bb[1])))}{_guess(ta, tb)}", [a.id, b.id], p)
                    out.append(v)
        for w in pg.shapes.values():
            if not _is_line(w) or not w.paths or not w.lined:
                continue
            wb = w.box
            tips = [q for path in w.paths for q in (path.pts[0], path.pts[-1])]
            for s, t, b in texts:
                if _apart(wb, b, -1e-6) or _symbol(w, s) or (s.filled and s.z > w.z):
                    continue
                if any(b[0] - 0.05 <= q[0] <= b[2] + 0.05 and b[1] - 0.05 <= q[1] <= b[3] + 0.05 for q in tips):
                    continue
                cx, cy = sum(q[0] for q in t.rect) / 4, sum(q[1] for q in t.rect) / 4
                if _through(t, w) is not None:
                    v = _say(pg, f"{_name(w)} runs through the text {_short(s.text)!r} of shape {s.id} near {s.at((cx, cy))}", [w.id, s.id], p)
                    v.severity = "warn"
                    out.append(v)
    for v in out:
        v.severity = v.severity or "error"
    return out


# ---------------------------------------------------------------- C009, C010: a line and its ends
def _pins(s) -> list:
    """Where a 1-D shape's Pin may stand for its Begin and End, in its parent's coordinates (LocPin need not be the middle):
      * a line or an arrow is turned along its ends, which stand at x = 0 and Width of its own box: the pin divides Begin - End as
        LocPinX divides Width, however the shape is turned or flipped;
      * a connector's box spans its ends unturned (Width = EndX - BeginX, Height = EndY - BeginY): the same in x and in y apart;
      * a shape whose ends are not on the line through its LocPin (at its lower edge, half its height or its upper edge): Begin + the way from there to
        LocPin, turned and flipped."""
    n = s.num
    w, h = n("Width"), n("Height")
    lx, ly = n("LocPinX", w / 2), n("LocPinY", h / 2)
    bx, by, ex, ey = n("BeginX"), n("BeginY"), n("EndX"), n("EndY")
    f, g = (loc / size if abs(size) > 1e-6 else 0.5 for loc, size in ((lx, w), (ly, h)))
    out = [(bx + f * (ex - bx), by + f * (ey - by))]
    a, fx, fy = n("Angle"), (-1 if n("FlipX") else 1), (-1 if n("FlipY") else 1)
    if abs(a) < 1e-9:
        out.append((bx + f * (ex - bx), by + g * (ey - by)))
    for y0 in (0.0, h / 2, h):
        dx, dy = lx * fx, (ly - y0) * fy
        out.append((bx + math.cos(a) * dx - math.sin(a) * dy, by + math.sin(a) * dx + math.cos(a) * dy))
    return out


def _walks(s) -> bool:
    return provisional(s.el)


def c009(doc, ctx) -> list:
    """A 1-D shape drawn in another place than its Begin / End say (its Pin is not where they put it), as a copy can leave it."""
    out = []
    for p, pg in _each(doc):
        for s in pg.shapes.values() if pg.exact else ():
            if not s.one_d or not s.shown or _walks(s):
                continue
            pin = (s.num("PinX"), s.num("PinY"))
            want = _pins(s)
            off = min(math.dist(pin, q) for q in want) * pg.scale
            if off > PIN_TOL:
                (b, e), q = s.ends, _at(s.outer, want[0])
                out.append(_say(pg, f"{_name(s)} is drawn {math.dist(s.pin, q):.2f} in away from its ends: it begins at {s.at(b)} and ends at "
                                    f"{s.at(e)}, which puts its pin at {s.at(q)}, but the pin is at {s.at(s.pin)}", [s.id], p))
    return out


def c010(doc, ctx) -> list:
    """An end glued to a connection point that does not stand on it. An end glued to a whole shape walks round it: not judged."""
    out = []
    for p, pg in _each(doc):
        for (sid, end), (tid, cell, part) in sorted(pg.glue.items()) if pg.exact else ():
            s, t = pg.shapes.get(sid), pg.shapes.get(tid)
            if s is None or t is None or not s.one_d or not s.shown or not cell.lower().startswith("connections.") or _walks(s):
                continue
            q = t.connection(cell, part)
            if q is None:
                continue
            at = s.ends[0 if end == "begin" else 1]
            if math.dist(at, q) > GLUE_TOL:
                out.append(_say(pg, f"{_name(s)}: its {end} at {s.at(at)} is glued to a connection point of {_name(t)} that stands at "
                                    f"{t.at(q)}, {math.dist(at, q):.2f} in away", [sid, tid], p))
    return out


# ---------------------------------------------------------------- C011, C012, C013: lines
def c011(doc, ctx) -> list:
    """Two lines side by side so close that they read as one. Lines on top of each other that share a shape at an end are a trunk."""
    out = []
    for p, pg in _each(doc):
        runs = []                                             # (axis, place, from, to, shape)
        for s in pg.shapes.values():
            if not _is_line(s) or not s.lined:
                continue
            for a, b, straight in _pieces(s):
                if straight and math.dist(a, b) > GAP_RUN:
                    if abs(a[1] - b[1]) < 1e-3:
                        runs.append((0, (a[1] + b[1]) / 2, min(a[0], b[0]), max(a[0], b[0]), s))
                    elif abs(a[0] - b[0]) < 1e-3:
                        runs.append((1, (a[0] + b[0]) / 2, min(a[1], b[1]), max(a[1], b[1]), s))
        runs.sort(key=lambda r: r[:4])
        ends = {}
        for (sid, _), (tid, *_x) in pg.glue.items():
            ends.setdefault(sid, set()).add(tid)
        worst: dict = {}
        for i, r in enumerate(runs):
            for o in runs[i + 1:]:
                gap = o[1] - r[1]
                if o[0] != r[0] or gap >= GAP - 1e-6:
                    break
                run = min(r[3], o[3]) - max(r[2], o[2])
                if o[4] is r[4] or run <= GAP_RUN or (o[4].parent is not None and o[4].top is r[4].top):
                    continue
                a, b = sorted((r[4], o[4]), key=lambda s: s.id)
                ea, eb = ends.get(a.id, set()), ends.get(b.id, set())
                if gap <= SAME_LINE and (ea & eb or a.id in eb or b.id in ea):
                    continue
                key = (a.id, b.id)
                if key not in worst or gap < worst[key][0]:
                    mid = max(r[2], o[2]) + run / 2
                    worst[key] = (gap, run, a, b, (mid, r[1]) if r[0] == 0 else (r[1], mid))
        for gap, run, a, b, q in worst.values():
            out.append(_say(pg, f"{_name(a)} and {_name(b)} run side by side {gap:.2f} in apart over {run:.2f} in near {a.at(q)}: they read "
                                "as one line", [a.id, b.id], p))
    return out


def c012(doc, ctx) -> list:
    """A line glued to nothing at both ends and without a text: left over, or a connection somebody forgot."""
    return [_say(pg, f"{_name(s)}{_place(s)} is glued to nothing at either end and has no text: a stray line?", [s.id], p)
            for p, pg in _each(doc) for s in pg.tops if _is_line(s) and _stray(pg, s)]


def c013(doc, ctx) -> list:
    """A 1-D shape drawn past the edge of the page (C005 looks at 2-D shapes)."""
    out = []
    for p, pg in _each(doc):
        for s in pg.shapes.values() if pg.exact else ():
            if not s.one_d or not s.shown or _walks(s):
                continue
            pts = [q for path in s.paths for q in path.pts]
            far = max(((max(-q[0], q[0] - pg.width, -q[1], q[1] - pg.height), q) for q in pts), default=None)
            if far and far[0] > OFF_PAGE:
                out.append(_say(pg, f"{_name(s)} leaves the page by {far[0]:.2f} in at {s.at(far[1])} (the page is {p.width:g} x {p.height:g} in)",
                                [s.id], p))
    return out
