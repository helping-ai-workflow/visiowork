"""Ports and boundaries of a block diagram (pure geometry; inches, page y up).

A PORT is a signal end without a box on the page: a stencil port symbol (PortIn / PortOut / PortInOut) on a short stub that ends on
its own connection point of `at`, its name (and `peer`) written beyond the symbol:

    at a block (side left)            at a container / frame (side left), with `to: blk`

    name  |>-----[ block ]            name  |>-----|- - - - ->[ blk ]
    peer                              peer         | container

`at` a block: the ports of one side are spread along it in declaration order (top to bottom, left to right), clear of the middle of a
side an edge is expected on (the data path keeps its straight line). `at` a container / frame: the symbol stands outside the edge;
with `to` it stands where a port of that block's facing side would (level with the block), else from the top / left of the edge.
The layouts reserve the room (`rooms`, `need`); `place_ports` then only reads the rectangles.

A BOUNDARY is one dashed vertical line in the middle of a gap between two columns, its two names beside it near the top of every lane
it crosses. The layouts widen the gap (`boundary_gap`) and place the line.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from visiowork import textw

from .spec import BlockSpec, port_side

SYM_L, SYM_H = 0.3, 0.2      # the port symbol: length (along the stub), height
NOTCH = 0.1                  # tip / notch depth of the symbol (the master's User.T = Height*0.5)
STUB = 0.5                   # edge of `at` <-> the symbol
TEXT_GAP = 0.05              # symbol <-> its text
MARGIN = 0.1                 # free room beyond the text
LINE = 1.3                   # line height / font size
SIDE = {"left": "W", "right": "E", "top": "N", "bottom": "S"}
OUT = {"W": (-1, 0), "E": (1, 0), "N": (0, 1), "S": (0, -1)}
B_TEXT_PT = 9.0              # a boundary's two names
B_MIN_GAP = 0.8


def label_pt(sp: BlockSpec) -> float:
    return float(sp.style.get("label_size") or 7.0)


def name_pt(sp: BlockSpec) -> float:
    return label_pt(sp) + 1.0


def _up(v: float, step: float = 0.05) -> float:
    return round(math.ceil(v / step - 1e-9) * step, 4)


def _snap(v: float, step: float = 0.05) -> float:
    return round(round(v / step) * step, 4)


def text_size(sp: BlockSpec, p) -> tuple:
    """(width, name height, peer height) of a port's text."""
    npt, ppt = name_pt(sp), label_pt(sp)
    w = max(textw.text_w(p.name, npt), textw.text_w(p.peer, ppt) if p.peer else 0.0) + 0.06
    return _up(w), round(len(p.name.split("\n")) * npt * LINE / 72, 4), round(ppt * LINE / 72 if p.peer else 0.0, 4)


def depth(sp: BlockSpec, p) -> float:
    """How far a port reaches out of the edge of `at` (stub + symbol + text)."""
    w, nh, ph = text_size(sp, p)
    return round(STUB + SYM_L + TEXT_GAP + (w if port_side(p) in ("left", "right") else nh + ph), 4)


def breadth(sp: BlockSpec, p) -> float:
    """A port's extent along the edge of `at`."""
    w, nh, ph = text_size(sp, p)
    return max(SYM_H, (nh + ph) if port_side(p) in ("left", "right") else w)


def rooms(sp: BlockSpec) -> dict:
    """(at id, side) -> the room the layout keeps free outside that side."""
    out: dict = {}
    for p in sp.ports:
        k = (p.at, port_side(p))
        out[k] = max(out.get(k, 0.0), _up(depth(sp, p) + MARGIN, 0.1))
    return out


def _arrivals(sp: BlockSpec) -> dict:
    """(block id, side) -> [(port, half extent along the side)] in declaration order: the ports at that side of the block and the
    `to` ports whose wire arrives there."""
    out: dict = {}
    for p in sp.ports:
        if p.to is not None:
            out.setdefault((p.to, port_side(p)), []).append((p, SYM_H / 2))
        elif any(b.id == p.at for b in sp.blocks):
            out.setdefault((p.at, port_side(p)), []).append((p, breadth(sp, p) / 2))
    return out


