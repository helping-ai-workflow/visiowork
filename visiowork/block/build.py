"""BlockSpec -> Ops: the FIRST version of a block diagram (the .vsdx is golden afterwards; nothing regenerates over it).

Everything is a plain rectangle dropped from the existing `Text` master (no line / fill by default; this builder sets fill, outline
and text per shape through `cells`), so the stencil needs no new master. Drawing order = back to front: bands, frame / containers
(parents first), clock-domain tints, blocks, outside boxes, legend, title, edges (+ their CDC markers). Every shape carries Bk*
Shape Data (BkKind / BkId / BkDiagram, + BkRole / BkShared / BkGated / BkLink on blocks); every connector BkEdge / BkLabel /
BkFlow / BkBus; `Scope` on all of them when a scope is given.

Palette (R1), line weights (R4), layers (R16), sizes (R10, in layout.py) are fixed here / there.

0.11.0 (flow / lanes pages): a port (`ports:`) is dropped from the stencil's PortIn / PortOut / PortInOut master (BkKind port), its
wire is a connector with BkPort; a boundary (`boundaries:`) is one dashed line (BkKind boundary) with its two names; a page whose
routes are stored carries the line-jump cells (`jumps:`) on its sheet and on every routed connector. Geometry: extra.py.
"""
from __future__ import annotations

from visiowork import textw
from visiowork.ops import NO_TEXT_BKGND, Ops
from visiowork.schem.build import theme

from . import extra as X
from . import flow as F
from . import judge as J
from . import lanes as L
from . import ports as P
from . import route as R
from .layout import BAND_LABEL_H, BLOCK_H, BLOCK_W, GAP, GGAP, GRAND_H, GRAND_W, MARGIN, TITLE, Layout, place
from .spec import BlockSpec, SpecError, port_side

STENCIL = "visiowork.vssx"
FILL = {"datapath": "#f39e87", "control": "#ece6db", "safety": "#e1eee8", "neighbour": "#f9cec3",
        "service": "#c8b593", "frame": "#dacdb7"}
OUTLINE = "#595959"
SAFETY_OUTLINE = "#4a856a"
BAND_FILL, BAND_LINE = "#f2f2f2", "#bfbfbf"
ROLE_LABEL = {"datapath": "datapath", "control": "control / FSM", "safety": "safety mechanism",
              "neighbour": "neighbour module", "service": "system service", "frame": "module / container"}
THIN_PT, BUS_PT = 0.75, 1.5
DATA_RGB, CONTROL_RGB = "#000000", "#7f7f7f"
ARROW = 13                      # Visio EndArrow 13: filled triangle at the sink
LAYERS = ("data", "control", "review")
VISIBLE = {"small": ("data", "control"), "large": ("data",)}     # R16
FONT = "8 pt"
GIVE_WAY = True                 # False: no wire is routed again round a label (the page as it is without that step; tests, sweeps)


class Look:
    """The page's look: the plugin's own (R1, R4) unless the spec's `style` says otherwise."""

    def __init__(self, sp: BlockSpec) -> None:
        st = sp.style or {}
        self.custom = bool(st)
        self.rounding = st.get("rounding")
        self.line = st.get("line_color")                # None: OUTLINE (safety: SAFETY_OUTLINE)
        self.weight = st.get("line_weight")             # None: 0.75 pt
        self.font = f"{_num(float(st['font_size']))} pt" if st.get("font_size") else FONT
        self.label_pt = float(st.get("label_size") or L.LABEL_PT)
        self.thin = float(st.get("edge_weight") or THIN_PT)
        self.bus = float(st.get("bus_weight") or (2 * self.thin if st.get("edge_weight") else BUS_PT))
        self.arrow = int(st.get("arrow", ARROW))
        self.ctl_rgb = st.get("control_color") or CONTROL_RGB
        self.ctl_pat = int(st.get("control_pattern", 2))
        self.cfills = st.get("container_fills") or []
        self.classes = st.get("classes") or {}

    def outline(self, role: str = "") -> str:
        return self.line or (SAFETY_OUTLINE if role == "safety" else OUTLINE)

    def w(self, base: float = 0.75) -> float:
        return base if self.weight is None else float(self.weight) * base / 0.75

    def container_fill(self, c, depth: int) -> str:
        if c is not None and c.cls:
            return self.classes[c.cls]["fill"]
        return self.cfills[min(depth, len(self.cfills) - 1)] if self.cfills else FILL["frame"]


def fixed_routes(sp: BlockSpec) -> bool:
    return (sp.routes or ("fixed" if sp.layout in ("lanes", "flow") else "visio")) == "fixed"


def route_engine(sp: BlockSpec, router: str = "") -> str:
    """The router that draws the stored routes: `router` (the command line) before the spec's `router`, else ports. "" when the
    routes are left to Visio. Never chosen by what is installed: one spec builds one page on every machine."""
    if not fixed_routes(sp):
        return ""
    return router or sp.router or "ports"


def _rgb(h: str) -> str:
    h = h.lstrip("#")
    return f"RGB({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)})"


def _box_cells(fill=None, line=None, pattern=1, weight=0.75, size=FONT, halign="1", valign="1", color="#000000", margin=0.05) -> dict:
    c = {"FillPattern": "1" if fill else "0", "LinePattern": str(pattern if line else 0), "Char.Size": size,
         "Char.Color": _rgb(color), "Para.HorzAlign": halign, "VerticalAlign": valign,
         "LeftMargin": f"{margin} in", "RightMargin": f"{margin} in", "TopMargin": f"{margin} in", "BottomMargin": f"{margin} in"}
    if fill:
        c["FillForegnd"] = _rgb(fill)
    if line:
        c["LineColor"] = _rgb(line)
        c["LineWeight"] = f"{weight} pt"
    return c


def enc_text(t: str) -> str:
    """Shape Data holds one line: a line break in a name is stored as a backslash-n pair (dec_text reverses it)."""
    return t.replace("\n", "\\n")


def dec_text(t: str) -> str:
    return t.replace("\\n", "\n")


def _num(v: float) -> str:
    return f"{v:.4f}".rstrip("0").rstrip(".")


def grid_text(x0: float, y_base: float, px: float, py: float, cols=None, rows=None) -> str:
    """BkGrid (on a frame / container), RELATIVE to the holder's lower-left corner: x offset of column 0's left edge, y offset of the base
    row's centre (small: row 1, large: row 0), column / row pitch; inches. Relative so dragging the holder with its blocks keeps the grid.
    A container sized per track (it holds a container, 0.7.0) adds `|` the x offset of every column's left edge `/`-separated `|` the y
    offset of a block's centre in every row (row 0 first); past the last listed track the pitch continues."""
    text = ",".join(_num(v) for v in (x0, y_base, px, py))
    if cols and rows:
        text += "|" + "/".join(_num(v) for v in cols) + "|" + "/".join(_num(v) for v in rows)
    return text


def parse_grid(text: str):
    """BkGrid -> (x0, y_base, px, py, cols or None, rows or None); ValueError when it does not parse."""
    head, *tracks = text.split("|")
    x0, yb, px, py = (float(v) for v in head.split(","))
    if not tracks:
        return x0, yb, px, py, None, None
    if len(tracks) != 2:
        raise ValueError(f"BkGrid {text!r}")
    cols, rows = ([float(v) for v in t.split("/")] for t in tracks)
    if not cols or not rows:
        raise ValueError(f"BkGrid {text!r}")
    return x0, yb, px, py, cols, rows


def check_page_empty(doc, page: int, scope: str = "") -> None:
    """Review focus 3: `block build` only creates the first version; refuse a page that already holds block shapes
    (with a scope: block shapes of that scope, and any UNSCOPED block diagram, which owns the whole page)."""
    pg = next((p for p in doc.pages if p.index == page), None)      # a one-page read holds just that page: look it up by index
    if pg is None:
        raise SpecError(f"page {page} does not exist")
    if not scope and any(not s.data.get("BkKind") and not s.data.get("BkEdge") for s in pg.shapes.values()):
        raise SpecError("page has shapes that are not a block diagram: an unscoped build resizes the page; use an empty page or --scope NAME")
    for s in pg.shapes.values():
        if ("BkKind" in s.data or "BkEdge" in s.data) and (not scope or not s.data.get("Scope") or s.data["Scope"] == scope):
            raise SpecError("page already has a block diagram; use the edit commands")


