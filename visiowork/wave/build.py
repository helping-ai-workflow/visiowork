"""WaveDoc -> Ops (list-based wave structure) and diagram / lane edits.

List-based model (verified in the real UI): a diagram is a control shape D plus one lane per signal; a lane is ONE list
[tail, pad, phase spacer, cells...] and its text is the signal name. D publishes a live registry of its lanes (nothing stores an order
string or a count). The tool never drags anything: `wave import` drops the WaveDiagram master (D + clk + rst_n, fully built), reuses
those two lanes, adds the rest with the lane's own "insert below" action and fills every lane (name, Shape Data, one cell per cycle
with its explicit value / label / node). Edges are derived live from the neighbouring value. A group title gets a WaveHeader on the
left spanning the group's lanes. Edges glue to the node cell's ``lt`` point (begin and end; a single-node note glues both ends to its one node); a span glues to the first covered lane's
first cell ``lt`` and the last covered lane's last cell ``rb`` (1-D, behind the waveforms). Unit / NameCol / Period / Phase are edited
under DeferRecalc (a plain edit ejects the cells from their lists). Deleting a lane is a soft delete; the tool sweeps the dead lanes.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Optional

from visiowork.model import LEADER_ROLE, SPAN_LABEL_ROLE, Page
from visiowork.ops import NO_TEXT_BKGND, Ops
from visiowork.textw import text_w as _tw

from .color import theme
from . import struct as st
from .model import Cell, Lane, Span, WaveDoc, cell_spans, clock_half, lane_end, lane_path, span_lane_index, span_lane_names

STENCIL = "visiowork.vssx"
BLOCK_H = 0.4
LANE_PITCH = 0.4            # lanes stack tight in the WaveDiagram list: the pitch is the lane height
HEADER_H = 0.3              # (CLI) spare height per lane when picking a default origin
GROUP_W = 0.9               # width of the group-label column to the left of the name cells (a block header's indent)
GROUP_W_MIN = 0.3           # the group-tag column left of the origin, at least
TITLE_H = 0.4
NAME_COL = 1.5
# The dropped WaveDiagram is a group [D + clk + rst_n] 5.7 x 1.0 in at Unit 0.5 (its pin is the drop point); D keeps a 0.1 in margin around
# the lanes: the lanes' top-left is the drop point + (-2.75, +0.4) (tests/visio/test_wave.py::test_diagram_placement guards it).
DROP_DX = 2.75
DROP_DY = 0.4
MARGIN = 0.1          # D's margin around its lanes
# D's frame (0.6.9): a thin light-grey solid line on D's own outline (MARGIN outside its lanes), no fill. The master draws D with no
# line and no fill, so nothing of it could be clicked and a diagram moved only by a lasso; the line is D's hit area (a click on it
# selects D, a drag moves the diagram: the lanes follow D by their SETF cells, cells follow their lane, spans / arrows their glued cells)
FRAME_RGB = (191, 191, 191)
FRAME_CELLS = {"LinePattern": "1", "LineWeight": "0.5 pt", "LineColor": "RGB(191,191,191)", "FillPattern": "0"}
FRAME_CLEAR = 0.04    # inches a group tag keeps from the frame when it would cross it (it moves left of the frame)
ROW_H = 0.4           # lane height = the row pitch of D
CAP = 400                 # slots per lane (spec 5.6)


def span_rgb(color: str) -> tuple:
    c = (color or "").strip().lower()
    t = theme()
    if c in t["span_colors"]:
        return tuple(t["span_colors"][c])
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", c)
    if not m:
        return tuple(t["default_span"])
    h = m.group(1)
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _num(v) -> str:
    return str(int(v)) if float(v).is_integer() else repr(float(v))


def _m(name: str, stencil: str) -> str:
    return f"{stencil}!{name}"


MAX_TEXT = 78       # the lane Join / slot strings pack one entry into 80 chars separated by '~'


def _check_text(text: str, what: str) -> None:
    if "~" in text or '"' in text:
        raise ValueError(f"{what} {text!r} contains '~' or '\"' (they delimit the lane's slot string): rename it")
    if len(text) > MAX_TEXT:
        raise ValueError(f"{what} {text[:20]!r}... is {len(text)} characters (max {MAX_TEXT})")


def effective_cells(cells: list) -> list:
    """[(value, label, node)] of what every block is given: data digits 2-9 become '=' (the block's data value, the text is the label),
    and a repeater ('.', Cell.cont) without a label of its own takes its segment's label: every block holds its own value."""
    out, level, level_label = [], None, ""
    for c in cells:
        v = "=" if c.value in "23456789" else c.value
        label = c.label or ""
        if c.cont and not label and v == level:
            label = level_label
        if v != "=":
            label = ""
        out.append((v, label, c.node or ""))
        if v != "|":
            level, level_label = v, label
    return out


NODE_CP = "nd"                    # a node cell's mark point: its start, mid-height (a WaveEdge end)
SPAN_FONT_MIN = 8.0                 # a band label (no free spot) shrinks no further than readable (D014)
SPAN_LABEL_STEP = 0.14            # inches a span label moves down per clash with another label in the same row
# the WaveSpan master's TxtPinY (stencil/src/wave_span.yaml): the text block centred on the span, labels at its top
SPAN_TXT_PINY = "(-((BeginX+EndX)*0.5-PinX)*User.Sn+((BeginY+EndY)*0.5-PinY)*User.C+LocPinY)"
# where the builder puts a span label instead: centred on the span's top edge ({y} = BeginY) or bottom edge (EndY), i.e. in the band
# between two lanes where no waveform line runs (the lines sit 0.2 / 0.8 of the lane height); a third label steps down from the top
SPAN_TXT_PINX = "((BeginX+EndX)*0.5-PinX)*User.C+({y}-PinY)*User.Sn+LocPinX"
SPAN_TXT_PINY_AT = "-((BeginX+EndX)*0.5-PinX)*User.Sn+({y}-PinY)*User.C+LocPinY"
SPAN_TXT_H = 0.14
SPAN_EDGE_CELLS = {"LinePattern": "1", "LineWeight": "0.5 pt"}   # a span touching one of its colour: outlined (LineColor: the master's
#                                 darker shade of its fill), so the two read as two blocks
SPAN_TRANS = 0.5                  # every span's fill is this translucent (stored on the span itself, not only on its master)


def span_font_min() -> float:
    """The smallest span label size: SPAN_FONT_MIN at print scale (a little over, so the page as finally sized, slightly wider than the
    layout estimate, still prints it at 8 pt or more); exactly SPAN_FONT_MIN on a page that prints at full size."""
    k = _TS[0]
    return SPAN_FONT_MIN if k <= 1.0 else math.ceil(SPAN_FONT_MIN * k * 1.01 * 100) / 100


# ---- labels in a free spot: inside a lane, on the free side of a FLAT trace (a level that does not change under the label). A lane's
# lines sit at 0.2 / 0.8 of its height, so a low stretch leaves 0.2..1.2 of the height free (up to the lane above's low line), a high
# one -0.2..0.8: room for a readable label with clearance all round, where the 0.16 in band between two lanes touched both traces.
LABEL_FONT = 9.0                  # span and arrow labels (lane names 10 pt, group labels 8 pt)
LABEL_CLEAR = 0.04                # inches kept between a label and a transition / an arrow
_LO, _HI = set("0lLd"), set("1hHu")


def _flat_runs(lane: Lane) -> list:
    """[(t0, t1, 'lo' | 'hi')] of the lane's flat stretches (its lead included), consecutive cells of one level merged."""
    out: list = []
    spans = cell_spans(lane)

    def add(a, b, k):
        if k and out and out[-1][2] == k and abs(out[-1][1] - a) < 1e-9:
            out[-1] = (out[-1][0], b, k)
        elif k:
            out.append((a, b, k))
        else:
            out.append((a, b, None))
    if lane.lead and spans and spans[0][0] > 0:
        add(0.0, spans[0][0], "lo" if lane.lead in _LO else "hi" if lane.lead in _HI else None)
    for c, (a, b) in zip(lane.cells, spans):
        add(a, b, "lo" if c.value in _LO else "hi" if c.value in _HI else None)
    return [r for r in out if r[2]]


# ---- text readable at print scale: a page wider than PRINT_WIDTH prints scaled down to it, so the annotation text (span / arrow labels,
# group tags, ruler) grows with the page (at most TEXT_MAX_SCALE times) to stay about LABEL_FONT pt on paper (D014: at least 8 pt)
PRINT_WIDTH = 17.0                # inches: the widest common office sheet (tabloid / ledger landscape; A3 is 16.5)
TEXT_MAX_SCALE = 2.0
_TS = [1.0]                       # the text scale of the diagram being built (wave_ops sets it)


def text_scale(page_w: float) -> float:
    return min(TEXT_MAX_SCALE, max(1.0, page_w / PRINT_WIDTH))


def label_font() -> float:
    return round(LABEL_FONT * _TS[0], 2)


LABEL_GAP = 0.1                   # inches kept between two labels side by side in one row (they must not read as one text)


def _wrap2(label: str) -> list:
    """The label on two lines, split at the space nearest its middle ([label] when it has no space)."""
    cuts = [i for i, ch in enumerate(label) if ch == " "]
    if not cuts:
        return [label]
    i = min(cuts, key=lambda c: (max(c, len(label) - c - 1), c))
    return [label[:i], label[i + 1:]]


LABEL_PAD = 0.08                  # inches a label's box (where it is placed, clear of lines and labels) keeps around its text
LABEL_SLACK = 0.02                # inches a label shape keeps over its text and its 4 pt margins
# the label shape's width (0.6.12): Visio sizes it to the text it composes, by its own font metrics, so it never wraps (TEXTWIDTH
# counts the left / right margins: the Dynamic connector's TxtWidth is MAX(TEXTWIDTH(TheText), 5*Char.Size) and its text does not
# wrap); it was the builder's estimate, narrower than the text plus the margins: Visio broke the label, even inside a word
FIT_W = f"GUARD(TEXTWIDTH(TheText)+{LABEL_SLACK} in)"


def _label_wh(label: str, size: Optional[float] = None, lines: int = 1) -> tuple:
    """(width, height) in inches of a label's box at `size` pt on `lines` lines (two: split at the space nearest its middle): its
    widest line at Arial's widths with a safety margin (visiowork.textw), plus LABEL_PAD. The shape drawing it is as wide as Visio
    composes the text (FIT_W), its invisible margins reaching past the box."""
    size = label_font() if size is None else size
    parts = _wrap2(label) if lines == 2 else [label]
    return max(_tw(x, size) for x in parts) + LABEL_PAD, size / 72 * 1.2 * len(parts)


def shape_w(box_w: float) -> float:
    """The width of the shape drawing a label whose box is `box_w` wide: its text, its 4 pt + 4 pt margins and LABEL_SLACK (what FIT_W
    makes it in Visio, at the estimate)."""
    return box_w - LABEL_PAD + 2 * 4 / 72 + LABEL_SLACK


def label_text(label: str, lines: int = 1) -> str:
    """The text a label shape shows: on two lines an explicit line break (never a wrap driven by the shape's width)."""
    return "\n".join(_wrap2(label)) if lines == 2 else label


def _seg_box(p0, p1, box) -> bool:
    """Segment p0-p1 meets box (x0, y0, x1, y1)."""
    (ax, ay), (bx, by) = p0, p1
    t0, t1 = 0.0, 1.0
    for p_, q_ in ((-(bx - ax), ax - box[0]), (bx - ax, box[2] - ax), (-(by - ay), ay - box[1]), (by - ay, box[3] - ay)):
        if p_ == 0:
            if q_ < 0:
                return False
            continue
        r = q_ / p_
        if p_ < 0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
        if t0 > t1:
            return False
    return True


def _free_spot(doc: WaveDoc, lanes: list, t_lo: float, t_hi: float, pref: tuple, label: str, unit_in: float, pitch: float,
               placed: list, avoid=None, max_dx: Optional[float] = None, size: Optional[float] = None, lines: int = 1, ok=None,
               clip: Optional[tuple] = None):
    """(x, depth, box) of a label's centre (x in inches from the time origin, depth below the diagram top) on the free side of a flat
    trace of one of `lanes`, inside [t_lo, t_hi], clear of the boxes in `placed` (LABEL_GAP beside one in its row) and of `avoid(box)`,
    accepted by `ok(box)`, nearest `pref` (x, depth; at most `max_dx` inches across); None when there is no such spot. The free side
    of a flat line is a full lane pitch high (no line of the lane above / below reaches into it): `lines` 2 fits when the two lines and
    their clearance do. `clip` (depth0, depth1): the label stays between these depths (a span's own rows; no line runs on a row
    boundary, so the label may touch it)."""
    w, h = _label_wh(label, size, lines)
    m = LABEL_CLEAR
    if clip is None and h + 2 * m > pitch + 1e-9:
        return None
    best = None
    for k in lanes:
        if not 0 <= k < len(doc.lanes) or not doc.lanes[k].cells:
            continue
        for a, b, kind in _flat_runs(doc.lanes[k]):
            x_lo, x_hi = max(a, t_lo) * unit_in + m + w / 2, min(b, t_hi) * unit_in - m - w / 2
            if x_hi < x_lo - 1e-9:
                continue
            # the free side of the line: a full pitch from the line to the nearest line of the next lane; the label centred in it, or
            # pushed to either end of it (clear of an arrow running along the gap between two lanes)
            top = (k - 0.2 if kind == "lo" else k + 0.2) * pitch + m
            bot = top + pitch - 2 * m
            if clip is not None:
                top, bot = max(top, clip[0]), min(bot, clip[1])
            if bot - top < h - 1e-9:
                continue
            z0, z1 = top + h / 2, bot - h / 2
            y_mid = (z0 + z1) / 2
            ycs = dict.fromkeys([y_mid] + ([z0, z1] if z1 >= z0 - 1e-9 else []))
            steps = 16
            near_pref = {min(max(pref[0] + d, x_lo), x_hi) for d in (0.0, -0.1, 0.1, -0.25, 0.25, -0.5, 0.5)}
            for xc, yc in [(x_, y_) for x_ in near_pref | {x_lo + (x_hi - x_lo) * i / steps for i in range(steps + 1)} for y_ in ycs]:
                if max_dx is not None and abs(xc - pref[0]) > max_dx:
                    continue
                score = abs(xc - pref[0]) + abs(yc - pref[1]) + (0.0 if yc == y_mid else 0.3)   # centred on its free side first
                if best is not None and score >= best[0]:
                    continue
                box = (xc - w / 2, yc - h / 2, xc + w / 2, yc + h / 2)
                g_ = m - 0.005
                grown = (box[0] - g_, box[1] - g_, box[2] + g_, box[3] + g_)
                apart = (box[0] - LABEL_GAP, box[1] - m, box[2] + LABEL_GAP, box[3] + m)
                if any(apart[0] < q[2] and q[0] < apart[2] and apart[1] < q[3] and q[1] < apart[3] for q in placed):
                    continue
                if avoid is not None and avoid(grown):
                    continue
                if ok is not None and not ok(box):
                    continue
                best = (score, xc, yc, box)
    return None if best is None else best[1:]


def _pin_cells(xp: str, yp: str, c: str, sn: str, w: float, h: float, size: Optional[float] = None, fit: bool = False) -> dict:
    """Text block cells putting the label's centre at page point (xp, yp), in a 1-D shape's rotated frame (c / sn its COS / SIN).
    `fit` (an arrow's label, 0.6.12): the block is as wide as the text Visio composes (FIT_W, 4 pt margins), so it never wraps."""
    out = {"TxtPinX": f"({xp}-PinX)*{c}+({yp}-PinY)*{sn}+LocPinX", "TxtPinY": f"-({xp}-PinX)*{sn}+({yp}-PinY)*{c}+LocPinY",
           "TxtWidth": f"{_num(round(shape_w(w), 4))} in", "TxtHeight": f"{_num(round(h + 0.01, 4))} in", "VerticalAlign": "1",
           "Char.Size": f"{_num(round(label_font() if size is None else size, 2))} pt"}
    if fit:
        out.update({"TxtWidth": FIT_W, "LeftMargin": "4 pt", "RightMargin": "4 pt"})
    return out


SPAN_OVERHANG = 0.1               # inches a span label may run past either end of its span (D021 allows 0.15 over a changing row)
SPAN_CENTRE = 0.03                # inches a span label placed above / below its span may sit off the span's centre
SPAN_ADJ = 0.14                   # inches between a span's rows and a label placed right above / below them (D021: check.SPAN_ADJ)
LEADER_REACH = 1.0                # inches: how far from its span a label joined by a leader may sit


def span_size(doc: WaveDoc, unit_in: float) -> float:
    """The page's one span-label size: LABEL_FONT at print scale, or every label at the 8 pt print floor when a label fits inside its
    span on one line only at the floor (shrink all, never some: mixed sizes read as different kinds of note)."""
    f = label_font()
    floor = min(f, span_font_min())
    for s in doc.spans:
        if not s.label:
            continue
        room = (s.end - s.start) * unit_in - 2 * LABEL_CLEAR
        if _label_wh(s.label, f)[0] > room + 1e-9 and _label_wh(s.label, floor)[0] <= room + 1e-9:
            return floor
    return f


LEADER_CP = "ld"                  # the connection point of a span label shape its leader starts at


def _leader(o: Ops, page: int, stencil: str, label: str, at: tuple, cell: str, cp: str, p0: tuple = (0.0, 0.0)):
    """A leader line from a span label to its span (0.6.12): a 1-D line (the WaveEdge master: no arrowheads, no text, thin grey; Shape
    Data Role WaveLeader) glued at its begin to a connection point of the label shape (`at` = its fractions of the label's width /
    height) and at its end to the span's cell's connection point `cp`, so moving the label (or the diagram) keeps it attached. It
    used to be a Text shape drawing the line as its geometry, left behind when the label moved."""
    o.add("cp_add", shape=label, name=LEADER_CP, fx=at[0], fy=at[1])
    ref = o.add("drop", master=_m("WaveEdge", stencil), page=page, x=p0[0], y=p0[1],
                data={"Role": LEADER_ROLE, "Label": "", "Arrow": ""},
                cells={"LinePattern": "1", "LineColor": "RGB(90,90,90)", "LineWeight": "0.5 pt", "BeginArrow": "0", "EndArrow": "0",
                       **NO_TEXT_BKGND})
    o.add("set_text", shape=ref, text="")
    o.add("glue", connector=ref, end="begin", shape=label, cp=LEADER_CP)
    o.add("glue", connector=ref, end="end", shape=cell, cp=cp)
    return ref


def _sg(v: float) -> str:
    return f"{'-' if v < 0 else '+'}{_num(abs(round(v, 4)))} in"


EDGE_LABEL_NEAR = 0.25            # inches: an arrow label's box is at most this far from its own arrow (D021)


def _box_seg_dist(box, p0, p1) -> float:
    """Distance between box (x0, y0, x1, y1) and segment p0-p1 (0 when they meet)."""
    if _seg_box(p0, p1, box):
        return 0.0
    cx = [box[0], box[2]]
    cy = [box[1], box[3]]
    corners = [(x, y) for x in cx for y in cy]

    def pt_seg(q, a, b):
        (ax, ay), (bx, by) = a, b
        L = (bx - ax) ** 2 + (by - ay) ** 2
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((q[0] - ax) * (bx - ax) + (q[1] - ay) * (by - ay)) / L))
        return math.dist(q, (ax + t * (bx - ax), ay + t * (by - ay)))

    def pt_box(q):
        dx = max(box[0] - q[0], 0.0, q[0] - box[2])
        dy = max(box[1] - q[1], 0.0, q[1] - box[3])
        return math.hypot(dx, dy)
    return min([pt_seg(q, p0, p1) for q in corners] + [pt_box(p0), pt_box(p1)])


