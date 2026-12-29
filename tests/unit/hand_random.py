#!/usr/bin/env python3
"""Random clean pages as a person might draw them, and the same pages with one planted fault, judged by `visiowork check`.

    python3 tests/unit/hand_random.py [--n 400] [--seed 0] [--jobs 4]

A page is a grid of cells 3 in apart; what is put in a cell stays clear of its border, a label stays inside the gap it stands in whatever
font measures it (its block is never wider than the gap and Visio breaks a word that does not fit), so a clean page is clean by the way
it is built, not by what the checker thinks. On it: boxes, ellipses, diamonds, boxes turned by 90 / 180 degrees or flipped, groups (turned,
flipped, a group in a group) whose inner box is what lines are glued to, frames and fill-only backgrounds round neighbouring cells, a
heading in a frame, straight and bent lines glued to connection points or to a whole shape, labels on one or several lines, block
arrows, free text, texts that end 0 to 0.05 in from a line, labels of many lines whose short lines stand beside a box, blocks with a pin square
in a corner, blocks with labelled sub-boxes or port boxes, containers with a heading and one small block, containers
with a caption at mid-height (centred, left) that hold wired blocks at 5 to 24 % fill, a wire in them and one that leaves, icons with a caption below them, texts of two paragraphs aligned to opposite sides with a box beside each; documents that store
every cell and documents whose shapes inherit from their masters; known, unknown and
monospaced fonts, a page scale. Prints how many pages gave findings; a clean page must give none, a planted
fault exactly its own rule on its own shape."""
from __future__ import annotations

import argparse
import collections
import math
import pathlib
import random
import sys

if __name__ == "__main__":
    sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[2]), str(pathlib.Path(__file__).resolve().parent)]

from hand_page import HandDoc, geometry

NAMES = ["pulse_a", "pulse_b", "xfer_a", "pipe_core", "check_unit", "alarm_hub", "line_io", "PART_A", "regs core", "idle src 2"]
LABELS = ["data", "req", "ack", "s0", "clk 25MHz", "12.3456MHz", "second_a / start_b", "cfg and st", "資料", "tick-out", "a/b/c"]
FONTS = ["Arial", "Times New Roman", "Calibri", "Some Font", "Some Mono", "Some Mono TC"]
PX, PY = 3.0, 2.0            # cell pitch
FAULTS = ("C001", "C004", "C005", "C008 box", "C008 label", "C008 text", "C009", "C010", "C011", "C012", "C013", "D004 text", "D004 line", "D004 cross",
          "C008 long line", "C008 pin block", "C008 caption", "C008 paragraph", "C008 sub block",
          "C008 wired caption", "C008 wired block", "C008 wired passing", "C008 wired pin")


def _on(q, x, y, angle, fx, fy):
    """Point q (from the centre) of a shape at (x, y), flipped and turned."""
    a, b = q[0] * (-1 if fx else 1), q[1] * (-1 if fy else 1)
    return x + a * math.cos(angle) - b * math.sin(angle), y + a * math.sin(angle) + b * math.cos(angle)


class Cell:
    """A thing lines can be glued to: `side(d)` -> (page point, connection point number) on its left / right / top / bottom as seen."""

    def __init__(self, sid, x, y, w, h, angle=0.0, fx=0, fy=0) -> None:
        self.sid, self.x, self.y = sid, x, y
        self.cps = [(_on(q, x, y, angle, fx, fy), i + 1) for i, q in enumerate(((-w / 2, 0), (w / 2, 0), (0, h / 2), (0, -h / 2)))]

    def side(self, dx, dy):
        return max(self.cps, key=lambda c: (c[0][0] - self.x) * dx + (c[0][1] - self.y) * dy)