class _B:
    def __init__(self, sp, page, stencil, scope, offset, link_pages):
        self.sp, self.page, self.stencil = sp, page, stencil
        self.o = Ops()
        self.dx, self.dy = offset
        self.sc = {"Scope": scope} if scope else {}
        self.link_pages = link_pages
        self.ref: dict = {}          # spec id -> drop ref
        self.rect: dict = {}         # spec id -> absolute (x, y, w, h)
        self.lay = None
        self.look = Look(sp)
        self.routed = True           # False: leave every route to Visio (the COM path)
        self.router = ""             # router asked for on the command line (overrides the spec's)
        self.engine = ""             # the router that drew the routes
        self.texts: list = []        # text_rects of the page (set with the routes)
        self.ports: dict = {}        # port id -> extra.PortGeo (absolute)
        self.port_ref: dict = {}     # port id -> drop ref of its symbol
        self.port_wire: dict = {}    # port id -> page points of its wire (symbol end .. the edge / the block)
        self.route_ctx: dict = {}    # what the routes were searched in (to route a port's wire again round the labels)
        self.tail = None             # draws what follows the edges (legend, title) on a builder: their texts are judged too

    def box(self, bid, kind, rect, text="", cells=None, role=None, extra=None, diagram=True, layer=None) -> str:
        x, y, w, h = rect
        data = {"BkKind": kind, "BkId": bid}
        if diagram:
            data["BkDiagram"] = self.sp.kind
        if role is not None:
            data["BkRole"] = role
        data.update(extra or {})
        data.update(self.sc)
        if self.look.rounding and kind in ("block", "outside", "frame", "container", "lane", "band"):
            cells = {**(cells or {}), "Rounding": f"{_num(float(self.look.rounding))} in"}
        r = self.o.add("drop", master=f"{self.stencil}!Text", page=self.page, x=round(x + w / 2, 4), y=round(y + h / 2, 4),
                       w=w, h=h, data=data, cells=cells or {})
        self.o.add("set_text", shape=r, text=text)      # also "" : the Text master's own placeholder text must not show
        if layer is None and kind in ("note", "legend"):
            layer = "data"          # R16: a note-like shape is on exactly one layer (a CDC marker passes its edge's layer)
        if layer:
            self.o.add("layer_assign", shape=r, layer=layer)
        return r


def block_ops(sp: BlockSpec, page: int = 1, stencil: str = STENCIL, scope: str = "", offset: tuple = (0.0, 0.0),
              link_pages=None, layers=(), routed: bool = True, router: str = "") -> Ops:
    """`link_pages`: names of the pages a block `link` may point to (the hyperlink op fails on a missing page, so a link to
    another page is only drawn when it is in this set; the BkLink Shape Data is always written so the B-rule can warn).
    None = draw every link (the target is known to exist).
    `layers`: names of the layers the page already has (a second diagram on the same page): layer_add is skipped for those.
    `router`: ports | maze for the stored routes (default: the spec's `router`, else ports). The Ops' `router` attribute
    names the one that drew them ("" when Visio routes)."""
    if router and router not in ("ports", "maze"):
        raise SpecError(f"router must be ports|maze, got {router!r}")
    lay = place(sp)
    b = _B(sp, page, stencil, scope, offset, link_pages)
    b.lay = lay
    b.routed = routed
    b.router = router
    o = b.o
    for k, (x, y, w, h) in lay.rect.items():
        b.rect[k] = (x + b.dx, y + b.dy, w, h)
    if sp.ports:
        b.ports = X.place_ports(sp, b.rect)
    if not scope:      # the page is this diagram's alone: fit it (PNG export crops to the page)
        o.add("set_page_size", page=page, width=round(lay.page[0] + b.dx, 4), height=round(lay.page[1] + b.dy, 4))
        if jump_mode(sp, routed) and page_jump_cells(jump_mode(sp, routed), sp.jump_cells):
            o.add("set_page_cells", page=page, cells=page_jump_cells(jump_mode(sp, routed), sp.jump_cells))
    vis = visible_layers(sp)
    for name in LAYERS:
        if name in layers:
            continue
        o.add("layer_add", page=page, name=name, visible=name in vis, printable=name in vis)
    roles_used, shared, gated = set(), False, False
    classes_used = [c.cls for c in sp.containers if c.cls]
    _bands(b, sp)
    if sp.kind == "large":
        _domains(b, sp)          # band < tint < container < block
    _structure(b, sp)
    if sp.layout == "lanes":
        _strips(b, sp)
    _boundaries(b, sp)
    if sp.kind == "small":
        _domains(b, sp)          # frame < tint < block
    for blk in sp.blocks:
        if blk.cls:
            classes_used.append(blk.cls)
        else:
            roles_used.add(blk.role)
        shared |= blk.shared
        gated |= bool(blk.gated)
        _block(b, blk)
    for ob in sp.outside:
        roles_used.add(ob.role)
        _outside(b, ob)
    _ports(b, sp)
    if sp.frame or (sp.containers and not b.look.cfills and any(not c.cls for c in sp.containers)):
        roles_used.add("frame")
    styles = {(e.flow, e.bus) for e in sp.edges} | {(p.flow, p.bus) for p in sp.ports}

    def tail(bb: _B) -> None:
        _legend(bb, lay, roles_used, styles, shared, gated, classes_used)
        if sp.title:
            W = lay.page[0]
            bb.box("title", "note", (bb.dx + W / 2 - 3.0, bb.dy + lay.page[1] - 0.45, 6.0, 0.35), sp.title,
                   _box_cells(size="14 pt"))
    b.tail = tail
    _edges(b, sp)
    tail(b)
    o.router = b.engine
    return o


# Line jumps (Microsoft's ShapeSheet reference, Page Layout / Shape Layout sections). Page: LineJumpCode 1 = horizontal lines jump
# (0 = none), LineJumpStyle 1 arc / 2 gap, LineJumpFactorX / Y = the jump's size relative to LineToLineX / Y (Visio's own 2/3),
# PageLineJumpDirX / Y 0 = the default direction. Connector: ConLineJumpCode 0 = as the page specifies (1 = never), ConLineJumpStyle
# 1 arc / 2 gap (its own, so it does not hang on the page's), ConLineJumpDirX / Y 0 = the page's direction.
JUMP_STYLE = {"arc": 1, "gap": 2}


def jump_mode(sp: BlockSpec, routed: bool = True) -> str:
    """arc | gap | none for a page whose routes are stored; "" when Visio routes (its own setting stays)."""
    return (sp.jumps or "arc") if (routed and fixed_routes(sp)) else ""


def page_jump_cells(mode: str, raw=None) -> dict:
    if mode == "raw":             # the cells the spec gives, as given (an experiment in Visio)
        return dict((raw or {}).get("page") or {})
    if mode == "none":
        return {"LineJumpCode": 0}
    return {"LineJumpCode": 1, "LineJumpStyle": JUMP_STYLE[mode], "LineJumpFactorX": 0.66666666666667, "LineJumpFactorY": 0.66666666666667,
            "PageLineJumpDirX": 0, "PageLineJumpDirY": 0}


def connector_jump_cells(mode: str, raw=None) -> dict:
    if mode == "raw":
        return {k: _num(float(v)) for k, v in ((raw or {}).get("connector") or {}).items()}
    if mode == "none":
        return {"ConLineJumpCode": "1"}
    return {"ConLineJumpCode": "0", "ConLineJumpStyle": str(JUMP_STYLE[mode]), "ConLineJumpDirX": "0", "ConLineJumpDirY": "0"}


def visible_layers(sp: BlockSpec) -> tuple:
    """R16: the layers shown / printed. A large page shows data only, unless the spec says `show_control: true`."""
    return ("data", "control") if sp.kind == "large" and sp.show_control else VISIBLE[sp.kind]


