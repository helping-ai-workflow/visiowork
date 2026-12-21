"""Ops list: what Python sends back to the COM layer to be applied to Visio."""
from __future__ import annotations

import json
import re

# No text background (0.6.11, "no text block has a background"): written on every drawn shape that shows text the plugin generates and that
# would otherwise get one (a 1-D shape inherits the Connector style's page-background box; the span label had a white one).
NO_TEXT_BKGND = {"TextBkgnd": "0"}

# kind -> (required fields, optional fields, fields that name a shape (int id or earlier ref),
#          produces a ref?)
_SPEC = {
    "drop": (("master", "page", "x", "y"), ("data", "w", "h", "cells"), (), True),  # w/h: optional size in inches; cells: ShapeSheet cell -> formula
    "set_data": (("shape", "data"), (), ("shape",), False),
    "set_text": (("shape", "text"), (), ("shape",), False),
    "set_user": (("shape", "user"), (), ("shape",), False),
    "glue": (("connector", "end", "shape", "cp"), (), ("connector", "shape"), False),
    # line_*: connector look. line_weight_pt in points (> 0), line_pattern 1 solid / 2 dashed, line_color "#rrggbb", end_arrow = Visio EndArrow 0..45
    "connect": (("from_shape", "from_cp", "to_shape", "to_cp"),
                ("data", "cells", "line_weight_pt", "line_pattern", "line_color", "end_arrow"),
                ("from_shape", "to_shape"), True),
    # Visio layers: a page's layer (visible / printable flags), a shape's membership (the layer is named, on the shape's own page; idempotent)
    "layer_add": (("page", "name", "visible"), ("printable",), (), False),
    "layer_assign": (("shape", "layer"), (), ("shape",), False),
    # a link on the shape to a page (by name) of the same document: Visio sub-address link, Description = the page name;
    # with `address` (a .vsdx path, relative to the document) a link to page `page_name` of THAT file (the page is not checked)
    "hyperlink": (("shape", "page_name"), ("address",), ("shape",), False),
    # index: 0-based, counted from the LEFT among non-1-D members. The COM layer
    # translates it (Visio's InsertListMember counts from the end, 1-based).
    # a named connection point on a shape (instance level), at fx / fy (0..1) of its width / height from the bottom-left; idempotent by name.
    # A later glue / connect names it in from_cp / to_cp / cp.
    # dx / dy: the direction the connection point faces (outward normal: left -1,0 / right 1,0 / top 0,1 / bottom 0,-1; 0,0 = no direction)
    "cp_add": (("shape", "name", "fx", "fy"), ("dx", "dy"), ("shape",), False),
    # a connector's stored route (generated .vsdx only): page points begin .. end (both ends glued to connection points that sit on
    # them), kept as the connector's own Geometry; label_at = page centre of its text. The connector carries ConFixedCode 2.
    "route": (("shape", "points"), ("label_at", "label_w"), ("shape",), False),
    "list_insert": (("list", "index", "shape"), (), ("list", "shape"), False),
    "relayout": (("list",), (), ("list",), False),  # re-seat members in order, closing gaps
    # List-based wave structure: D (WaveFrame) + one single-list lane per signal, found by their User cells.
    # drop WaveDiagram (a group [D + clk + rst_n] that ungroups itself) and optionally set D's Shape Data under DeferRecalc; the ref is D
    "wave_diagram": (("master", "page", "x", "y"), ("data",), (), True),
    # the live lane of diagram D in 1-based `row` (top = 1); produces a ref
    "wave_lane": (("diagram", "row"), (), ("diagram",), True),
    # the lane's own menu action on a click-like selection: a new lane (all 0, as long as the longest lane) `where` = below | above `lane`
    "wave_lane_add": (("lane", "where"), (), ("lane",), True),
    # soft delete (the lane's own menu action); the lane stays, invisible, until `wave_sweep`
    "wave_lane_delete": (("lane",), (), ("lane",), False),
    # delete the soft-deleted lanes of diagram D and the cells the headless list engine ejected from them
    "wave_sweep": (("diagram",), (), ("diagram",), False),
    # the cell at 0-based `index` of a lane (left to right); produces a ref
    "wave_cell": (("lane", "index"), (), ("lane",), True),
    # name + lane Shape Data (under DeferRecalc) + exactly len(cells) cells ([value, label, node] each): grows with the last cell's own
    # InsNext, shrinks from the right, then writes every cell's Value / Label / Node
    "wave_lane_fill": (("lane", "cells"), ("name", "data", "durs", "halves"), ("lane",), False),
    # Shape Data edit under Application.DeferRecalc (Unit / NameCol / Period / Phase: a plain edit ejects the cells from their lists)
    "set_data_deferred": (("shape", "data"), (), ("shape",), False),
    # insert one cycle into a lane at column `index` (0-based; index = number of cycles appends): the new cell copies the previous
    # cell (the first one when index = 0), by firing the block's own InsNext / InsPrev action
    "insert_cycle": (("lane", "index"), (), ("lane",), False),
    "send_to_back": (("shape",), (), ("shape",), False),
    # the shape's own path: Geometry section 0 replaced by `rows`, each [T, X, Y] with T "M" (MoveTo) / "L" (LineTo) and X / Y a
    # number (inches) or a ShapeSheet formula in the shape's local frame; the master's other Geometry sections are hidden (an elbow
    # arrow, a time ruler's axis and ticks)
    "geometry": (("shape", "rows"), (), ("shape",), False),
    # edit-in-place ops (block edit commands): move = set the shape's centre (inches, page y up) and optionally its size (the centre stays the
    # pin, glued connectors follow); set_cells = ShapeSheet cell -> formula on an existing shape; set_line = a connector's look (same fields as
    # connect); unlink = remove the shape's page hyperlink; layer_set = put the shape on exactly this layer (off every other one)
    "move": (("shape", "x", "y"), ("w", "h"), ("shape",), False),
    "set_cells": (("shape", "cells"), (), ("shape",), False),
    "set_line": (("shape",), ("line_weight_pt", "line_pattern", "line_color", "end_arrow"), ("shape",), False),
    "unlink": (("shape",), (), ("shape",), False),
    "layer_set": (("shape", "layer"), (), ("shape",), False),
    "container_add": (("container", "shape"), (), ("container", "shape"), False),
    "delete": (("shape",), (), ("shape",), False),
    "add_page": (("name", "width", "height"), (), (), False),   # name "" keeps Visio's default page name
    "set_page_size": (("page", "width", "height"), (), (), False),   # page: 1-based index, inches
    # cells of the page's own sheet: name -> number (the line-jump cells of the Page Layout section)
    "set_page_cells": (("page", "cells"), (), (), False),
}
KINDS = tuple(_SPEC)
# kinds whose name / layer / page_name must be a non-empty string (wave_lane_fill name is optional and may be "")
_STRICT_NAME = ("layer_add", "cp_add", "layer_assign", "layer_set", "hyperlink")