def _need_len(n: int, half: float, busy: bool) -> float:
    pitch = 2 * half + 0.1
    if not busy:
        return (n - 1) * pitch + 0.2
    return 2 * (half + 0.2 + ((n + 1) // 2 - 1) * pitch)


def need(sp: BlockSpec) -> dict:
    """block id -> (least width, least height) its ports ask of it (a side long enough for its ports and an edge in its middle)."""
    wired = {x for e in sp.edges for x in (e.src, e.dst)}
    out: dict = {}
    own = {b.id for b in sp.blocks}
    for (bid, side), ps in _arrivals(sp).items():
        half = max(h for _, h in ps)
        n = _need_len(len(ps), half, bid in wired)
        if side in ("top", "bottom") and any(p.at in own for p, _ in ps):
            n += 2 * half - 0.2          # as wide as its ports' texts: a text above / under a block never reaches past its corners
        n = _up(n, 0.1)
        w, h = out.get(bid, (0.0, 0.0))
        out[bid] = (w, max(h, n)) if side in ("left", "right") else (max(w, n), h)
    return out


def spots(lo: float, hi: float, n: int, half: float, busy: bool) -> list:
    """Centres of n ports along a side lo .. hi, ascending: around the middle, or (an edge is expected in the middle) half above and
    half below it."""
    pitch, mid = 2 * half + 0.1, (lo + hi) / 2
    if not busy:
        return [_snap(mid + (i - (n - 1) / 2) * pitch) for i in range(n)]
    band = half + 0.1
    ups = [mid + band + j * pitch for j in range((n + 1) // 2)]
    los = [mid - band - j * pitch for j in range(n // 2)]
    return [_snap(v) for v in sorted(los) + ups]


@dataclass
class PortGeo:
    port: object
    side: str                   # W | E | N | S: the side of `at` it stands on
    tip: tuple                  # the stub's end on the edge of `at`
    sym: tuple                  # the symbol's box (x, y, w, h)
    point: tuple                # the way the symbol points (dx, dy)
    start: tuple                # the stub's end on the symbol
    name: tuple                 # rect of the name text
    peer: tuple = None          # rect of the peer text
    halign: int = 1
    solid: tuple = None         # everything of the port: symbol, texts, stub
    plug: tuple = None          # `to`: a small box whose side on the edge of `at` carries the tip (the router's source / sink)
    extra: dict = field(default_factory=dict)

    def rows(self) -> list:
        """Geometry rows of the symbol in its own box (the master's flag / notched arrow / hexagon, turned to `point`)."""
        t = NOTCH / SYM_L
        d = self.port.dir
        if d == "in":
            pts = [(0, 0), (1 - t, 0), (1, 0.5), (1 - t, 1), (0, 1), (0, 0)]
        elif d == "out":
            pts = [(0, 0), (1 - t, 0), (1, 0.5), (1 - t, 1), (0, 1), (t, 0.5), (0, 0)]
        else:
            pts = [(t, 0), (1 - t, 0), (1, 0.5), (1 - t, 1), (t, 1), (0, 0.5), (t, 0)]
        turn = {(1, 0): lambda u, v: (u, v), (-1, 0): lambda u, v: (1 - u, v), (0, 1): lambda u, v: (v, u), (0, -1): lambda u, v: (v, 1 - u)}[self.point]
        out = []
        for i, (u, v) in enumerate(pts):
            x, y = turn(u, v)
            out.append(["M" if i == 0 else "L", f"Width*{round(x, 6):g}", f"Height*{round(y, 6):g}"])
        return out

    def cp(self) -> tuple:
        """(fx, fy, dx, dy) of the stub's connection point on the symbol."""
        x, y, w, h = self.sym
        dx, dy = OUT[self.side]
        return round((self.start[0] - x) / w, 6), round((self.start[1] - y) / h, 6), -dx, -dy


def _geo(sp: BlockSpec, p, side: str, tip: tuple) -> PortGeo:
    w, nh, ph = text_size(sp, p)
    dx, dy = OUT[side]
    tx, ty = tip
    if side in "WE":
        x0 = tx + dx * STUB - (SYM_L if dx < 0 else 0.0)
        sym = (round(x0, 4), round(ty - SYM_H / 2, 4), SYM_L, SYM_H)
        txx = (sym[0] - TEXT_GAP - w) if dx < 0 else (sym[0] + SYM_L + TEXT_GAP)
        top = ty + (nh + ph) / 2
        halign = 2 if dx < 0 else 0
    else:
        y0 = ty + dy * STUB - (SYM_L if dy < 0 else 0.0)
        sym = (round(tx - SYM_H / 2, 4), round(y0, 4), SYM_H, SYM_L)
        txx = tx - w / 2
        top = (sym[1] + SYM_L + TEXT_GAP + nh + ph) if dy > 0 else (sym[1] - TEXT_GAP)
        halign = 1
    name = (round(txx, 4), round(top - nh, 4), w, nh)
    peer = (round(txx, 4), round(top - nh - ph, 4), w, ph) if p.peer else None
    point = (dx, dy) if p.dir == "out" else (-dx, -dy)
    off = STUB + (NOTCH if p.dir == "out" else 0.0)
    start = (round(tx + dx * off, 4), round(ty + dy * off, 4))
    rs = [sym, name] + ([peer] if peer else []) + [(min(tx, start[0]), min(ty, start[1]), abs(tx - start[0]), abs(ty - start[1]))]
    sx0, sy0 = min(r[0] for r in rs), min(r[1] for r in rs)
    solid = (round(sx0, 4), round(sy0, 4), round(max(r[0] + r[2] for r in rs) - sx0, 4), round(max(r[1] + r[3] for r in rs) - sy0, 4))
    g = PortGeo(p, side, (round(tx, 4), round(ty, 4)), sym, point, start, name, peer, halign, solid)
    if p.to is not None:
        s = 0.2
        g.plug = {"W": (tx - s, ty - s / 2, s, s), "E": (tx, ty - s / 2, s, s), "N": (tx - s / 2, ty, s, s), "S": (tx - s / 2, ty - s, s, s)}[side]
        g.plug = tuple(round(v, 4) for v in g.plug)
    return g


def expected_sides(sp: BlockSpec, rect: dict) -> set:
    """(block id, side W|E|N|S) an edge is expected to end on, from where the two boxes lie (what ports.Plan decides, in short)."""
    from .ports import sides
    out, data_lr = set(), set()
    boxes = {x.id for x in list(sp.blocks) + list(sp.outside)}
    fid = sp.frame["id"] if sp.frame else None
    for ctl in (False, True):
        for e in sp.edges:
            if (e.flow == "control") != ctl:
                continue
            if fid in (e.src, e.dst):
                other = e.dst if e.src == fid else e.src
                if other in boxes:
                    out.add((other, "E" if rect[other][0] < rect[fid][0] else "W"))
                continue
            if e.src not in boxes or e.dst not in boxes or e.src == e.dst:
                continue
            a, z = rect[e.src], rect[e.dst]
            sa, sz = sides(a, z)
            for bid, s, me, other in ((e.src, sa, a, z), (e.dst, sz, z, a)):
                if ctl and s in "EW" and bid in data_lr:
                    s = "N" if other[1] + other[3] / 2 >= me[1] + me[3] / 2 else "S"
                elif not ctl and s in "EW":
                    data_lr.add(bid)
                out.add((bid, s))
    return out


def _free(want: float, lo: float, hi: float, half: float, taken: list) -> float:
    """The spot nearest `want` in lo .. hi whose band (half) meets none of `taken` [(a, b)]; `want` itself when there is none."""
    def ok(v):
        return lo <= v <= hi and not any(v + half + 0.1 > a + 1e-9 and v - half - 0.1 < b - 1e-9 for a, b in taken)
    for k in range(0, 400):
        for v in ((want - k * 0.05, want + k * 0.05) if k else (want,)):
            if ok(v):
                return _snap(v)
    return _snap(want)


def _next(start: float, step: float, lo: float, hi: float, half: float, taken: list):
    """The first free spot from `start` on, going one way (step < 0: down / left); None when the edge has none left that way."""
    v = start
    while lo - 1e-9 <= v <= hi + 1e-9:
        if not any(v + half + 0.1 > a + 1e-9 and v - half - 0.1 < b - 1e-9 for a, b in taken):
            return _snap(v)
        v += step
    return None


def place_ports(sp: BlockSpec, rect: dict) -> dict:
    """port id -> PortGeo, from the layout's rectangles (id -> (x, y, w, h), y up)."""
    if not sp.ports:
        return {}
    blocks = {b.id for b in sp.blocks}
    busy = expected_sides(sp, rect)
    arr = _arrivals(sp)
    on_block: dict = {}                 # port id -> its coordinate along the block's side
    for (bid, side), ps in arr.items():
        x, y, w, h = rect[bid]
        s = SIDE[side]
        lo, hi = (y, y + h) if s in "WE" else (x, x + w)
        at = spots(lo, hi, len(ps), max(hf for _, hf in ps), (bid, s) in busy)
        if s in "WE":
            at = at[::-1]               # declaration order runs top to bottom
        for (p, _), v in zip(ps, at):
            on_block[p.id] = v
    out: dict = {}
    edge_taken: dict = {}               # (at id, side) -> [(a, b)] taken along that edge
    cursor: dict = {}                   # (at id, side) -> where the last free port of that edge stands
    outside = [rect[o.id] for o in sp.outside]
    for p in sorted(sp.ports, key=lambda p: p.to is None):       # the ports level with their block first, the free ones fill in
        s = SIDE[port_side(p)]
        x, y, w, h = rect[p.at]
        if p.at in blocks:
            v = on_block[p.id]
        else:
            half = breadth(sp, p) / 2
            taken = edge_taken.setdefault((p.at, s), [])
            if not taken and s in "WE":                         # an outside box level with the edge: its wire to the frame runs there
                taken += [(o[1], o[1] + o[3]) for o in outside if (o[0] < x) == (s == "W")]
            lo, hi = ((y + 0.15, y + h - 0.15) if s in "WE" else (x + 0.15, x + w - 0.15))
            if p.to is not None:
                v = _free(on_block[p.id], lo + half, hi - half, half, taken)
            else:                       # a free port: the next spot from the top (under the title strip) / from the left, as declared
                start, step = ((y + h - 0.5 - half, -0.05) if s in "WE" else (x + 0.3 + half, 0.05))
                start = cursor[(p.at, s)] if (p.at, s) in cursor else start
                v = _next(start, step, lo + half, hi - half, half, taken)
                if v is None:           # the edge is full that way: the nearest spot there is
                    v = _free(start, lo + half, hi - half, half, taken)
                cursor[(p.at, s)] = v
            taken.append((v - half, v + half))
        tip = {"W": (x, v), "E": (x + w, v), "N": (v, y + h), "S": (v, y)}[s]
        out[p.id] = _geo(sp, p, s, tip)
    return out


# ---------------------------------------------------------------- boundaries
def boundary_gap(sp: BlockSpec, x) -> float:
    """The least gap a boundary needs between its two columns: both names beside the line, a clear strip on either side."""
    w = max(textw.text_w(x.left, B_TEXT_PT), textw.text_w(x.right, B_TEXT_PT)) + 0.1
    return max(B_MIN_GAP, _up(2 * (w + 0.15), 0.1))


def boundary_texts(x, line_x: float, tops: list) -> list:
    """[(side, rect, text)] of a boundary's names: just left / right of the line, under each of `tops` (page y of a lane's top)."""
    out = []
    for top in tops:
        for side, txt in (("left", x.left), ("right", x.right)):
            w = _up(textw.text_w(txt, B_TEXT_PT) + 0.1)
            rx = line_x - 0.08 - w if side == "left" else line_x + 0.08
            out.append((side, (round(rx, 4), round(top - 0.05 - 0.2, 4), w, 0.2), txt))
    return out