def band_label_rect(rect, bands_dir: str) -> tuple:
    """rows: a 0.9 in strip on the band's left; columns: a BAND_LABEL_H strip along the band's top."""
    x, y, w, h = rect
    if bands_dir == "columns":
        return (x + 0.05, y + h - BAND_LABEL_H, w - 0.1, BAND_LABEL_H)
    return (x + 0.05, y, 0.9, h)


def _bands(b: _B, sp: BlockSpec) -> None:
    for band in sp.bands:
        x, y, w, h = b.rect[band.id]
        b.box(band.id, "band", (x, y, w, h), "", _box_cells(BAND_FILL, BAND_LINE, 1, 0.5), extra={"BkBandDir": sp.bands_dir})
        cells = _box_cells(halign="1" if sp.bands_dir == "columns" else "0", size="9 pt")
        b.box(band.id + ".label", "note", band_label_rect((x, y, w, h), sp.bands_dir), band.name, cells)


def _structure(b: _B, sp: BlockSpec) -> None:
    if sp.frame:
        fid = sp.frame["id"]
        fx, fy, fw, fh = b.rect[fid]
        rows = [blk.cell[0] for blk in sp.blocks] or [1]
        main = 1 if 1 in rows else min(rows)
        r0 = min(rows + [main])                  # layout.py: the top row of the frame is r0; row 1 is the main data row
        ymain = fy + fh - TITLE - MARGIN - BLOCK_H / 2 + (r0 - 1) * (BLOCK_H + GAP)
        grid = {"BkLayout": "flow"} if sp.layout == "flow" else {"BkGrid": grid_text(MARGIN, ymain - fy, BLOCK_W + GAP, BLOCK_H + GAP)}
        b.ref[fid] = b.box(fid, "frame", b.rect[fid], sp.frame["name"],
                           _box_cells(FILL["frame"], b.look.outline(), 1, b.look.w(), halign="0", valign="0", size="10 pt", margin=0.1), "frame",
                           grid)
    par = {c.id: c.parent for c in sp.containers}

    def depth(c):
        n, p = 0, c.parent
        while p:
            n, p = n + 1, par[p]
        return n
    lk = b.look
    for c in sorted(sp.containers, key=depth):       # parents before children (z-order), at every level
        fill = lk.container_fill(c, depth(c))
        custom = {"BkFill": fill} if fill != FILL["frame"] else {}
        if c.cls:
            custom["BkClass"] = c.cls
        if sp.layout == "lanes" and c.frameless:
            continue
        if sp.layout == "lanes":
            b.ref[c.id] = b.box(c.id, "container", b.rect[c.id], c.name,
                                _box_cells(fill, lk.outline(), 2 if c.dashed else 1, lk.w(), size=f"{_num(max(L.TITLE_PT, L.font_pt(sp)))} pt",
                                           halign="0", valign="0", margin=0.08), "frame",
                                {"BkLayout": "lanes", **custom, **({"BkLink": c.link} if c.link else {})})
            if c.link and (b.link_pages is None or c.link in b.link_pages):
                b.o.add("hyperlink", shape=b.ref[c.id], page_name=c.link)
            continue
        cx, cy, cw, ch = b.rect[c.id]
        w, h, gap = (GRAND_W, GRAND_H, GGAP) if c.parent else (BLOCK_W, BLOCK_H, GAP)
        cols, rows = b.lay.tracks.get(c.id, (None, None))
        rows = [ch - t - h / 2 for t in rows] if rows else None          # row top (from the container top) -> block centre (from its bottom)
        b.ref[c.id] = b.box(c.id, "container", b.rect[c.id], c.name,
                            _box_cells(fill, lk.outline(), 2 if c.dashed else 1, lk.w(), halign="0", valign="0", size="10 pt", margin=0.1), "frame",
                            {"BkGrid": grid_text(MARGIN, ch - TITLE - MARGIN - h / 2, *b.lay.pitch.get(c.id, (w + gap, h + gap)), cols, rows),
                             **custom, **({"BkLink": c.link} if c.link else {})})
        if c.link and (b.link_pages is None or c.link in b.link_pages):
            b.o.add("hyperlink", shape=b.ref[c.id], page_name=c.link)


def _strips(b: _B, sp: BlockSpec) -> None:
    """layout: lanes: a container's own strip of a lane (the lane's fill) and its label, drawn over the containers, under the blocks."""
    fills = {ln.id: ln.fill for ln in sp.lanes}
    for sid, cid, lane, label in b.lay.strips:
        x, y, w, h = b.rect[sid]
        if fills.get(lane):
            b.box(sid, "lane", (x, y, w, h), "", _box_cells(fills[lane], b.look.outline(), 1, b.look.w()), extra={"BkLane": lane, "BkOwner": cid})
        if label:
            tw = min(w - 0.1, L.up(textw.text_w(label, 9) + 0.15))
            b.box(sid + ".label", "note", (x + 0.05, y + h - 0.28, tw, 0.24), label, _box_cells(halign="0", size="9 pt", margin=0.02))


def _boundaries(b: _B, sp: BlockSpec) -> None:
    """A boundary: one dashed vertical line (pattern 2, the outline colour, a thin edge's weight) and its two names beside it under
    the top of every lane it crosses."""
    for x in sp.boundaries:
        lx, y, _, h = b.rect[x.id]
        r = b.box(x.id, "boundary", (round(lx - 0.01, 4), y, 0.02, h), "", _box_cells(None, b.look.outline(), 2, b.look.thin),
                  extra={"BkIn": x.host, "BkLeft": x.left, "BkRight": x.right}, layer="data")
        b.o.add("geometry", shape=r, rows=[["M", "Width*0.5", "Height*0"], ["L", "Width*0.5", "Height*1"]])
        for n, (side, rect, txt) in enumerate(boundary_texts(b, x)):
            b.box(f"{x.id}.{side}" + (f".{n // 2}" if n > 1 else ""), "note", rect, txt,
                  _box_cells(halign="2" if side == "left" else "0", size=f"{_num(X.B_TEXT_PT)} pt", margin=0.02))


def boundary_texts(b: _B, x) -> list:
    return X.boundary_texts(x, b.rect[x.id][0], [round(v + b.dy, 4) for v in b.lay.bounds[x.id]])


PORT_MASTER = {"in": "PortIn", "out": "PortOut", "inout": "PortInOut"}
PEER_RGB = "#595959"


def _ports(b: _B, sp: BlockSpec) -> None:
    """A port: the stencil's port master (its outline turned to the side it stands on, so the symbol itself is never rotated), a
    connection point `s` for its stub, its name and peer as two texts beyond it. On the layer of its kind, like its wire."""
    lk = b.look
    for p in sp.ports:
        g = b.ports[p.id]
        rgb = lk.ctl_rgb if p.flow == "control" else DATA_RGB
        x, y, w, h = g.sym
        data = {"Port": "", "BkKind": "port", "BkId": p.id, "BkDiagram": sp.kind, "BkDir": p.dir, "BkPeer": p.peer,
                "BkAt": p.at, "BkSide": port_side(p), "BkTo": p.to or "", "BkName": enc_text(p.name), "BkFlow": p.flow, **b.sc}
        r = b.port_ref[p.id] = b.o.add("drop", master=f"{b.stencil}!{PORT_MASTER[p.dir]}", page=b.page, x=round(x + w / 2, 4), y=round(y + h / 2, 4),
                                       w=w, h=h, data=data,
                                       cells={"HideText": "1", "LineColor": _rgb(rgb), "LineWeight": f"{_num(lk.thin)} pt", "LinePattern": "1"})
        b.o.add("geometry", shape=r, rows=g.rows())
        fx, fy, dx, dy = g.cp()
        b.o.add("cp_add", shape=r, name="s", fx=fx, fy=fy, dx=dx, dy=dy)
        b.o.add("layer_assign", shape=r, layer=p.flow)
        size = f"{_num(X.name_pt(sp))} pt"
        b.box(p.id + ".name", "note", g.name, p.name, _box_cells(halign=str(g.halign), size=size, color=rgb, margin=0.0), layer=p.flow)
        if g.peer:
            b.box(p.id + ".peer", "note", g.peer, p.peer,
                  _box_cells(halign=str(g.halign), size=f"{_num(X.label_pt(sp))} pt", color=PEER_RGB, margin=0.0), layer=p.flow)


