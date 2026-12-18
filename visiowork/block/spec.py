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
            (default = kind)}]  (R3, R4, R16)
domains?:   optional clock domains [{id, name, blocks: [block / outside ids]}]; a block is in at most one domain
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


@dataclass
class Container:
    id: str
    name: str
    parent: Optional[str] = None
    band: Optional[str] = None
    cell: tuple = (0, 0)
    link: str = ""


@dataclass
class Band:
    id: str
    name: str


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
    sp._given = tuple(k for k in ("bands_dir", "show_control") if k in d)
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
            _cell(c.get("cell", [0, 0]), f"container {cid}"), str(c.get("link") or "")))
    for b in _seq(d, "blocks"):
        _map(b, "block")
        bid = str(_req(b, "id", "block"))
        sp.blocks.append(Block(
            bid, str(b.get("name") or bid), str(b.get("note") or ""), str(b.get("role", "datapath")),
            _cell(_req(b, "cell", f"block {bid}"), f"block {bid}"), bool(b.get("shared", False)),
            str(b.get("gated") or ""), str(b.get("link") or ""), b.get("parent")))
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
                             str(e.get("layer", flow))))
    sp.domains = _seq(d, "domains")
    return sp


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
            raise SpecError(f"'{k}' is large only (a small diagram has no bands and always shows its control layer)")
    else:
        if sp.outside or sp.frame:
            raise SpecError("large diagram cannot have outside boxes / frame")
    if sp.bands_dir not in BANDS_DIRS:
        raise SpecError(f"bands_dir must be rows|columns, got {sp.bands_dir!r}")
    if not isinstance(sp.show_control, bool):
        raise SpecError(f"show_control must be true|false, got {sp.show_control!r}")
    seen_cells = {}
    for b in sp.blocks:
        if b.role not in BLOCK_ROLES:
            raise SpecError(f"block {b.id}: role must be datapath|control|safety, got {b.role!r}")
        nlines = 1 + len(b.name.split("\n")) + (len(b.note.split("\n")) if b.note else 0)
        if nlines > MAX_LINES:
            raise SpecError(f"block {b.id}: label has {nlines} lines, more than {MAX_LINES} "
                            "(id + name + note, R2)")
        if len(b.note) > MAX_NOTE:
            raise SpecError(f"block {b.id}: note longer than {MAX_NOTE} chars (R2)")
        if sp.kind == "large":
            if b.parent not in ids or ids.get(b.parent) != "container":
                raise SpecError(f"block {b.id}: parent {b.parent!r} is not a container")
        key = (b.parent, b.cell)
        if key in seen_cells:
            raise SpecError(f"blocks {seen_cells[key]} and {b.id} share cell {list(b.cell)}")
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
    return sp