def _thing(p, r, x, y, k) -> Cell:
    w, h = r.uniform(0.9, 1.5), r.uniform(0.5, 0.9)
    kw = dict(font=r.choice(FONTS), size=r.choice([8, 9]) * k, bold=r.random() < 0.2)
    text, kind = r.choice(NAMES), r.random()
    if kind < 0.5:
        return Cell(p.box(x, y, w, h, text, master=r.choice(["Box", "Plain", None]), fill=r.random() < 0.8, **kw), x, y, w, h)
    if kind < 0.65:
        geo = [(w / 2 * (1 + math.cos(k * math.pi / 12)), h / 2 * (1 + math.sin(k * math.pi / 12))) for k in range(25)] if r.random() < 0.5 \
            else [(0, h / 2), (w / 2, h), (w, h / 2), (w / 2, 0), (0, h / 2)]
        geo[-1] = geo[0]
        return Cell(p.box(x, y, w, h, "s0", geo=geo, **kw), x, y, w, h)
    a, fx, fy = r.choice([0.0, math.pi / 2, math.pi, -math.pi / 2]), r.random() < 0.3, r.random() < 0.3
    if a % math.pi:
        w, h = h, w
        if abs(w - h) < 0.2:
            h = w + 0.2
    if kind < 0.8:
        return Cell(p.box(x, y, w, h, "u1", angle=a, flipx=int(fx), flipy=int(fy), **kw), x, y, w, h, a, fx, fy)
    g = p.group(x, y, w, h, angle=a, flipx=int(fx), flipy=int(fy))
    into = p.group(w / 2, h / 2, w, h, into=g) if r.random() < 0.4 else g
    b = p.box(w / 2, h / 2, w, h, "", into=into, **kw)
    if r.random() < 0.5:
        p.box(w / 2, h / 2, w * 0.4, h * 0.4, "", into=into)
    return Cell(b, x, y, w, h, a, fx, fy)


def _beside(p, r, x, y, k, a, b, crossing: bool = False) -> int:
    """In the cell at (x, y): a line's text of 4 to 9 lines, left- or right-aligned, and a box beside its first, short lines; what is under them is
    long. The short lines end clear of the box in any font (a character is at most 1.2 em). `crossing`: the box stands on the long lines.
    Returns the line."""
    side, size, font = r.choice([1, -1]), 6 * k, r.choice(FONTS)                    # 1: left-aligned, the box on the right
    n, m = r.randint(2, 3), r.randint(2, 5)
    text = [r.choice(["s0", "x", "req"]) for _ in range(n)] + r.choice([[], [""]]) + [r.choice(NAMES)[:6] + " data and more" for _ in range(m)]
    lh = size * 1.2 / 72 / k                                                    # drawing inches; the page scale leaves type as it is
    em, edge = size / 72 / k, x - side * 1.1                                    # where the letters start
    margin = 4 / 72 / k
    top = y + len(text) * lh / 2
    x0 = edge + side * 3 * 1.2 * em + side * 0.05
    rows = (len(text) - m, len(text)) if crossing else (0, n)
    y1, y0 = top - rows[0] * lh, top - rows[1] * lh
    p.box(x0 + side * 0.3, (y0 + y1) / 2, 0.6, y1 - y0, "", points=())
    x1 = x - side * 1.3
    return p.line((x1, y - 0.7), (x1, y + 0.7), "\n".join(text), begin=(a, "pin"), end=(b, "pin"), txt=(edge + side * (1.1 - margin), y), txtw=2.2, size=size,
                  font=font, halign=0 if side > 0 else 2)


def _pin_block(p, r, x, y, k, a, b, crossing: bool = False) -> list:
    """In the cell at (x, y): a block, or a group with an outline of its own, with a pin square in a corner; a line passes above it, its text
    beside the block (`crossing`: on the block, clear of the square)."""
    w, h, s = 1.4, 0.8, r.uniform(0.12, 0.2)
    if r.random() < 0.5:
        q = p.box(x, y - 0.3, w, h, r.choice(["", "xfer_a"]), points=(), size=8 * k)
        p.box(x + w / 2 - s / 2, y - 0.3 + h / 2 - s / 2, s, s, "", points=())
    else:
        q = p.group(x, y - 0.3, w, h)
        p.xml[q][1] += geometry([(0, 0), (w, 0), (w, h), (0, h), (0, 0)])
        p.box(w - s / 2, h - s / 2, s, s, "", points=(), into=q)
    at = (x - 0.3, y - 0.45) if crossing else (x, y + 0.35)
    return [q, p.line((x - 1.2, y + 0.55), (x + 1.2, y + 0.55), "req", begin=(a, "pin"), end=(b, "pin"), txt=at, size=8 * k, font=r.choice(FONTS))]