def _domains(b: _B, sp: BlockSpec) -> None:
    if len(sp.domains) < 2:
        return
    doms = theme()["domains"]
    keys = [d for d in doms if d["key"] != "none"]
    for i, d in enumerate(sp.domains):
        th = keys[i % len(keys)]
        rs = [b.rect[x] for x in d["blocks"]]
        par = {c.id: c.parent for c in sp.containers}
        own = {blk.id: blk.parent for blk in sp.blocks}
        for x in d["blocks"]:           # the tint encloses each member's containers (all levels below the band)
            c = own.get(x)
            while c:
                rs.append(b.rect[c])
                c = par[c]
        x0, y0 = min(r[0] for r in rs) - 0.15, min(r[1] for r in rs) - 0.15
        x1, y1 = max(r[0] + r[2] for r in rs) + 0.15, max(r[1] + r[3] for r in rs) + 0.3     # headroom for the domain name
        cells = _box_cells(None, None, halign="0", valign="0", size="8 pt")
        cells.update({"FillPattern": "1", "FillForegnd": th["fill"], "FillForegndTrans": "60%", "LinePattern": "2", "LineWeight": "0.5 pt",
                      "LineColor": th["rgb"], "Char.Color": th["rgb"]})
        b.box(f"domain.{d['id']}", "note", (x0, y0, x1 - x0, y1 - y0), str(d.get("name") or d["id"]), cells)


def _outside(b: _B, ob) -> None:
    b.ref[ob.id] = b.box(ob.id, "outside", b.rect[ob.id], L.outside_text(b.sp, ob) if b.sp.show_id else ob.name,
                         _box_cells(FILL[ob.role], b.look.outline(), 1, b.look.w(), b.look.font), ob.role,
                         {"BkName": enc_text(ob.name)})


def block_look(role: str, shared: bool, gated) -> tuple:
    """(line pattern, line weight pt, outline colour) of a block: R1 / R6 (shared = thin dashed, gated = dashed)."""
    pattern, weight = (2, 0.5 if shared and not gated else 1.0) if (shared or gated) else (1, 0.75)
    return pattern, weight, SAFETY_OUTLINE if role == "safety" else OUTLINE


def gate_rect(sp: BlockSpec, blk, rect) -> tuple:
    """Where a gated block's condition tag sits: inside the top-right corner (grid layouts, fixed block size); on top of the block's
    top edge, right-aligned, where the block is as wide as its text (flow / lanes) and has no room to spare."""
    x, y, w, h = rect
    if sp.layout in ("flow", "lanes"):
        tag = blk.gated if blk.gated.startswith("[") else f"[{blk.gated}]"
        tw = max(0.6, L.up(textw.text_w(tag, 7) + 0.1))
        return (x + w - tw, y + h + 0.02, tw, 0.2)
    return (x + w - 1.0, y + h - 0.22, 0.95, 0.2)


def gate_tag(b: _B, blk) -> None:
    tag = blk.gated if blk.gated.startswith("[") else f"[{blk.gated}]"
    b.box(blk.id + ".gate", "note", gate_rect(b.sp, blk, b.rect[blk.id]), tag,
          _box_cells(halign="2", valign="0", size="7 pt", margin=0.02))


def _block(b: _B, blk) -> None:
    lk = b.look
    pattern, weight, line = block_look(blk.role, blk.shared, blk.gated)
    text = L.block_text(b.sp, blk)
    fill = lk.classes[blk.cls]["fill"] if blk.cls else FILL[blk.role]
    extra = {"BkShared": 1 if blk.shared else 0, "BkGated": blk.gated, "BkLink": blk.link, "BkName": enc_text(blk.name),
             "BkNote": enc_text(blk.note), "BkCell": "{},{}".format(*(b.lay.cells if b.lay else {}).get(blk.id, blk.cell))}
    if blk.cls:
        extra.update({"BkClass": blk.cls, "BkFill": fill})
    if blk.lane is not None:
        extra["BkLane"] = blk.lane
    if not b.sp.show_id:
        extra["BkShowId"] = 0
    r = b.ref[blk.id] = b.box(blk.id, "block", b.rect[blk.id], text,
                              _box_cells(fill, lk.line or line, pattern, lk.w(weight), lk.font), blk.role, extra)
    if blk.gated:
        gate_tag(b, blk)
    if blk.link and (b.link_pages is None or blk.link in b.link_pages):
        b.o.add("hyperlink", shape=r, page_name=blk.link)


def text_rects(sp: BlockSpec, rect: dict, strips=()) -> list:
    """Where the page's own texts lie outside the blocks (x, y, w, h): container / frame titles, strip labels, a gated block's
    condition tag. A route is better not drawn through one; an edge label is never put on one."""
    texts = []
    for c in sp.containers:
        if c.frameless:
            continue
        x, y, w, h = rect[c.id]
        texts.append((x, y + h - L.TITLE_H, min(w, textw.text_w(c.name, max(L.TITLE_PT, L.font_pt(sp))) + 0.2), L.TITLE_H))
    for sid, _, _, label in strips:
        if label:
            x, y, w, h = rect[sid]
            texts.append((x, y + h - 0.3, min(w, textw.text_w(label, 9) + 0.2), 0.3))
    for blk in sp.blocks:
        if blk.gated:
            texts.append(gate_rect(sp, blk, rect[blk.id]))
    if sp.frame:
        x, y, w, h = rect[sp.frame["id"]]
        texts.append((x, y + h - TITLE, min(w, textw.text_w(sp.frame["name"], 10) + 0.2), TITLE))
    return texts


def _routes(b: _B, sp: BlockSpec) -> dict:
    """`routes: fixed`: {edge index: page points}. Between two boxes (blocks, outside boxes): a maze route through no box. Between an
    outside box and the frame's own edge: one piece at the box's height (a Z when the frame does not reach it)."""
    if not (b.routed and fixed_routes(sp)):
        return {}
    blocks = {x.id: b.rect[x.id] for x in list(sp.blocks) + list(sp.outside)}
    texts = b.texts = text_rects(sp, b.rect, b.lay.strips) + [r for x in sp.boundaries for _, r, _ in boundary_texts(b, x)]
    fid = sp.frame["id"] if sp.frame else None
    edges = [(i, e.src, e.dst, e.flow == "data") for i, e in enumerate(sp.edges) if e.src in blocks and e.dst in blocks and e.src != e.dst]
    page = (b.lay.page[0] + b.dx, b.lay.page[1] + b.dy)
    # ports: each is an obstacle; its stub is drawn already (a pin on its block); a `to` port's wire runs from its plug on the edge
    more = {"solid": [g.solid for g in b.ports.values()], "walls": [(b.rect[x.id][0], b.rect[x.id][1], b.rect[x.id][1] + b.rect[x.id][3]) for x in sp.boundaries],
            "held": {}, "loose": set()} if (sp.ports or sp.boundaries) else {}
    port_pins, port_lines, plugs = [], [], {}
    for n, p in enumerate(sp.ports):
        g = b.ports[p.id]
        port_lines.append((g.start, g.tip))
        if p.to is None:
            b.port_wire[p.id] = [g.tip, g.start] if p.dir == "out" else [g.start, g.tip]
            if p.at in blocks:
                port_pins.append((p.at, g.side, g.tip[1] if g.side in "WE" else g.tip[0], g.tip[1] if g.side in "WE" else g.tip[0]))
            continue
        key, plug = len(sp.edges) + n, f"port:{p.id}"
        blocks[plug] = g.plug
        more["loose"].add(plug)
        plugs[key] = p
        edges.append((key, p.to, plug, p.flow == "data") if p.dir == "out" else (key, plug, p.to, p.flow == "data"))
        more["held"][(key, plug)] = ({"W": "E", "E": "W", "N": "S", "S": "N"}[g.side], g.tip[0], g.tip[1])
    framed = {}
    for i, e in enumerate(sp.edges):                  # an edge that ends on the frame itself
        if fid and (e.src == fid) != (e.dst == fid):
            other = e.dst if e.src == fid else e.src
            if other in blocks and any(o.id == other for o in sp.outside):
                framed[i] = F.frame_route(b.rect[fid], b.rect[other], to_frame=e.dst == fid)
    b.engine = route_engine(sp, b.router)
    b.route_ctx = {"page": page, "blocks": dict(blocks), "texts": texts, "solid": more.get("solid", []), "walls": more.get("walls", []),
                   "loose": more.get("loose", ())}
    if b.engine == "ports":
        # the frame's own edges are drawn already: their end on the outside box is a port like any other, their track is taken
        pins, lines = [], []
        for i, pts in framed.items():
            e = sp.edges[i]
            at, away = (pts[-1], pts[0]) if e.src == fid else (pts[0], pts[-1])
            box = b.rect[e.dst if e.src == fid else e.src]
            pins.append((e.dst if e.src == fid else e.src, "E" if abs(at[0] - box[0] - box[2]) < 1e-6 else "W", at[1], away[1]))
            lines += list(zip(pts, pts[1:]))
        out = P.route_ports(page, blocks, edges, texts, pins + port_pins, lines + port_lines, **more)
    else:
        out = R.route_all(page, blocks, edges, texts, lines=port_lines, **more) if more else R.route_all(page, blocks, edges, texts)
    for key, p in plugs.items():                      # the whole wire of a `to` port: symbol .. edge .. block
        g, pts = b.ports[p.id], out.pop(key, None)
        if pts and (pts[-1] if p.dir == "out" else pts[0]) == g.tip:
            b.port_wire[p.id] = _clean((pts + [g.start]) if p.dir == "out" else ([g.start] + pts))
    out.update(framed)
    return out


