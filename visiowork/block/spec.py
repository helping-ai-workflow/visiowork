"""Block-diagram draft spec (block.yaml): the one-time input that creates the first version of a page.

kind:       small (one module's inside) | large (hierarchy / partition)
title?:     page heading
frame?:     small only: {id, name} the module frame (default id "frame", name = title)
bands?:     large only: [{id, name}] partition bands (R15): horizontal, top to bottom (default), or vertical columns, left
            to right, with `bands_dir: columns`
bands_dir?: large only: rows (default) | columns
show_control?: large only: true = the control layer is visible and printed (default: data only, R16), for a figure whose
            sideband / control wires are part of the point
containers?: large only: [{id, name, parent?: container id, band?: band id, cell?: [row, col], link?}]
            depth-0 containers sit on a band (band required when bands exist; cell = [row, col] on the band, row
            normally 0); a container with `parent` is a child box of that container (R14, at most
            MAX_CONTAINER_LEVELS levels); its band must match the parent's (a module box never spans two bands). A container
            that holds only containers sizes each column / row to its own children; one that holds a block keeps one uniform
            pitch (its block grid).
blocks:     [{id, name, note?, role, cell: [row, col], shared?, gated?, link?, parent?: container id}]
            small: cell is on the frame grid, row 1 = main data row, row 0 above, row 2 below.
            large: cell is local to the parent container; a block directly in a depth-0 container is a child box
            (2.1 x 1.25 in), a block in a deeper container is a grandchild (1.4 x 0.6 in).
            role: datapath|control|safety (outside boxes: neighbour|service); shared = dashed thin outline; gated = condition
            text such as "EN=1" (dashed outline + tag); link = target page name.
            label (R2, <= 3 lines in total) = id line (always drawn) + name (exactly 1 line) + optional note
            (1 line, <= 24 chars).
outside:    small only: [{id, name, role: neighbour|service, side: upstream|downstream|topleft|service}] (R11/R12)
edges:      [{from, to, label (1..20 chars), kind?: data|control (default data), bus?: bool, layer?: data|control|review
            (default = kind), color?: "#rrggbb", weight?: pt}]  (R3, R4, R16); color / weight single one edge out
domains?:   optional clock domains [{id, name, blocks: [block / outside ids]}]; a block is in at most one domain
show_id?:   false = a block's text is its name (+ note) only, the id stays in Shape Data (default true: id line first);
            blocks = the id line on blocks only, an outside box shows its name alone
style?:     the look, read from a reference drawing with `block style` (every key optional):
            {rounding: inches, line_color: "#rrggbb", line_weight: pt, font_size: pt, label_size: pt (edge labels), edge_weight: pt (bus_weight: pt, default twice that), arrow: Visio EndArrow,
             control_color: "#rrggbb", control_pattern: Visio LinePattern, container_fills: ["#rrggbb" per nesting depth],
             classes: {name: {fill: "#rrggbb", label?: legend text}}}
            a block / container takes `class: name` (its fill; the legend lists the classes used instead of the roles).
layout?:    small: grid | flow. flow = the positions come from the wiring, `cell` is left out (the default when no block
            has a `cell`): columns are the layers of the data edges, the longest data chain is the main row, a block off the
            data path sits by its neighbours (control above, a parallel branch below, safety collectors on the bottom row),
            an outside box stands level with the blocks it is wired to, a block is as wide as its text, and the edges get
            stored routes (`routes: fixed`).
            large: grid (default) | lanes. lanes = columns are the hierarchy, rows are the lanes:
            lanes: [{id, name?, fill?}] global horizontal rows, top to bottom, every one at one height across the page, so a
            data path drawn in one lane reads as one horizontal line. A container is a column (cell = [0, col] among its
            siblings) that spans the lanes its blocks use; `lanes: {lane id: label}` on a container draws its own strip of
            that lane (the lane's fill) with the label; `frameless: true` makes it a group that only sets
            blocks side by side (no box). A block takes `lane: id`, `cell: [row, col]` (row inside the lane,
            col = the slot in its container, shared with child containers) and optionally `rowspan`; its box is as wide as
            its text. Edges get a stored orthogonal route that passes through no block (`routes: fixed`, the default here;
            `routes: visio` leaves routing to Visio).
router?:    who draws the stored routes (`routes: fixed` only): auto (default) | elk | ports | maze.
            maze  = every edge searches its own way and takes any free spot of a side (several edges can end on one spot);
            ports = every edge end gets its own port first, the ports of a side spread evenly (>= 0.1 in apart) in an order
                    that makes no crossing, a straight hop keeps one height, a control edge ends on the top / bottom of a
                    block whose left / right carry data, then the search runs between the ports;
            elk   = ports, with the order of the ports taken from elkjs (needs Node.js and the elkjs package, see README);
            auto  = elk when Node.js and elkjs are found, else maze. `block build --router` overrides the spec.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import yaml


class SpecError(ValueError):
    pass


ROLES = ("datapath", "control", "safety", "neighbour", "service", "frame")
BLOCK_ROLES = ("datapath", "control", "safety")      # a block inside the frame / containers
OUTSIDE_ROLES = ("neighbour", "service")
SIDES = ("upstream", "downstream", "topleft", "service")
FLOWS = ("data", "control")
LAYERS = ("data", "control", "review")
MAX_NOTE = 24
MAX_LABEL = 20
MAX_LINES = 3
MAX_CONTAINER_LEVELS = 5       # R14: container levels drawn on one large page (deeper: link a page)
BANDS_DIRS = ("rows", "columns")
LAYOUTS = ("grid", "lanes", "flow")
ROUTES = ("visio", "fixed")
ROUTERS = ("auto", "elk", "ports", "maze")
STYLE_KEYS = ("rounding", "line_color", "line_weight", "font_size", "label_size", "edge_weight", "bus_weight", "arrow", "control_color", "control_pattern",
              "container_fills", "classes")
LARGE_ONLY = ("bands_dir", "show_control", "layout", "lanes", "routes")


@dataclass
class Block:
    id: str
    name: str
    note: str = ""
    role: str = "datapath"
    cell: tuple = (0, 0)
    shared: bool = False
    gated: str = ""
    link: str = ""
    parent: Optional[str] = None
    lane: Optional[str] = None      # layout: lanes
    cls: str = ""                   # style class (its fill)
    rowspan: int = 1                # layout: lanes


@dataclass
class Outside:
    id: str
    name: str
    role: str = "neighbour"
    side: str = "upstream"


@dataclass
class Edge:
    src: str
    dst: str
    label: str
    flow: str = "data"
    bus: bool = False
    layer: str = "data"
    color: str = ""                 # "#rrggbb": this edge alone in another colour (a path to point out)
    weight: float = 0.0             # pt: this edge alone at another weight


@dataclass
class Container:
    id: str
    name: str
    parent: Optional[str] = None
    band: Optional[str] = None
    cell: tuple = (0, 0)
    link: str = ""
    lanes: dict = field(default_factory=dict)    # layout: lanes: lane id -> label of this container's own strip of that lane
    cls: str = ""
    dashed: bool = False
    frameless: bool = False         # layout: lanes: a group that only arranges its blocks side by side, no box drawn


@dataclass
class Band:
    id: str
    name: str


@dataclass
class Lane:
    id: str
    name: str = ""
    fill: str = ""


@dataclass
class BlockSpec:
    kind: str
    title: str = ""
    frame: Optional[dict] = None
    containers: list = field(default_factory=list)
    bands: list = field(default_factory=list)
    blocks: list = field(default_factory=list)
    outside: list = field(default_factory=list)
    edges: list = field(default_factory=list)
    domains: list = field(default_factory=list)
    bands_dir: str = "rows"
    show_control: bool = False
    layout: str = "grid"
    lanes: list = field(default_factory=list)
    routes: str = ""              # "" = the layout's default (grid: visio, lanes: fixed)
    router: str = ""              # "" = auto (elk when Node.js + elkjs are found, else maze); only with routes: fixed
    show_id: bool = True
    style: dict = field(default_factory=dict)
    _nocell: list = field(default_factory=list)      # blocks written without a `cell`
    _given: tuple = ()            # large-only keys present in the source (validate refuses them on a small diagram)


def _cell(v, what):
    if (not isinstance(v, (list, tuple)) or len(v) != 2
            or not all(isinstance(i, int) and not isinstance(i, bool) and i >= 0 for i in v)):
        raise SpecError(f"{what}: cell must be [row, col] of non-negative integers, got {v!r}")
    return (v[0], v[1])


def _map(x, what):
    if not isinstance(x, dict):
        raise SpecError(f"{what}: expected a mapping, got {type(x).__name__}")
    return x


def _seq(d, key):
    v = d.get(key)
    if v is None:
        return []
    if not isinstance(v, list):
        raise SpecError(f"'{key}' must be a list, got {type(v).__name__}")
    return v


def _req(d, key, what):
    if not isinstance(d, dict) or key not in d or d[key] in (None, ""):
        raise SpecError(f"{what}: missing '{key}'")
    return d[key]


def from_dict(d: dict) -> BlockSpec:
    if not isinstance(d, dict):
        raise SpecError("block spec must be a mapping")
    kind = d.get("kind")
    sp = BlockSpec(kind=kind, title=str(d.get("title") or ""))
    sp.bands_dir = str(d.get("bands_dir") or "rows")
    sp.show_control = d.get("show_control", False)
    sp._given = tuple(k for k in LARGE_ONLY if k in d)
    sp.layout = str(d.get("layout") or "grid")
    sp.routes = str(d.get("routes") or "")
    sp.router = str(d.get("router") or "")
    sp.show_id = d.get("show_id", True)
    sp._nocell = [str(b.get("id")) for b in _seq(d, "blocks") if isinstance(b, dict) and "cell" not in b]
    sp.style = d.get("style") or {}
    for ln in _seq(d, "lanes"):
        _map(ln, "lane")
        sp.lanes.append(Lane(str(_req(ln, "id", "lane")), str(ln.get("name") or ""), str(ln.get("fill") or "")))
    frame = d.get("frame")
    if frame is not None:
        _map(frame, "frame")
        sp.frame = {"id": str(frame.get("id", "frame")), "name": str(frame.get("name") or sp.title)}
    elif kind == "small":
        sp.frame = {"id": "frame", "name": sp.title}
    for b in _seq(d, "bands"):
        _map(b, "band")
        sp.bands.append(Band(str(_req(b, "id", "band")), str(b.get("name") or b["id"])))
    for c in _seq(d, "containers"):
        _map(c, "container")
        cid = str(_req(c, "id", "container"))
        sp.containers.append(Container(
            cid, str(c.get("name") or cid), c.get("parent"), c.get("band"),
            _cell(c.get("cell", [0, 0]), f"container {cid}"), str(c.get("link") or ""),
            c.get("lanes") or {}, str(c.get("class") or ""), bool(c.get("dashed", False)), bool(c.get("frameless", False))))
    for b in _seq(d, "blocks"):
        _map(b, "block")
        bid = str(_req(b, "id", "block"))
        sp.blocks.append(Block(
            bid, str(b.get("name") or bid), str(b.get("note") or ""), str(b.get("role", "datapath")),
            _cell(b.get("cell", [0, 0]), f"block {bid}"), bool(b.get("shared", False)),
            str(b.get("gated") or ""), str(b.get("link") or ""), b.get("parent"),
            (str(b["lane"]) if b.get("lane") is not None else None), str(b.get("class") or ""), b.get("rowspan", 1)))
    for o in _seq(d, "outside"):
        _map(o, "outside")
        oid = str(_req(o, "id", "outside"))
        sp.outside.append(Outside(oid, str(o.get("name") or oid), str(o.get("role", "neighbour")),
                                  str(o.get("side", "upstream"))))
    for e in _seq(d, "edges"):
        _map(e, "edge")
        what = f"edge {e.get('from')}->{e.get('to')}"
        flow = str(e.get("kind", "data"))
        sp.edges.append(Edge(str(_req(e, "from", what)), str(_req(e, "to", what)),
                             str(e.get("label") or ""), flow, bool(e.get("bus", False)),
                             str(e.get("layer", flow)), str(e.get("color") or ""), e.get("weight") or 0.0))
    sp.domains = _seq(d, "domains")
    return sp


def _is_color(v) -> bool:
    import re
    return isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) is not None


def _validate_style(sp: BlockSpec) -> None:
    st = sp.style
    if not isinstance(st, dict):
        raise SpecError("style must be a mapping")
    for k in st:
        if k not in STYLE_KEYS:
            raise SpecError(f"style: unknown key {k!r} (known: {', '.join(STYLE_KEYS)})")
    for k in ("rounding", "line_weight", "font_size", "label_size", "edge_weight", "bus_weight"):
        v = st.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0):
            raise SpecError(f"style.{k} must be a non-negative number, got {v!r}")
    for k in ("arrow", "control_pattern"):
        v = st.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
            raise SpecError(f"style.{k} must be a non-negative integer, got {v!r}")
    for k in ("line_color", "control_color"):
        if st.get(k) is not None and not _is_color(st[k]):
            raise SpecError(f"style.{k} must be \"#rrggbb\", got {st[k]!r}")
    fills = st.get("container_fills")
    if fills is not None and (not isinstance(fills, list) or not fills or not all(_is_color(f) for f in fills)):
        raise SpecError("style.container_fills must be a non-empty list of \"#rrggbb\"")
    classes = st.get("classes")
    if classes is not None:
        if not isinstance(classes, dict):
            raise SpecError("style.classes must be a mapping name -> {fill, label?}")
        for name, c in classes.items():
            if not isinstance(c, dict) or not _is_color(c.get("fill")):
                raise SpecError(f"style.classes.{name}: needs fill \"#rrggbb\"")


def load(path) -> BlockSpec:
    with open(path, encoding="utf-8") as f:
        sp = from_dict(yaml.safe_load(f))
    validate(sp)
    return sp


def validate(sp: BlockSpec) -> BlockSpec:
    if sp.kind not in ("small", "large"):
        raise SpecError(f"kind must be small|large, got {sp.kind!r}")
    ids = {}
    allitems = ([("block", b.id) for b in sp.blocks] + [("outside", o.id) for o in sp.outside]
                + [("container", c.id) for c in sp.containers] + [("band", b.id) for b in sp.bands])
    if sp.frame:
        allitems.append(("frame", sp.frame["id"]))
    for k, i in allitems:
        if i in ids:
            raise SpecError(f"duplicate id {i!r} ({ids[i]} and {k})")
        ids[i] = k
    if sp.kind == "small":
        if sp.containers or sp.bands:
            raise SpecError("small diagram cannot have containers / bands")
        if any(b.parent for b in sp.blocks):
            raise SpecError("small diagram blocks cannot have a parent")
        for k in sp._given:
            if k not in ("layout", "routes"):
                raise SpecError(f"'{k}' is large only (a small diagram has no bands and always shows its control layer)")
        if sp.layout == "lanes":
            raise SpecError("'layout: lanes' is large only (small: grid | flow)")
        if sp.layout == "grid" and "layout" not in sp._given and sp.blocks and len(sp._nocell) == len(sp.blocks):
            sp.layout = "flow"            # no block has a cell: the positions come from the wiring
    else:
        if sp.outside or sp.frame:
            raise SpecError("large diagram cannot have outside boxes / frame")
        if sp.layout == "flow":
            raise SpecError("'layout: flow' is small only (large: grid | lanes)")
    if sp.bands_dir not in BANDS_DIRS:
        raise SpecError(f"bands_dir must be rows|columns, got {sp.bands_dir!r}")
    if not isinstance(sp.show_control, bool):
        raise SpecError(f"show_control must be true|false, got {sp.show_control!r}")
    if sp.show_id not in (True, False, "blocks"):
        raise SpecError(f"show_id must be true|false|blocks, got {sp.show_id!r}")
    if sp.layout not in LAYOUTS:
        raise SpecError(f"layout must be grid|lanes|flow, got {sp.layout!r}")
    if sp.routes and sp.routes not in ROUTES:
        raise SpecError(f"routes must be visio|fixed, got {sp.routes!r}")
    if sp.routes == "fixed" and sp.layout == "grid":
        raise SpecError("routes: fixed needs layout: lanes (large) or flow (small)")
    if sp.router and sp.router not in ROUTERS:
        raise SpecError(f"router must be auto|elk|ports|maze, got {sp.router!r}")
    if sp.router and (sp.routes or ("fixed" if sp.layout in ("lanes", "flow") else "visio")) != "fixed":
        raise SpecError("router needs routes: fixed (layout: lanes or flow): with routes: visio Visio draws the routes")
    if sp.layout != "flow" and sp._nocell:
        raise SpecError(f"block {sp._nocell[0]}: missing 'cell' (only layout: flow places blocks by itself)")
    if sp.layout == "flow" and len(sp._nocell) != len(sp.blocks):
        raise SpecError("layout: flow places every block from the wiring: leave 'cell' out of every block")
    _validate_style(sp)
    lanes_on = sp.layout == "lanes"
    lane_ids = [ln.id for ln in sp.lanes]
    if lanes_on:
        if not sp.lanes:
            raise SpecError("layout: lanes needs 'lanes' (the rows, top to bottom)")
        if sp.bands:
            raise SpecError("layout: lanes has no bands: a partition is a depth-0 container")
        if sp.domains:
            raise SpecError("layout: lanes does not draw clock-domain tints")
        for ln in sp.lanes:
            if lane_ids.count(ln.id) > 1 or ln.id in ids:
                raise SpecError(f"duplicate id {ln.id!r} (lane)")
            if ln.fill and not _is_color(ln.fill):
                raise SpecError(f"lane {ln.id}: fill must be \"#rrggbb\", got {ln.fill!r}")
    elif sp.lanes:
        raise SpecError("'lanes' needs layout: lanes")
    seen_cells = {}
    for b in sp.blocks:
        if b.role not in BLOCK_ROLES:
            raise SpecError(f"block {b.id}: role must be datapath|control|safety, got {b.role!r}")
        nlines = (1 if sp.show_id else 0) + len(b.name.split("\n")) + (len(b.note.split("\n")) if b.note else 0)
        if nlines > MAX_LINES:
            raise SpecError(f"block {b.id}: label has {nlines} lines, more than {MAX_LINES} "
                            "(id + name + note, R2)")
        if len(b.note) > MAX_NOTE:
            raise SpecError(f"block {b.id}: note longer than {MAX_NOTE} chars (R2)")
        if sp.kind == "large":
            if b.parent not in ids or ids.get(b.parent) != "container":
                raise SpecError(f"block {b.id}: parent {b.parent!r} is not a container")
        if b.cls and b.cls not in (sp.style.get("classes") or {}):
            raise SpecError(f"block {b.id}: class {b.cls!r} is not in style.classes")
        if lanes_on:
            if b.lane not in lane_ids:
                raise SpecError(f"block {b.id}: lane must be one of {'|'.join(lane_ids)}, got {b.lane!r}")
            if not isinstance(b.rowspan, int) or isinstance(b.rowspan, bool) or b.rowspan < 1:
                raise SpecError(f"block {b.id}: rowspan must be a positive integer, got {b.rowspan!r}")
        elif b.lane is not None or b.rowspan != 1:
            raise SpecError(f"block {b.id}: lane / rowspan need layout: lanes")
        if sp.layout == "flow":
            continue
        for r in range(b.cell[0], b.cell[0] + (b.rowspan if lanes_on else 1)):
            key = (b.parent, b.lane, (r, b.cell[1]))
            if key in seen_cells:
                raise SpecError(f"blocks {seen_cells[key]} and {b.id} share cell {[r, b.cell[1]]}")
            seen_cells[key] = b.id
    for o in sp.outside:
        if o.role not in OUTSIDE_ROLES:
            raise SpecError(f"outside {o.id}: role must be neighbour|service, got {o.role!r}")
        if o.side not in SIDES:
            raise SpecError(f"outside {o.id}: unknown side {o.side!r}")
    cmap = {c.id: c for c in sp.containers}
    band_ids = {b.id for b in sp.bands}
    for c in sp.containers:
        if c.parent is not None and c.parent not in cmap:
            raise SpecError(f"container {c.id}: unknown parent {c.parent!r}")
        depth, p = 0, c
        while p.parent is not None:
            p = cmap[p.parent]
            depth += 1
            if depth >= MAX_CONTAINER_LEVELS:
                raise SpecError(f"container {c.id}: nesting deeper than {MAX_CONTAINER_LEVELS} levels (R14): "
                                "link the deeper levels to their own page")
        if c.band is not None and c.band not in band_ids:
            raise SpecError(f"container {c.id}: unknown band {c.band!r}")
        if c.parent is None:
            if sp.bands and c.band is None:
                raise SpecError(f"container {c.id}: needs a band")
        elif c.band is not None and c.band != cmap[c.parent].band:
            raise SpecError(f"container {c.id}: band {c.band!r} differs from parent's "
                            f"{cmap[c.parent].band!r}; a module box must not span two bands (R15)")
        if c.cls and c.cls not in (sp.style.get("classes") or {}):
            raise SpecError(f"container {c.id}: class {c.cls!r} is not in style.classes")
        if not isinstance(c.lanes, dict) or (c.lanes and not lanes_on):
            raise SpecError(f"container {c.id}: 'lanes' is a mapping lane id -> label and needs layout: lanes")
        for k in c.lanes:
            if str(k) not in lane_ids:
                raise SpecError(f"container {c.id}: unknown lane {k!r}")
        if lanes_on:
            if c.cell[0] != 0:
                raise SpecError(f"container {c.id}: in layout: lanes a container is a column, cell = [0, col]")
            continue                      # a slot may hold several things in different lanes: the layout checks they do not meet
        key = (c.parent if c.parent else f"band:{c.band}", c.cell)
        if key in seen_cells:
            raise SpecError(f"{seen_cells[key]} and container {c.id} share cell {list(c.cell)}")
        seen_cells[key] = f"container {c.id}"
    owner = {}
    for i, d in enumerate(sp.domains):
        if not isinstance(d, dict) or not d.get("id"):
            raise SpecError(f"domains[{i}]: expected a mapping with an 'id'")
        did = str(d["id"])
        if not isinstance(d.get("blocks"), list) or not d["blocks"]:
            raise SpecError(f"domain {did}: 'blocks' must be a non-empty list of block ids")
        for bid in d["blocks"]:
            if ids.get(bid) not in ("block", "outside"):
                raise SpecError(f"domain {did}: unknown block {bid!r}")
            if bid in owner and owner[bid] != did:
                raise SpecError(f"block {bid!r} is in two clock domains ({owner[bid]} and {did})")
            owner[bid] = did
    for e in sp.edges:
        what = f"edge {e.src}->{e.dst}"
        for end in (e.src, e.dst):
            if end not in ids or ids[end] == "band":
                raise SpecError(f"{what}: unknown block {end!r}")
        if not e.label:
            raise SpecError(f"{what}: missing label (R3)")
        if len(e.label) > MAX_LABEL:
            raise SpecError(f"{what}: label longer than {MAX_LABEL} chars (R3)")
        if e.flow not in FLOWS:
            raise SpecError(f"{what}: kind must be data|control, got {e.flow!r}")
        if e.layer not in LAYERS:
            raise SpecError(f"{what}: unknown layer {e.layer!r}")
        if e.color and not _is_color(e.color):
            raise SpecError(f"{what}: color must be \"#rrggbb\", got {e.color!r}")
        if isinstance(e.weight, bool) or not isinstance(e.weight, (int, float)) or e.weight < 0:
            raise SpecError(f"{what}: weight must be a number of points, got {e.weight!r}")
    return sp
