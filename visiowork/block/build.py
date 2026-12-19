"""BlockSpec -> Ops: the FIRST version of a block diagram (the .vsdx is golden afterwards; nothing regenerates over it).

Everything is a plain rectangle dropped from the existing `Text` master (no line / fill by default; this builder sets fill, outline
and text per shape through `cells`), so the stencil needs no new master. Drawing order = back to front: bands, frame / containers
(parents first), clock-domain tints, blocks, outside boxes, legend, title, edges (+ their CDC markers). Every shape carries Bk*
Shape Data (BkKind / BkId / BkDiagram, + BkRole / BkShared / BkGated / BkLink on blocks); every connector BkEdge / BkLabel /
BkFlow / BkBus; `Scope` on all of them when a scope is given.

Palette (R1), line weights (R4), layers (R16), sizes (R10, in layout.py) are fixed here / there.
"""
from __future__ import annotations

from visiowork import textw
from visiowork.ops import NO_TEXT_BKGND, Ops
from visiowork.schem.build import theme

from . import elk as K
from . import flow as F
from . import lanes as L
from . import ports as P
from . import route as R
from .layout import BAND_LABEL_H, BLOCK_H, BLOCK_W, GAP, GGAP, GRAND_H, GRAND_W, MARGIN, TITLE, Layout, place
from .spec import BlockSpec, SpecError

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
    """The router that draws the stored routes: `router` (the command line) before the spec's `router`; auto = elk when Node.js
    and elkjs are there, else maze. "" when the routes are left to Visio."""
    if not fixed_routes(sp):
        return ""
    want = router or sp.router or "auto"
    if want == "auto":
        return "elk" if K.available() else "maze"
    return want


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
    `router`: auto | elk | ports | maze for the stored routes (default: the spec's `router`, else auto). The Ops' `router` attribute
    names the one that drew them ("" when Visio routes)."""
    if router and router not in ("auto", "elk", "ports", "maze"):
        raise SpecError(f"router must be auto|elk|ports|maze, got {router!r}")
    lay = place(sp)
    b = _B(sp, page, stencil, scope, offset, link_pages)
    b.lay = lay
    b.routed = routed
    b.router = router
    o = b.o
    for k, (x, y, w, h) in lay.rect.items():
        b.rect[k] = (x + b.dx, y + b.dy, w, h)
    if not scope:      # the page is this diagram's alone: fit it (PNG export crops to the page)
        o.add("set_page_size", page=page, width=round(lay.page[0] + b.dx, 4), height=round(lay.page[1] + b.dy, 4))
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
    if sp.frame or (sp.containers and not b.look.cfills and any(not c.cls for c in sp.containers)):
        roles_used.add("frame")
    styles = _edges(b, sp)
    _legend(b, lay, roles_used, styles, shared, gated, classes_used)
    if sp.title:
        W = lay.page[0]
        b.box("title", "note", (b.dx + W / 2 - 3.0, b.dy + lay.page[1] - 0.45, 6.0, 0.35), sp.title,
              _box_cells(size="14 pt"))
    o.router = b.engine
    return o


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
    texts = b.texts = text_rects(sp, b.rect, b.lay.strips)
    fid = sp.frame["id"] if sp.frame else None
    edges = [(i, e.src, e.dst, e.flow == "data") for i, e in enumerate(sp.edges) if e.src in blocks and e.dst in blocks and e.src != e.dst]
    page = (b.lay.page[0] + b.dx, b.lay.page[1] + b.dy)
    framed = {}
    for i, e in enumerate(sp.edges):                  # an edge that ends on the frame itself
        if fid and (e.src == fid) != (e.dst == fid):
            other = e.dst if e.src == fid else e.src
            if other in blocks and any(o.id == other for o in sp.outside):
                framed[i] = F.frame_route(b.rect[fid], b.rect[other], to_frame=e.dst == fid)
    b.engine = route_engine(sp, b.router)
    out = None
    if b.engine in ("elk", "ports"):
        # the frame's own edges are drawn already: their end on the outside box is a port like any other, their track is taken
        pins, lines = [], []
        for i, pts in framed.items():
            e = sp.edges[i]
            at, away = (pts[-1], pts[0]) if e.src == fid else (pts[0], pts[-1])
            box = b.rect[e.dst if e.src == fid else e.src]
            pins.append((e.dst if e.src == fid else e.src, "E" if abs(at[0] - box[0] - box[2]) < 1e-6 else "W", at[1], away[1]))
            lines += list(zip(pts, pts[1:]))
        rank = None
        if b.engine == "elk":
            try:
                rank = K.rank(blocks, edges)
            except K.ElkError as err:
                if (b.router or sp.router or "auto") != "auto":
                    raise SpecError(str(err)) from None
                b.engine = "maze"                     # auto: Node / elkjs missing or failing is not an error
        if b.engine != "maze":
            out = P.route_ports(page, blocks, edges, texts, rank, pins, lines)
    if out is None:
        out = R.route_all(page, blocks, edges, texts)
    out.update(framed)
    return out


def _edges(b: _B, sp: BlockSpec) -> set:
    o, lk = b.o, b.look
    dom = {x: str(d["id"]) for d in sp.domains for x in d["blocks"]} if len(sp.domains) > 1 else {}
    styles = set()
    routes = _routes(b, sp)
    fcp = {} if routes and sp.layout == "flow" else _frame_cps(b, sp)      # flow: each frame edge has its own point, on its route
    obstacles = [b.rect[x.id] for x in list(sp.blocks) + list(sp.outside)] + list(b.texts)     # what a label never lies on
    wires = [seg for pts in routes.values() for seg in zip(pts, pts[1:])]
    lsize = {i: (textw.text_w(e.label, lk.label_pt) + 0.06, lk.label_pt * 1.45 / 72 * (e.label.count("\n") + 1))
             for i, e in enumerate(sp.edges) if routes.get(i)}
    spots = dict(zip(lsize, R.place_labels([(routes[i], *lsize[i]) for i in lsize], obstacles, wires)))
    for i, e in enumerate(sp.edges):
        ctl = e.flow == "control"
        rgb = e.color or (lk.ctl_rgb if ctl else DATA_RGB)
        styles.add((e.flow, e.bus))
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
        c = o.add("connect", from_shape=b.ref[e.src], from_cp=from_cp, to_shape=b.ref[e.dst], to_cp=to_cp, data=data,
                  line_weight_pt=e.weight or (lk.bus if e.bus else lk.thin), line_pattern=lk.ctl_pat if ctl else 1, line_color=rgb, end_arrow=lk.arrow,
                  cells=cells)
        o.add("set_text", shape=c, text=e.label)
        o.add("layer_assign", shape=c, layer=e.layer)
        if pts:
            o.add("route", shape=c, points=[list(p) for p in pts], label_at=list(spots[i]), label_w=round(lsize[i][0] + 0.1, 4))
        if pts and b.engine in ("elk", "ports"):
            _boundary_cps(b, sp, i, pts)
        if dom.get(e.src) and dom.get(e.dst) and dom[e.src] != dom[e.dst]:
            m = b.box(f"cdc.{e.src}.{e.dst}", "note", _cdc_rect(b.rect[e.src], b.rect[e.dst]), "CDC",
                      {**_box_cells("#ffffff", "#c00000", 1, 0.75, "7 pt", color="#c00000", margin=0.01)}, layer=e.layer)
    return styles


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