def _again(b: _B, keep_off: list, taken: list, within=None, texts=()) -> "R.Router":
    """The router a wire is searched again in: the page as its first route saw it, plus `keep_off` (label text blocks, never
    entered), the wires `taken`, `within` (the container it stays in) and `texts` (text boxes it must not run through)."""
    ctx = b.route_ctx
    r = R.Router(ctx["page"], ctx["blocks"], ctx["texts"], list(ctx["solid"]) + list(keep_off), ctx["walls"], ctx["loose"])
    R.take(r, taken)
    if within is not None:
        R.fence(r, within)
    R.harden(r, texts)
    return r


def _budget(first: list) -> float:
    """How long a wire may be when it is searched again: judge's limit on the route the router first gave it."""
    n = J.route_len(first)
    return min(n * J.LONGER, n + J.MORE_IN)


def _end_port(at, nxt) -> tuple:
    """(perimeter cell x, y, index into DIRS of the way the wire leaves the box) of a route's end `at`, its next point `nxt`."""
    d = ((1 if nxt[0] > at[0] else -1), 0) if abs(nxt[1] - at[1]) < 1e-9 else (0, (1 if nxt[1] > at[1] else -1))
    return (R._c(at[0]), R._c(at[1]), R.DIRS.index(d))


def _reroute_edge(b: _B, sp: BlockSpec, i: int, pts: list, keep_off: list, taken: list, within=None, texts=(), budget: float = 0.0):
    """Edge i searched again round `keep_off` (the other edges' labels): every other way it could go, the one that changes
    least first. Between the two points its route has now, left and entered the same way; else an end takes another spot on
    its own side of its box; last, any side. Nothing when it is no edge between two boxes or there is no such way. The
    caller judges each (judge.worse: an end that moved keeps 0.1 in from every other wire end, with both routers)."""
    ctx, e = b.route_ctx, sp.edges[i]
    if not ctx or e.src not in ctx["blocks"] or e.dst not in ctx["blocks"] or len(pts) < 2:
        return
    pa, pz = _end_port(pts[0], pts[1]), _end_port(pts[-1], pts[-2])
    seen = {tuple(tuple(q) for q in pts)}
    for a_port, z_port, a_side, z_side in ((pa, pz, None, None), (None, pz, pa[2], None), (pa, None, None, pz[2]), (None, None, pa[2], pz[2]),
                                           (None, pz, None, None), (pa, None, None, None), (None, None, None, None)):
        for room in (0.0, budget):                    # the router's own choice; where that is too long, the best way within the length
            out = _again(b, keep_off, taken, within, texts).route(e.src, e.dst, e.flow == "data", a_port, z_port, a_side, z_side, max_len=room)
            out = tuple(tuple(q) for q in out)
            if out and out not in seen:
                seen.add(out)
                yield list(out)
            if not budget or not out or J.route_len(out) <= budget + 1e-6:
                break


def _reroute_port(b: _B, sp: BlockSpec, p, pts: list, keep_off: list, taken: list, within=None, texts=(), budget: float = 0.0):
    """The wire of `to` port p searched again from its point on the edge of `at` to its block, round `keep_off` (the edge
    labels) and at a distance from the wires `taken`: every other way, the one that changes least first (its end on the block
    where it is; else another spot on that side; last, any side). An end that moves is searched 0.1 in from every other wire
    end; an edge's end is not (it takes the router's spot and judge.worse refuses it when it stands closer): steering it too
    finds a way on one more page built with 0.10, whose stored routes are to stay as they are.
    The caller judges each (judge.worse)."""
    ctx, g = b.route_ctx, b.ports[p.id]
    if not ctx or len(pts) < 3:
        return
    plug = f"port:{p.id}"
    port = (R._c(g.tip[0]), R._c(g.tip[1]), "ENWS".index({"W": "E", "E": "W", "N": "S", "S": "N"}[g.side]))
    data = p.flow == "data"
    mine = _end_port(pts[0], pts[1]) if p.dir == "out" else _end_port(pts[-1], pts[-2])        # its end on the block
    avoid = [(R._c(q[0]), R._c(q[1])) for seg in taken for q in seg]
    stub = abs(g.start[0] - g.tip[0]) + abs(g.start[1] - g.tip[1])
    seen = {tuple(tuple(q) for q in pts)}
    for fixed, side in ((mine, None), (None, mine[2]), (None, None)):
        for room in (0.0, max(budget - stub, 0.01)):  # the router's own choice; where that is too long, the best way within the length
            r = _again(b, keep_off, taken, within, texts)
            out = r.route(p.to, plug, data, fixed, port, side, None, avoid, room) if p.dir == "out" else r.route(plug, p.to, data, port, fixed, None, side, avoid, room)
            if not out or (out[-1] if p.dir == "out" else out[0]) != g.tip:
                break
            long = J.route_len(out) + stub > budget + 1e-6
            out = tuple(_clean((list(out) + [g.start]) if p.dir == "out" else ([g.start] + list(out))))
            if out not in seen:
                seen.add(out)
                yield list(out)
            if not budget or not long:
                break


def _labels_under(items: list, at: list, wires: list) -> int:
    """How many labels [(route, w, h)] placed at `at` have their text crossed by a wire that is not a piece of their own route."""
    n = 0
    for (pts, w, h), c in zip(items, at):
        own = set(zip([tuple(q) for q in pts], [tuple(q) for q in pts[1:]]))
        r = (c[0] - w / 2, c[1] - h / 2, w, h)
        n += any(R._seg_hits(p, q, r) for p, q in wires if (tuple(p), tuple(q)) not in own)
    return n


def _clean(pts: list) -> list:
    """The points of an orthogonal route without the ones that lie on a straight piece."""
    out = [tuple(pts[0])]
    for q in pts[1:]:
        q = tuple(q)
        if q == out[-1]:
            continue
        if len(out) > 1 and ((out[-2][0] == out[-1][0] == q[0]) or (out[-2][1] == out[-1][1] == q[1])):
            out[-1] = q
        else:
            out.append(q)
    return out