def _sub_block(p, r, x, y, k, a, b, crossing: bool = False) -> list:
    """In the cell at (x, y): a block with its name in the middle and one or two sub-boxes along its top, each with a text or a port box with a
    line glued to it; sometimes an unrelated line runs through the block. A line passes above it, its text beside the block (`crossing`: on its
    blank body)."""
    w, h, s = 1.9, 0.9, r.uniform(0.2, 0.24)
    y0, kw = y - 0.2, dict(points=(), size=8 * k)
    if r.random() < 0.6:
        q, into, ox, oy = p.box(x, y0, w, h, r.choice(["xfer_a", "pulse_b"]), **kw), None, x - w / 2, y0 - h / 2
    else:
        q, ox, oy = p.group(x, y0, w, h, text="xfer_a"), 0.0, 0.0
        p.xml[q][1] = p.xml[q][1].replace('<Cell N="VerticalAlign" V="0"/>', '<Cell N="VerticalAlign" V="1"/>') + \
            geometry([(0, 0), (w, 0), (w, h), (0, h), (0, 0)])
        into = q
    for i in range(r.randint(1, 2)):
        sw, named = r.uniform(0.4, 0.5), r.random() < 0.6
        sx = w - 0.05 - sw / 2 if i == 0 else 0.05 + sw / 2
        sub = p.box(ox + sx, oy + h - 0.02 - s / 2, sw, s, r.choice(["cfg", "s0"]) if named else "", into=into, **kw)
        if not named:
            out = 1 if i == 0 else -1
            p.line((x - w / 2 + sx + out * sw / 2, y0 + h / 2 - 0.02 - s / 2), (x + out * 1.25, y0 + h / 2 - 0.02 - s / 2), "", begin=(sub, "pin"), end=(a, "pin"))
    if r.random() < 0.4:
        p.line((x - 1.25, y0 - h / 2 + 0.08), (x + 1.25, y0 - h / 2 + 0.08), "", begin=(a, "pin"), end=(b, "pin"))
    at = (x - 0.6, y0 - 0.25) if crossing else (x, y + 0.4)
    return [q, p.line((x - 1.2, y + 0.55), (x + 1.2, y + 0.55), "req", begin=(a, "pin"), end=(b, "pin"), txt=at, size=8 * k, font=r.choice(FONTS))]


def _container(p, r, x, y, k, a, b) -> None:
    """In the cell at (x, y): a container with a heading and one small block; the text of a line above it stands on its free background."""
    kw = dict(points=(), size=8 * k)
    p.box(x, y - 0.1, 2.4, 0.9, "chip_top", valign=0, halign=r.choice([0, 1]), **kw)
    w, h = r.uniform(0.42, 0.5) / k, r.uniform(0.21, 0.23) / k                  # its size on paper is what counts, under a quarter of the container
    p.box(x - 1.15 + w / 2, y - 0.53 + h / 2, w, h, r.choice(["s0", "cfg"]), **kw)
    p.line((x - 1.2, y + 0.55), (x + 1.2, y + 0.55), "req", begin=(a, "pin"), end=(b, "pin"), txt=(x + 0.5, y - 0.3), size=8 * k, font=r.choice(FONTS))


