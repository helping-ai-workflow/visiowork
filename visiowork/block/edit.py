"""Edit commands on the golden block-diagram .vsdx (no regeneration): page model in -> Ops out.

Everything an edit draws reuses build.py's helpers, so an added block looks exactly like a built one. Positions are never
re-derived for shapes the edit does not name: a grid cell is turned into inches from the page's OWN frame (small) or parent
container (large) read from the model, so hand-moved shapes stay where the user put them. The legend is kept consistent (B006):
it is redrawn in place when a role / line style appears or disappears.
"""
from __future__ import annotations

import copy
import statistics
from typing import Optional

from visiowork.lint import block_rules as BR
from visiowork.model import Page, Shape
from visiowork.ops import NO_TEXT_BKGND, Ops

from . import build as B
from .layout import (BAND_LABEL_H, BAND_PAD, BLOCK_H, BLOCK_W, GAP, GGAP, GRAND_H, GRAND_W, LEGEND_H, LEGEND_W, MARGIN, OUT_GAP, OUT_H, OUT_W, PAGE_M, TITLE)
from .spec import (BLOCK_ROLES, FLOWS, LAYERS, MAX_LABEL, MAX_LINES, MAX_NOTE, OUTSIDE_ROLES, SIDES, Block, BlockSpec, Outside, SpecError)

BOXES = ("block", "outside")
HOLDERS = ("frame", "container")
EPS = 0.02


def _g(s, k) -> str:
    return str(s.data.get(k, "") or "")


def _check_label(bid: str, name: str, note: str) -> None:
    nlines = 1 + len(name.split("\n")) + (len(note.split("\n")) if note else 0)
    if nlines > MAX_LINES:
        raise SpecError(f"block {bid}: label has {nlines} lines, more than {MAX_LINES} (id + name + note, R2)")
    if len(note) > MAX_NOTE:
        raise SpecError(f"block {bid}: note longer than {MAX_NOTE} chars (R2)")


def _check_edge_label(text: str) -> None:
    if not text:
        raise SpecError("edge: missing label (R3)")
    if len(text) > MAX_LABEL:
        raise SpecError(f"edge: label longer than {MAX_LABEL} chars (R3)")


