"""The audit model (visiowork.model.Document) read straight from a .vsdx package: what `com.read` reports, from the saved XML.

It mirrors vw.ps1's ReadPage (top-level shapes, Shape Data, User cells, style, pin / size / loc, connector route, layers, first
hyperlink, containers and list order, connects), taking each cell's cached value (local, else the master's). A Visio-saved document
has fresh caches; a generated package carries the values the generator wrote (formulas it left to Visio keep the master's cached
value, and a dynamic connector has no route until Visio routes it: `verts` is then empty, which the route rules report as unchecked).
It costs milliseconds per page, against ~0.08 s per shape for a COM read."""
from __future__ import annotations

import math
import re

from visiowork.model import Connect, Container, Document, Page, Shape
from visiowork.vsdx.effective import Package, load, raw_cells
from visiowork.vsdx.view import ShapeView
from visiowork.vsdx.xml import V

_DEP = re.compile(r"DEPENDSON\((\d+),(.*?)(?=DEPENDSON\(|$)")
_SHEET = re.compile(r"Sheet\.(\d+)!")
_PART_END = {"9": "begin", "12": "end"}


class Source:
    """The package page a model Page was read from. A copy of the model shares it (a Package is read-only)."""

    def __init__(self, pkg: Package, index: int) -> None:
        self.pkg, self.index = pkg, index

    def __deepcopy__(self, memo):
        return self


def _values(pkg: Package, s, mid) -> dict:
    """key -> cached value string (raw_cells keys), the master's under the shape's own; locally deleted rows drop out."""
    base: dict = {}
    m = s.get("Master")
    if m is not None:
        base = {k: c.get("V") for k, c in pkg.master_cells(pkg.masters[m][2]).items()}
    elif s.get("MasterShape") is not None and mid is not None:
        base = {k: c.get("V") for k, c in pkg.master_cells(pkg.masters[mid][1][s.get("MasterShape")]).items()}
    out = dict(base)
    for k, c in raw_cells(s).items():
        if c.get("V") is not None or k not in out:
            out[k] = c.get("V")
    for k in [k for k in out if k.endswith("/__del__")]:
        pre = k[: -len("__del__")]
        for kk in [kk for kk in out if kk.startswith(pre)]:
            del out[kk]
    return out


_GEOM = ("PinX", "PinY", "Width", "Height", "LocPinX", "LocPinY", "Angle", "BeginX", "BeginY", "EndX", "EndY")


def _geometry(pkg: Package, s, vals: dict) -> None:
    """The xform cells evaluated in the shape's own context (a generated package caches the master's values for the formulas it
    leaves to Visio, e.g. LocPinX = Width*0.5 of a resized instance); a formula the evaluator cannot resolve keeps its cache."""
    m = pkg.masters[s.get("Master")][2] if s.get("Master") is not None else None
    view = ShapeView(None, s, m)
    for c in _GEOM:
        if vals.get(c) is None:
            continue
        try:
            vals[c] = repr(float(view.value(c)))
        except (ValueError, TypeError, KeyError, ZeroDivisionError, RecursionError):
            pass