def _near_path(pts: list):
    return lambda box: min(_box_seg_dist(box, a, b) for a, b in zip(pts, pts[1:])) <= EDGE_LABEL_NEAR - 0.01


def _edge_label_near(pts: list, label: str, placed: list, blocked) -> tuple:
    """An arrow label right next to its own arrow when no flat stretch is free: beside a point of its longest leg (above / below a
    level leg, right / left of a steep one), stepping along the leg until it is clear of the other labels and every arrow; (cells,
    box). The text block's centre is stored relative to the arrow's begin."""
    xa, ya = pts[0]
    w, h = _label_wh(label)
    legs = sorted(zip(pts, pts[1:]), key=lambda ab: -math.dist(*ab))
    tries = []
    for a, b in legs:
        level = abs(b[1] - a[1]) <= abs(b[0] - a[0])
        for f in (0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9):
            x, y = a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])
            dx_, dy_ = b[0] - a[0], b[1] - a[1]
            if level:                     # above / below the leg, clear of it over the label's whole width (a slant rises across it)
                d = h / 2 + 0.03 + (abs(dy_ / dx_) * w / 2 if dx_ else 0.0)
                offs = [(0.0, -d), (0.0, d)]
            else:
                d = w / 2 + 0.03 + (abs(dx_ / dy_) * h / 2 if dy_ else 0.0)
                offs = [(d, 0.0), (-d, 0.0)]
            for dx, dy in offs:
                tries.append((x + dx, y + dy))
    pick = None
    # LABEL_GAP all round first (a label right above / below a span's rows sits near the band), else LABEL_CLEAR above / below
    for (xc, yc), vgap in [(t, g) for g in (LABEL_GAP, LABEL_CLEAR) for t in tries]:
        if pick is not None:
            break
        box = (xc - w / 2, yc - h / 2, xc + w / 2, yc + h / 2)
        apart = (box[0] - LABEL_GAP, box[1] - vgap, box[2] + LABEL_GAP, box[3] + vgap)
        if any(apart[0] < q[2] and q[0] < apart[2] and apart[1] < q[3] and q[1] < apart[3] for q in placed):
            continue
        if blocked((box[0] - 0.01, box[1] - 0.01, box[2] + 0.01, box[3] + 0.01)):
            continue
        pick = (xc, yc, box)
    if pick is None:
        xc, yc = tries[0]
        pick = (xc, yc, (xc - w / 2, yc - h / 2, xc + w / 2, yc + h / 2))
    xc, yc, box = pick
    return _pin_cells(f"(BeginX{_sg(xc - xa)})", f"(BeginY{_sg(-(yc - ya))})", "COS(Angle)", "SIN(Angle)", w, h, fit=True), box


def _edge_label_free(doc: WaveDoc, pts: list, label: str, unit_in: float, pitch: float, placed: list, blocked):
    """An arrow label inside a lane next to its arrow (on the free side of a flat trace, clear of every arrow and label, within
    EDGE_LABEL_NEAR of the arrow), near the middle of the arrow's longest leg: (cells, box) or None. The text block's centre is stored
    relative to the arrow's begin."""
    xa, ya = pts[0]
    seg = max(zip(pts, pts[1:]), key=lambda ab: math.dist(*ab))
    pref = ((seg[0][0] + seg[1][0]) / 2, (seg[0][1] + seg[1][1]) / 2)
    w, _ = _label_wh(label)
    k_lo = int(min(p_[1] for p_ in pts) / pitch)
    k_hi = int(max(p_[1] for p_ in pts) / pitch)
    order = sorted(range(k_lo - 1, k_hi + 2), key=lambda k: (abs((k + 0.5) * pitch - pref[1]), k))
    xs = [p_[0] for p_ in pts]
    span_x = max(xs) - min(xs)
    t_lo, t_hi = (min(xs) - w * 3 - span_x) / unit_in, (max(xs) + w * 3 + span_x) / unit_in
    spot = None
    for more in (0.3, 0.8, 1.5):          # nearest first; further along the lanes before the band between two (D014 warns there)
        spot = _free_spot(doc, order, max(t_lo - more / unit_in, 0.0), t_hi + more / unit_in, pref, label, unit_in, pitch, placed,
                          avoid=blocked, max_dx=w / 2 + span_x / 2 + more, ok=_near_path(pts))
        if spot is not None:
            break
    if spot is None:
        return None
    xc, yc, box = spot
    w, h = _label_wh(label)
    return _pin_cells(f"(BeginX{_sg(xc - xa)})", f"(BeginY{_sg(-(yc - ya))})", "COS(Angle)", "SIN(Angle)", w, h, fit=True), box


GROUP_FONT = 9.0                  # group tags (bold), times the text scale
TAG_GAP = 0.12                    # inches between a group tag and its lanes' longest name
NAME_FONT = 10.0                  # lane names (theme wave.name_size), right-aligned NAME_MARGIN left of the waveform
NAME_MARGIN = 0.1


def _text_w(text: str, size: float, k: float = 0.55, bold: bool = False) -> float:
    return _tw(text, size, k, bold)


def name_font() -> float:
    """The lane names' size: NAME_FONT times the text scale (a page wider than PRINT_WIDTH prints scaled down: 10 pt names on a 28 in
    page came out about 6 pt on paper, under the annotation text beside them)."""
    return round(NAME_FONT * _TS[0], 2)


def name_col_for(doc: WaveDoc, scale: float = 1.0) -> float:
    """The name column: NAME_COL, wider when the longest lane name at its scaled size (plus its margins) needs more."""
    keep, _TS[0] = _TS[0], scale
    try:
        need = max((_text_w(ln.name, name_font()) for ln in doc.lanes), default=0.0) + NAME_MARGIN + 0.1
    finally:
        _TS[0] = keep
    return max(NAME_COL, round(need + 0.005, 2))


def _group_tags(doc: WaveDoc, name_col: float, top_header: bool = True) -> list:
    """[(first lane, rows, depth, title, right end, width)] of the group tags: right end in inches from the origin (the name column's
    left edge), TAG_GAP left of the group's longest lane name; a deeper group's tag sits between its lanes and the outer one."""
    n = len(doc.lanes)
    size = GROUP_FONT * _TS[0]
    out, prev = [], []
    for i, lane in enumerate(doc.lanes):
        common = 0
        while common < min(len(prev), len(lane.group)) and prev[common] == lane.group[common]:
            common += 1
        for depth in range(common, len(lane.group)):
            if depth == 0 and not top_header:
                continue
            rows = 0
            while i + rows < n and doc.lanes[i + rows].group[:depth + 1] == lane.group[:depth + 1]:
                rows += 1
            out.append([i, rows, depth, lane.group[depth], 0.0, _text_w(lane.group[depth], size, 0.6, bold=True) + 0.06])
        prev = list(lane.group)
    for t in sorted(out, key=lambda t: -t[2]):          # deepest first: an outer tag clears the inner ones
        i, rows, depth = t[0], t[1], t[2]
        names = max((_text_w(doc.lanes[k].name, name_font()) for k in range(i, i + rows)), default=0.0)
        right = name_col - NAME_MARGIN - names - TAG_GAP
        for u in out:
            if u[2] > depth and i <= u[0] < i + rows:
                right = min(right, u[4] - u[5] - TAG_GAP)
        if right - t[5] < -MARGIN + FRAME_CLEAR and right > -MARGIN - FRAME_CLEAR:
            right = -MARGIN - FRAME_CLEAR         # across the diagram's frame (D's outline, MARGIN left of the origin): wholly left of it
        t[4] = right
    return [tuple(t) for t in out]