def _wired(p, r, x, y, k, a, b, fault: str | None = None) -> list:
    """Round (x, y): a container with its caption at mid-height, centred or left, and 2 to 6 blocks above and below the caption that take 5 to
    24 % of it; a labelled wire between two of them and one that
    leaves it. Planted: a wire's label on the caption or on a
    block (`caption`, `block`), the label of a line that only passes through on the ground of a centred one (`passing`), that of a wire from
    a pin square on the ground of a block with nothing else in it (`pin`)."""
    kw = dict(size=8 * k, font=r.choice(FONTS))
    gap = 0.75                                                                   # between two blocks: room for a label
    while True:
        cols = r.randint(2, 3)
        n, bw, bh = r.randint(2, 2 * cols), r.uniform(0.42, 1.2) / k, r.uniform(0.21, 0.6) / k            # by their size on paper
        w, h = cols * bw + (cols + 1) * gap, 2 * bh + 1.2
        f = max(math.sqrt(n * bw * bh / r.uniform(0.05, 0.24) / (w * h)), 1.0)      # wider and higher until the blocks take that share
        w, h = w * f, h * f
        if w < 9.8 and h < 8.8 and n * bw * bh > 0.05 * w * h:
            break
    left = r.random() < 0.5 and fault not in ("passing", "pin")
    look = dict(fill=1) if (v := r.random()) < 0.4 else dict(fill=0) if v < 0.7 else dict(fill=0, line=2)
    pitch, row = bw + (w - cols * bw) / (cols + 1), h / 2 - 0.1 - bh / 2
    spots = [((i - (cols - 1) / 2) * pitch, s * row) for s in (1, -1) for i in range(cols)][: n if fault != "pin" else 0]
    if r.random() < 0.6:
        q, into, ox, oy = p.box(x, y, w, h, "chip_top", points=(), halign=0 if left else 1, **look, **kw), None, x, y
    else:
        q, ox, oy = p.group(x, y, w, h, text="chip_top"), w / 2, h / 2
        p.xml[q][1] = p.xml[q][1].replace('<Cell N="VerticalAlign" V="0"/>', '<Cell N="VerticalAlign" V="1"/>') + \
            f'<Section N="Character"><Row IX="0"><Cell N="Size" V="{8 * k / 72}"/></Row></Section><Section N="Paragraph"><Row IX="0">' \
            f'<Cell N="HorzAlign" V="{0 if left else 1}"/></Row></Section>' + geometry([(0, 0), (w, 0), (w, h), (0, h), (0, 0)], 1 - look["fill"])
        into = q
    ids = [p.box(ox + u, oy + v, bw, bh, r.choice(["s0", "u1", ""]), into=into, points=(), **kw) for u, v in spots]
    label = dict(size=8 * k, font=r.choice(FONTS), txtw=gap - 0.05)
    if fault == "pin":
        s = r.uniform(0.1, 0.19) / k
        pin = p.box(ox + w / 2 - s / 2, oy + row, s, s, "", into=into, points=())
        return [q, p.line((x + w / 2, y + row), (x + w / 2 + 0.08, y + row), "req", begin=(pin, "pin"), end=(b, "pin"), txt=(x + w / 4, y + row), **label)]
    (u0, v0), (u1, _) = spots[:2]
    mid = (x + (u0 + u1) / 2, y + v0)
    third = cols if n > cols and r.random() < 0.5 else 0                          # a block at the left; its wire leaves up or down, the label beside it
    u, v = spots[third]
    up = 1 if v > 0 else -1
    on = {"caption": (x if not left else x - w / 2 + 0.25, y), "block": (x + u1, y + v0)}.get(fault)
    wires = [p.line((x + u0 + bw / 2, y + v0), (x + u1 - bw / 2, y + v0), "req", begin=(ids[0], "pin"), end=(ids[1], "pin"), txt=on or mid, **label),
             p.line((x + u, y + v + up * bh / 2), (x + u, y + up * (h / 2 + 0.05)), "s0", begin=(ids[third], "pin"), end=(a, "pin"),
                    txt=(x + u - bw / 2 - gap / 2, y + v), **label)]
    if fault == "passing":
        wires = [p.line((x - w / 2 - 0.1, y - 0.25), (x + w / 2 + 0.1, y - 0.25), "ack", begin=(a, "pin"), end=(b, "pin"), txt=(x, y - 0.35), **label)]
    return [ids[1] if fault == "block" else q, wires[0]]


def _caption(p, r, x, y, k, a, b, crossing: bool = False) -> list:
    """An icon with its text below it, and a line above both whose text stands between line and icon (`crossing`: on the caption)."""
    w = r.uniform(0.4, 0.6)
    q = p.box(x, y - 0.1, w, w, "icon caption", points=(), size=8 * k, font=r.choice(FONTS), master=r.choice(["Box", None]),
              more=dict(TxtPinX=w / 2, TxtPinY=-0.2, TxtWidth=2.4, TxtHeight=0.2, TxtLocPinX=1.2, TxtLocPinY=0.1))
    at = (x + r.uniform(-0.1, 0.1), y - 0.1 - w / 2 - 0.2) if crossing else (x, y + 0.37)
    return [q, p.line((x - 1.2, y + 0.55), (x + 1.2, y + 0.55), "req", begin=(a, "pin"), end=(b, "pin"), txt=at, size=8 * k, font=r.choice(FONTS))]


