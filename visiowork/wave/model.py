"""In-memory lane model shared by the WaveDrom codec, VCD importer and Visio builder."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Cell:
    value: str  # WaveDrom character; never "." (gaps are "|")
    label: Optional[str] = None
    node: Optional[str] = None
    cont: bool = field(default=False, compare=False)  # parsed from a "." repeater; informational only (emit compresses equal cells)
    dur: Optional[float] = None  # the cell's own duration (base units): every cell of a run lane, a grid lane's last cell clipped at the
                                 # window end; None = the lane's period


@dataclass
class Lane:
    name: str
    period: int = 1
    phase: int = 0
    cells: list = field(default_factory=list)
    group: list = field(default_factory=list)  # group titles, outermost first
    src: Optional[str] = None
    async_: bool = False
    lead: Optional[str] = None  # level over [t_start, phase) when phase > 0
    color: Optional[str] = None  # "#rrggbb" line + name colour (None = black)
    weight: Optional[float] = None  # line weight in pt (None = the theme's normal weight)
    role: Optional[str] = None  # clock | reset | input | output | cdc | sync | data | request (explicit; picks the default look, see style.py;
    #                              stored on the drawn lane as Shape Data Role; W014: a page with spans whose request lanes stay idle)
    runs: bool = False  # a run lane: one cell per run of a value, each with its own duration (Cell.dur): exact times, any spacing
    marks: dict = field(default_factory=dict)  # node letter -> exact time (base units) on this lane: an arrow end anywhere inside a cell
    alias: bool = False  # the name differs from the last segment of src on purpose (W006 does not report it)


def cell_spans(lane: Lane) -> list:
    """[(start, end)] of every cell in base units from the window start: phase + k * period, or a run lane's own durations."""
    out, t = [], float(lane.phase)
    for c in lane.cells:
        d = float(c.dur) if c.dur is not None else float(lane.period)
        out.append((t, t + d))
        t += d
    return out


def clock_half(lane: Lane, k: int) -> float:
    """Where clock cell k draws its mid edge, from its start (base units): half the lane's period on a cycle lane (a last cycle cut at the
    window end keeps it); half the cell's own duration on a run lane, except a last clock cell shorter than the clock cell before it
    (the cut last cycle), which keeps that cell's half."""
    spans = cell_spans(lane)
    a, b = spans[k]
    if not lane.runs:
        return lane.period / 2
    if k == len(lane.cells) - 1 and k > 0:
        prev = next((j for j in range(k - 1, -1, -1) if lane.cells[j].value == lane.cells[k].value), None)
        if prev is not None and (spans[prev][1] - spans[prev][0]) > (b - a) + 1e-9:
            return (spans[prev][1] - spans[prev][0]) / 2
    return (b - a) / 2


def lane_end(lane: Lane) -> float:
    sp = cell_spans(lane)
    return sp[-1][1] if sp else float(lane.phase)


@dataclass
class Edge:
    src_node: str
    dst_node: str  # "" for a single-node note
    label: str
    style: str  # WaveDrom arrow shape, e.g. "~>"


@dataclass
class Span:
    lanes: list
    start: int  # base units
    end: int
    label: str
    color: str
    exact: bool = False  # True: cover exactly the named lanes (a reset-only span is not widened to its domain group)
    widened: bool = False  # set by the house style: a reset-only span widened to its reset lane's clock-domain group


@dataclass
class WaveDoc:
    lanes: list = field(default_factory=list)
    edges: list = field(default_factory=list)
    unit_ns: Optional[float] = None
    spans: list = field(default_factory=list)
    title: str = ""  # page title (top centre)
    note: str = ""  # note box text (bottom, light grey)
    group_colors: dict = field(default_factory=dict)  # group title -> "#rrggbb" (label colour)
    vcd: str = ""  # the VCD the lanes' Src paths come from (`visiowork check` compares every such lane with it)
    window_ns: Optional[tuple] = None  # (t_start, t_end) in ns: time 0 of the lanes is t_start of that VCD
    edge_route: str = ""  # arrows: auto (an arrow over 3+ lane rows is an elbow) | straight | elbow; "" = auto
    ruler: Optional[bool] = None  # a ns time axis under each diagram; None = on a page with run lanes or a VCD window
    edge_color: str = ""  # "#rrggbb" of the arrows; "" = an annotation colour no lane uses


def lane_path(lane: Lane) -> str:
    """"<group>/.../<lane name>": the lane qualified by its group titles (outermost first); the plain name outside any group."""
    return "/".join([*lane.group, lane.name])


def span_lane_index(doc: WaveDoc, span: Span) -> list:
    """Sorted indices of the lanes a span names. An entry is a lane name, or "<group>/<lane>" with nested groups joined by "/" (resolved
    within that group: its titles must end the lane's group path). A name that matches no lane is skipped (WaveDrom-style leniency); one
    that matches several lanes is a ValueError listing the qualified candidates."""
    out = set()
    for nm in span.lanes:
        hits = [i for i, ln in enumerate(doc.lanes) if ln.name == nm]
        if not hits and "/" in nm:
            path, _, name = nm.rpartition("/")
            parts = path.split("/")
            hits = [i for i, ln in enumerate(doc.lanes) if ln.name == name and ln.group[-len(parts):] == parts]
        if len(hits) > 1:
            raise ValueError(f"span {span.label!r}: lane {nm!r} matches {len(hits)} lanes "
                             f"({', '.join(repr(lane_path(doc.lanes[i])) for i in hits)}): write it as '<group>/<lane>'")
        out.update(hits)
    return sorted(out)


def span_lane_names(doc: WaveDoc, lo: int, hi: int) -> list:
    """How a span over lanes lo..hi names them: the plain name, or the group-qualified path where the plain name is not unique."""
    count: dict = {}
    for ln in doc.lanes:
        count[ln.name] = count.get(ln.name, 0) + 1
    return [ln.name if count[ln.name] == 1 else lane_path(ln) for ln in doc.lanes[lo:hi + 1]]