def group_col(doc: WaveDoc, name_col: float = None, scale: float = 1.0, top_header: bool = True) -> float:
    """Width the group tags need left of the origin (at least GROUP_W_MIN)."""
    name_col = NAME_COL if name_col is None else name_col
    keep, _TS[0] = _TS[0], scale
    try:
        need = max((t[5] - t[4] for t in _group_tags(doc, name_col, top_header)), default=0.0)
    finally:
        _TS[0] = keep
    return round(max(GROUP_W_MIN, need + 0.1), 3)


EDGE_ROUTES = ("auto", "straight", "elbow")
# arrows are annotations: drawn in a colour no lane uses (the master's red was the colour of a red lane: an elbow leg read as its trace)
EDGE_PALETTE = ("#7030a0", "#a0207a", "#00807f", "#5a5a5a")     # purple, dark magenta, teal, dark grey
COLOR_NEAR = 80.0                 # RGB distance under which two colours read as one (D023)


def _rgb(c: str) -> tuple:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def color_dist(a: str, b: str) -> float:
    return math.dist(_rgb(a), _rgb(b))


def edge_color(doc: WaveDoc) -> str:
    """The arrows' colour: the source's `visiowork.edge_color`, else the first of EDGE_PALETTE far from every lane colour."""
    if doc.edge_color:
        return doc.edge_color
    used = {ln.color or "#000000" for ln in doc.lanes}
    return next((c for c in EDGE_PALETTE if all(color_dist(c, u) > COLOR_NEAR for u in used)), EDGE_PALETTE[0])
ELBOW_LANES = 3                   # auto: an arrow over this many lane rows or more is drawn as an elbow (no long diagonal)


def _mark_cell(lane: Lane, t: float) -> int:
    """Index of the cell holding time t (the last cell for its end)."""
    sp = cell_spans(lane)
    for k, (a, b) in enumerate(sp):
        if a - 1e-9 <= t < b:
            return k
    return 0 if t < sp[0][0] else len(sp) - 1


def _cp_name(prefix: str, t: float) -> str:
    """A connection-point row name for time t: the formula `Connections.<name>.X` refers to it, so the name holds letters, digits and
    `_` only (t = 200.5 is `nd200_5`; a `.` in the name made Visio read `Connections.nd200.5.X`, which names no row: the glued end fell
    to the page origin)."""
    return prefix + _num(round(t, 6)).replace("-", "m").replace(".", "_")


def _mark_fraction(lane: Lane, ci: int, t: float) -> float:
    """Where time t sits in cell ci, as a fraction of its width (0 = its start)."""
    a, b = cell_spans(lane)[ci]
    return 0.0 if b <= a else (t - a) / (b - a)


def _shape_route(style: str) -> str:
    """The WaveDrom shapes that are drawn orthogonal: -| (across, then up / down), |- (up / down, then across), -|- (across, up /
    down at the middle, across); "" for the others."""
    core = (style or "").strip("<>")
    return core if core in ("-|", "|-", "-|-") else ""


def _route_pts(route: str, a: tuple, z: tuple, gy: Optional[float] = None) -> list:
    (xa, ya), (xb, yb) = a, z
    if route == "|-|":                    # down / up at the source time to the gap at depth gy, across there, down / up to the target
        return [a, (xa, gy), (xb, gy), z]
    if route == "-|":
        return [a, (xb, ya), z]
    if route == "|-":
        return [a, (xa, yb), z]
    if route == "-|-":
        mx = (xa + xb) / 2
        return [a, (mx, ya), (mx, yb), z]
    return [a, z]


def _collinear_overlap(pts: list, others: list) -> bool:
    """A leg of `pts` runs along a leg of another arrow (the two would read as one line). Two arrows leaving (or reaching) one node
    share their first leg's start there: that fan-out is not counted."""
    for p0, p1 in zip(pts, pts[1:]):
        for q in others:
            for q0, q1 in zip(q, q[1:]):
                shared = {p0, p1} & {q0, q1} & {pts[0], pts[-1]} & {q[0], q[-1]}
                if shared:
                    continue
                if abs(p0[1] - p1[1]) < 1e-9 and abs(q0[1] - q1[1]) < 1e-9 and abs(p0[1] - q0[1]) < 0.02:
                    if min(max(p0[0], p1[0]), max(q0[0], q1[0])) - max(min(p0[0], p1[0]), min(q0[0], q1[0])) > 0.02:
                        return True
                if abs(p0[0] - p1[0]) < 1e-9 and abs(q0[0] - q1[0]) < 1e-9 and abs(p0[0] - q0[0]) < 0.02:
                    if min(max(p0[1], p1[1]), max(q0[1], q1[1])) - max(min(p0[1], p1[1]), min(q0[1], q1[1])) > 0.02:
                        return True
    return False


# ---- an elbow must not read as waveform: a level leg inside a lane's level band (between its 0.2 and 0.8 lines) runs parallel to its
# trace within LEG_NEAR and reads as the signal stepping; a steep leg within VLEG_NEAR of a trace's edge reads as that edge
LEG_NEAR = 0.12                   # inches (D023)
LEG_RUN = 0.3                     # inches of such a run that are tolerated (crossing a short pulse)
VLEG_NEAR = 0.05                  # inches (D023)
VLEG_RUN = 0.1


def lane_lines(doc: WaveDoc, unit_in: float, pitch: float) -> list:
    """Per lane: ([(x0, x1, depth)] level lines, [(x, depth0, depth1)] edges) as drawn (inches from the time origin, depth below the
    diagram top): a low line at 0.8 of the row, a high one at 0.2, a bus both, a clock both halves, an edge at every level change."""
    out = []
    for k, lane in enumerate(doc.lanes):
        hs, vs = [], []
        hi_y, lo_y, top, bot = (k + 0.2) * pitch, (k + 0.8) * pitch, (k + 0.2) * pitch, (k + 0.8) * pitch
        prev = None
        sp = cell_spans(lane)
        items = []
        if lane.lead and sp and sp[0][0] > 0:
            items.append((0.0, sp[0][0], lane.lead, None))
        items += [(a, b, c.value, j) for j, (c, (a, b)) in enumerate(zip(lane.cells, sp))]
        for a, b, v, j in items:
            x0, x1 = a * unit_in, b * unit_in
            if v in "pPnN" and j is not None:
                xm = (a + clock_half(lane, j)) * unit_in
                first, second = (hi_y, lo_y) if v in "pP" else (lo_y, hi_y)
                hs += [(x0, xm, first), (xm, x1, second)]
                vs += [(x0, top, bot), (xm, top, bot)]
                prev = "lo" if v in "pP" else "hi"
                continue
            kind = "lo" if v in _LO else "hi" if v in _HI else "z" if v == "z" else None if v == "|" else "bus"
            if kind == "lo":
                hs.append((x0, x1, lo_y))
            elif kind == "hi":
                hs.append((x0, x1, hi_y))
            elif kind == "z":
                hs.append((x0, x1, (k + 0.5) * pitch))
            elif kind == "bus":
                hs += [(x0, x1, hi_y), (x0, x1, lo_y)]
            if kind and prev and (kind != prev or kind == "bus"):
                vs.append((x0, top, bot))
            prev = kind or prev
        out.append((hs, vs))
    return out


def _overlap(a0, a1, b0, b1) -> float:
    return max(0.0, min(max(a0, a1), max(b0, b1)) - max(min(a0, a1), min(b0, b1)))


def route_faults(pts: list, lines: list, pitch: float, end_rows: tuple = ()) -> float:
    """Inches of the path that read as waveform: a level leg inside a lane's level band within LEG_NEAR of that lane's level line, a
    steep leg within VLEG_NEAR of an edge of a lane it passes (the rows of its own ends aside)."""
    tot = 0.0
    for p0, p1 in zip(pts, pts[1:]):
        if abs(p0[1] - p1[1]) < 1e-9 and abs(p0[0] - p1[0]) > 1e-9:
            y = p0[1]
            k = int(math.floor(y / pitch + 1e-9))
            f = y / pitch - k
            if 0 <= k < len(lines) and 0.2 - 1e-6 <= f <= 0.8 + 1e-6:
                tot += sum(_overlap(p0[0], p1[0], a, b) for a, b, yy in lines[k][0] if abs(yy - y) <= LEG_NEAR + 1e-6)
            else:                         # in the gap between two lanes: only a line it would sit on counts
                for kk in (k - 1, k):
                    if 0 <= kk < len(lines):
                        tot += sum(_overlap(p0[0], p1[0], a, b) for a, b, yy in lines[kk][0] if abs(yy - y) < LABEL_CLEAR)
        elif abs(p0[0] - p1[0]) < 1e-9 and abs(p0[1] - p1[1]) > 1e-9:
            x = p0[0]
            for kk, (_, vs) in enumerate(lines):
                if kk in end_rows:
                    continue
                tot += sum(_overlap(p0[1], p1[1], d0, d1) for xe, d0, d1 in vs if abs(xe - x) <= VLEG_NEAR + 1e-6)
    return tot


HLEG_CLEAR = 0.06                 # inches: a level leg this close to a level trace over HLEG_RUN reads as the trace (D023 error)
HLEG_RUN = 0.3
VLEG_CLEAR = 0.03                 # inches: a vertical leg this close to a trace's edge reads as that edge (D023 error)


def hard_faults(pts: list, lines: list, pitch: float, end_rows: tuple = ()) -> float:
    """Inches of the path on a trace: level legs within HLEG_CLEAR of a level line, vertical legs within VLEG_CLEAR of an edge of a
    lane other than its own ends' (weighted 10: a vertical leg on an edge is never tolerated)."""
    tot = 0.0
    for p0, p1 in zip(pts, pts[1:]):
        if abs(p0[1] - p1[1]) < 1e-9 and abs(p0[0] - p1[0]) > 1e-9:
            for hs, _ in lines:
                tot += sum(_overlap(p0[0], p1[0], a, b) for a, b, yy in hs if abs(yy - p0[1]) <= HLEG_CLEAR + 0.005)
        elif abs(p0[0] - p1[0]) < 1e-9 and abs(p0[1] - p1[1]) > 1e-9:
            for kk, (_, vs) in enumerate(lines):
                if kk in end_rows:
                    continue
                tot += 10 * sum(_overlap(p0[1], p1[1], d0, d1) for xe, d0, d1 in vs if abs(xe - p0[0]) <= VLEG_CLEAR + 0.005)
    return tot


def _gap_depth(lines: list, g: int, x0: float, x1: float, pitch: float) -> tuple:
    """(depth, clearance) of a level leg from x0 to x1 in the gap above lane g: midway between the upper lane's lowest line and the lower
    lane's highest line over that stretch (the band where the two traces are farthest apart)."""
    lo_x, hi_x = min(x0, x1), max(x0, x1)

    def ys(k):
        if not 0 <= k < len(lines):
            return []
        return [yy for a, b, yy in lines[k][0] if _overlap(lo_x, hi_x, a, b) > 1e-9 or (a - 1e-9 <= lo_x <= b + 1e-9)]
    up, down = ys(g - 1), ys(g)
    upper = max(up) if up else (g - 0.8) * pitch
    lower = min(down) if down else (g + 0.2) * pitch
    if lower <= upper:                    # a z line / odd trace: the boundary itself
        return g * pitch, 0.0
    return (upper + lower) / 2, (lower - upper) / 2


def _choose_route(cands: list, scores: list):
    """The candidate (route, points, gap) with the lowest score (the first on a tie)."""
    return cands[min(range(len(cands)), key=lambda i: (scores[i], i))]


def _edge_path(src: tuple, dst: tuple, style: str, mode: str, unit_in: float, pitch: float, others: list,
               lines: Optional[list] = None) -> tuple:
    """(route, points, gap depth) of an arrow from node src to node dst ((lane, cell, time, mark?) each), in inches from the time origin
    / depth below the diagram top. WaveDrom's -| / |- / -|- shapes are drawn as they say; another arrow is straight, unless it spans
    ELBOW_LANES lane rows or more (`auto`) or `elbow` is asked: then it is the elbow that reads least as waveform and does not run along
    another arrow: down / up at its source time and across to its target (|-), across first (-|), down / up to a gap between two lanes,
    across there (in the band where the two lanes' traces are farthest apart) and down / up at the target time (|-|), or, when a
    vertical leg would run on another lane's edge, a jog: across in a gap near the source to a time clear of every edge, down / up there
    to a gap near the target and across (|-|-|). A level leg never within HLEG_CLEAR of a trace, a vertical one never within
    VLEG_CLEAR of an edge, where a route can avoid it."""
    a = (src[2] * unit_in, (src[0] + 0.5) * pitch)
    z = (dst[2] * unit_in, (dst[0] + 0.5) * pitch)
    route = _shape_route(style)
    if src[0] == dst[0] or abs(a[0] - z[0]) < 1e-9:
        return "", _route_pts("", a, z), None
    if route or not (mode == "elbow" or (mode == "auto" and abs(dst[0] - src[0]) >= ELBOW_LANES)):
        return route, _route_pts(route, a, z), None
    r0, r1 = sorted((src[0], dst[0]))
    ends = (src[0], dst[0])
    cands = [("|-", _route_pts("|-", a, z), None), ("-|", _route_pts("-|", a, z), None)]
    clear = [0.0, 0.0]
    for g in range(r0 + 1, r1 + 1):
        gy, c = _gap_depth(lines, g, a[0], z[0], pitch) if lines is not None else (g * pitch, 0.08)
        cands.append(("|-|", _route_pts("|-|", a, z, gy), gy))
        clear.append(c)

    def score(i, pts):
        sc = 0.0
        if lines is not None:
            sc = 100 * hard_faults(pts, lines, pitch, ends) + route_faults(pts, lines, pitch, ends)
        if _collinear_overlap(pts, others):
            sc += 1000.0
        return sc + 0.01 * (len(pts) - 3) - 0.1 * clear[i]
    scores = [score(i, pts) for i, (_, pts, _) in enumerate(cands)]
    if lines is not None and min(scores) >= 0.5:
        # every simple elbow runs on a trace: a jog, its vertical leg at a time clear of every edge of the lanes it crosses
        down = dst[0] > src[0]
        g_src = src[0] + 1 if down else src[0]           # the gap next to the source row / next to the target row
        g_dst = dst[0] if down else dst[0] + 1
        xs = sorted({a[0] + (z[0] - a[0]) * i / 24 for i in range(1, 24)})
        for xm in xs:
            gy1, c1 = _gap_depth(lines, g_src, a[0], xm, pitch)
            gy2, c2 = _gap_depth(lines, g_dst, xm, z[0], pitch)
            pts = [a, (a[0], gy1), (xm, gy1), (xm, gy2), (z[0], gy2), z]
            cands.append(("|-|-|", pts, (gy1, xm, gy2)))
            clear.append(min(c1, c2))
            scores.append(score(len(cands) - 1, pts) + 0.002 * abs(xm - (a[0] + z[0]) / 2))
    return _choose_route(cands, scores)