def _edges(b: _B, sp: BlockSpec) -> None:
    o, lk = b.o, b.look
    dom = {x: str(d["id"]) for d in sp.domains for x in d["blocks"]} if len(sp.domains) > 1 else {}
    routes = _routes(b, sp)
    fcp = {} if routes and sp.layout == "flow" else _frame_cps(b, sp)      # flow: each frame edge has its own point, on its route
    obstacles = [b.rect[x.id] for x in list(sp.blocks) + list(sp.outside)] + list(b.texts)     # what a label never lies on
    # a label is judged by its bare text; its stored text block is 0.05 in wider on each side: a port and a boundary line are
    # kept off the whole block (0.05 in more for the line, which a centred label of a hop across it would otherwise straddle)
    obstacles += [(r[0] - 0.05, r[1], r[2] + 0.1, r[3]) for g in b.ports.values() for r in (g.sym, g.name, g.peer) if r]
    obstacles += [(b.rect[x.id][0] - 0.1, b.rect[x.id][1], 0.2, b.rect[x.id][3]) for x in sp.boundaries]
    jump = connector_jump_cells(jump_mode(sp, b.routed), sp.jump_cells) if jump_mode(sp, b.routed) else {}
    lsize = {i: (textw.text_w(e.label, lk.label_pt) + J.LABEL_PAD, lk.label_pt * J.LINE_H / 72 * (e.label.count("\n") + 1))
             for i, e in enumerate(sp.edges) if routes.get(i)}
    keys = list(lsize)
    first = {**{i: [tuple(q) for q in pts] for i, pts in routes.items()},                      # every wire as the router drew it
             **{f"port:{k}": [tuple(q) for q in pts] for k, pts in b.port_wire.items()}}
    seen: dict = {}

    def static() -> J.Static:
        """What no re-route moves, as judge measures it (made once, when a wire first asks to give way)."""
        if "static" not in seen:
            rest = _B(sp, b.page, b.stencil, "", (b.dx, b.dy), b.link_pages)                   # the texts drawn after the edges
            rest.lay, rest.sc = b.lay, b.sc
            for e in sp.edges:
                _cdc(rest, dom, e)
            if b.tail:
                b.tail(rest)
            holders = {k: b.rect[k] for k in [c.id for c in sp.containers] + ([sp.frame["id"]] if sp.frame else []) if k in b.ref}
            seen["static"] = J.Static((b.lay.page[0] + b.dx, b.lay.page[1] + b.dy), {x.id: b.rect[x.id] for x in list(sp.blocks) + list(sp.outside)},
                                      holders, J.texts_of(b.o.ops) + J.texts_of(rest.o.ops),
                                      {f"port:{p.id}": p.at for p in sp.ports if p.to is not None and p.at in holders})
        return seen["static"]

    def pic(routes, pw, at) -> J.Picture:
        return J.Picture(static(), {**{i: [tuple(q) for q in pts] for i, pts in routes.items()}, **{f"port:{k}": [tuple(q) for q in pts] for k, pts in pw.items()}},
                         {i: (sp.edges[i].label, lk.label_pt, tuple(at[n])) for n, i in enumerate(keys)})

    def origin(now: J.Picture) -> J.Picture:
        """The picture before any wire gave way: the router's routes, the labels as first placed (`now`'s until then)."""
        return seen.get("origin") or J.Picture(static(), first, now.labels)

    def kept(key, now: J.Picture) -> tuple:
        """(the container wire `key` stays in, the text boxes it must not run through, how long it may be) when it is
        searched again."""
        o = origin(now)
        k = J.home(o, key)
        pieces = list(zip(first[key], first[key][1:]))
        return (k if k is not None and J.kept_in(o, key, k) else None,
                [bx for _, bx in static().texts if not any(J.seg_in(p, q, bx, 0.005) for p, q in pieces)], _budget(first[key]))

    def settle(routes, pw: dict) -> tuple:
        """(label centres in the order of `keys`, the ports' wires) for these routes."""
        items = [([tuple(q) for q in routes[i]], *lsize[i]) for i in keys]
        edge_wires = [seg for pts in routes.values() for seg in zip([tuple(q) for q in pts], [tuple(q) for q in pts[1:]])]
        if not (sp.ports or sp.boundaries):
            # a page without ports: the placement of 0.10 stands wherever it leaves no label under another edge's wire; where it
            # does, the labels are placed again with every other wire counted like a block, and that is taken when it is better
            at = R.place_labels([(routes[i], *lsize[i]) for i in keys], obstacles, [seg for pts in routes.values() for seg in zip(pts, pts[1:])])
            if _labels_under(items, at, edge_wires):
                again = R.place_labels(items, obstacles, edge_wires, strict=True)
                if better(score(routes, pw, again), score(routes, pw, at)):
                    at = again
            return at, pw
        # Ports / boundaries: every other wire counts like a block (never on a partner's wire to keep off a port's). A label
        # stands where it would without the `to` ports' wires (they are the ones that can move); a `to` wire that then runs
        # through a label's text block is searched again, round every label, and a way is taken when the picture is not worse
        # for it (judge.worse); if that leaves a label under a wire after all, the labels are placed once more against every
        # wire as it is.
        to_ports = [p for p in sp.ports if p.to is not None and p.id in pw]

        def segs(pw, skip=None, only_fixed=False):
            return [seg for pid, pts in pw.items() if pid != skip and not (only_fixed and any(p.id == pid for p in to_ports))
                    for seg in zip(pts, pts[1:])]

        def under(pts, rects) -> bool:
            return any(R._seg_hits(p, q, r) for p, q in zip(pts, pts[1:]) for r in rects)
        at = R.place_labels(items, obstacles, edge_wires, close=segs(pw, only_fixed=True), strict=True)
        rects = [(at[n][0] - (w + 0.1) / 2, at[n][1] - h / 2, w + 0.1, h) for n, (_, w, h) in enumerate(items)]      # the whole text blocks
        given = pw
        for p in to_ports:
            if not (GIVE_WAY and under(pw[p.id], rects)):
                continue
            old = pic(routes, pw, at)
            for again in _reroute_port(b, sp, p, pw[p.id], rects, edge_wires + segs(pw, skip=p.id), *kept(f"port:{p.id}", old)):
                if not under(again, rects) and not J.worse(pic(routes, {**pw, p.id: again}, at), old, origin(old)):
                    pw = {**pw, p.id: again}
                    break
        if any(under(pw[p.id], rects) for p in to_ports):
            at = R.place_labels(items, obstacles, edge_wires, close=segs(pw), strict=True)
        if pw is not given:
            # a pin's wire gave way: only when the page is no worse for it than with every wire where it was and the labels
            # placed against them (the page without this step)
            stay = pic(routes, given, R.place_labels(items, obstacles, edge_wires, close=segs(given), strict=True))
            if J.worse(pic(routes, pw, at), stay, origin(stay)):
                return [stay.labels[i][2] for i in keys], given
        return at, pw

    def crossed(routes, at) -> list:
        """[(label's edge, the edge whose wire runs through that label's text)]."""
        out = []
        for n, i in enumerate(keys):
            w, h = lsize[i]
            r = (at[n][0] - w / 2, at[n][1] - h / 2, w, h)
            out += [(i, j) for j, pts in routes.items() if j != i and any(R._seg_hits(p, q, r) for p, q in zip(pts, pts[1:]))]
        return out

    def score(routes, pw, at) -> tuple:
        """(labels on a block, pairs of labels that overlap, pairs that overlap or touch, labels under a wire): what `check`
        reports as an error, a warning, (nearly) a warning, a warning. Judged on the labels' whole text blocks (judge.measure)."""
        m = J.measure(pic(routes, pw, at), wires=False)
        return len(m["on_block"]), len(m["overlap"]), len(m["touch"]), len(m["under"])

    def better(new: tuple, old: tuple) -> bool:
        """Fewer labels under a wire, and not one more on a block or on another label: never a warning traded for an error."""
        return new[0] <= old[0] and new[1] <= old[1] and new[2] <= old[2] and new[3] < old[3]
    at, pw = settle(routes, dict(b.port_wire))
    for _ in range(3 if GIVE_WAY else 0):
        # An edge whose wire still runs through another edge's label (no spot beside that label's own wire is clear) gives way:
        # it is searched again round every label but its own, and the labels are placed anew. A way is taken only when fewer
        # labels lie under a wire for it and the picture is worse in nothing judge.worse measures: labels (on a block, on each
        # other, off the page, out of their container), what `check` reports (D011, D004), and the wire itself (it stays in its
        # container, at most 1.5 times and 1.5 in longer than the router's route, no jog, no end closer than 0.1 in to
        # another, no more wire crossings on the page). The way that changes least is tried first, so an end leaves its spot,
        # and then its side, only when nothing less removes the finding.
        bad = crossed(routes, at)
        if not bad:
            break
        old = pic(routes, pw, at)
        seen.setdefault("origin", J.Picture(static(), first, old.labels))

        def ways(base: dict, j: int):
            """Every other route of edge j on the page `base` that is, as a wire, no worse than the one it has."""
            rects = [(at[n][0] - (lsize[i][0] + 0.1) / 2, at[n][1] - lsize[i][1] / 2, lsize[i][0] + 0.1, lsize[i][1]) for n, i in enumerate(keys) if i != j]
            others = [seg for k, pts in base.items() if k != j for seg in zip(pts, pts[1:])] + [seg for pts in pw.values() for seg in zip(pts, pts[1:])]
            was = pic(base, pw, at)
            for again in _reroute_edge(b, sp, j, base[j], rects, others, *kept(j, old)):
                if not J.worse(pic({**base, j: again}, pw, at), was, seen["origin"], labels=False):
                    yield again

        def tries():
            offenders = list(dict.fromkeys(j for _, j in bad))
            if len(offenders) > 1:                    # all of them, each its first way; then one alone, each of its ways
                trial = dict(routes)
                for j in offenders:
                    trial[j] = next(ways(trial, j), trial[j])
                yield trial
            for j in offenders:
                for again in ways(routes, j):
                    yield {**routes, j: again}
        done = False
        for cand in tries():
            if cand == routes:
                continue
            at2, pw2 = settle(cand, pw)
            new = pic(cand, pw2, at2)
            if J.fewer_under(new, old) and not J.worse(new, old, seen["origin"]):
                routes.clear()
                routes.update(cand)
                at, pw, done = at2, pw2, True
                break
        if not done:
            break
    b.port_wire = pw
    spots = dict(zip(keys, at))
    for i, e in enumerate(sp.edges):
        ctl = e.flow == "control"
        rgb = e.color or (lk.ctl_rgb if ctl else DATA_RGB)
        data = {"BkEdge": 1, "BkLabel": e.label, "BkFlow": e.flow, "BkBus": 1 if e.bus else 0, **b.sc}
        cells = {"Char.Size": f"{_num(lk.label_pt)} pt", "Char.Color": _rgb(rgb), **NO_TEXT_BKGND}     # no label box (0.6.11: no text background)
        from_cp, to_cp, pts = fcp.get((id(e), "src")), fcp.get((id(e), "dst")), routes.get(i)
        if pts:               # each end glued to its own connection point, on the route's end; the route is the connector's geometry
            for end, bid, p, q in (("o", e.src, pts[0], pts[1]), ("i", e.dst, pts[-1], pts[-2])):
                x, y, w, h = b.rect[bid]
                d = ((1 if q[0] > p[0] else -1), 0) if abs(q[1] - p[1]) < 1e-9 else (0, (1 if q[1] > p[1] else -1))
                o.add("cp_add", shape=b.ref[bid], name=f"{end}{i}", fx=round((p[0] - x) / w, 6), fy=round((p[1] - y) / h, 6), dx=d[0], dy=d[1])
            from_cp, to_cp = f"o{i}", f"i{i}"
            cells["ConFixedCode"] = "2"
            cells.update(jump)
        c = o.add("connect", from_shape=b.ref[e.src], from_cp=from_cp, to_shape=b.ref[e.dst], to_cp=to_cp, data=data,
                  line_weight_pt=e.weight or (lk.bus if e.bus else lk.thin), line_pattern=lk.ctl_pat if ctl else 1, line_color=rgb, end_arrow=lk.arrow,
                  cells=cells)
        o.add("set_text", shape=c, text=e.label)
        o.add("layer_assign", shape=c, layer=e.layer)
        if pts:
            o.add("route", shape=c, points=[list(p) for p in pts], label_at=list(spots[i]), label_w=round(lsize[i][0] + 0.1, 4))
        if pts and b.engine == "ports":
            _boundary_cps(b, sp, i, pts)
        _cdc(b, dom, e)
    for n, p in enumerate(sp.ports):
        _port_wire(b, sp, n, p, jump)