def _num(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _units(pkg: Package, s, mid) -> dict:
    """key -> the cell's U (unit) attribute, the master's under the shape's own (as `_values`): "STR" marks a string result."""
    base: dict = {}
    m = s.get("Master")
    if m is not None:
        base = {k: c.get("U") for k, c in pkg.master_cells(pkg.masters[m][2]).items()}
    elif s.get("MasterShape") is not None and mid is not None:
        base = {k: c.get("U") for k, c in pkg.master_cells(pkg.masters[mid][1][s.get("MasterShape")]).items()}
    for k, c in raw_cells(s).items():
        if c.get("V") is not None or k not in base:
            base[k] = c.get("U")
    return base


def _str(v) -> str:
    """A value as Visio's ResultStr prints a plain number (no trailing zeros), text as is."""
    if v is None:
        return ""
    try:
        f = float(v)
    except ValueError:
        return v
    if not math.isfinite(f):
        return v
    return str(int(f)) if f == int(f) and abs(f) < 1e15 else repr(f)


def _rows(vals: dict, sec: str) -> list:
    """Row keys of a section in document order: [(row key, {cell: value})]."""
    out: dict = {}
    pre = sec + "/"
    for k, v in vals.items():
        if k.startswith(pre) and not k.startswith(pre + "/"):
            rk, cell = k[len(pre):].rsplit("/", 1)
            out.setdefault(rk, {})[cell] = v
    return list(out.items())


def _hidden(vals: dict, text: str, typ: str) -> bool:
    if typ == "Group":
        return False
    if text and _num(vals.get("HideText")) == 0:
        return False
    fill_on, line_on = _num(vals.get("FillPattern"), 1) != 0, _num(vals.get("LinePattern"), 1) != 0
    geos = sorted({k.split("//")[0].split("/")[0] for k in vals if k.startswith("Geometry")})
    for g in geos:
        if _num(vals.get(f"{g}//NoShow")) != 0:
            continue
        if (fill_on and _num(vals.get(f"{g}//NoFill")) == 0) or (line_on and _num(vals.get(f"{g}//NoLine")) == 0):
            return False
    return True


def _verts(vals: dict) -> list:
    a = _num(vals.get("Angle"))
    px, py, lx, ly = (_num(vals.get(c)) for c in ("PinX", "PinY", "LocPinX", "LocPinY"))
    out = []
    rows = _rows(vals, "Geometry[0]") or _rows(vals, "Geometry")
    for _, r in rows:
        if "X" not in r or "Y" not in r:
            continue
        dx, dy = _num(r["X"]) - lx, _num(r["Y"]) - ly
        out.append((round(px + math.cos(a) * dx - math.sin(a) * dy, 6), round(py + math.sin(a) * dx + math.cos(a) * dy, 6)))
    return out


def _color(v) -> str | None:
    if v is None:
        return None
    if re.fullmatch(r"#[0-9a-fA-F]{6}", v):
        return v.lower()
    return None


def provisional(s) -> bool:
    """A connector glued to a whole shape (walking glue, _WALKGLUE) whose stored route is not Visio's: Visio walks it when it opens the
    file and replaces the route. Once Visio has walked a connector it stores the place of its label (Control row TextPosition, X / Y)
    and the frame it computed (Width / Height with a GUARD formula) on the connector itself; vsdx/recalc.py writes neither for a walking
    connector. Any one of these signs makes the route Visio's. (ConFixedCode is no sign: Visio leaves it out on some connectors.)"""
    cells = raw_cells(s)

    def formula(n):
        c = cells.get(n)
        return ((c.get("F") if c is not None else "") or "").upper()
    if not any(formula(n).startswith("_WALKGLUE(") for n in ("BeginX", "EndX")):
        return False
    return not (any(f"Control/TextPosition/{x}" in cells for x in "XY") or any(formula(n).startswith("GUARD(") for n in ("Width", "Height")))


def _page(pkg: Package, index: int, page_el, root) -> Page:
    ps = page_el.find(V + "PageSheet")
    pv = {k: c.get("V") for k, c in raw_cells(ps).items()} if ps is not None else {}
    layer_names: dict = {}
    layers: dict = {}
    for rk, r in _rows(pv, "Layer"):
        if "__del__" in r:
            continue
        name = r.get("Name") or ""
        layer_names[rk] = name
        if name:
            layers[name] = {"visible": _num(r.get("Visible"), 1) != 0, "printable": _num(r.get("Print"), 1) != 0}
    pg = Page(index, page_el.get("NameU") or page_el.get("Name") or "", round(_num(pv.get("PageWidth")), 6),
              round(_num(pv.get("PageHeight")), 6), layers=layers)
    pg.__dict__["_source"] = Source(pkg, index)             # what vsdx/drawn.py reads the drawn geometry from (not part of the model)
    box = root.find(V + "Shapes")
    tops = box.findall(V + "Shape") if box is not None else []
    rich = any(n != "Connector" for n in layers)
    by_id = {s.get("ID"): s for s in tops}
    for s in tops:
        mid = s.get("Master")
        vals = _values(pkg, s, mid)
        _geometry(pkg, s, vals)
        t = s.find(V + "Text")
        if t is None and mid is not None:
            t = pkg.masters[mid][2].find(V + "Text")
        text = "".join(t.itertext()).replace("\r\n", "\n").rstrip("\n") if t is not None else ""
        name = s.get("NameU") or s.get("Name")
        if name is None and mid is not None:
            name = pkg.masters[mid][2].get("NameU") or pkg.masters[mid][0]
            name = f"{name}.{s.get('ID')}"
        units = _units(pkg, s, mid)

        def text_or_num(sec, rk, v):           # a string cell ("00", "0a": labels) as written, a number as ResultStr prints it
            return (v or "") if units.get(f"{sec}/{rk}/Value") == "STR" else _str(v)
        data = {}
        for rk, r in _rows(vals, "Property"):
            data[rk] = repr(_num(r.get("Value"))) if _num(r.get("Type")) == 2 else text_or_num("Property", rk, r.get("Value"))
        user = {rk: text_or_num("User", rk, r.get("Value")) for rk, r in _rows(vals, "User")}
        one_d = vals.get("BeginX") is not None and s.get("Type") != "Group" and _num(vals.get("ObjType"), 0) != 1
        one_d = one_d and (raw_cells(s).get("BeginX") is not None or mid is not None)
        style = {c: _color(vals.get(c)) or _str(vals.get(c)) for c in ("LineColor", "LineWeight", "LinePattern", "FillForegnd",
                                                                          "FillPattern") if vals.get(c) is not None}
        sh = Shape(int(s.get("ID")), name or "", pkg.masters[mid][0] if mid else None, text, data, user,
                   (round(_num(vals.get("PinX")), 6), round(_num(vals.get("PinY")), 6)),
                   (round(_num(vals.get("Width")), 6), round(_num(vals.get("Height")), 6)), bool(one_d), index,
                   _hidden(vals, text, s.get("Type") or "Shape"), style,
                   (round(_num(vals.get("LocPinX")), 6), round(_num(vals.get("LocPinY")), 6)))
        if one_d:
            sh.dynamic = any(k == "ConFixedCode" for k in vals) or (mid is not None and pkg.masters[mid][0] == "Dynamic connector")
            # a dynamic connector Visio never routed has no Geometry of its own: the master's cached bend is a placeholder
            unrouted = sh.dynamic and not any(k.startswith("Geometry") for k in raw_cells(s))
            sh.verts = [] if unrouted else _verts(vals)
            if sh.verts and provisional(s):
                sh.verts, sh.walk = [], sh.verts
            if rich:
                sh.line = {k: v for k, v in (("weight_pt", round(_num(vals.get("LineWeight")) * 72, 4)),
                                              ("pattern", int(_num(vals.get("LinePattern")))),
                                              ("color", _color(vals.get("LineColor"))),
                                              ("end_arrow", int(_num(vals.get("EndArrow"))))) if v is not None}
        lm = vals.get("LayerMember") or ""
        if rich and lm:
            sh.layers = [layer_names.get(x, x) for x in lm.split(";") if x != ""]
        if rich:
            for _, r in _rows(vals, "Hyperlink"):
                sub = r.get("SubAddress") or ""
                if sub:
                    sh.link = sub
                    break
        pg.shapes[sh.id] = sh
        if user.get("msvStructureType") in ("Container", "List"):
            rel = (raw_cells(s).get("Relationships").get("F") if raw_cells(s).get("Relationships") is not None else "") or ""
            members = [int(x) for m in _DEP.finditer(rel) if m.group(1) in ("1", "2") for x in _SHEET.findall(m.group(2))]
            kind = "list" if user.get("msvStructureType") == "List" else "plain"
            pg.containers[sh.id] = Container(sh.id, kind, members, int(_num(user.get("msvSDListDirection"))) if kind == "list" else None)
    for c in pg.containers.values():
        if c.kind == "list":
            _order_list(pg, c)
        else:
            c.members.sort()
    for c in root.findall(V + "Connects/" + V + "Connect"):
        end = _PART_END.get(c.get("FromPart"))
        if end is None:
            continue
        cid, to = int(c.get("FromSheet")), int(c.get("ToSheet"))
        cp = None
        tc = c.get("ToCell") or ""
        if tc.startswith("Connections."):
            cp = tc.split(".")[1]
            cp = None if cp in ("X", "Y") else cp
        x = y = None
        el = by_id.get(str(cid))
        if el is not None:
            cv = _values(pkg, el, el.get("Master"))
            _geometry(pkg, el, cv)
            bx, by = ("BeginX", "BeginY") if end == "begin" else ("EndX", "EndY")
            x, y = round(_num(cv.get(bx)), 6), round(_num(cv.get(by)), 6)
        ns = False
        tgt = pg.shapes.get(to)
        if cp and tgt is not None:
            ns = _num(tgt.user.get(f"ns_{cp}")) != 0
        pg.connects.append(Connect(cid, end, to, cp, ns, x, y))
    return pg


def _order_list(pg: Page, c: Container) -> None:
    """List members in visual order (the COM reader's OrderedBlocks), 1-D members after them by id."""
    d = c.direction or 0
    items = []
    for i, mid in enumerate(c.members):
        s = pg.shapes.get(mid)
        if s is None or s.one_d:
            continue
        x0, y0, x1, y1 = s.bbox()
        key = {0: x0, 1: -x0 - (x1 - x0), 2: -y1}.get(d, y1 - (y1 - y0))
        items.append((round(key, 4), round(x1 - x0, 4), i, mid))
    oned = sorted(m for m in c.members if m in pg.shapes and pg.shapes[m].one_d)
    c.members = [x[3] for x in sorted(items)] + oned


def read(src, page: int | None = None) -> Document:
    """Document model of a .vsdx (path or bytes); `page` (1-based) reads only that page, like `com.read(path, page)`."""
    pkg = load(src)                 # parsed once per process for the same bytes
    pages = []
    for i, (p, root) in enumerate(pkg.pages, 1):
        if page is None or page == i:
            pages.append(_page(pkg, i, p, root))
    return Document(src if isinstance(src, str) else "", pages)


__all__ = ["read"]