def _arrow_obstacles(paths: list) -> list:
    """The arrow paths a label must keep clear of."""
    return list(paths)


def _elbow_rows(route: str, gap_dy: Optional[float] = None) -> list:
    """Geometry rows of an elbow WaveEdge in its own (rotated 1-D) frame: begin (0, 0), end (Width, 0); a corner at page offset (dx, dy)
    from the begin is at (dx*COS(Angle)+dy*SIN(Angle), -dx*SIN(Angle)+dy*COS(Angle)), so the corners follow the glued ends."""
    def corner(dx: str, dy: str) -> list:
        return ["L", f"({dx})*COS(Angle)+({dy})*SIN(Angle)", f"-({dx})*SIN(Angle)+({dy})*COS(Angle)"]
    if route == "|-|-|":                  # gap_dy = (dy1, dx, dy2): page offsets from the begin (constants: the lanes move together)
        dy1, dx, dy2 = (f"{_num(round(v, 6))} in" for v in gap_dy)
        mid = [corner("0", dy1), corner(dx, dy1), corner(dx, dy2), corner("EndX-BeginX", dy2)]
    elif route == "|-|":                  # the gap's page offset from the begin is a constant: the lanes move together
        dy = f"{_num(round(gap_dy, 6))} in"
        mid = [corner("0", dy), corner("EndX-BeginX", dy)]
    else:
        mid = {"-|": [corner("EndX-BeginX", "0")], "|-": [corner("0", "EndY-BeginY")],
               "-|-": [corner("(EndX-BeginX)*0.5", "0"), corner("(EndX-BeginX)*0.5", "EndY-BeginY")]}[route]
    return [["M", 0, 0], *mid, ["L", "Width", 0]]


def _cell_at(lane: Lane, t: float, end: bool) -> tuple:
    """(cell index, fraction of its width) of time t: the cell starting at or holding t (end: the cell ending at or holding t)."""
    spans = cell_spans(lane)
    for k, (a, b) in enumerate(spans):
        if (a <= t < b) if not end else (a < t <= b):
            return k, (t - a) / (b - a)
    k = 0 if t < spans[0][0] else len(spans) - 1
    a, b = spans[k]
    if not end and 0 <= t < a and k == 0:
        return 0, (t - a) / (b - a)      # in the lead before the first cell (a clock's first edge after the window start): left of it
    return k, (0.0 if not end else 1.0) if t < spans[0][0] or t > spans[-1][1] else (t - a) / (b - a)


def _lane_data(lane: Lane, doc: WaveDoc) -> dict:
    return {"Lane": lane.name, "Period": _num(lane.period), "Phase": _num(lane.phase), "Src": lane.src or "",
            "Async": "1" if lane.async_ else "0", "Lead": lane.lead or "",
            "Group": json.dumps(lane.group, ensure_ascii=False) if lane.group else "",
            "UnitNs": "" if doc.unit_ns is None else _num(doc.unit_ns),
            "Color": lane.color or "", "Weight": _num(lane.weight if lane.weight is not None else theme()["weight"]),
            **({"Runs": "1"} if lane.runs else {}), **({"Alias": "1"} if lane.alias else {}), **({"Role": lane.role} if lane.role else {})}


def dropped_edges(doc: WaveDoc) -> list:
    """The source's edges that cannot be drawn, each as "<edge>: node 'x' is on no cell": WaveDrom silently ignores an edge whose node
    no cell carries (a node letter past the lane's last cell, or two marks that collided on one cell)."""
    nodes = {c.node for ln in doc.lanes for c in ln.cells if c.node} | {k for ln in doc.lanes for k in ln.marks}
    out = []
    for e in doc.edges:
        miss = [x for x in (e.src_node, e.dst_node) if x and x not in nodes]
        if miss:
            name = f"{e.src_node}{e.style}{e.dst_node}" + (f" {e.label}" if e.label else "")
            out.append(f"{name!r}: node {', '.join(repr(m) for m in miss)} is on no cell")
    return out