def _paragraphs(p, r, x, y, k, a, b, crossing: bool = False) -> list:
    """A line's text of two paragraphs, one at each side of its block, and a box on the free side of the first (`crossing`: of the second as
    well, so it lies on it)."""
    lh, size = 8 * 1.2 / 72, 8 * k                                              # a line of text: 8 pt x k on paper is this high in the drawing
    side = r.choice([0, 2])                                                     # the first paragraph's: left or right
    out = 1 if side == 0 else -1
    before = r.choice([0.0, 0.1])
    first = y + lh + before / 2                                                 # the middle of the first paragraph, of two lines
    y0 = first - lh if not crossing else first - 2 * lh - before
    q = p.box(x + out * 0.65, (y0 + first + lh) / 2, 0.5, first + lh - y0, "", points=())
    n = p.line((x - 1.2, y - 0.55), (x + 1.2, y - 0.55), ("s0\u2028s0", "s1 req\u2028s1 req"), begin=(a, "pin"), end=(b, "pin"), txt=(x, y), txtw=1.8, txth=0.8, size=size,
               font=r.choice(FONTS), halign=({"HorzAlign": side}, {"HorzAlign": 2 - side, "SpBefore": before * k}))
    return [q, n]


def _at_line(p, r, x, y, k, a, b) -> None:
    """In the cell at (x, y): a line, level or upright, and texts on both sides that end 0 to 0.05 in from it."""
    margin, size = 4 / 72 / k, 8 * k
    upright = r.random() < 0.7
    d = 0.7 if upright else 0.0
    p.line((x - 0.7 + d, y - d), (x + 0.7 - d, y + d), "", begin=(a, "pin"), end=(b, "pin"))
    for side in (1, -1):
        gap, text = r.uniform(0.0, 0.05) / k, "bus-%s (128b)" % r.choice("ab")
        if upright:                                                              # left-aligned on the right of it, right-aligned on the left
            p.note(x + side * (gap - margin + 0.65), y + r.uniform(-0.5, 0.5), 1.3, 0.2, text, font=r.choice(FONTS), size=size, halign=0 if side > 0 else 2)
        else:                                                                    # above it, below it
            p.note(x, y + side * (gap + size * 0.6 / 72 / k), 1.3, 0.2, text, font=r.choice(FONTS), size=size)