def _cdc(b: _B, dom: dict, e) -> None:
    """The CDC marker of an edge between two clock domains."""
    if dom.get(e.src) and dom.get(e.dst) and dom[e.src] != dom[e.dst]:
        b.box(f"cdc.{e.src}.{e.dst}", "note", _cdc_rect(b.rect[e.src], b.rect[e.dst]), "CDC",
              {**_box_cells("#ffffff", "#c00000", 1, 0.75, "7 pt", color="#c00000", margin=0.01)}, layer=e.layer)


def _port_wire(b: _B, sp: BlockSpec, n: int, p, jump: dict) -> None:
    """A port's wire: one connector between the symbol's point `s` and a connection point of its own on `at` (`to`: on that block,
    the crossing of `at`'s edge is a connection point too). in / inout: symbol -> box; out: box -> symbol. inout has no arrow head.
    It carries BkPort (its port's id): its name is the port's, so it has no text of its own."""
    o, lk, g = b.o, b.look, b.ports[p.id]
    ctl = p.flow == "control"
    rgb = lk.ctl_rgb if ctl else DATA_RGB
    box = p.to or p.at
    pts = b.port_wire.get(p.id)
    x, y, w, h = b.rect[box]
    if pts:
        end, near = (pts[0], pts[1]) if p.dir == "out" else (pts[-1], pts[-2])
    else:                       # no stored route (Visio routes it): the point on the edge of `at`, or the middle of the block's side
        end = g.tip if p.to is None else {"W": (x, y + h / 2), "E": (x + w, y + h / 2), "N": (x + w / 2, y + h), "S": (x + w / 2, y)}[g.side]
        near = (end[0] + X.OUT[g.side][0], end[1] + X.OUT[g.side][1])
    d = ((1 if near[0] > end[0] else -1), 0) if abs(near[1] - end[1]) < 1e-9 else (0, (1 if near[1] > end[1] else -1))
    o.add("cp_add", shape=b.ref[box], name=f"p{n}", fx=round((end[0] - x) / w, 6), fy=round((end[1] - y) / h, 6), dx=d[0], dy=d[1])
    if p.to is not None:        # the edge of `at` it crosses
        ax, ay, aw, ah = b.rect[p.at]
        o.add("cp_add", shape=b.ref[p.at], name=f"p{n}", fx=round((g.tip[0] - ax) / aw, 6), fy=round((g.tip[1] - ay) / ah, 6),
              dx=X.OUT[g.side][0], dy=X.OUT[g.side][1])
    data = {"BkEdge": 1, "BkLabel": p.name.split("\n")[0], "BkFlow": p.flow, "BkBus": 1 if p.bus else 0, "BkPort": p.id, **b.sc}
    cells = {**NO_TEXT_BKGND, **({"ConFixedCode": "2", **jump} if pts else {})}
    ends = ((b.ref[box], f"p{n}"), (b.port_ref[p.id], "s")) if p.dir == "out" else ((b.port_ref[p.id], "s"), (b.ref[box], f"p{n}"))
    c = o.add("connect", from_shape=ends[0][0], from_cp=ends[0][1], to_shape=ends[1][0], to_cp=ends[1][1], data=data,
              line_weight_pt=lk.bus if p.bus else lk.thin, line_pattern=lk.ctl_pat if ctl else 1, line_color=rgb,
              end_arrow=lk.arrow if p.dir == "in" else 0, cells=cells)
    o.add("layer_assign", shape=c, layer=p.flow)
    if pts:
        o.add("route", shape=c, points=[list(q) for q in pts])