def wave_ops(doc: WaveDoc, page: int, origin: tuple, unit_in: float, *, name_col: float = NAME_COL,
             pitch: float = LANE_PITCH, stencil: str = STENCIL, ops: Optional[Ops] = None, diagram_data: Optional[dict] = None,
             top_header: bool = True, edge_route: Optional[str] = None, ruler: bool = False, scale: float = 1.0,
             group_w: Optional[float] = None, span_pt: Optional[float] = None, foot_rows: int = 0,
             probe: Optional[dict] = None, labels: Optional[list] = None) -> Ops:
    """Ops that draw `doc` with its top-left (the lanes' left edge / top) at `origin` (inches); `unit_in` = inches per base time unit.
    `ops`: append to these (one ref space for several diagrams); `diagram_data`: extra Shape Data on D; `top_header` False: no side
    label for the top-level group (a block's bold header above the diagram names it). `edge_route`: auto | straight | elbow (default:
    the doc's, else auto); `ruler`: a ns time axis under the lanes; `scale`: the annotation text scale (see text_scale); `group_w`: the
    group-tag column width left of the origin (default: what the tags need). `foot_rows` 1: keep a row of room under the lanes (above the
    ruler) for the labels of spans on the last lane that find no spot in or right next to their rows; `probe`: a dict, its "foot" set
    to 1 when the drawing needs that room (see foot_rows_for). `labels`: collect the span label shapes here (the caller draws them
    with span_label_text after everything else on the page); default: drawn at the end of these ops."""
    ox, oy = origin
    label_q: list = [] if labels is None else labels
    _TS[0] = scale
    span_pt = span_pt or span_size(doc, unit_in)
    foot = foot_h(span_pt) if foot_rows else 0.0
    edge_route = edge_route or doc.edge_route or "auto"
    if edge_route not in EDGE_ROUTES:
        raise ValueError(f"edge_route must be one of {' | '.join(EDGE_ROUTES)}, got {edge_route!r}")
    gw = group_w if group_w is not None else group_col(doc, name_col, scale)
    o = ops if ops is not None else Ops()
    diagram_data = {**vcd_data(doc), **(diagram_data or {})}
    lost = dropped_edges(doc)
    if lost:                              # recorded on D: `visiowork check` (D018) fails on an arrow the source has and the page lacks
        diagram_data["EdgesDropped"] = "; ".join(lost)
    n = len(doc.lanes)
    for ln in doc.lanes:
        for c in ln.cells:
            if c.label:
                _check_text(c.label, f"lane {ln.name!r}: data label")
        if len(ln.cells) > CAP:
            raise ValueError(f"lane {ln.name!r} has {len(ln.cells)} cycles (> {CAP}, the slots of a lane): stop and ask the user; "
                             "pick a coarser base unit / shorter window")
    if n > st.SLOTS:
        raise ValueError(f"the waveform has {n} lanes (> {st.SLOTS}, the slots of a diagram): stop and ask the user; "
                         "pick fewer signals or split them over several diagrams")
    span_idx = [span_lane_index(doc, s) for s in doc.spans]     # "<group>/<lane>" or a lane name that is unique
    for s, idx in zip(doc.spans, span_idx):
        if idx and idx != list(range(idx[0], idx[-1] + 1)):
            raise ValueError(f"span {s.label!r}: lanes {s.lanes} are not adjacent in the diagram (a span covers a contiguous block of "
                             "lanes); split it into one span per adjacent group or reorder the lanes")
    unit_w = [name_col + lane_end(ln) * unit_in for ln in doc.lanes]
    total_w = max(unit_w, default=name_col)
    if doc.title:
        t = theme()
        ref = o.add("drop", master=_m("Text", stencil), page=page, x=ox + total_w / 2, y=oy + TITLE_H / 2 + 0.05,
                    w=max(total_w * 0.8, 3.0), h=TITLE_H, data={"Role": "WaveTitle"},
                    cells={"Char.Size": t["title_size"], "Char.Color": "RGB(0,0,0)", "Para.HorzAlign": "1", "VerticalAlign": "1"})
        o.add("set_text", shape=ref, text=doc.title)
    # group titles: one WaveHeader per group extent, left of the name cells; its tag right next to the group's lane names
    for i, rows, depth, title, right, tw in _group_tags(doc, name_col, top_header):
        col = doc.group_colors.get(title, "")
        hw = gw + total_w
        x_right = gw + right                       # the tag's right end in the header's own frame (its left edge at ox - gw)
        o.add("drop", master=_m("WaveHeader", stencil), page=page, x=ox - gw + hw / 2, y=oy - (i + rows / 2) * pitch,
              w=hw, h=rows * pitch,
              data={"Title": title, "Depth": str(depth), "Rows": str(rows), "Color": col, "Sep": "1" if depth == 0 and i > 0 else "0"},
              cells={"Char.Size": f"{_num(round(GROUP_FONT * scale, 2))} pt", "Para.HorzAlign": "2", "LeftMargin": "0 in",
                     "RightMargin": "0 in", "TxtWidth": f"{_num(round(tw, 4))} in", "TxtPinX": f"{_num(round(x_right - tw / 2, 4))} in"})
    lane_refs: list = []
    if n:
        # the dropped diagram is [D + clk + rst_n]: reuse those two lanes, add the rest below the last one with the lane's own menu action
        d = o.add("wave_diagram", master=_m("WaveDiagram", stencil), page=page, x=ox + DROP_DX, y=oy - DROP_DY,
                  data={"Unit": _num(unit_in), "NameCol": _num(name_col), **(diagram_data or {}),
                        "Ruler": "1" if ruler and doc.unit_ns else "0"})
        o.add("set_cells", shape=d, cells=dict(FRAME_CELLS))
        if n == 1:
            o.add("wave_lane_delete", lane=o.add("wave_lane", diagram=d, row=2))
            o.add("wave_sweep", diagram=d)
        for i, lane in enumerate(doc.lanes):
            if i < 2:
                lref = o.add("wave_lane", diagram=d, row=i + 1)
            else:
                lref = o.add("wave_lane_add", lane=lane_refs[-1], where="below")
            lane_refs.append(lref)
            fill = dict(lane=lref, name=lane.name, data=_lane_data(lane, doc), cells=[list(c) for c in effective_cells(lane.cells)])
            if lane.runs or any(c.dur is not None for c in lane.cells):   # own durations: a run lane, or a clipped last cell
                fill["durs"] = [_num(b - a) for a, b in cell_spans(lane)]
                # a clock cell whose edge is not at its own mid (a cycle cut at the window end): where that edge is
                halves = [(_num(clock_half(lane, k)) if c.value in "pPnN" and abs(clock_half(lane, k) - (b - a) / 2) > 1e-9 else None)
                          for k, (c, (a, b)) in enumerate(zip(lane.cells, cell_spans(lane)))]
                if any(h is not None for h in halves):
                    fill["halves"] = halves
            o.add("wave_lane_fill", **fill)
            if abs(name_font() - NAME_FONT) > 1e-9:     # a page printed scaled down: the name grows with it (>= 8 pt on paper)
                o.add("set_cells", shape=lref, cells={"Char.Size": f"{_num(name_font())} pt"})
    cache: dict = {}

    def cell_ref(li: int, ci: int) -> str:
        if (li, ci) not in cache:
            cache[(li, ci)] = o.add("wave_cell", lane=lane_refs[li], index=ci)
        return cache[(li, ci)]

    node_cps: dict = {}

    def node_cp(li: int, ci: int, t: float):
        """The cell's connection point at time t, mid-row (an arrow end): `nd` at the cell's start, else one at that fraction."""
        ref = cell_ref(li, ci)
        f = _mark_fraction(doc.lanes[li], ci, t)
        name = NODE_CP if abs(f) < 1e-9 else _cp_name("nd", t)
        if (li, ci, name) not in node_cps:
            node_cps[(li, ci, name)] = True
            o.add("cp_add", shape=ref, name=name, fx=round(f, 6), fy=0.5)
        return ref, name

    def leader_end(idx: list, tx: float, ty: float) -> tuple:
        """(cell ref, connection point) of a leader's span end at (tx, ty) (inches from the time origin, depth below the diagram top):
        on the span's lane row holding ty (the nearest with cells), at that time and height of the cell."""
        rows_ = [k for k in idx if doc.lanes[k].cells]
        k = min(rows_, key=lambda k: (0 if k * pitch - 1e-9 <= ty <= (k + 1) * pitch + 1e-9 else 1, abs((k + 0.5) * pitch - ty)))
        fy = round(min(max(1 - (ty - k * pitch) / pitch, 0.0), 1.0), 6)
        t = tx / unit_in
        lane = doc.lanes[k]
        ci, fx = _cell_at(lane, t, t >= lane_end(lane) - 1e-9)
        ref = cell_ref(k, ci)
        name = _cp_name("ld", t) + "_" + _num(round(fy * 1000))
        if (k, ci, name) not in node_cps:
            node_cps[(k, ci, name)] = True
            o.add("cp_add", shape=ref, name=name, fx=round(fx, 6), fy=fy)
        return ref, name

    nodes: dict = {}                  # node -> (lane, cell, time, a `marks` node?)
    for li, lane in enumerate(doc.lanes):
        sp = cell_spans(lane)
        for ci, c in enumerate(lane.cells):
            if c.node and c.node not in nodes:
                nodes[c.node] = (li, ci, sp[ci][0], False)
        for k, t in lane.marks.items():
            if k not in nodes and lane.cells:
                nodes[k] = (li, _mark_cell(lane, t), t, True)
    label_boxes: list = []            # (x0, depth0, x1, depth1) of every label placed so far (inches; depth below the diagram top)
    # every arrow's path first (inches from the time origin, depth below the diagram top): no label is placed across one
    drawn = []
    paths: list = []
    lines = lane_lines(doc, unit_in, pitch)
    for e in doc.edges:
        src = nodes.get(e.src_node)
        dst = nodes.get(e.dst_node) if e.dst_node else None
        if src is None or (e.dst_node and dst is None):
            continue                      # WaveDrom ignores an edge that names an unknown node
        d_ = dst if dst is not None else src
        route, pts, gap = _edge_path(src, d_, e.style, edge_route, unit_in, pitch, paths, lines)
        paths.append(pts)
        drawn.append((e, src, d_, route, pts, gap))
    obstacles = _arrow_obstacles(paths)

    def blocked(box) -> bool:
        return any(_seg_box(a, b, box) for pts in obstacles for a, b in zip(pts, pts[1:]))

    # z order of the spans: the widest at the back (see below), so a span is covered by every span after it in `order`; a label stays
    # off the box of every span drawn in front of its own (it was the span's own text before 0.6.8; now in front of the page, it keeps
    # that placement, so a page reads the same either way)
    order = sorted(zip(doc.spans, span_idx), key=lambda x: -(0 if not x[1] else
                                                              (x[0].end - x[0].start) * (max(x[1]) - min(x[1]) + 1)))
    front: dict = {}
    for k_, (s_, i_) in enumerate(order):
        front[id(s_)] = [(o_.start * unit_in, min(j_) * pitch, o_.end * unit_in, (max(j_) + 1) * pitch) for o_, j_ in order[k_ + 1:] if j_]

    def span_label(s, idx, stage: int):
        """(drop kwargs, extra Shape Data, leader) of span s's label, at the page's one span-label size, clear of the other labels, of
        every arrow, of the lane-name column and of every span drawn in front of s (its fill would cover the label). The x axis is time:
        the label stays over the span's own time range, centred on it, never moved sideways. Stage 1: inside the span's rows, on the free
        side of a flat trace, at most SPAN_OVERHANG past either end (one line, else two). Stage 2: centred right above or below the span's
        rows (Shape Data LabelAt), over flat stretches. Stage 3: the nearest free spot on or reaching the lane row right above / below
        the span's rows, joined to the span by a short leader line (Leader = 1); else, for a span on the last lane over bus / clock lanes
        only, centred right below that lane (in the room kept under the lanes: `foot_rows`); else centred on the span in its rows (D014
        may warn). Before that last fallback (0.6.11): the nearest free spot on any row of the span's own lane group, with a leader.
        Every stage keeps the label off the rows of another lane group (D027). A span touching another on a shared row
        (one ends where the other starts) first looks for a stage-3 spot centred over its own time range, and never takes one centred
        over or past the span it touches; it may overhang that span by SPAN_OVERHANG. Stage 0 runs stages 2 and 3's neighbour searches first for a span whose rows hold no flat trace over its time (it has
        no spot of its own, so it picks before the others take its neighbours' free sides). None when the stage finds no spot (every
        span gets its own rows before any other label takes a neighbour's row or a leader). `leader`: (x0, depth0, x1, depth1) of the
        leader line, or None."""
        lo, hi = min(idx), max(idx)
        top = doc.lanes[lo]
        k0, f0 = _cell_at(top, s.start, False)
        a0 = cell_spans(top)[k0]
        t_b = a0[0] + f0 * (a0[1] - a0[0])                 # where the span's begin is glued (its start, or the cell's corner)
        if not s.label:
            return {}, {}, None, None
        x0s, x1s = s.start * unit_in, s.end * unit_in
        xm = (x0s + x1s) / 2
        y0s, y1s = lo * pitch, (hi + 1) * pitch
        rows = list(range(lo, hi + 1))
        # no flat trace in its rows over its time (bus / clock lanes): no spot of its own, so it picks its neighbours' first (stage 0)
        homeless = not any(a < s.end and b > s.start for k in rows for a, b, _ in _flat_runs(doc.lanes[k]))
        if stage == 0 and not homeless:
            return None
        size = span_pt
        pref = (xm, (y0s + y1s) / 2)
        covers = front.get(id(s), [])
        # the rows of the span's own lane group(s): the label never goes on a row of another group (a group tag names every run of
        # lanes; a label on the row of the group above reads as an event of that group: D027). Past the first / last lane is free.
        grps = {tuple(doc.lanes[k].group) for k in rows}
        g_lo, g_hi = lo, hi
        while g_lo > 0 and tuple(doc.lanes[g_lo - 1].group) in grps:
            g_lo -= 1
        while g_hi + 1 < len(doc.lanes) and tuple(doc.lanes[g_hi + 1].group) in grps:
            g_hi += 1
        gy0 = g_lo * pitch if g_lo > 0 else -1e9
        gy1 = (g_hi + 1) * pitch if g_hi + 1 < len(doc.lanes) else 1e9

        def in_group(box):
            return box[1] >= gy0 - 1e-6 and box[3] <= gy1 + 1e-6
        # a span touching another on a shared row (one ends where the other starts): its label centred over its own time range, so the
        # two labels (and their leaders) never swap sides
        nbrs = [(o_.start * unit_in, o_.end * unit_in) for o_, j_ in zip(doc.spans, span_idx)
                if o_ is not s and j_ and min(j_) <= hi and max(j_) >= lo and (abs(o_.end - s.start) < 1e-9 or abs(o_.start - s.end) < 1e-9)]
        touching = bool(nbrs)

        def overhang(box, r):             # a span touching s at one end, the label no more than SPAN_OVERHANG over it (as over a free row)
            return (abs(r[0] - x1s) < 1e-6 and box[2] - r[0] <= SPAN_OVERHANG + 1e-6) or \
                (abs(r[2] - x0s) < 1e-6 and r[2] - box[0] <= SPAN_OVERHANG + 1e-6)

        def avoid(box):
            return blocked(box) or any(box[0] < r[2] - 0.005 and r[0] < box[2] - 0.005 and box[1] < r[3] - 0.005 and r[1] < box[3] - 0.005
                                       and not overhang(box, r) for r in covers)

        def within(box):                  # over the span's time range (a small overhang), right of the lane-name column
            return box[0] >= max(x0s - SPAN_OVERHANG, LABEL_CLEAR) - 1e-6 and box[2] <= x1s + SPAN_OVERHANG + 1e-6

        def own(box):                     # ... and inside the span's rows
            return within(box) and box[1] >= y0s - 1e-6 and box[3] <= y1s + 1e-6
        free, lines_n, leader, at = None, 1, None, ""
        reach = SPAN_OVERHANG / unit_in
        for n_ in (1, 2):
            free = _free_spot(doc, rows, max(s.start - reach, 0.0), s.end + reach, pref, s.label, unit_in, pitch, label_boxes,
                              avoid=avoid, size=size, lines=n_, ok=own, clip=(y0s, y1s))
            if free is not None:
                lines_n = n_
                break
        if free is None and stage != 1:
            # centred right above / below the span's rows (same time range: never moved sideways), over flat stretches of that row
            cands = []
            for side, near_, clip_, py in (("above", [lo - 1, lo], (y0s - pitch, y0s), lambda h: y0s - h / 2),
                                           ("below", [hi, hi + 1], (y1s, y1s + pitch), lambda h: y1s + h / 2)):
                if not (0 <= near_[0] and near_[-1] < len(doc.lanes)):
                    continue
                for n_ in (1, 2):
                    w_, h_ = _label_wh(s.label, size, n_)

                    def ok(box, side=side, w_=w_):
                        if abs((box[0] + box[2]) / 2 - xm) > SPAN_CENTRE + 1e-6 or box[0] < LABEL_CLEAR - 1e-6 or not in_group(box):
                            return False
                        return y0s - SPAN_ADJ <= box[3] <= y0s + 1e-6 if side == "above" else y1s - 1e-6 <= box[1] <= y1s + SPAN_ADJ
                    half = (w_ / 2 + LABEL_CLEAR + SPAN_CENTRE) / unit_in
                    got = _free_spot(doc, near_, max(xm / unit_in - half, 0.0), xm / unit_in + half, (xm, py(h_)), s.label, unit_in,
                                     pitch, label_boxes, avoid=avoid, size=size, lines=n_, ok=ok, clip=clip_)
                    if got is not None:
                        cands.append((abs(got[1] - py(h_)) + (0.5 if n_ == 2 else 0.0), side, n_, got))
                        break
            if cands:
                _, at, lines_n, free = min(cands, key=lambda c: c[0])
        if free is None and 0 < stage < 3:
            return None
        def clear_of(box):
            ap = (box[0] - LABEL_GAP, box[1] - LABEL_CLEAR, box[2] + LABEL_GAP, box[3] + LABEL_CLEAR)
            return not any(ap[0] < q[2] and q[0] < ap[2] and ap[1] < q[3] and q[1] < ap[3] for q in label_boxes)

        def adjacent(box):                # on the span's rows or reaching the lane row right above / below them (D027)
            return box[3] >= y0s - pitch - 1e-6 and box[1] <= y1s + pitch + 1e-6
        # no room in or right next to its rows: the nearest free spot reaching the lane row right above / below them, joined by a leader
        # (never farther: the label would read as a note on a lane the span does not cover, its leader crossing the lanes between). The
        # free side of a flat trace reaches 0.2 of a lane into the next lane's row, so the lanes two away are searched too.
        near = [k for k in range(lo - 2, hi + 3) if 0 <= k < len(doc.lanes)]
        def over_own(box):
            return x0s - 1e-6 <= (box[0] + box[2]) / 2 <= x1s + 1e-6

        def over_nbr(box):                # centred over (or past) a span touching s: it would read as that span's label, its leader
            xc_ = (box[0] + box[2]) / 2   # crossing that span's
            return any((xc_ < x0s - 1e-6) if b_ <= x0s + 1e-6 else (xc_ > x1s + 1e-6) for a_, b_ in nbrs)
        grp_rows = [k for k in range(g_lo, g_hi + 1) if doc.lanes[k].cells]
        tries = ([(LEADER_REACH, True, near, True), (2 * LEADER_REACH, True, near, True)] if touching else []) + \
            [(LEADER_REACH, False, near, True), (2 * LEADER_REACH, False, near, True)]

        def leader_search(tries, n_=1, sides=True):
            free, leader = None, None
            for far, centred, rows_, need_adj in tries:
                if free is not None:
                    break
                reach = (_label_wh(s.label, size)[0] + far) / unit_in
                free = _free_spot(doc, rows_, max(s.start - reach, 0.0), s.end + reach, (pref[0], y0s), s.label, unit_in, pitch,
                                  label_boxes, avoid=avoid, size=size, lines=n_,
                                  ok=lambda b, c_=centred, a_=need_adj: (b[0] >= LABEL_CLEAR - 1e-6 and (adjacent(b) or not a_)
                                                                         and in_group(b) and (over_own(b) if c_ else not (sides and over_nbr(b)))),
                                  max_dx=_label_wh(s.label, size)[0] / 2 + (x1s - x0s) / 2 + far)
                if free is not None:
                    bx = free[2]
                    tx, ty = min(max(free[0], x0s), x1s), min(max(free[1], y0s), y1s)      # the span's nearest point
                    ins = min(0.1, (bx[2] - bx[0]) / 2)     # the label's nearest point to it (well inside its width: text widths vary)
                    sx, sy = min(max(tx, bx[0] + ins), bx[2] - ins), min(max(ty, bx[1]), bx[3])
                    leader = (sx, sy, tx, ty)
            return free, leader
        if free is None:
            free, leader = leader_search(tries)
        if free is None and stage == 0:
            return None
        if free is None and hi == len(doc.lanes) - 1 and homeless:
            # a span on the diagram's last lane whose rows hold no flat trace over its time (bus / clock lanes: no free side to hold
            # text, and a bus's filled segments would hide it): centred right below the lane, in the room the diagram keeps under its
            # lanes for such labels (`foot`: wave_ops probes whether it needs it, then draws with it)
            w_, h_ = _label_wh(s.label, size)
            xc_ = max(xm, LABEL_CLEAR + w_ / 2)
            # below the diagram's frame (D's bottom edge, MARGIN under the lanes), not across it: the room is the same (the ruler
            # sits foot + MARGIN under the lanes, so the row between the frame and the ruler is exactly `foot` high)
            box_ = (xc_ - w_ / 2, y1s + MARGIN, xc_ + w_ / 2, y1s + MARGIN + h_)
            if clear_of(box_) and not avoid(box_) and (foot_rows or probe is not None):   # probing: as if the room were kept
                free, at = (xc_, y1s + MARGIN + h_ / 2, box_), "below"
                state["foot"] = 1
        if free is None:
            # then (0.6.11): the nearest free spot on ANY row of the span's own lane group, farther and farther along time, joined
            # by a leader (a crowded group may hold no free side next to the span; centred on the span the label would lie over its
            # traces and run past its ends). Never on another group's row (D027 accepts a leadered label anywhere in its group).
            # (a span touching another: on its own side first, then anywhere in the group: a leadered label beats one lying over
            # the traces)
            for sides_, n_ in ((True, 1), (True, 2), (False, 1), (False, 2)):     # one line, else two (a long label)
                if sides_ is False and not touching:
                    break
                free, leader = leader_search([(f_ * LEADER_REACH, False, grp_rows, False) for f_ in (1, 2, 4, 8, 64)], n_, sides_)
                if free is not None:
                    lines_n = n_
                    break
        if free is None:                  # nowhere free: centred on the span over its traces (D014 warns), clear of the other labels
            state["fell"] += 1
            steps = [j * 0.02 for j in range(int(SPAN_ADJ / 0.02) + 1)]
            cands = []                    # (x centre, y centre, LabelAt, lines, w, h)
            for n_ in (1, 2):
                w_, h_ = _label_wh(s.label, size, n_)
                xc_ = max(xm, LABEL_CLEAR + w_ / 2)
                ys = [(y0s + y1s) / 2] + [y for k in rows for y in ((k + 0.5) * pitch, k * pitch + h_ / 2, (k + 1) * pitch - h_ / 2)]
                cands += [(xc_, y, "", n_, w_, h_) for y in dict.fromkeys(ys) if y0s - 1e-6 <= y - h_ / 2 and y + h_ / 2 <= y1s + 1e-6]
                # ... or centred right above / below the span's rows, where a neighbour lane of its own group is
                if lo > 0:
                    cands += [(xc_, y0s - h_ / 2 - d, "above", n_, w_, h_) for d in steps if y0s - h_ - d >= gy0 - 1e-6]
                if hi + 1 < len(doc.lanes):
                    cands += [(xc_, y1s + h_ / 2 + d, "below", n_, w_, h_) for d in steps if y1s + h_ + d <= gy1 + 1e-6]
            if not cands:
                w_, h_ = _label_wh(s.label, size)
                cands = [(max(xm, LABEL_CLEAR + w_ / 2), (y0s + y1s) / 2, "", 1, w_, h_)]

            def bx_of(c):
                return (c[0] - c[4] / 2, c[1] - c[5] / 2, c[0] + c[4] / 2, c[1] + c[5] / 2)

            # over its span's time range (within SPAN_OVERHANG) first, clear of the arrows and the spans in front, then less
            tests = [lambda b: within(b) and clear_of(b) and not avoid(b), lambda b: within(b) and clear_of(b),
                     lambda b: clear_of(b) and not avoid(b), clear_of]
            xc, yc, at, lines_n, w_, h_ = next((c for f_ in tests for c in cands if f_(bx_of(c))), cands[0])
            free = (xc, yc, bx_of((xc, yc, at, lines_n, w_, h_)))
        xc, yc, box = free
        label_boxes.append(box)
        w_l, h_l = _label_wh(s.label, size, lines_n)
        kw = {"cells": _pin_cells(f"(BeginX{_sg(xc - t_b * unit_in)})", f"(BeginY{_sg(-(yc - lo * pitch))})", "User.C", "User.Sn",
                                  w_l, h_l, size)}
        return kw, ({"Leader": "1"} if leader else {"LabelAt": at} if at else {}), leader, (xc, yc, w_l, h_l, size, lines_n)

    def place(first: bool):
        """Every span's label, stage by stage; `first`: the spans with no spot of their own (stage 0) pick before the others."""
        state.update(fell=0, foot=0)
        del label_boxes[base:]
        got_: dict = {}
        pending = [(s_, idx_) for s_, idx_ in reversed(order) if idx_ and doc.lanes[min(idx_)].cells and doc.lanes[max(idx_)].cells]
        for stage in ((0,) if first else ()) + (1, 2, 3):
            left = []
            for s_, idx_ in pending:
                got = span_label(s_, idx_, stage)
                if got is None:
                    left.append((s_, idx_))
                else:
                    got_[id(s_)] = got
            pending = left
        return got_, dict(state)

    # the usual order first; when a label finds no free spot, again with the spans that have no spot of their own picking first
    # (a span over bus / clock lanes only needs a neighbour's free side, which a label with its own rows may have taken); the
    # arrangement with fewer labels left without a free spot wins (the usual one on a tie)
    state = {"fell": 0, "foot": 0}
    base = len(label_boxes)
    span_labels, got_state = place(False)
    if got_state["fell"]:
        boxes_a = label_boxes[base:]
        alt, alt_state = place(True)
        if alt_state["fell"] < got_state["fell"]:
            span_labels, got_state = alt, alt_state
        else:
            label_boxes[base:] = boxes_a
    if probe is not None and got_state["foot"]:
        probe["foot"] = 1
    ecol = edge_color(doc)
    erg = "RGB({},{},{})".format(*_rgb(ecol))
    span_rects = [(s_.start * unit_in, min(i_) * pitch, s_.end * unit_in, (max(i_) + 1) * pitch) for s_, i_ in zip(doc.spans, span_idx)
                  if i_]
    for e, src, dst, route, pts, gap in drawn:
        kw = {}
        if e.label:
            # an arrow label stays out of every span that is not the arrow's (one holding neither of its ends) and out of the name column
            foreign = [r for r in span_rects if not any(r[0] - 1e-6 <= x <= r[2] + 1e-6 and r[1] - 1e-6 <= y <= r[3] + 1e-6
                                                        for x, y in (pts[0], pts[-1]))]

            def blocked_e(box, foreign=foreign):
                return box[0] < -0.005 or blocked(box) or \
                    any(box[0] < r[2] and r[0] < box[2] and box[1] < r[3] and r[1] < box[3] for r in foreign)
            free = _edge_label_free(doc, pts, e.label, unit_in, pitch, label_boxes, blocked_e)
            if free is None:              # no flat stretch near the arrow: right beside one of its legs (D014 may warn)
                free = _edge_label_near(pts, e.label, label_boxes, blocked_e)
            kw["cells"], box = free
            label_boxes.append(box)
        kw.setdefault("cells", {}).update({"LineColor": erg, "Char.Color": erg, **NO_TEXT_BKGND})
        if "~" in e.style and route:
            kw.setdefault("cells", {})["Rounding"] = "0.08 in"
        data = {"Label": e.label, "Arrow": e.style, "T0": _num(round(src[2], 6)), "T1": _num(round(dst[2], 6))}
        if src[3]:
            data["N0"] = e.src_node
        if dst[3] and e.dst_node:
            data["N1"] = e.dst_node
        if route:
            data["Route"] = route
        er = o.add("drop", master=_m("WaveEdge", stencil), page=page, x=ox + name_col, y=oy - (src[0] + 0.5) * pitch, data=data, **kw)
        if e.label:                   # plain text, not a field showing Prop.Label: a double-click edits it in place (the text wins on readback)
            o.add("set_text", shape=er, text=e.label)
        # each end at the mark time INSIDE its lane's row (mid-height): glued to a cell corner the head sat on the boundary with the
        # lane above and read as pointing at the wrong signal; a mark inside a cell glues to a point at that time, not the cell's start
        sref, scp = node_cp(*src[:3])
        o.add("glue", connector=er, end="begin", shape=sref, cp=scp)
        # a single-node note: both ends on the node's cell (a zero-length connector carrying the label), so no end dangles
        dref, dcp = node_cp(*dst[:3])
        o.add("glue", connector=er, end="end", shape=dref, cp=dcp)
        if route:
            if route == "|-|-|":
                off = (-(gap[0] - pts[0][1]), gap[1] - pts[0][0], -(gap[2] - pts[0][1]))
            else:
                off = None if gap is None else -(gap - pts[0][1])
            o.add("geometry", shape=er, rows=_elbow_rows(route, off))
    def touches_same(s, idx):
        """Span s shares an end with another span of its colour on a row they both cover: drawn as one block without an outline."""
        return any(o_ is not s and j_ and min(j_) <= max(idx) and max(j_) >= min(idx) and span_rgb(o_.color) == span_rgb(s.color) and
                   (abs(o_.end - s.start) < 1e-9 or abs(o_.start - s.end) < 1e-9) for o_, j_ in zip(doc.spans, span_idx))
    # spans: the widest first in z (each send_to_back puts the span under everything, so the largest is sent last: a small span is
    # never hidden under a larger one)
    for s, idx in reversed(order):
        if not idx:
            continue
        top, bot = doc.lanes[min(idx)], doc.lanes[max(idx)]
        if not top.cells or not bot.cells:
            continue
        k0, f0 = _cell_at(top, s.start, False)
        k1, f1 = _cell_at(bot, s.end, True)
        # exact times: an end inside a cell glues to a connection point at that fraction of the cell's width (relative, so it follows
        # the cell when the diagram moves or re-flows); an end on a cell boundary keeps the cell corner (lt / rb), as before
        exact = (f0 != 0 and f0 < 1) or 0 < f1 < 1
        r, g, b = span_rgb(s.color)
        # the lanes it covers (group-qualified), for `visiowork check` (D026: its stored box covers exactly their rows)
        data = {"Label": s.label, "Color": s.color, "Lanes": json.dumps([lane_path(doc.lanes[i]) for i in idx], ensure_ascii=False),
                **({"Widened": "1"} if s.widened else {})}
        if exact:
            data.update(Start=_num(s.start), End=_num(s.end))
        kw, extra, leader, lab_at = span_labels.get(id(s), ({}, {}, None, None))
        kw = {**kw, "cells": {**kw.get("cells", {}), "FillForegndTrans": _num(SPAN_TRANS), **NO_TEXT_BKGND}}   # the traces show through, whatever covers them
        if touches_same(s, idx):          # one ends where another of its colour starts: a thin outline (the master's darker shade)
            kw["cells"].update(SPAN_EDGE_CELLS)
        data.update(extra)
        if s.label and lab_at is not None:
            data["LabelKey"] = _label_key(page, ox + name_col + lab_at[0], oy - lab_at[1], s)
        sp = o.add("drop", master=_m("WaveSpan", stencil), page=page, x=ox + name_col, y=oy - (min(idx) + 0.5) * pitch, data=data,
                   **kw)
        o.add("set_user", shape=sp, user={"R": str(r), "G": str(g), "B": str(b)})
        if s.label and lab_at is not None:
            # no text of its own (the span sits behind the waveform: every cell in front of it would take the click); its text cells
            # still say where the label is drawn. The label is a text-only shape in front of the page (span_label_text), linked by
            # LabelKey, so a click on it selects it and a double-click edits it
            o.add("set_text", shape=sp, text="")
            lead = None
            if leader is not None:
                # the leader's ends: a point of the label's box (relative, so it follows the label) and a point of the span's cell
                xc_, yc_, w_, h_ = lab_at[0], lab_at[1], lab_at[2], lab_at[3] + 0.01
                fx = (leader[0] - (xc_ - w_ / 2)) / w_
                fy = 1 - (leader[1] - (yc_ - h_ / 2)) / h_
                lead = (round(min(max(fx, 0.0), 1.0), 6), round(min(max(fy, 0.0), 1.0), 6), *leader_end(idx, leader[2], leader[3]))
            label_q.append((ox + name_col + lab_at[0], oy - lab_at[1], lab_at[2], lab_at[3], lab_at[4], label_text(s.label, lab_at[5]),
                            data["LabelKey"], lead))
        elif s.label:
            o.add("set_text", shape=sp, text=s.label)
        b0, b1 = cell_ref(min(idx), k0), cell_ref(max(idx), k1)
        cp0, cp1 = "lt", "rb"
        if f0 != 0 and f0 < 1:          # inside the cell, or in the lane's lead left of its first cell (fx < 0)
            cp0 = _cp_name("s", s.start)
            o.add("cp_add", shape=b0, name=cp0, fx=round(f0, 6), fy=1)
        if 0 < f1 < 1:
            cp1 = _cp_name("e", s.end)
            o.add("cp_add", shape=b1, name=cp1, fx=round(f1, 6), fy=0)
        o.add("glue", connector=sp, end="begin", shape=b0, cp=cp0)
        o.add("glue", connector=sp, end="end", shape=b1, cp=cp1)
        o.add("send_to_back", shape=sp)
    rh = 0.0
    if ruler and n and doc.unit_ns:
        rh = _ruler(o, doc, page, (ox + name_col, oy - n * pitch - foot - MARGIN), unit_in, stencil)
    if doc.note and n:
        t = theme()
        nh = 0.17 * (doc.note.count("\n") + 1) + 0.2
        ref = o.add("drop", master=_m("Text", stencil), page=page, x=ox + total_w / 2, y=oy - n * pitch - foot - rh - 0.25 - nh / 2,
                    w=total_w, h=nh,
                    data={"Role": "WaveNote"},
                    cells={"Char.Size": t["note_size"], "Char.Color": "RGB(0,0,0)", "LinePattern": "1", "FillPattern": "1",
                           "LineColor": t["note_line"], "LineWeight": t["note_weight"], "FillForegnd": t["note_fill"],
                           "VerticalAlign": "1", "LeftMargin": "0.15 in", "RightMargin": "0.15 in"})
        o.add("set_text", shape=ref, text=doc.note)
    if labels is None:
        span_label_text(o, page, stencil, label_q)
    return o