class Ops:
    def __init__(self) -> None:
        self.ops: list = []
        self._refs: set = set()
        self._n = 0

    def add(self, kind: str, **kw) -> str:
        """Append an op and return its ref ("r1", "r2", ...).

        Every op gets a ref (so numbering is stable); only drop/connect create shapes.
        Any shape-naming field accepts an int id or an earlier ref string.
        """
        if kind not in _SPEC:
            raise ValueError(f"unknown op kind: {kind}")
        req, opt, shape_fields, _ = _SPEC[kind]
        for k in kw:
            if k not in req and k not in opt:
                raise ValueError(f"{kind}: unexpected field {k!r}")
        for k in req:
            if k not in kw:
                raise ValueError(f"{kind}: missing field {k!r}")
        for k in shape_fields:
            v = kw[k]
            if isinstance(v, bool) or not isinstance(v, (int, str)):
                raise ValueError(f"{kind}: {k} must be an int id or ref, got {v!r}")
            if isinstance(v, str) and v not in self._refs:
                raise ValueError(f"{kind}: undefined ref {v!r}")
        for fld in ("index", "keep", "row"):
            if kind in ("list_insert", "wave_cell", "insert_cycle") and fld in kw:
                i = kw[fld]
                if isinstance(i, bool) or not isinstance(i, int) or i < 0:
                    raise ValueError(f"{kind}: {fld} must be an int >= 0, got {i!r}")
        self._check_values(kind, kw)
        self._n += 1
        ref = f"r{self._n}"
        self._refs.add(ref)
        self.ops.append({"kind": kind, "ref": ref, **kw})
        return ref

    @staticmethod
    def _check_values(kind: str, kw: dict) -> None:
        def bad(f):
            raise ValueError(f"{kind}: bad {f}: {kw[f]!r}")
        def num(v):
            return isinstance(v, (int, float)) and not isinstance(v, bool)
        for f in ("name", "layer", "page_name"):
            if f in kw and kind in _STRICT_NAME and (not isinstance(kw[f], str) or not kw[f].strip()):
                bad(f)
        if kind == "hyperlink" and "address" in kw and (not isinstance(kw["address"], str) or not kw["address"].strip()):
            bad("address")
        if kind == "cp_add":
            # fy inside the shape's height; fx may lie LEFT of the shape (fx < 0): a span starting in a lane's lead, before its first
            # cell, glues to a point left of that cell
            if not (num(kw["fx"]) and -1000 <= kw["fx"] <= 1):
                bad("fx")
            if not (num(kw["fy"]) and 0 <= kw["fy"] <= 1):
                bad("fy")
            for f in ("dx", "dy"):
                if f in kw and (isinstance(kw[f], bool) or kw[f] not in (-1, 0, 1)):
                    bad(f)
        if kind == "layer_add":
            if isinstance(kw["page"], bool) or not isinstance(kw["page"], int) or kw["page"] < 1:
                bad("page")
            for f in ("visible", "printable"):
                if f in kw and not isinstance(kw[f], bool):
                    bad(f)
        if kind in ("connect", "set_line"):
            if "line_weight_pt" in kw and not (num(kw["line_weight_pt"]) and kw["line_weight_pt"] > 0):
                bad("line_weight_pt")
            if "line_pattern" in kw and (isinstance(kw["line_pattern"], bool) or kw["line_pattern"] not in (1, 2)):
                bad("line_pattern")
            if "line_color" in kw and not (isinstance(kw["line_color"], str) and re.fullmatch(r"#[0-9a-fA-F]{6}", kw["line_color"])):
                bad("line_color")
            if "end_arrow" in kw and (isinstance(kw["end_arrow"], bool) or not isinstance(kw["end_arrow"], int)
                                      or not 0 <= kw["end_arrow"] <= 45):
                bad("end_arrow")

    def to_json(self) -> str:
        return json.dumps({"ops": self.ops}, indent=2, sort_keys=True)