def _boundary_cps(b: _B, sp: BlockSpec, i: int, pts: list) -> None:
    """Where the route of edge i crosses the outline of the frame / a container, that box gets a connection point `x<i>_<n>`
    facing the way the edge runs: the crossing is a point of the drawing (a place to glue to when the edge is split there later).
    The route itself is not changed."""
    n = 0
    for bid, ref in b.ref.items():
        if bid not in b.rect or not (bid == (sp.frame or {}).get("id") or any(c.id == bid for c in sp.containers)):
            continue
        x, y, w, h = b.rect[bid]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            hits = []
            if abs(ay - by) < 1e-9 and y < ay < y + h:
                hits = [(ex, ay) for ex in (x, x + w) if min(ax, bx) < ex < max(ax, bx)]
            elif abs(ax - bx) < 1e-9 and x < ax < x + w:
                hits = [(ax, ey) for ey in (y, y + h) if min(ay, by) < ey < max(ay, by)]
            for px, py in hits:
                d = ((1 if bx > ax else -1), 0) if abs(ay - by) < 1e-9 else (0, (1 if by > ay else -1))
                b.o.add("cp_add", shape=ref, name=f"x{i}_{n}", fx=round((px - x) / w, 6), fy=round((py - y) / h, 6), dx=d[0], dy=d[1])
                n += 1


def _frame_cps(b: _B, sp: BlockSpec) -> dict:
    """R12: an edge that ends on the frame glues to its own outward-facing connection point. On the left / right side the points
    are spread evenly along the part of the side that faces their targets: above the main data row for targets above it, below for
    targets below it, inside the row for targets level with it (never straddling the row); in each part they follow the targets'
    order (top to bottom) so the edges do not cross. Top / bottom sides: spread along the width, left to right.
    -> {(id(edge), "src"|"dst"): cp name}"""
    if not sp.frame:
        return {}
    fid = sp.frame["id"]
    fx, fy, fw, fh = b.rect[fid]
    rows = [blk.cell[0] for blk in sp.blocks]
    main = 1 if 1 in rows else (min(rows) if rows else None)
    mr = [b.rect[blk.id] for blk in sp.blocks if blk.cell[0] == main]
    my0, my1 = (min(r[1] for r in mr), max(r[1] + r[3] for r in mr)) if mr else (fy + fh / 2, fy + fh / 2)
    groups: dict = {}
    for e in sp.edges:
        if (e.src == fid) == (e.dst == fid):
            continue
        end = "src" if e.src == fid else "dst"
        ox, oy, ow, oh = b.rect[e.dst if end == "src" else e.src]
        cx, cy = ox + ow / 2, oy + oh / 2
        if cx < fx:
            side = "left"
        elif cx > fx + fw:
            side = "right"
        else:
            side = "top" if cy > fy + fh / 2 else "bottom"
        part = ("above" if cy > my1 else "below" if cy < my0 else "row") if side in ("left", "right") else "all"
        groups.setdefault((side, part), []).append((cx, cy, e, end))
    seg = {"above": (my1, fy + fh), "row": (my0, my1), "below": (fy, my0), "all": (fy, fy + fh)}
    out = {}
    for (side, part), items in groups.items():
        items.sort(key=(lambda t: -t[1]) if side in ("left", "right") else (lambda t: t[0]))
        n = len(items)
        lo, hi = seg[part]
        for i, (_, _, e, end) in enumerate(items):
            f = (i + 1) / (n + 1)
            if side in ("left", "right"):
                pt = (0.0 if side == "left" else 1.0, (hi - (hi - lo) * f - fy) / fh)
            else:
                pt = (f, 1.0 if side == "top" else 0.0)
            d = {"left": (-1, 0), "right": (1, 0), "top": (0, 1), "bottom": (0, -1)}[side]
            name = f"{side}_{part}_{i + 1}"
            b.o.add("cp_add", shape=b.ref[fid], name=name, fx=round(pt[0], 4), fy=round(pt[1], 4), dx=d[0], dy=d[1])
            out[(id(e), end)] = name
    return out


def _cdc_rect(s, d) -> tuple:
    """A 0.4 x 0.18 marker just before the sink, on the gap between the two boxes (centre-to-centre midpoint when they overlap)."""
    w, h = 0.4, 0.18
    scx, scy, dcx, dcy = s[0] + s[2] / 2, s[1] + s[3] / 2, d[0] + d[2] / 2, d[1] + d[3] / 2
    if s[0] + s[2] <= d[0]:
        cx, cy = d[0] - 0.3, dcy
    elif d[0] + d[2] <= s[0]:
        cx, cy = d[0] + d[2] + 0.3, dcy
    elif s[1] + s[3] <= d[1]:
        cx, cy = dcx, d[1] - 0.2
    elif d[1] + d[3] <= s[1]:
        cx, cy = dcx, d[1] + d[3] + 0.2
    else:
        cx, cy = (scx + dcx) / 2, (scy + dcy) / 2
    return (cx - w / 2, cy - h / 2, w, h)


def _legend(b: _B, lay: Layout, roles: set, styles: set, shared: bool, gated: bool, classes=()) -> None:
    """R7: only the roles (or style classes) / line styles used on this page (fills left column, line styles + outlines right column)."""
    lk = b.look
    x, y, w, h = lay.legend_rect
    x, y = x + b.dx, y + b.dy
    b.box("legend", "legend", (x, y, w, h), "Legend", _box_cells("#ffffff", lk.outline(), 1, 0.5, "8 pt", "0", "0", margin=0.06))
    pitch, top = 0.17, y + h - 0.3
    fills = [(f"class.{k}", lk.classes[k]["fill"], str(lk.classes[k].get("label") or k), lk.outline()) for k in lk.classes if k in classes]
    fills += [(role, FILL[role], ROLE_LABEL[role], lk.outline(role)) for role in FILL if role in roles]
    for i, (key, fill, label, line) in enumerate(fills):
        ry = top - i * pitch
        b.box(f"legend.{key}.swatch", "legend", (x + 0.1, ry - 0.06, 0.25, 0.12), "", _box_cells(fill, line))
        b.box(f"legend.{key}", "legend", (x + 0.4, ry - 0.08, 0.9, 0.16), label,
              _box_cells(halign="0", size="7 pt", margin=0.0))
    rows = []         # (key, label, pattern, weight, colour, layer): the visible-layer rows first, so a hidden control layer leaves no gap
    for flow, bus in sorted(styles, key=lambda s: (s[0] != "data", s[1])):
        key = f"line.{flow}" + (".bus" if bus else "")
        rows.append((key, f"{flow} {'bus' if bus else 'signal'}", lk.ctl_pat if flow == "control" else 1,
                     lk.bus if bus else lk.thin, lk.ctl_rgb if flow == "control" else DATA_RGB, "control" if flow == "control" else "data"))
    if shared:
        rows.append(("shared", "shared / generic", 2, 0.5, lk.outline(), "data"))
    if gated:
        rows.append(("gated", "gated", 2, 1.0, lk.outline(), "data"))
    rows.sort(key=lambda r: r[5] != "data")
    for i, (key, label, pat, wt, col, lyr) in enumerate(rows):
        ry = top - i * pitch
        cells = _box_cells(None, col, pat, wt)
        # ONE line, not a flat box: a box's top and bottom edges lie on each other and a dashed sample reads as solid
        smp = b.box(f"legend.{key}.sample", "legend", (x + 1.35, ry - 0.01, 0.4, 0.02), "", cells, layer=lyr)
        b.o.add("geometry", shape=smp, rows=[["M", "Width*0", "Height*0.5"], ["L", "Width*1", "Height*0.5"]])
        b.box(f"legend.{key}", "legend", (x + 1.8, ry - 0.08, 0.78, 0.16), label, _box_cells(halign="0", size="7 pt", margin=0.0), layer=lyr)