def _label_key(page: int, x: float, y: float, s) -> str:
    """The key linking a span to its label shape (Shape Data LabelKey on both): stable for the same drawing, distinct for two spans
    on one page (it hashes where the label is drawn, the span's lanes, times and label)."""
    raw = f"{page}|{x:.4f}|{y:.4f}|{s.label}|{s.start}|{s.end}|{'/'.join(s.lanes)}"
    return "sl" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _span_font() -> str:
    """The WaveSpan master's label font (stencil theme `vars.font`, `{T.font}` in wave_span.yaml)."""
    from visiowork.stencil.build import load_theme
    return load_theme()["vars"]["font"]


def span_label_text(o: Ops, page: int, stencil: str, front: list) -> None:
    """Draw the span labels collected by wave_ops, each a text-only Text shape (Role WaveSpanLabel, LabelKey = its span's), centred
    where the span's text block puts it, in the span label look (WaveSpan master: Arial, black, centred, 4 pt margins), no text
    background (0.6.11), no fill and no line: Visio hits it only on its text, so it hides no cell from a click. Called last, so the labels
    are in front of every shape of the page. Its width is the text Visio composes (FIT_W, 0.6.12), a two-line label an explicit line
    break; a label placed away from its span gets its glued leader (_leader) right after it."""
    for x, y, w, h, size, label, key, lead in front:
        ref = o.add("drop", master=_m("Text", stencil), page=page, x=x, y=y, w=round(shape_w(w), 4), h=round(h + 0.01, 4),
                    data={"Role": SPAN_LABEL_ROLE, "LabelKey": key},
                    cells={"Char.Size": f"{_num(round(size, 2))} pt", "Char.Font": _span_font(), "Char.Color": "RGB(0,0,0)",
                           "Char.Style": "0", "Para.HorzAlign": "1", "VerticalAlign": "1", "LeftMargin": "4 pt", "RightMargin": "4 pt",
                           "TopMargin": "4 pt", "BottomMargin": "4 pt", "Width": FIT_W, **NO_TEXT_BKGND})
        o.add("set_text", shape=ref, text=label)
        if lead is not None:
            _leader(o, page, stencil, ref, lead[:2], lead[2], lead[3], (x, y))