def page(seed: int, fault: str | None = None, scale: float | None = None):
    """(HandDoc, (rule, shape ids of which the finding names one)) of a random page; None instead of the pair without a fault."""
    r = random.Random(seed)
    nx, ny = r.randint(3, 5), r.randint(3, 4)
    d = HandDoc(inherit=r.random() < 0.4)
    k = scale or r.choice([1.0, 1.0, 1.0, 0.5])
    p = d.page(r.choice(["Overview", "Page-1", "總覽"]), nx * PX + 1, ny * PY + 1, k)
    at = {(i, j): (0.5 + PX * (i + 0.5), 0.5 + PY * (j + 0.5)) for i in range(nx) for j in range(ny)}
    # behind everything: a frame or a background round some neighbouring cells, sometimes one in the other
    if r.random() < 0.7:
        i0, i1 = sorted(r.sample(range(nx + 1), 2))
        j0, j1 = sorted(r.sample(range(ny + 1), 2))
        for m in range(r.randint(1, 2)):
            x0, x1, y0, y1 = (0.5 + PX * i0 + 0.05 + m * 0.06, 0.5 + PX * i1 - 0.05 - m * 0.06, 0.5 + PY * j0 + 0.05 + m * 0.06, 0.5 + PY * j1 - 0.05 - m * 0.06)
            outlined = (i1 - i0) * (j1 - j0) > 1 and r.random() < 0.6
            p.box((x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0, "", line=int(outlined), points=())
    things, later = {}, []
    for c, (x, y) in at.items():
        t = r.random()
        if t >= 0.83 and c not in ((0, 0), (1, 0), (0, 1), (1, 1)):
            later.append((x, y))
        if t < 0.66 or c in ((0, 0), (1, 0), (0, 1), (1, 1)):
            things[c] = _thing(p, r, x, y, k)
        elif t < 0.73:
            p.arrow((x - 0.7, y), (x + 0.7, y), r.choice(["", "bus"]), size=8 * k)
        elif t < 0.83:
            p.note(x, y, 1.6, 0.8, "a remark on " + r.choice(NAMES) + " that takes more than one line", font=r.choice(FONTS), size=8 * k,
                   halign=r.choice([0, 1]), valign=r.choice([0, 1]))
    lines = []
    for x, y in later:
        r.choice([_beside, _at_line, _pin_block, _sub_block, _container, _caption, _paragraphs])(p, r, x, y, k, things[(0, 0)].sid, things[(1, 0)].sid)

    def label(a, b, room):
        """A text in the gap a - b: above the line, or on it, its block no wider than the gap."""
        tw = r.uniform(0.6, 1.0) * room
        return dict(text=r.choice(LABELS), txt=((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + r.choice([0.0, 0.12])), txtw=tw, font=r.choice(FONTS),
                    size=r.choice([7, 8]) * k, halign=r.choice([0, 1, 2]), txtangle=None)
    for (i, j), t in things.items():
        o = things.get((i + 1, j))
        if o and (r.random() < 0.8 or (i, j) in ((0, 0), (0, 1))):
            (a, ca), (b, cb) = t.side(1, 0), o.side(-1, 0)
            kw = label(a, b, b[0] - a[0] - 0.1) if r.random() < 0.7 or (i, j) in ((0, 0), (0, 1)) else {}
            whole = r.random() < 0.2 and (i, j) not in ((0, 0), (0, 1))
            if r.random() < 0.3 and (i, j) not in ((0, 0), (0, 1)) and kw:
                kw.update(txtw=None, text="s0", size=8 * k)                    # a block as wide as its text
            sid = p.line(a, b, begin=(t.sid, "pin" if whole else ca), end=(o.sid, cb), master=r.choice([None, "Dynamic connector"]),
                         loc=r.choice([0.5, 0.5, 0.25]), **kw)
            lines.append((sid, a, b, t, o, bool(kw)))
        o = things.get((i + (1 if (i + j) % 2 else 0), j + 1))
        if o and r.random() < 0.6 and (i, j) != (0, 0):
            (a, ca), (b, cb) = t.side(0, 1), o.side(0, -1)
            my = 0.5 + PY * (j + 1)
            if abs(a[0] - b[0]) < 1e-9:
                p.line(a, b, begin=(t.sid, ca), end=(o.sid, cb))
            else:
                p.line(a, b, begin=(t.sid, ca), end=(o.sid, cb), via=((a[0], my), (b[0], my)))
    r = random.Random(f"wired {seed}")                                            # its own numbers: the rest of the page stays as it was
    if fault is None and r.random() < 0.5:
        p.h += 9                                                                 # above the page's other rows
        _wired(p, r, p.w / 2, p.h - 4.5, k, things[(0, 0)].sid, things[(1, 0)].sid)
    if fault is None:
        return d, None
    # the two bottom rows' first two cells always hold a thing each, joined by a labelled line
    s, a, b, t, o, _ = next(ln for ln in lines if ln[3] is things[(0, 0)])
    s2, a2, b2, *_ = next(ln for ln in lines if ln[3] is things[(0, 1)])
    mx = (a[0] + b[0]) / 2
    want = [s]
    if fault == "C001":
        p.connects = [c for c in p.connects if not (f'FromSheet="{s}"' in c and 'FromPart="12"' in c)]
    elif fault == "C004":
        want = [p.box(mx, 0.25, 0.4, 0.3, "", points=()), p.box(mx + 0.3, 0.3, 0.4, 0.3, "", points=())]
    elif fault == "C005":
        want = [p.box(p.w + 0.1, p.h - 0.25, 0.4, 0.3, "s0", points=())]
    elif fault in ("C008 box", "C008 label", "C008 text"):
        q = (o.x, o.y) if fault == "C008 box" else ((a2[0] + b2[0]) / 2, a2[1])
        if fault == "C008 label":
            q = (mx, a[1] - 0.4)
            p.line((mx + PX - 0.2, 0.05), (mx + PX + 0.2, 0.05), "tick 7", begin=(t.sid, "pin"), end=(o.sid, "pin"), txt=q, size=8 * k)
        if fault == "C008 text":
            q = (mx, a[1] - 0.4)
            p.note(q[0], q[1], 0.6, 0.3, "note", size=8 * k)
        want = [p.line((mx - 0.2, 0.05), (mx + 0.2, 0.05), "req 3", begin=(t.sid, "pin"), end=(o.sid, "pin"), txt=q, size=8 * k)]
    elif fault == "C009":
        want = [p.line((mx, 0.1), (mx + 0.3, 0.1), "", begin=(t.sid, "pin"), end=(o.sid, "pin"), shift=(0.0, 0.05 / k))]
    elif fault == "C010":
        q = (a[0] + 0.02 / k * 1.5, a[1])
        want = [p.line(q, (q[0], a[1] - 0.7), "", begin=(t.sid, t.side(1, 0)[1]), end=(o.sid, "pin"))]
    elif fault == "C011":
        want = [p.line((mx - 0.15, y0), (mx + 0.15, y0), "", begin=(t.sid, "pin"), end=(o.sid, "pin")) for y0 in (0.1, 0.2)]
    elif fault == "C012":
        want = [p.line((mx - 0.2, 0.2), (mx + 0.2, 0.2))]
    elif fault == "C013":
        want = [p.line((mx, 0.2), (mx + 0.2, 0.2), "", begin=(t.sid, "pin"), end=(o.sid, "pin"), via=((mx, -0.2 / k), (mx + 0.2, -0.2 / k)))]
    elif fault == "D004 text":
        want = [p.note(mx - 0.1, 0.25, 0.8, 0.3, "one remark", size=8 * k), p.note(mx + 0.1, 0.25, 0.8, 0.3, "two remarks", size=8 * k)]
    elif fault == "D004 line":
        want = [p.note(mx, 0.2, 0.8, 0.3, "one remark", size=8 * k), p.line((mx - 0.6 / k, 0.2), (mx + 0.6 / k, 0.2), "", begin=(t.sid, "pin"), end=(o.sid, "pin"))]
    elif fault == "D004 cross":
        n = p.note(mx, 0.25, 1.2 / k, 0.2, r.choice(["alarm_hub", "bus-a (128b)", "s0"]), size=8 * k, font=r.choice(FONTS), halign=1)
        want = [n, p.line((mx, 0.03), (mx, 0.47), "", begin=(t.sid, "pin"), end=(o.sid, "pin"))]
    elif fault == "C008 long line":
        p.h += 3                                              # a row of its own above the page's others
        want = [_beside(p, r, 2, p.h - 1.5, k, t.sid, o.sid, crossing=True)]
    elif fault in ("C008 pin block", "C008 caption", "C008 paragraph", "C008 sub block"):
        p.h += 3
        make = {"C008 pin block": _pin_block, "C008 caption": _caption, "C008 paragraph": _paragraphs, "C008 sub block": _sub_block}[fault]
        want = make(p, r, 2, p.h - 1.5, k, t.sid, o.sid, crossing=True)
    elif fault.startswith("C008 wired"):
        p.h += 9
        want = _wired(p, r, p.w / 2, p.h - 4.5, k, t.sid, o.sid, fault.split()[-1])
    return d, (fault.split()[0], want)


def judge(seed: int, fault: str | None = None) -> list:
    """Findings that should not be there and faults not found, as text; [] = as expected."""
    import tempfile

    from visiowork import check as C
    d, want = page(seed, fault)
    with tempfile.TemporaryDirectory() as t:
        rep = C.check(d.save(pathlib.Path(t) / "d.vsdx"))
    out = [f"{v.rule} {v.severity} {v.message}" for v in rep.violations if want is None or v.rule != want[0] or not set(v.shape_ids) & set(want[1])]
    if want and not any(v.rule == want[0] and set(v.shape_ids) & set(want[1]) for v in rep.violations):
        out.append(f"MISSED {fault} on {want[1]}")
    return out if rep.hand_drawn else out + ["not judged as hand-drawn"]


def _job(a):
    return a, judge(*a)


def main() -> None:
    from concurrent.futures import ProcessPoolExecutor
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    jobs = [(s, None) for s in range(a.seed, a.seed + a.n)] + [(s, f) for f in FAULTS for s in range(a.seed, a.seed + max(a.n // 8, 1))]
    bad: collections.Counter = collections.Counter()
    tot = collections.Counter(f or "clean" for _, f in jobs)
    with ProcessPoolExecutor(a.jobs) as ex:
        for (s, f), msgs in ex.map(_job, jobs, chunksize=8):
            if msgs:
                bad[f or "clean"] += 1
                if bad[f or "clean"] <= 3:
                    print(f"seed {s} {f or 'clean'}:", *msgs[:4], sep="\n    ")
    for f, n in tot.items():
        print(f"{f:12s} {n:5d} pages, {bad[f]} not as expected")


if __name__ == "__main__":
    main()