class Edit:
    def __init__(self, pg: Page, scope: str = "", stencil: str = B.STENCIL, link_pages=None):
        self.pg, self.scope, self.stencil = pg, scope or "", stencil
        self.sh = {sid: s for sid, s in pg.shapes.items() if not self.scope or _g(s, "Scope") == self.scope}
        self.kind = next((_g(s, "BkDiagram") for s in self.sh.values() if _g(s, "BkDiagram")), "small")
        if any(k in s.data for s in self.sh.values() for k in ("BkLayout", "BkClass", "BkFill", "BkShowId")):
            raise SpecError("this page was built with `layout: lanes` or a `style`: the edit commands draw the plugin's own look and "
                            "grid only; change the spec and build it again on an empty page, or edit it in Visio")
        self.o = Ops()
        self.b = B._B(BlockSpec(kind=self.kind), pg.index, stencil, self.scope, (0.0, 0.0), link_pages)
        self.b.o = self.o                      # build.py's helpers append to the same op list
        self.w = Page(pg.index, pg.name, pg.width, pg.height, shapes={sid: copy.deepcopy(s) for sid, s in self.sh.items()},
                      layers=dict(pg.layers))        # shadow: what the page will hold after the ops (legend sync)
        self._n = 0
        self._dead: set = set()
        self.notes: list = []
        self.width, self.height = pg.width, pg.height

    # ---------------------------------------------------------------- model lookups
    def find(self, bid: str, kinds=None) -> tuple:
        hit = [(sid, s) for sid, s in sorted(self.sh.items())
               if not s.one_d and _g(s, "BkId") == bid and _g(s, "BkKind") and (kinds is None or _g(s, "BkKind") in kinds)]
        if not hit:
            raise SpecError(f"no {'/'.join(kinds) if kinds else 'shape'} with BkId {bid!r} on page {self.pg.index}")
        return hit[0]

    def exists(self, bid: str) -> bool:
        return any(not s.one_d and _g(s, "BkId") == bid for s in self.sh.values())

    def ends(self, cid: int) -> dict:
        return {c.end: c for c in self.pg.connects if c.connector_id == cid}

    def edges(self) -> list:
        """[(connector id, shape, src BkId, dst BkId)] of the drawn edges."""
        out = []
        for sid, s in sorted(self.sh.items()):
            if not s.one_d or not _g(s, "BkEdge"):
                continue
            e = self.ends(sid)
            nm = lambda k: _g(self.pg.shapes[e[k].to_id], "BkId") if k in e and e[k].to_id in self.pg.shapes else ""
            out.append((sid, s, nm("begin"), nm("end")))
        return out

    def pick_edge(self, src: str, dst: str, label: Optional[str] = None) -> tuple:
        hit = [e for e in self.edges() if e[2] == src and e[3] == dst and (label is None or (e[1].text.strip() or _g(e[1], "BkLabel")) == label)]
        if not hit:
            raise SpecError(f"no edge {src} -> {dst}" + (f" labelled {label!r}" if label else ""))
        if len(hit) > 1:
            raise SpecError(f"{len(hit)} edges {src} -> {dst}: say which with --label ({', '.join(repr(_g(e[1], 'BkLabel')) for e in hit)})")
        return hit[0]

    def rect(self, s) -> tuple:
        x0, y0, x1, y1 = s.bbox()
        return (x0, y0, x1 - x0, y1 - y0)

    def frame(self) -> tuple:
        fr = [(sid, s) for sid, s in sorted(self.sh.items()) if _g(s, "BkKind") == "frame"]
        if not fr:
            raise SpecError("the page has no frame shape (BkKind=frame): use --at X,Y")
        return fr[0]

    def blocks(self) -> list:
        return [(sid, s) for sid, s in sorted(self.sh.items()) if not s.one_d and _g(s, "BkKind") == "block"]

    # ---------------------------------------------------------------- grid <-> inches (origin persisted on the frame / container: BkGrid)
    def _depth(self, cid: int) -> int:
        r = self.rect(self.sh[cid])
        for sid, s in self.sh.items():
            if sid != cid and _g(s, "BkKind") == "container" and _inside(r, self.rect(s)):
                return 1
        return 0

    def _note(self, msg: str) -> None:
        if msg not in self.notes:
            self.notes.append(msg)

    def _grid(self, parent: Optional[str]) -> dict:
        """origin / pitch of the grid of a parent, read from its BkGrid (x0, y of the base row, pitch x, pitch y; base row = 1 small, 0 large)
        so adding blocks to another row or growing the frame never changes what a cell means. Without BkGrid (older document) the build
        rule is applied (row 1 = the main row if present else the min row) and the inferred mapping is printed."""
        if self.kind == "small":
            if parent:
                raise SpecError("a small diagram has one grid (the frame): no --parent")
            gid, gs = self.frame()
            w, h, gap, base = BLOCK_W, BLOCK_H, GAP, 1
        else:
            if not parent:
                raise SpecError("a large diagram block lives in a container: give --parent CONTAINER_ID")
            gid, gs = self.find(parent, ("container",))
            w, h, gap = (GRAND_W, GRAND_H, GGAP) if self._depth(gid) else (BLOCK_W, BLOCK_H, GAP)
            base = 0
        px0, py0, pw, ph = self.rect(gs)
        cols = rows = None
        try:
            rx, ry, px, py, cols, rows = B.parse_grid(_g(gs, "BkGrid"))
            x0, yb = px0 + rx, py0 + ry            # relative to the holder's lower-left corner: it follows the holder when the user drags it
            if cols:
                cols, rows = [px0 + v for v in cols], [py0 + v for v in rows]
        except ValueError:
            x0, px, py = px0 + MARGIN, w + gap, h + gap
            yb = py0 + ph - TITLE - MARGIN - h / 2
            if self.kind == "small":
                mine = sorted(self.rect(s)[1] + self.rect(s)[3] / 2 for _, s in self.blocks() if _inside(self.rect(s), (px0, py0, pw, ph)))
                if mine:
                    groups, cur = [], [mine[0]]
                    for v in mine[1:]:
                        if v - cur[-1] <= 0.3 * h:
                            cur.append(v)
                        else:
                            groups.append(cur)
                            cur = [v]
                    groups.append(cur)
                    yb = statistics.median(max(groups, key=lambda g: (len(g), -abs(statistics.median(g) - (py0 + ph / 2)))))
            self._note(f"{_g(gs, 'BkId')} has no BkGrid (older document): inferred row {base} at y={yb:.2f} in, column 0 at x={x0:.2f} in, "
                       f"pitch {px:.2f} x {py:.2f} in (build rule: row 1 is the main row if present, else the lowest row)")
        if cols:        # sized per track (a container child): the listed tracks, then the pitch past the last one
            def cx(c, cols=cols, px=px):
                return cols[c] if c < len(cols) else cols[-1] + (c - len(cols) + 1) * px

            def cy(r, rows=rows, py=py):
                return rows[r] if r < len(rows) else rows[-1] - (r - len(rows) + 1) * py
        else:
            def cx(c, x0=x0, px=px):
                return x0 + c * px

            def cy(r, yb=yb, base=base, py=py):
                return yb - (r - base) * py
        return {"id": gid, "rect": (px0, py0, pw, ph), "w": w, "h": h, "px": px, "py": py, "x0": x0, "base": base,
                "cx": cx, "cy": cy, "ntracks": (len(rows), len(cols)) if cols else None, "shape": gs}

    def cell_rect(self, grid: dict, cell) -> tuple:
        r, c = cell
        return (grid["cx"](c), grid["cy"](r) - grid["h"] / 2, grid["w"], grid["h"])

    def nearest(self, grid: dict, rect) -> tuple:
        cy = rect[1] + rect[3] / 2
        if grid["ntracks"]:
            nr, nc = grid["ntracks"]
            far = 1 + int(max(grid["rect"][2] / grid["px"], grid["rect"][3] / grid["py"]))
            r = min(range(nr + far), key=lambda k: abs(grid["cy"](k) - cy))
            c = min(range(nc + far), key=lambda k: abs(grid["cx"](k) - rect[0]))
            return (r, c)
        return (max(0, grid["base"] + round((grid["cy"](grid["base"]) - cy) / grid["py"])), max(0, round((rect[0] - grid["x0"]) / grid["px"])))

    def members(self, grid: dict) -> list:
        """blocks sitting on this grid: centre inside the parent rect (large: and not inside a deeper container)."""
        inner = [self.rect(s) for sid, s in self.sh.items() if _g(s, "BkKind") == "container" and sid != grid["id"]
                 and _inside(self.rect(s), grid["rect"])] if self.kind == "large" else []
        def ctr(r, o):
            return o[0] <= r[0] + r[2] / 2 <= o[0] + o[2] and o[1] <= r[1] + r[3] / 2 <= o[1] + o[3]
        return [(sid, s) for sid, s in self.blocks() if ctr(self.rect(s), grid["rect"]) and not any(ctr(self.rect(s), r) for r in inner)]

    def cell_of(self, grid: dict, s) -> tuple:
        near = self.nearest(grid, self.rect(s))
        try:
            r, c = (int(v) for v in _g(s, "BkCell").split(","))
        except ValueError:
            return near
        x, y, w, h = self.rect(s)
        ex, ey = grid["cx"](c) + w / 2, grid["cy"](r)
        if abs(x + w / 2 - ex) > grid["px"] / 2 or abs(y + h / 2 - ey) > grid["py"] / 2:
            return near                                   # hand-moved far from its stored cell: BkCell is stale, trust the position
        return (r, c)

    def _cell_data(self, cell) -> dict:
        return {"BkCell": f"{cell[0]},{cell[1]}"}

    def _parent_of(self, s) -> Optional[str]:
        """large diagram: the innermost container holding the shape's centre."""
        if self.kind == "small":
            return None
        x, y, w, h = self.rect(s)
        cx, cy = x + w / 2, y + h / 2
        hit = [(sid, c) for sid, c in self.sh.items() if _g(c, "BkKind") == "container"
               and self.rect(c)[0] <= cx <= self.rect(c)[0] + self.rect(c)[2] and self.rect(c)[1] <= cy <= self.rect(c)[1] + self.rect(c)[3]]
        if not hit:
            raise SpecError("the shape is not inside a container: give --parent")
        return _g(min(hit, key=lambda t: self.rect(t[1])[2] * self.rect(t[1])[3])[1], "BkId")

    def _free(self, rect, ignore=(), kind="block") -> None:
        """The spot must be free of blocks, outside boxes, the legend, the title and user notes (an outside box also of the frame / containers)."""
        for sid, s in self.sh.items():
            if sid in ignore or s.one_d:
                continue
            k, bid = _g(s, "BkKind"), _g(s, "BkId")
            note = k == "note" and not (bid.endswith((".gate", ".label")) or bid.startswith(("domain.", "cdc.")))
            if not (k in BOXES or (k == "legend" and bid == "legend") or note or (kind == "outside" and k in HOLDERS)):
                continue
            x, y, w, h = self.rect(s)
            if rect[0] < x + w - EPS and x < rect[0] + rect[2] - EPS and rect[1] < y + h - EPS and y < rect[1] + rect[3] - EPS:
                raise SpecError(f"that spot is taken by {bid!r}: pick another cell or use --at X,Y")

    # ---------------------------------------------------------------- frame / page growth
    def _fit_page(self, x1: float, y1: float) -> None:
        if x1 > self.width or y1 > self.height:
            self.width, self.height = max(self.width, round(x1, 4)), max(self.height, round(y1, 4))
            self.o.add("set_page_size", page=self.pg.index, width=self.width, height=self.height)

    def _grow(self, holder, rect) -> None:
        """Enlarge a frame / container (and its container parent) so it still encloses `rect` + the margin; the page grows too and the
        title rides up with the page top. Growth into another box / the legend is refused."""
        sid, s = holder
        fx, fy, fw, fh = self.rect(s)
        x0, y0 = min(fx, rect[0] - MARGIN), min(fy, rect[1] - MARGIN)
        x1, y1 = max(fx + fw, rect[0] + rect[2] + MARGIN), max(fy + fh, rect[1] + rect[3] + TITLE + MARGIN)
        if (x0, y0, x1, y1) == (fx, fy, fx + fw, fy + fh):
            return
        if x0 < 0 or y0 < 0:
            raise SpecError("no room on the page to the left / below the frame: use --at X,Y inside the page")
        old, new = (fx, fy, fw, fh), (x0, y0, x1 - x0, y1 - y0)
        title = None
        for oid, os_ in self.sh.items():
            k, bid = _g(os_, "BkKind"), _g(os_, "BkId")
            if oid == sid or os_.one_d:
                continue
            if k == "note" and bid == "title":
                title = (oid, os_)
                continue
            if k not in BOXES + HOLDERS + ("legend",) or (k == "legend" and bid != "legend"):
                continue
            r = self.rect(os_)
            if _inside(r, old) or _inside(old, r) or r == old or not _overlap(new, r):
                continue
            if k == "legend":
                self._legend_aside(new)          # the legend is the builder's: it steps aside instead of blocking the growth
                continue
            raise SpecError(f"{_g(s, 'BkKind')} {_g(s, 'BkId')!r} would grow into {bid!r}: make room first (move it) or use --at X,Y")
        top = y1
        if title is not None:
            tx, ty, tw, th = self.rect(title[1])
            if _overlap(new, (tx, ty, tw, th)):
                shift = y1 + 0.1 - ty
                self.o.add("move", shape=title[0], x=round(tx + tw / 2, 4), y=round(ty + th / 2 + shift, 4))
                title[1].pin = (title[1].pin[0], title[1].pin[1] + shift)
                title[1].loc = None
                top = max(top, ty + shift + th)
        self.o.add("move", shape=sid, x=round((x0 + x1) / 2, 4), y=round((y0 + y1) / 2, 4), w=round(x1 - x0, 4), h=round(y1 - y0, 4))
        self._fit_page(x1 + PAGE_M, top + (0.1 if title is not None else PAGE_M))
        if (x0 < fx or y0 < fy) and _g(s, "BkGrid"):            # the lower-left corner moved: keep the grid where it is on the page
            try:
                rx, ry, gpx, gpy, cols, rows = B.parse_grid(_g(s, "BkGrid"))
                dx, dy = fx - x0, fy - y0
                text = B.grid_text(rx + dx, ry + dy, gpx, gpy, cols and [v + dx for v in cols], rows and [v + dy for v in rows])
                self.o.add("set_data", shape=sid, data={"BkGrid": text})
                s.data["BkGrid"] = text
            except ValueError:
                pass
        s.pin, s.size, s.loc = ((x0 + x1) / 2, (y0 + y1) / 2), (x1 - x0, y1 - y0), None      # later lookups see the new rect
        if _g(s, "BkKind") == "container":
            parents = [(psid, ps) for psid, ps in self.sh.items()
                       if psid != sid and _g(ps, "BkKind") == "container" and _inside(old, self.rect(ps))]
            for psid, ps in parents:
                self._grow((psid, ps), new)
            if not parents:
                self._grow_band(new)

    def _grow_band(self, rect) -> None:
        """A depth-0 container grew: its band (and the band label, which follows) must still enclose it (R15). Refused when the
        band would run into another band; on the right every band grows to the same width."""
        bands = [(bid, b) for bid, b in self.sh.items() if _g(b, "BkKind") == "band" and not b.one_d]
        cx, cy = rect[0] + rect[2] / 2, rect[1] + rect[3] / 2
        mine = [(bid, b) for bid, b in bands
                if self.rect(b)[0] <= cx <= self.rect(b)[0] + self.rect(b)[2] and self.rect(b)[1] <= cy <= self.rect(b)[1] + self.rect(b)[3]]
        if not mine:
            return
        mid, mb = mine[0]
        if _g(mb, "BkBandDir") == "columns":
            return self._grow_band_column(rect, bands, mid, mb)
        bx, by_, bw, bh = self.rect(mb)
        y0, y1 = min(by_, rect[1] - BAND_PAD), max(by_ + bh, rect[1] + rect[3] + BAND_PAD)
        x1 = max(bx + bw, rect[0] + rect[2] + BAND_PAD)
        for oid, ob in bands:
            if oid != mid:
                r = self.rect(ob)
                if y0 < r[1] + r[3] - EPS and r[1] < y1 - EPS:
                    raise SpecError(f"band {_g(mb, 'BkId')!r} would grow into band {_g(ob, 'BkId')!r}: make room first or use --at X,Y")
        if y0 < 0:
            raise SpecError("no room on the page below the band: use --at X,Y inside the page")
        for oid, ob in bands:
            r = self.rect(ob)
            ny0, ny1 = (y0, y1) if oid == mid else (r[1], r[1] + r[3])
            nx1 = x1
            if (ny0, ny1, nx1) == (r[1], r[1] + r[3], r[0] + r[2]):
                continue
            self.o.add("move", shape=oid, x=round((r[0] + nx1) / 2, 4), y=round((ny0 + ny1) / 2, 4), w=round(nx1 - r[0], 4), h=round(ny1 - ny0, 4))
            ob.pin, ob.size, ob.loc = ((r[0] + nx1) / 2, (ny0 + ny1) / 2), (nx1 - r[0], ny1 - ny0), None
            for lid, lb in self.sh.items():
                if _g(lb, "BkKind") == "note" and _g(lb, "BkId") == _g(ob, "BkId") + ".label":
                    lx, _, lw, _ = self.rect(lb)
                    self.o.add("move", shape=lid, x=round(lx + lw / 2, 4), y=round((ny0 + ny1) / 2, 4), w=lw, h=round(ny1 - ny0, 4))
                    lb.pin, lb.size, lb.loc = (lx + lw / 2, (ny0 + ny1) / 2), (lw, ny1 - ny0), None
        self._fit_page(x1 + PAGE_M, y1 + PAGE_M)

    def _grow_band_column(self, rect, bands, mid, mb) -> None:
        """bands_dir: columns. The band widens sideways to enclose the container (refused when it would run into another band) and
        every band takes the same new top / bottom; each band's label strip stays on the band's top (R15)."""
        bx, by_, bw, bh = self.rect(mb)
        x0, x1 = min(bx, rect[0] - BAND_PAD), max(bx + bw, rect[0] + rect[2] + BAND_PAD)
        y0 = min(by_, rect[1] - BAND_PAD)
        y1 = max(by_ + bh, rect[1] + rect[3] + BAND_PAD + BAND_LABEL_H)
        for oid, ob in bands:
            if oid != mid:
                r = self.rect(ob)
                if x0 < r[0] + r[2] - EPS and r[0] < x1 - EPS:
                    raise SpecError(f"band {_g(mb, 'BkId')!r} would grow into band {_g(ob, 'BkId')!r}: make room first or use --at X,Y")
                y0, y1 = min(y0, r[1]), max(y1, r[1] + r[3])
        if y0 < 0 or x0 < 0:
            raise SpecError("no room on the page for the band: use --at X,Y inside the page")
        right = x1
        for oid, ob in bands:
            r = self.rect(ob)
            nx0, nx1 = (x0, x1) if oid == mid else (r[0], r[0] + r[2])
            right = max(right, nx1)
            if (nx0, nx1, y0, y1) == (r[0], r[0] + r[2], r[1], r[1] + r[3]):
                continue
            self.o.add("move", shape=oid, x=round((nx0 + nx1) / 2, 4), y=round((y0 + y1) / 2, 4), w=round(nx1 - nx0, 4), h=round(y1 - y0, 4))
            ob.pin, ob.size, ob.loc = ((nx0 + nx1) / 2, (y0 + y1) / 2), (nx1 - nx0, y1 - y0), None
            for lid, lb in self.sh.items():
                if _g(lb, "BkKind") == "note" and _g(lb, "BkId") == _g(ob, "BkId") + ".label":
                    lx, ly, lw, lh = B.band_label_rect((nx0, y0, nx1 - nx0, y1 - y0), "columns")
                    self.o.add("move", shape=lid, x=round(lx + lw / 2, 4), y=round(ly + lh / 2, 4), w=round(lw, 4), h=round(lh, 4))
                    lb.pin, lb.size, lb.loc = (lx + lw / 2, ly + lh / 2), (lw, lh), None
        self._fit_page(right + PAGE_M, y1 + PAGE_M)

    def _legend_aside(self, rect) -> None:
        """Move the legend (all its pieces) right, past `rect` and every box it would land on, keeping its height; the page widens."""
        parts = [(sid, s) for sid, s in self.sh.items() if not s.one_d and _g(s, "BkKind") == "legend"]
        frame = next((self.rect(s) for _, s in parts if _g(s, "BkId") == "legend"), None)
        if frame is None:
            return
        lx, ly, lw, lh = frame
        right = rect[0] + rect[2]
        for _, os_ in self.sh.items():
            if not os_.one_d and _g(os_, "BkKind") in BOXES + HOLDERS + ("band",):
                r = self.rect(os_)
                if r[1] < ly + lh and ly < r[1] + r[3]:
                    right = max(right, r[0] + r[2])
        dx = right + 0.3 - lx
        if dx <= 0:
            return
        for sid, ps in parts:
            x, y, w, h = self.rect(ps)
            self.o.add("move", shape=sid, x=round(x + dx + w / 2, 4), y=round(y + h / 2, 4))
            ps.pin, ps.loc = (x + dx + w / 2, y + h / 2), None
        self._fit_page(lx + dx + lw + PAGE_M, ly + lh + PAGE_M)

    # ---------------------------------------------------------------- shadow page (for the legend)
    def _sh_add(self, kind, bid, role=None, one_d=False, **data) -> int:
        self._n -= 1
        d = {"BkKind": kind, "BkId": bid, **data} if not one_d else dict(data)
        d = {k: str(v) for k, v in d.items()}
        if role:
            d["BkRole"] = role
        self.w.shapes[self._n] = Shape(self._n, "sh", "Text", "", d, {}, (0, 0), (1, 1), one_d, self.pg.index)
        return self._n

    def _sh_del(self, sid) -> None:
        self.w.shapes.pop(sid, None)

    def _sh_set(self, sid, **kv) -> None:
        if sid in self.w.shapes:
            self.w.shapes[sid].data.update({k: str(v) for k, v in kv.items()})

    def sync_legend(self) -> None:
        used, listed = BR._used(self.w), BR._listed(self.w)
        has = [(sid, s) for sid, s in self.sh.items() if not s.one_d and _g(s, "BkKind") == "legend"]
        if not has or used == listed:
            return
        old = next((self.rect(s) for _, s in has if _g(s, "BkId") == "legend"), None)
        for sid, _ in has:
            self._del(sid)
        x, y, w, h = old or (self.width - PAGE_M - LEGEND_W, PAGE_M, LEGEND_W, LEGEND_H)

        class _L:
            legend_rect = (x, y, w, h)
        roles = {k for k in used if k in B.FILL}
        styles = {(k.split(".")[1], k.endswith(".bus")) for k in used if k.startswith("line.")}
        B._legend(self.b, _L, roles, styles, "shared" in used, "gated" in used)

    def _del(self, sid) -> None:
        if sid not in self._dead:
            self._dead.add(sid)
            self.o.add("delete", shape=sid)

    def done(self) -> Ops:
        self.sync_legend()
        return self.o

    # ---------------------------------------------------------------- commands
    def add(self, bid, name, note="", role="datapath", cell=None, at=None, shared=False, gated="", link="", parent=None, side=None) -> Ops:
        if self.exists(bid):
            raise SpecError(f"BkId {bid!r} already exists on the page (R8)")
        if role in OUTSIDE_ROLES:
            if cell is not None:
                raise SpecError("an outside box is placed with --at X,Y or --side, not --cell")
            return self._add_outside(bid, name, role, at, side)
        if (cell is None) == (at is None):
            raise SpecError("say where: --cell R,C or --at X,Y")
        if role not in BLOCK_ROLES:
            raise SpecError(f"role must be one of {', '.join(BLOCK_ROLES + OUTSIDE_ROLES)}, got {role!r}")
        _check_label(bid, name, note)
        if self.kind == "small" and parent:
            raise SpecError("a small diagram has no containers: no --parent")
        grid = self._grid(parent)
        rect = self.cell_rect(grid, cell) if cell is not None else (at[0] - grid["w"] / 2, at[1] - grid["h"] / 2, grid["w"], grid["h"])
        self._free(rect)
        blk = Block(bid, name, note, role, tuple(cell) if cell is not None else self.nearest(grid, rect), bool(shared), gated or "", link or "", parent)
        self._grow((grid["id"], grid["shape"]), rect)
        self.b.rect[bid] = rect
        B._block(self.b, blk)
        self._sh_add("block", bid, role, BkShared=1 if shared else 0, BkGated=gated or "", BkLink=link or "")
        return self.done()

    def _add_outside(self, bid, name, role, at, side) -> Ops:
        if self.kind != "small":
            raise SpecError("outside boxes exist on small diagrams only")
        if side and side not in SIDES:
            raise SpecError(f"side must be one of {', '.join(SIDES)}")
        if at is not None:
            rect = (at[0] - OUT_W / 2, at[1] - OUT_H / 2, OUT_W, OUT_H)
        else:
            if not side:
                raise SpecError("an outside box needs --at X,Y or --side")
            fid, fs = self.frame()
            fx, fy, fw, fh = self.rect(fs)
            left = side in ("upstream", "topleft")
            x = fx - OUT_GAP - OUT_W if left else fx + fw + OUT_GAP
            col = [self.rect(s) for _, s in self.sh.items() if not s.one_d and _g(s, "BkKind") == "outside"
                   and abs(self.rect(s)[0] - x) < 0.5]
            main_cy = self._grid(None)["cy"](1)
            if col:
                lowest = min(r[1] for r in col)       # page y up: stack downwards
                y = lowest - 0.3 - OUT_H
            else:
                y = main_cy - OUT_H / 2
            rect = (x, y, OUT_W, OUT_H)
            if y < 0:
                raise SpecError("no room under that column: use --at X,Y")
        self._free(rect, kind="outside")
        self.b.rect[bid] = rect
        B._outside(self.b, Outside(bid, name, role, side or "upstream"))
        self._sh_add("outside", bid, role)
        return self.done()

    def rm(self, bid) -> Ops:
        sid, s = self.find(bid, BOXES)
        for c in self.pg.connects:
            conn = self.pg.shapes.get(c.connector_id)
            if c.to_id == sid and conn is not None and conn.one_d and not _g(conn, "BkEdge"):
                raise SpecError(f"connector {c.connector_id} is glued to {bid}: adopt it (`block adopt --shape {c.connector_id} ...`) or delete it first")
        for cid, es, src, dst in self.edges():
            if bid in (src, dst):
                self._del(cid)
                self._drop_edge(cid, es, src, dst)
        for gid, gs in self.sh.items():
            if _g(gs, "BkId") == bid + ".gate":
                self._del(gid)
        self._del(sid)
        self._sh_del_by_id(bid)
        return self.done()

    def _sh_del_by_id(self, bid) -> None:
        for k in [k for k, v in self.w.shapes.items() if not v.one_d and _g(v, "BkId") == bid]:
            self._sh_del(k)

    def _drop_edge(self, cid, es, src, dst) -> None:
        """shadow-remove an edge (call after _del(cid)); its CDC marker goes with the last edge of that pair."""
        self._sh_del(cid)
        rest = [e for e in self.edges() if e[0] not in self._dead and e[2] == src and e[3] == dst]
        if not rest:
            for mid, ms in self.sh.items():
                if not ms.one_d and _g(ms, "BkId") == f"cdc.{src}.{dst}":
                    self._del(mid)

    def connect(self, src, dst, label, flow="data", bus=False, layer=None) -> Ops:
        _check_edge_label(label)
        if flow not in FLOWS:
            raise SpecError(f"flow must be data|control, got {flow!r}")
        layer = layer or flow
        if layer not in LAYERS:
            raise SpecError(f"unknown layer {layer!r}")
        a, b = self.find(src, BOXES + HOLDERS), self.find(dst, BOXES + HOLDERS)
        if any(e[2] == src and e[3] == dst and (e[1].text.strip() or _g(e[1], "BkLabel")) == label for e in self.edges()):
            raise SpecError(f"edge {src} -> {dst} {label!r} already exists")
        if layer not in self.pg.layers:
            vis = B.VISIBLE[self.kind]
            self.o.add("layer_add", page=self.pg.index, name=layer, visible=layer in vis, printable=layer in vis)
            self.pg.layers[layer] = {"visible": layer in vis, "printable": layer in vis}
        ctl = flow == "control"
        rgb = B.CONTROL_RGB if ctl else B.DATA_RGB
        cps = {}
        for end, me, other in (("src", a, b), ("dst", b, a)):
            if _g(me[1], "BkKind") == "frame":
                cps[end] = self._frame_cp(me, other)
        data = {"BkEdge": 1, "BkLabel": label, "BkFlow": flow, "BkBus": 1 if bus else 0, **self.b.sc}
        c = self.o.add("connect", from_shape=a[0], from_cp=cps.get("src"), to_shape=b[0], to_cp=cps.get("dst"), data=data,
                       line_weight_pt=B.BUS_PT if bus else B.THIN_PT, line_pattern=2 if ctl else 1, line_color=rgb, end_arrow=B.ARROW,
                       cells={"Char.Size": "7 pt", "Char.Color": B._rgb(rgb), **NO_TEXT_BKGND})
        self.o.add("set_text", shape=c, text=label)
        self.o.add("layer_assign", shape=c, layer=layer)
        self._sh_add("", "", one_d=True, BkEdge=1, BkLabel=label, BkFlow=flow, BkBus=1 if bus else 0)
        mk = self._cdc(src, dst, a[1], b[1])
        if mk:
            self.b.box(f"cdc.{src}.{dst}", "note", mk, "CDC", B._box_cells("#ffffff", "#c00000", 1, 0.75, "7 pt", color="#c00000", margin=0.01), layer=layer)
        return self.done()

    def _domains(self) -> list:
        return [self.rect(s) for _, s in sorted(self.sh.items()) if not s.one_d and _g(s, "BkId").startswith("domain.")]

    def _cdc(self, src, dst, sa, sb) -> Optional[tuple]:
        doms = self._domains()
        if len(doms) < 2:
            return None
        def dom(s):
            x, y, w, h = self.rect(s)
            hit = [i for i, d in enumerate(doms) if _inside((x, y, w, h), d)]
            return hit[0] if hit else None
        da, db = dom(sa), dom(sb)
        if da is None or db is None or da == db or any(_g(s, "BkId") == f"cdc.{src}.{dst}" for s in self.sh.values()):
            return None
        return B._cdc_rect(self.rect(sa), self.rect(sb))

    def _frame_cp(self, frame, other) -> str:
        """R12: a connection point on the frame facing `other`, outward, in the part of the side facing it (never straddling the main row)."""
        fid, fs = frame
        fx, fy, fw, fh = self.rect(fs)
        ox, oy, ow, oh = self.rect(other[1])
        cx, cy = ox + ow / 2, oy + oh / 2
        side = "left" if cx < fx else "right" if cx > fx + fw else ("top" if cy > fy + fh / 2 else "bottom")
        rows = [self.rect(s) for _, s in self.blocks() if _inside(self.rect(s), (fx, fy, fw, fh))]
        if rows:
            g = self._grid(None) if self.kind == "small" else None
            mcy = g["cy"](1) if g else fy + fh / 2
            my0, my1 = mcy - BLOCK_H / 2, mcy + BLOCK_H / 2
        else:
            my0 = my1 = fy + fh / 2
        if side in ("left", "right"):
            part = "above" if cy > my1 else "below" if cy < my0 else "row"
            lo, hi = {"above": (my1, fy + fh), "row": (my0, my1), "below": (fy, my0)}[part]
            pad = min(0.08 * (hi - lo), 0.15)
            y = min(max(cy, lo + pad), hi - pad)
            taken = sorted(c.y for c in self.pg.connects if c.to_id == fid and c.y is not None and c.x is not None
                           and abs(c.x - (fx if side == "left" else fx + fw)) < 0.05)
            for _ in range(20):
                if all(abs(y - t) >= 0.15 for t in taken) or hi - lo < 0.3:
                    break
                y = y + 0.15 if y + 0.15 <= hi - pad else y - 0.15 * 2
                y = min(max(y, lo + pad), hi - pad)
            fxr, fyr = (0.0 if side == "left" else 1.0), (y - fy) / fh
            d = (-1, 0) if side == "left" else (1, 0)
        else:
            part = "all"
            x = min(max(cx, fx + 0.2), fx + fw - 0.2)
            fxr, fyr = (x - fx) / fw, (1.0 if side == "top" else 0.0)
            d = (0, 1) if side == "top" else (0, -1)
        used = {c.to_cp for c in self.pg.connects if c.to_id == fid and c.to_cp}
        k = 1
        while f"{side}_{part}_{k}" in used or f"{side}_{part}_{k}" in getattr(self, "_cpn", set()):
            k += 1
        name = f"{side}_{part}_{k}"
        self._cpn = getattr(self, "_cpn", set()) | {name}
        self.o.add("cp_add", shape=fid, name=name, fx=round(fxr, 4), fy=round(min(max(fyr, 0.0), 1.0), 4), dx=d[0], dy=d[1])
        return name

    def disconnect(self, src, dst, label=None) -> Ops:
        cid, es, s_, d_ = self.pick_edge(src, dst, label)
        self._del(cid)
        self._drop_edge(cid, es, s_, d_)
        return self.done()

    def label(self, bid=None, name=None, note=None, edge=None, text=None) -> Ops:
        if edge:
            if text is None:
                raise SpecError("--edge needs --text")
            _check_edge_label(text)
            cid, es, _, _ = self.pick_edge(*edge)
            self.o.add("set_text", shape=cid, text=text)
            self.o.add("set_data", shape=cid, data={"BkLabel": text})
            return self.done()
        if not bid or (name is None and note is None):
            raise SpecError("label: give --id with --name / --note, or --edge FROM,TO --text T")
        sid, s = self.find(bid, BOXES)
        outside = _g(s, "BkKind") == "outside"
        if outside and note is not None:
            raise SpecError("an outside box has no note")
        stored = None
        if "BkName" in s.data:                       # the stored split (build / add / adopt / label write it) ...
            cn, cno = B.dec_text(_g(s, "BkName")), B.dec_text(_g(s, "BkNote"))
            composed = "\n".join([bid, *cn.split("\n"), *([cno] if cno else [])])
            if _norm(composed) == _norm(s.text):
                stored = (cn, cno)
        if stored is not None:
            cur_name, cur_note = stored
        else:                                        # ... unless the text was retyped by hand / never had it: only an unambiguous label can be split
            edited = "BkName" in s.data
            lines = s.text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0b", "\n").split("\n")
            rest = lines[1:] if lines and lines[0].strip() == bid else lines
            if outside or len(rest) <= 1:
                cur_name, cur_note = "\n".join(rest), ""
            elif name is not None and (note is not None):
                cur_name = cur_note = ""
            else:
                why = "the text was edited by hand" if edited else f"its label has {len(rest)} lines after the id and no BkName / BkNote data"
                raise SpecError(f"{bid}: {why}, so the name / note split is ambiguous: give both --name and --note")
        new_name = cur_name if name is None else name
        new_note = cur_note if note is None else note
        _check_label(bid, new_name, new_note)
        self.o.add("set_text", shape=sid, text="\n".join([bid, *new_name.split("\n"), *([new_note] if new_note else [])]))
        self.o.add("set_data", shape=sid, data={"BkName": B.enc_text(new_name), **({} if outside else {"BkNote": B.enc_text(new_note)})})
        return self.done()

    def set(self, bid, role=None, gated=None, link=None, shared=None, pages=None) -> Ops:
        sid, s = self.find(bid, BOXES)
        outside = _g(s, "BkKind") == "outside"
        cur_role = _g(s, "BkRole")
        data = {}
        if role is not None:
            if role not in (OUTSIDE_ROLES if outside else BLOCK_ROLES):
                raise SpecError(f"{bid}: role must be {'|'.join(OUTSIDE_ROLES if outside else BLOCK_ROLES)}, got {role!r}")
            data["BkRole"] = role
        if outside and (gated is not None or link is not None or shared is not None):
            raise SpecError("an outside box has only a role")
        new_role = role or cur_role
        new_shared = (_g(s, "BkShared") == "1") if shared is None else bool(shared)
        new_gated = _g(s, "BkGated") if gated is None else gated
        if shared is not None:
            data["BkShared"] = 1 if shared else 0
        if gated is not None:
            data["BkGated"] = gated
        if link is not None:
            data["BkLink"] = link
        if not data:
            raise SpecError("nothing to set: give --role / --gated / --link / --shared")
        self.o.add("set_data", shape=sid, data=data)
        self._sh_set(next(k for k, v in self.w.shapes.items() if not v.one_d and _g(v, "BkId") == bid), **data)
        cells = {}
        if role is not None:
            cells["FillForegnd"] = B._rgb(B.FILL[role])
        if not outside and (role is not None or shared is not None or gated is not None):
            pat, wt, col = B.block_look(new_role, new_shared, new_gated)
            cells.update({"LinePattern": str(pat), "LineWeight": f"{wt} pt", "LineColor": B._rgb(col)})
        if cells:
            self.o.add("set_cells", shape=sid, cells=cells)
        if gated is not None:
            for gid, gs in self.sh.items():
                if _g(gs, "BkId") == bid + ".gate":
                    self._del(gid)
            if gated:
                self.b.rect[bid] = self.rect(s)
                B.gate_tag(self.b, Block(bid, "", role=new_role, gated=gated))
        if link is not None:
            if not link:
                self.o.add("unlink", shape=sid)
            elif pages is None or link in pages:
                self.o.add("hyperlink", shape=sid, page_name=link)
        return self.done()

    def _move_one(self, sid, s, rect, grow=None, cell=None) -> None:
        x, y, w, h = self.rect(s)
        if grow is not None:
            self._grow(grow, rect)
        if cell is not None:
            self.o.add("set_data", shape=sid, data=self._cell_data(cell))
        self.o.add("move", shape=sid, x=round(rect[0] + rect[2] / 2, 4), y=round(rect[1] + rect[3] / 2, 4))
        dx, dy = rect[0] - x, rect[1] - y
        for gid, gs in self.sh.items():
            if _g(gs, "BkId") == _g(s, "BkId") + ".gate":
                gx, gy = gs.pin
                self.o.add("move", shape=gid, x=round(gx + dx, 4), y=round(gy + dy, 4))
        s.pin = (rect[0] + rect[2] / 2, rect[1] + rect[3] / 2)
        s.loc = None

    def move(self, bid, cell=None, at=None, parent=None) -> Ops:
        if (cell is None) == (at is None):
            raise SpecError("move: give --cell R,C or --at X,Y")
        sid, s = self.find(bid, BOXES)
        x, y, w, h = self.rect(s)
        if cell is not None:
            if _g(s, "BkKind") != "block":
                raise SpecError("--cell moves blocks; use --at for an outside box")
            grid = self._grid(parent)
            rect = self.cell_rect(grid, cell)
            self._free(rect, ignore=(sid,))
            self._move_one(sid, s, rect, grow=(grid["id"], grid["shape"]), cell=tuple(cell))
        else:
            rect = (at[0] - w / 2, at[1] - h / 2, w, h)
            if _g(s, "BkKind") == "block":
                grid = self._grid(parent or self._parent_of(s))
                self._free(rect, ignore=(sid,))
                self._move_one(sid, s, rect, grow=(grid["id"], grid["shape"]), cell=self.nearest(grid, rect))
            else:
                self._free(rect, ignore=(sid,), kind="outside")
                self._move_one(sid, s, rect)
        return self.done()

    def _line(self, grid, by, n) -> list:
        return [(sid, s) for sid, s in self.members(grid) if self.cell_of(grid, s)[0 if by == "row" else 1] == n]

    def align(self, row=None, col=None, parent=None) -> Ops:
        if (row is None) == (col is None):
            raise SpecError("align: give --row R or --col C")
        grid = self._grid(parent)
        by, n = ("row", row) if row is not None else ("col", col)
        sel = self._line(grid, by, n)
        if not sel:
            raise SpecError(f"no block in {by} {n}")
        for sid, s in sel:
            x, y, w, h = self.rect(s)
            if by == "row":
                rect = (x, grid["cy"](n) - h / 2, w, h)
            else:
                rect = (grid["cx"](n), y, w, h)
            r0, c0 = self.cell_of(grid, s)
            cell = (n, c0) if by == "row" else (r0, n)
            if abs(rect[0] - x) > 1e-4 or abs(rect[1] - y) > 1e-4:
                self._free(rect, ignore={i for i, _ in sel})
                self._move_one(sid, s, rect, cell=cell)
            elif _g(s, "BkCell") != f"{cell[0]},{cell[1]}":
                self.o.add("set_data", shape=sid, data=self._cell_data(cell))
        return self.done()

    def relayout(self, row, parent=None) -> Ops:
        grid = self._grid(parent)
        sel = sorted(self._line(grid, "row", row), key=lambda t: self.rect(t[1])[0])
        if not sel:
            raise SpecError(f"no block in row {row}")
        for i, (sid, s) in enumerate(sel):
            rect = self.cell_rect(grid, (row, i))
            x, y, _, _ = self.rect(s)
            if abs(rect[0] - x) > 1e-4 or abs(rect[1] - y) > 1e-4:
                self._free(rect, ignore={i for i, _ in sel})
                self._move_one(sid, s, rect, grow=(grid["id"], grid["shape"]), cell=(row, i))
            elif _g(s, "BkCell") != f"{row},{i}":
                self.o.add("set_data", shape=sid, data=self._cell_data((row, i)))
        return self.done()

    def adopt(self, shape, role=None, bid=None, flow=None, label=None, bus=False, layer=None) -> Ops:
        if shape not in self.pg.shapes:
            raise SpecError(f"no shape {shape} on page {self.pg.index}")
        s = self.pg.shapes[shape]
        if s.one_d:
            return self._adopt_edge(shape, s, flow or "data", label, bus, layer)
        if flow:
            raise SpecError("--flow is for connectors; give --role for a shape")
        if _g(s, "BkKind") or _g(s, "BkEdge"):
            raise SpecError(f"shape {shape} already has Bk* data")
        allowed = BLOCK_ROLES + OUTSIDE_ROLES + ("frame",)
        if role not in allowed:
            raise SpecError(f"--role must be one of {', '.join(allowed)}")
        lines = [ln for ln in s.text.split("\n") if ln.strip()]
        bid = bid or (lines[0].strip() if lines else f"shape{shape}")
        if self.exists(bid):
            raise SpecError(f"BkId {bid!r} already exists on the page (R8)")
        kind = "frame" if role == "frame" and self.kind == "small" else "container" if role == "frame" else "outside" if role in OUTSIDE_ROLES else "block"
        data = {"BkKind": kind, "BkId": bid, "BkDiagram": self.kind, "BkRole": role, **self.b.sc}
        has_id = bool(lines) and lines[0].strip() == bid
        body = lines[1:] if has_id else lines
        if kind in BOXES:
            data["BkName"] = B.enc_text("\n".join(body))
        if kind == "block":
            data.update({"BkShared": 0, "BkGated": "", "BkLink": "", "BkNote": ""})
            try:
                grid = self._grid(None if self.kind == "small" else self._parent_of(s))
                data.update(self._cell_data(self.nearest(grid, self.rect(s))))
            except SpecError:
                pass                                  # no frame / container to read a grid from: the shape just has no BkCell
        elif kind in HOLDERS:
            x, y, w, h = self.rect(s)
            bw, bh, gap = (BLOCK_W, BLOCK_H, GAP) if self.kind == "small" or not self._depth_of_rect((x, y, w, h)) else (GRAND_W, GRAND_H, GGAP)
            base_y = y + h - TITLE - MARGIN - bh / 2 - (bh + gap if self.kind == "small" else 0)       # small: the top row is row 0, row 1 under it
            data["BkGrid"] = B.grid_text(MARGIN, base_y - y, bw + gap, bh + gap)
        self.o.add("set_data", shape=shape, data=data)
        cells = {"FillPattern": "1", "FillForegnd": B._rgb(B.FILL[role]), "LinePattern": "1", "LineColor": B._rgb(B.OUTLINE),
                 "LineWeight": "0.75 pt"}
        if role == "safety":
            cells["LineColor"] = B._rgb(B.SAFETY_OUTLINE)
        self.o.add("set_cells", shape=shape, cells=cells)
        if kind in BOXES and not has_id:
            if 1 + len(body) > MAX_LINES and kind == "block":
                raise SpecError(f"shape {shape}: label would be {1 + len(body)} lines (max {MAX_LINES}): shorten its text first")
            self.o.add("set_text", shape=shape, text="\n".join([bid, *body]))
        self._sh_add(kind, bid, role, BkShared=0, BkGated="", BkLink="")
        return self.done()

    def _depth_of_rect(self, r) -> int:
        return 1 if any(_g(c, "BkKind") == "container" and _inside(r, self.rect(c)) for c in self.sh.values()) else 0

    def _adopt_edge(self, shape, s, flow, label, bus, layer) -> Ops:
        if _g(s, "BkEdge"):
            raise SpecError(f"shape {shape} already has Bk* data")
        if flow not in FLOWS:
            raise SpecError(f"flow must be data|control, got {flow!r}")
        layer = layer or flow
        if layer not in LAYERS:
            raise SpecError(f"unknown layer {layer!r}")
        text = label if label is not None else (s.text or "").strip()
        _check_edge_label(text)
        if layer not in self.pg.layers:
            vis = B.VISIBLE[self.kind]
            self.o.add("layer_add", page=self.pg.index, name=layer, visible=layer in vis, printable=layer in vis)
        ctl = flow == "control"
        rgb = B.CONTROL_RGB if ctl else B.DATA_RGB
        self.o.add("set_data", shape=shape, data={"BkEdge": 1, "BkLabel": text, "BkFlow": flow, "BkBus": 1 if bus else 0, **self.b.sc})
        self.o.add("set_line", shape=shape, line_weight_pt=B.BUS_PT if bus else B.THIN_PT, line_pattern=2 if ctl else 1, line_color=rgb,
                   end_arrow=B.ARROW)
        self.o.add("set_cells", shape=shape, cells={"Char.Size": "7 pt", "Char.Color": B._rgb(rgb), **NO_TEXT_BKGND})
        if label is not None:
            self.o.add("set_text", shape=shape, text=text)
        self.o.add("layer_set", shape=shape, layer=layer)
        self._sh_add("", "", one_d=True, BkEdge=1, BkLabel=text, BkFlow=flow, BkBus=1 if bus else 0)
        return self.done()


def _norm(t: str) -> str:
    return "\n".join(ln.rstrip() for ln in t.replace("\r\n", "\n").replace("\r", "\n").replace("\x0b", "\n").strip().split("\n"))


def _overlap(a, b) -> bool:
    return a[0] < b[0] + b[2] - EPS and b[0] < a[0] + a[2] - EPS and a[1] < b[1] + b[3] - EPS and b[1] < a[1] + a[3] - EPS


def _inside(r, outer, tol=0.05) -> bool:
    return (r[0] >= outer[0] - tol and r[1] >= outer[1] - tol and r[0] + r[2] <= outer[0] + outer[2] + tol
            and r[1] + r[3] <= outer[1] + outer[3] + tol and r != outer)