# ---------------------------------------------------------------- the time ruler
RULER_FONT = 8.0                  # tick labels, times the text scale
RULER_TICK = 0.06                 # inches


def ruler_h() -> float:
    """Height of the ruler under a diagram's frame (axis, ticks, labels), at the current text scale."""
    return round(0.04 + RULER_TICK + RULER_FONT * _TS[0] / 72 * 1.2 + 0.06, 4)


def ruler_on(doc: WaveDoc, mode: Optional[str] = "auto") -> bool:
    """Whether page_ops draws a ruler: `on` / `off`, else (auto) the doc's `ruler`, else on for a page in simulated time: one with run
    lanes (exact times: a ruler reads their latencies) or with a VCD window (`window_ns` / `vcd`: a VCD page whose lanes all happen to
    sit on their clock grid has no run lane, and was the page of a document left without its ruler); never without unit_ns."""
    if not doc.unit_ns or mode == "off":
        return False
    if mode == "on":
        return True
    if doc.ruler is not None:
        return doc.ruler
    return any(ln.runs for ln in doc.lanes) or doc.window_ns is not None or bool(doc.vcd)


def _nice_step(raw: float) -> float:
    k = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    for m in (1, 2, 5, 10):
        if m * k >= raw - 1e-12:
            return m * k
    return 10 * k


def _ruler(o: Ops, doc: WaveDoc, page: int, at: tuple, unit_in: float, stencil: str) -> float:
    """A thin ns axis under a diagram: `at` = (x of lane time 0, y of the diagram frame's bottom). Ticks at a round ns step (labels at
    least their width apart), labelled with the VCD time (window start + t * unit_ns). One Text shape (Role WaveRuler) draws the axis
    and ticks as its own geometry; one Text shape per tick label (Role WaveRulerTick, Shape Data Ns). Returns the height used."""
    x0, y_top = at
    u = float(doc.unit_ns)
    t_end = max((lane_end(ln) for ln in doc.lanes), default=0.0)
    ns0 = doc.window_ns[0] if doc.window_ns else 0.0
    ns1 = ns0 + t_end * u
    size = RULER_FONT * _TS[0]
    widest = max(_text_w(f"{v:g}", size) for v in (ns0, ns1)) + 0.15
    step = _nice_step(max(0.4, widest) * u / unit_in)
    k0 = math.ceil(ns0 / step - 1e-9)
    ticks = []
    while True:
        ns = round(k0 * step, 9)
        if ns > ns1 + 1e-9:
            break
        ticks.append(ns)
        k0 += 1
    h = ruler_h()
    w = max(t_end * unit_in, 0.01)
    y_axis = y_top - 0.04
    ref = o.add("drop", master=_m("Text", stencil), page=page, x=x0 + w / 2, y=y_axis - RULER_TICK / 2, w=w, h=RULER_TICK,
                data={"Role": "WaveRuler", "StepNs": _num(step)},
                cells={"LinePattern": "1", "LineColor": "RGB(120,120,120)", "LineWeight": "0.5 pt", "FillPattern": "0"})
    rows = [["M", 0, RULER_TICK], ["L", round(w, 6), RULER_TICK]]
    for ns in ticks:
        x = round((ns - ns0) / u * unit_in, 6)
        rows += [["M", x, RULER_TICK], ["L", x, 0]]
    o.add("geometry", shape=ref, rows=rows)
    o.add("set_text", shape=ref, text="")          # the Text master's placeholder text
    th = size / 72 * 1.2
    for ns in ticks:
        tw = _text_w(f"{ns:g}", size) + 0.08
        t = o.add("drop", master=_m("Text", stencil), page=page, x=x0 + (ns - ns0) / u * unit_in, y=y_axis - RULER_TICK - 0.02 - th / 2,
                  w=tw, h=th, data={"Role": "WaveRulerTick", "Ns": _num(ns)},
                  cells={"Char.Size": f"{_num(round(size, 2))} pt", "Char.Color": "RGB(90,90,90)", "Para.HorzAlign": "1",
                         "VerticalAlign": "1", "LeftMargin": "0 in", "RightMargin": "0 in", "TopMargin": "0 in", "BottomMargin": "0 in"})
        o.add("set_text", shape=t, text=f"{ns:g}")
    # the unit right of the axis, past the diagram's frame (D's right edge, MARGIN right of the longest lane): not across its corner
    t = o.add("drop", master=_m("Text", stencil), page=page, x=x0 + w + MARGIN + FRAME_CLEAR + _text_w("ns", size) / 2 + 0.04,
              y=y_axis, w=_text_w("ns", size) + 0.08, h=th, data={"Role": "WaveRulerUnit"},
              cells={"Char.Size": f"{_num(round(size, 2))} pt", "Char.Color": "RGB(90,90,90)", "Para.HorzAlign": "0",
                     "VerticalAlign": "1", "LeftMargin": "0 in", "RightMargin": "0 in", "TopMargin": "0 in", "BottomMargin": "0 in"})
    o.add("set_text", shape=t, text="ns")
    return h


def foot_h(span_pt: float) -> float:
    """The room a diagram keeps under its lanes (foot_rows 1) for span labels right below its last lane: one label line and its
    clearance."""
    return round(_label_wh("x", span_pt)[1] + LABEL_CLEAR, 4)


def foot_rows_for(doc: WaveDoc, unit_in: float, **common) -> int:
    """1 when wave_ops(doc, ...) has a span on the last lane whose label finds no spot in or right next to its rows (it then goes right
    below the lane, in a row of room kept above the ruler), else 0. A dry run of the drawing (its ops are thrown away)."""
    if not any(s.label for s in doc.spans):
        return 0
    probe: dict = {}
    keep = _TS[0]
    try:
        wave_ops(doc, 1, (0.0, 0.0), unit_in, ops=Ops(), probe=probe, **common)
    finally:
        _TS[0] = keep
    return int(probe.get("foot", 0))


def _common(doc: WaveDoc, unit_in: float, pitch: float, name_col: Optional[float], ruler: Optional[str] = "auto",
            edge_route: Optional[str] = None, stencil: str = STENCIL) -> dict:
    """wave_ops' layout arguments for page_ops' blocks (one text scale, name column, group column and span-label size per page)."""
    scale, gw, _, name_col = layout(doc, unit_in, name_col)
    keep, _TS[0] = _TS[0], scale
    sp_pt = span_size(doc, unit_in)
    _TS[0] = keep
    return dict(name_col=name_col, pitch=pitch, stencil=stencil, edge_route=edge_route, ruler=ruler_on(doc, ruler), scale=scale,
                group_w=gw, span_pt=sp_pt)


def content_height(doc: WaveDoc, pitch: float = LANE_PITCH, ruler: bool = False, scale: float = 1.0,
                   unit_in: Optional[float] = None) -> tuple:
    """(height above the origin, height below it) that page_ops draws: the title above; the blocks (headers, gaps, frames, rulers)
    and the note below. `unit_in` given: with the room a block keeps under its lanes for span labels (foot_rows_for)."""
    above = TITLE_H + 0.05 if doc.title else 0.0
    parts = blocks(doc)
    keep, _TS[0] = _TS[0], scale
    rh = ruler_h() if ruler else 0.0
    _TS[0] = keep
    feet = [0.0] * len(parts)
    if unit_in is not None and any(s.label for s in doc.spans):
        common = _common(doc, unit_in, pitch, None, "on" if ruler else "off")
        single = len(parts) == 1 and parts[0][0] is None
        feet = [foot_h(common["span_pt"]) * foot_rows_for(doc if single else _sub_doc(doc, idx, k == 0, k == len(parts) - 1), unit_in,
                                                          **common) for k, (_, idx) in enumerate(parts)]
    if len(parts) == 1 and parts[0][0] is None:
        below = len(doc.lanes) * pitch + MARGIN + rh + feet[0]
    else:
        below = sum(BLOCK_TITLE_H + len(idx) * pitch + MARGIN + rh + f for (_, idx), f in zip(parts, feet)) + BLOCK_GAP * (len(parts) - 1)
    if doc.note:
        below += 0.25 + 0.17 * (doc.note.count("\n") + 1) + 0.2
    return above, below


def content_width(doc: WaveDoc, unit_in: float, name_col: float = NAME_COL) -> float:
    """Width right of the origin that page_ops draws (the name column and the longest lane; the group labels sit left of the origin)."""
    return max((name_col + lane_end(ln) * unit_in for ln in doc.lanes), default=name_col)


def vcd_data(doc: WaveDoc) -> dict:
    """Shape Data on D recording where the lanes come from (WaveDoc.vcd / window_ns): `visiowork check` compares each lane with it."""
    out = {}
    if doc.vcd:
        out["Vcd"] = doc.vcd
    if doc.window_ns is not None:
        out["TStartNs"], out["TEndNs"] = _num(doc.window_ns[0]), _num(doc.window_ns[1])
    return out


# ---------------------------------------------------------------- a page of several IP blocks
BLOCK_TITLE_H = 0.35        # height of a block's header (its top-level group title, bold, above its diagram)
BLOCK_TITLE_SIZE = "12 pt"  # larger than the lane names (10 pt) and the group labels (8 pt)
BLOCK_GAP = LANE_PITCH      # clear space between one block's diagram frame and the next block's header (one lane height)
BLOCK_EXTRA = BLOCK_TITLE_H + MARGIN + BLOCK_GAP     # height a block adds to the page besides its lanes


def blocks(doc: WaveDoc) -> list:
    """[(top-level group title or None, [lane indices])]: the IP blocks the page is split into. A page is split when it has two or more
    top-level groups and nested groups below them (e.g. `xfer_a` / `xfer_b`, each with master / slave): each
    top-level group (and each run of ungrouped lanes between them) is one block. Flat groups (e.g. the default clock-domain groups
    source / destination) stay in one diagram with the dashed separator of the reference figure. One untitled block = no split; a page
    that is one IP block (one top-level group over nested ones) is one titled block, its title a header above its first lane."""
    out: list = []
    for i, ln in enumerate(doc.lanes):
        key = ln.group[0] if ln.group else None
        if out and out[-1][0] == key:
            out[-1][1].append(i)
        else:
            out.append((key, [i]))
    tops = {k for k, _ in out if k is not None}
    nested = any(len(ln.group) >= 2 for ln in doc.lanes)
    if len(out) == 1 and out[0][0] is not None and nested:
        return out                    # ONE IP block (its groups nested in one top-level group): its title is a header above it
    if len(tops) < 2 or not nested:
        return [(None, list(range(len(doc.lanes))))]
    return out


def _sub_doc(doc: WaveDoc, idx: list, first: bool, last: bool) -> WaveDoc:
    """The block of lanes `idx` as its own WaveDoc: its spans clipped to its lanes (a span never bridges two blocks), the edges whose
    nodes are all in it, the page note on the last block. The page title is drawn by page_ops, above the first block's header."""
    lanes = [doc.lanes[i] for i in idx]
    sub = WaveDoc(lanes=lanes, unit_ns=doc.unit_ns, note=doc.note if last else "", group_colors=dict(doc.group_colors),
                  vcd=doc.vcd, window_ns=doc.window_ns, edge_route=doc.edge_route, ruler=doc.ruler,
                  edge_color=edge_color(doc))         # one arrow colour for the page, clear of every lane of it
    for sp in doc.spans:
        hit = [idx.index(i) for i in span_lane_index(doc, sp) if i in idx]
        if hit:
            sub.spans.append(Span(span_lane_names(sub, min(hit), max(hit)), sp.start, sp.end, sp.label, sp.color, sp.exact,
                                  sp.widened))
    nodes = {c.node for ln in lanes for c in ln.cells if c.node} | {k for ln in lanes for k in ln.marks}
    sub.edges = [e for e in doc.edges if e.src_node in nodes and (not e.dst_node or e.dst_node in nodes)]
    return sub


def layout(doc: WaveDoc, unit_in: float, name_col: Optional[float] = None) -> tuple:
    """(text scale, group-tag column width, the smallest origin x, name column) of `wave import`'s page: the page sized to the figure
    (the origin x, the lanes, a 0.5 in margin) prints at PRINT_WIDTH with its annotation text about LABEL_FONT pt and its lane names
    about NAME_FONT pt (the name column widened to hold them; `name_col` given: kept)."""
    th = not (len(blocks(doc)) > 1 or blocks(doc)[0][0] is not None)
    nc = NAME_COL if name_col is None else name_col
    scale = 1.0
    for _ in range(3):                    # the scale widens the name column, which widens the page: settle it
        gw1 = group_col(doc, nc, scale, th)
        scale = text_scale(max(1.0, gw1 + 0.2) + content_width(doc, unit_in, nc) + 0.5)
        nc = name_col_for(doc, scale) if name_col is None else name_col
    gw = group_col(doc, nc, scale, th)
    return scale, gw, round(max(1.0, gw + 0.2), 3), nc


def page_ops(doc: WaveDoc, page: int, origin: tuple, unit_in: float, *, name_col: Optional[float] = None, pitch: float = LANE_PITCH,
             stencil: str = STENCIL, notes: Optional[list] = None, diagram_data: Optional[dict] = None,
             edge_route: Optional[str] = None, ruler: Optional[str] = "auto") -> Ops:
    """`wave import`'s drawing: `wave_ops` for a single block, else one diagram per IP block (see `blocks`) stacked downward from
    `origin`, each under a bold header with its top-level group title, the blocks a clear gap apart (one lane height between a diagram's
    frame and the next header). Spans (reset shading included) are clipped to each block; an edge between two blocks is not drawn
    (a note in `notes` says so): nothing bridges the gap. Every diagram carries Shape Data `Block` (its title) and `BlockOf` (the number of blocks) so `wave readback`
    reads the page back as one waveform. `diagram_data`: extra Shape Data on every D (e.g. the VCD window, for `visiowork check`).
    `edge_route`: auto | straight | elbow (default: the doc's); `ruler`: auto | on | off (see ruler_on)."""
    parts = blocks(doc)
    if notes is not None:
        notes += [f"edge {x} - not drawn" for x in dropped_edges(doc)]
    common = _common(doc, unit_in, pitch, name_col, ruler, edge_route, stencil)   # one span-label size for the whole page (every block)
    scale, gw, name_col, rul = common["scale"], common["group_w"], common["name_col"], common["ruler"]
    if notes is not None and ruler == "on" and not rul:
        notes.append("no time ruler: the source gives no visiowork.unit_ns (no ns to label)")
    if len(parts) == 1 and parts[0][0] is None:
        return wave_ops(doc, page, origin, unit_in, diagram_data=diagram_data, foot_rows=foot_rows_for(doc, unit_in, **common), **common)
    ox, oy = origin
    o = Ops()
    t = theme()
    unit_w = [name_col + lane_end(ln) * unit_in for ln in doc.lanes]
    total_w = max(unit_w, default=name_col)
    if doc.title:
        ref = o.add("drop", master=_m("Text", stencil), page=page, x=ox + total_w / 2, y=oy + TITLE_H / 2 + 0.05,
                    w=max(total_w * 0.8, 3.0), h=TITLE_H, data={"Role": "WaveTitle"},
                    cells={"Char.Size": t["title_size"], "Char.Color": "RGB(0,0,0)", "Para.HorzAlign": "1", "VerticalAlign": "1"})
        o.add("set_text", shape=ref, text=doc.title)
    y = oy
    front: list = []                  # every block's span labels, drawn last: in front of the whole page
    for k, (title, idx) in enumerate(parts):
        if title:
            col = doc.group_colors.get(title) or "#000000"
            r, g, b = int(col[1:3], 16), int(col[3:5], 16), int(col[5:7], 16)
            ref = o.add("drop", master=_m("Text", stencil), page=page, x=ox - gw + (gw + total_w) / 2, y=y - BLOCK_TITLE_H / 2,
                        w=gw + total_w, h=BLOCK_TITLE_H,
                        data={"Role": "WaveBlockTitle", "Block": title, "Color": doc.group_colors.get(title, "")},
                        cells={"Char.Size": BLOCK_TITLE_SIZE, "Char.Style": "1", "Char.Color": f"RGB({r},{g},{b})", "Para.HorzAlign": "0",
                               "VerticalAlign": "1", "LeftMargin": "0.04 in", "BottomMargin": f"{_num(MARGIN)} in"})
            o.add("set_text", shape=ref, text=title)     # centred above the frame (D's top edge, MARGIN above the lanes): clear of it
        top = y - BLOCK_TITLE_H
        sub = _sub_doc(doc, idx, k == 0, k == len(parts) - 1)
        lost = {"EdgesDropped": "; ".join(dropped_edges(doc))} if k == 0 and dropped_edges(doc) else {}
        fr = foot_rows_for(sub, unit_in, top_header=False, **common)
        wave_ops(sub, page, (ox, top), unit_in, ops=o,
                 diagram_data={**(diagram_data or {}), "Block": title or "", "BlockOf": str(len(parts)), **lost}, top_header=False,
                 foot_rows=fr, labels=front, **common)
        _TS[0] = scale
        y = top - len(idx) * pitch - fr * foot_h(common["span_pt"]) - MARGIN - (ruler_h() if rul and sub.unit_ns else 0.0) - BLOCK_GAP
    span_label_text(o, page, stencil, front)
    if notes is not None:
        kept = {id(e) for _, idx in parts for e in _sub_doc(doc, idx, False, False).edges}
        nodes = {c.node for ln in doc.lanes for c in ln.cells if c.node} | {k for ln in doc.lanes for k in ln.marks}
        for e in doc.edges:
            if id(e) not in kept and e.src_node in nodes and (not e.dst_node or e.dst_node in nodes):
                notes.append(f"edge {e.src_node}->{e.dst_node} ({e.label!r}) joins two blocks: not drawn (an arrow never bridges the gap "
                             "between two IP blocks)")
    return o


# ---------------------------------------------------------------- diagram / lane edits
def _lane_ref(page: Page, d, key: str):
    """The live lane of diagram `d` named / numbered `key` (lane name or shape id)."""
    for ln in st.live_lanes(page, d):
        if st.lane_name(page, ln) == key or str(ln.id) == str(key):
            return ln
    raise ValueError(f"no such lane in diagram {d.id}: {key!r} (lanes: {[st.lane_name(page, ln) for ln in st.live_lanes(page, d)]})")


def add_lane(page: Page, after: str, name: str, cycles: int = 8, value: str = "0", diagram_id: Optional[int] = None,
             stencil: str = STENCIL) -> Ops:
    """Add a lane `name` right below lane `after` (lane name or shape id; '' / 'top' = at the top) of the diagram: the lane's own
    "insert below / above" menu action (a new lane is as long as the longest one), then its name and `cycles` cells of `value`."""
    if isinstance(cycles, bool) or not isinstance(cycles, int) or not 1 <= cycles <= CAP:
        raise ValueError(f"cycles must be an integer 1..{CAP}, got {cycles!r}")
    if value not in "01xzpn|" or len(value) != 1:
        raise ValueError(f"value must be one of 0 1 x z p n |, got {value!r}")
    _check_text(name, "lane name")
    if not name.strip():
        raise ValueError("the new lane needs a name")
    d = pick_diagram(page, diagram_id)
    if len([1 for _ in st.live_lanes(page, d)]) >= st.SLOTS:
        raise ValueError(f"diagram {d.id} already has {st.SLOTS} lanes (the maximum)")
    o = Ops()
    if after in ("", "top"):
        top = st.live_lanes(page, d)[0]
        new = o.add("wave_lane_add", lane=top.id, where="above")
    else:
        new = o.add("wave_lane_add", lane=_lane_ref(page, d, after).id, where="below")
    ln = Lane(name=name, cells=[Cell(value) for _ in range(cycles)])
    o.add("wave_lane_fill", lane=new, name=name, data=_lane_data(ln, WaveDoc(lanes=[ln])),
          cells=[list(c) for c in effective_cells(ln.cells)])
    return o


def delete_lane(page: Page, lane: str, diagram_id: Optional[int] = None) -> Ops:
    """Soft-delete a lane (the lane's own menu action) and sweep every soft-deleted lane of the diagram, this one included."""
    d = pick_diagram(page, diagram_id)
    ln = _lane_ref(page, d, lane)
    if len(st.live_lanes(page, d)) <= 1:
        raise ValueError(f"lane {lane!r} is the only lane of diagram {d.id}: a diagram keeps at least one lane")
    o = Ops()
    o.add("wave_lane_delete", lane=ln.id)
    o.add("wave_sweep", diagram=d.id)
    return o


def sweep(page: Page, diagram_id: Optional[int] = None) -> Ops:
    """Delete the soft-deleted lanes (and the cells they left behind) of the diagram."""
    d = pick_diagram(page, diagram_id)
    o = Ops()
    o.add("wave_sweep", diagram=d.id)
    return o


def diagrams(page: Page) -> list:
    """The diagrams (D) of the page, top first."""
    return st.diagrams(page)


def pick_diagram(page: Page, diagram_id: Optional[int] = None):
    if diagram_id is not None:
        d = page.shapes.get(diagram_id)
        if d is None or not st.is_diagram(d):
            raise ValueError(f"shape {diagram_id} is not a wave diagram")
        return d
    ds = diagrams(page)
    if len(ds) != 1:
        raise ValueError(f"the page has {len(ds)} wave diagrams: name one with --diagram (ids {[d.id for d in ds]})")
    return ds[0]


def diagram_lanes(page: Page, diagram) -> list:
    return st.live_lanes(page, diagram)


def lane_name(page: Page, lane) -> str:
    return st.lane_name(page, lane)


def _pos_number(v, what: str, integer: bool = False) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 or (integer and not float(v).is_integer()):
        raise ValueError(f"{what} must be a number > 0{' (integer)' if integer else ''}, got {v!r}")
    return _num(v)


def set_unit(page: Page, diagram_id: Optional[int] = None, unit_in: Optional[float] = None, name_col: Optional[float] = None) -> Ops:
    """Change a diagram's Unit (inches per base unit) and / or NameCol; every lane re-flows under DeferRecalc."""
    d = pick_diagram(page, diagram_id)
    data = {}
    if unit_in is not None:
        data["Unit"] = _pos_number(unit_in, "unit")
    if name_col is not None:
        data["NameCol"] = _pos_number(name_col, "name column width")
    if not data:
        raise ValueError("set-unit needs a unit and / or a name column width")
    o = Ops()
    o.add("set_data_deferred", shape=d.id, data=data)
    return o


def _lane_targets(page: Page, lane_id: Optional[int], diagram_id: Optional[int]) -> list:
    if lane_id is not None:
        ln = page.shapes.get(lane_id)
        if ln is None or not st.is_lane(ln):
            raise ValueError(f"shape {lane_id} is not a wave lane")
        return [ln]
    return st.live_lanes(page, pick_diagram(page, diagram_id))


def set_period(page: Page, lane_id: Optional[int], period: int, diagram_id: Optional[int] = None) -> Ops:
    """Change Period of one lane (`lane_id`) or of every lane of a diagram: block width = Unit x Period, edited under DeferRecalc."""
    if isinstance(period, bool) or not isinstance(period, int) or period < 1:
        raise ValueError(f"period must be an integer >= 1, got {period!r}")
    o = Ops()
    for ln in _lane_targets(page, lane_id, diagram_id):
        o.add("set_data_deferred", shape=ln.id, data={"Period": str(period)})
    return o


def set_phase(page: Page, lane_id: Optional[int], phase: int, lead: Optional[str] = None, diagram_id: Optional[int] = None) -> Ops:
    """Change Phase (width of the spacer after the name cell) of one lane or of every lane of a diagram; `lead` = level drawn over it."""
    if isinstance(phase, bool) or not isinstance(phase, int) or phase < 0:
        raise ValueError(f"phase must be an integer >= 0, got {phase!r}")
    data = {"Phase": str(phase)}
    if lead is not None or phase == 0:
        data["Lead"] = lead or ""
    o = Ops()
    for ln in _lane_targets(page, lane_id, diagram_id):
        o.add("set_data_deferred", shape=ln.id, data=dict(data))
    return o


def _lane_period(ln) -> float:
    for k, v in ln.data.items():
        if k.lower() == "period":
            try:
                return float(v or 1)
            except ValueError:
                return 1.0
    return 1.0


def insert_cycle(page: Page, col: int, lanes: Optional[list] = None, diagram_id: Optional[int] = None, count: int = 1) -> Ops:
    """Insert `count` cycles at column `col` (0-based; = the lane's length appends) in every lane of the diagram D, or only the named
    ones (lane names or shape ids). The new cell copies the previous cell (the first one for col 0), so the waveform just holds; the
    cell's own InsNext / InsPrev action does it, so every edge re-derives live."""
    if isinstance(col, bool) or not isinstance(col, int) or col < 0:
        raise ValueError(f"col must be an integer >= 0, got {col!r}")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError(f"count must be an integer >= 1, got {count!r}")
    d = pick_diagram(page, diagram_id)
    every = st.live_lanes(page, d)
    want = [str(x) for x in (lanes or []) if str(x).lower() != "all"]
    if want:
        sel = [ln for ln in every if st.lane_name(page, ln) in want or str(ln.id) in want]
        missing = [w for w in want if not any(st.lane_name(page, ln) == w or str(ln.id) == w for ln in every)]
        if missing:
            raise ValueError(f"no such lane in diagram {d.id}: {missing}")
    else:
        sel = every
    periods = {_lane_period(ln) for ln in sel}
    if len(periods) > 1:
        raise ValueError("insert-cycle: the targeted lanes have different Periods "
                         f"({', '.join(f'{st.lane_name(page, ln)!r}={_lane_period(ln):g}' for ln in sel)}): a column is time, so a cycle "
                         "cannot be inserted across them; name lanes of one period with --lanes")
    o = Ops()
    for ln in sel:
        n = len(st.lane_cells(page, ln))
        if n + count > CAP:
            raise ValueError(f"lane {st.lane_name(page, ln)!r} already has {n} cycles (the {CAP} slots of a lane): cannot insert more")
        if n == 0 or col > n:
            raise ValueError(f"lane {st.lane_name(page, ln)!r} has {n} cycles: column {col} is out of range (0..{n})")
        for _ in range(count):
            o.add("insert_cycle", lane=ln.id, index=col)
    return o
