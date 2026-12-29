"""ShapeSheet XML helpers over stdlib ElementTree (the .vsdx 2012 schema): cells, sections, rows, text."""
from __future__ import annotations

import posixpath
import xml.etree.ElementTree as ET

NS = "http://schemas.microsoft.com/office/visio/2012/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PRNS = "http://schemas.openxmlformats.org/package/2006/relationships"
V = "{%s}" % NS
RID = "{%s}id" % RNS
ET.register_namespace("", NS)
ET.register_namespace("r", RNS)


def part_name(source: str, target: str | None) -> str:
    """The part of the package a relationship of part `source` leads to. A target is relative to the folder of `source`, or absolute
    (`/visio/pages/page1.xml`); a part's name has no leading slash here."""
    return posixpath.normpath(posixpath.join("/", source.rsplit("/", 1)[0], target or "")).lstrip("/")


def rels(z, source: str) -> dict:
    """{relationship id: part name} of part `source` of the open package `z` (a ZipFile)."""
    d, f = source.rsplit("/", 1)
    name = f"{d}/_rels/{f}.rels"
    if name not in z.namelist():
        return {}
    return {r.get("Id"): part_name(source, r.get("Target")) for r in ET.fromstring(z.read(name)).findall("{%s}Relationship" % PRNS)}


# a shape's children are written in this order (the schema's sequence): cells, triggers, sections, Text, Data, ForeignData, Shapes
_ORDER = {V + "Cell": 0, V + "Trigger": 1, V + "Section": 2, V + "Text": 3, V + "Data1": 4, V + "Data2": 4, V + "Data3": 4,
          V + "ForeignData": 5, V + "Shapes": 6}

# Visio's single-row ShapeSheet sections: Visio always writes the cells of one group next to each other (checked against
# every COM-built fixture by test_vsdx_backend). A group split by other cells (e.g. ShapeShdwShow after LinePattern) makes
# Visio's RecalcDocument open reset the group's fill cells to Themed (PR #10 finding A): write_shape_cells keeps them together.
CELL_GROUPS = {
    "xform": ("PinX", "PinY", "Width", "Height", "LocPinX", "LocPinY", "Angle", "FlipX", "FlipY", "ResizeMode"),
    "xform1d": ("BeginX", "BeginY", "EndX", "EndY"),
    "event": ("TheData", "TheText", "EventDblClick", "EventXFMod", "EventDrop", "EventMultiDrop"),
    "line": ("LineWeight", "LineColor", "LinePattern", "Rounding", "EndArrowSize", "BeginArrow", "EndArrow", "LineCap",
             "BeginArrowSize", "LineColorTrans", "CompoundType"),
    "fill": ("FillForegnd", "FillBkgnd", "FillPattern", "ShdwForegnd", "ShdwPattern", "FillForegndTrans", "FillBkgndTrans",
             "ShdwForegndTrans", "ShapeShdwType", "ShapeShdwOffsetX", "ShapeShdwOffsetY", "ShapeShdwObliqueAngle",
             "ShapeShdwScaleFactor", "ShapeShdwBlur", "ShapeShdwShow"),
    "txtxform": ("TxtPinX", "TxtPinY", "TxtWidth", "TxtHeight", "TxtLocPinX", "TxtLocPinY", "TxtAngle"),
    "textblock": ("LeftMargin", "RightMargin", "TopMargin", "BottomMargin", "VerticalAlign", "TextBkgnd", "DefaultTabStop",
                  "TextDirection", "TextBkgndTrans"),
    "protection": ("LockWidth", "LockHeight", "LockMoveX", "LockMoveY", "LockAspect", "LockDelete", "LockBegin", "LockEnd",
                   "LockRotate", "LockCrop", "LockVtxEdit", "LockTextEdit", "LockFormat", "LockGroup", "LockCalcWH",
                   "LockSelect", "LockCustProp", "LockFromGroupFormat", "LockThemeColors", "LockThemeEffects",
                   "LockThemeConnectors", "LockThemeFonts", "LockThemeIndex", "LockReplace", "LockVariation"),
    "misc": ("NoObjHandles", "NonPrinting", "NoCtlHandles", "NoAlignBox", "UpdateAlignBox", "HideText", "DynFeedback",
             "GlueType", "WalkPreference", "BegTrigger", "EndTrigger", "ObjType", "Comment", "IsDropSource",
             "NoLiveDynamics", "LocalizeMerge", "NoProofing", "Calendar", "LangID", "DropOnPageScale"),
    "help": ("HelpTopic", "Copyright"),
    "layout": ("ShapePermeableX", "ShapePermeableY", "ShapePermeablePlace", "ShapeFixedCode", "ShapePlowCode",
               "ShapeRouteStyle", "ShapePlaceDepth", "ConFixedCode", "ConLineJumpCode", "ConLineJumpStyle",
               "ConLineJumpDirX", "ConLineJumpDirY", "ShapePlaceFlip", "ConLineRouteExt", "ShapeSplit", "ShapeSplittable",
               "DisplayLevel", "Relationships", "ShapePlaceStyle"),
    "group": ("SelectMode", "DisplayMode", "IsDropTarget", "IsSnapTarget", "IsTextEditTarget", "DontMoveChildren"),
}
_GROUP_OF = {n: g for g, members in CELL_GROUPS.items() for n in members}


def num(x) -> str:
    """A number as Visio writes it in V (shortest round-trip repr, no trailing .0)."""
    if isinstance(x, bool):
        return "1" if x else "0"
    if isinstance(x, int):
        return str(x)
    if isinstance(x, float):
        if x == int(x) and abs(x) < 1e15:
            return str(int(x))
        return repr(x)
    return str(x)


def _place(parent, el) -> None:
    """Insert `el` into `parent` keeping the schema's element order."""
    rank = _ORDER.get(el.tag, 2)
    for i, ch in enumerate(parent):
        if _ORDER.get(ch.tag, 2) > rank:
            parent.insert(i, el)
            return
    parent.append(el)


def group_cells(shape) -> None:
    """Reorder the shape's own cells so the cells of each CELL_GROUPS group are contiguous, the group at the place of its
    first cell and the cells in their existing order; ungrouped cells keep their place. Idempotent."""
    cells = [c for c in shape if c.tag == V + "Cell"]
    groups: dict = {}
    for c in cells:
        g = _GROUP_OF.get(c.get("N"))
        if g is not None:
            groups.setdefault(g, []).append(c)
    out, done = [], set()
    for c in cells:
        g = _GROUP_OF.get(c.get("N"))
        if g is None:
            out.append(c)
        elif g not in done:
            done.add(g)
            out += groups[g]
    if out == cells:
        return
    first = list(shape).index(cells[0])
    for c in cells:
        shape.remove(c)
    for k, c in enumerate(out):
        shape.insert(first + k, c)


def find_cell(parent, n: str):
    for c in parent.findall(V + "Cell"):
        if c.get("N") == n:
            return c
    return None


def set_cell(parent, n: str, v=None, f: str | None = None, u: str | None = None):
    """Set cell N of a shape / row / page sheet. v = cached value (None keeps it / writes 0 for a new cell); f = formula
    ('' removes it: the value is a constant); u = unit attribute."""
    c = find_cell(parent, n)
    if c is None:
        c = ET.Element(V + "Cell", {"N": n})
        if parent.tag in (V + "Row",):
            parent.append(c)
        else:
            _place(parent, c)
    if v is not None:
        c.set("V", num(v))
    elif c.get("V") is None:
        c.set("V", "0")
    if f is not None:
        if f == "":
            c.attrib.pop("F", None)
        else:
            c.set("F", f)
    if u is not None:
        if u == "":
            c.attrib.pop("U", None)
        else:
            c.set("U", u)
    return c


def section(shape, n: str, ix: str | None = None, create: bool = True):
    for s in shape.findall(V + "Section"):
        if s.get("N") == n and (ix is None or s.get("IX") == ix):
            return s
    if not create:
        return None
    s = ET.Element(V + "Section", {"N": n})
    if ix is not None:
        s.set("IX", ix)
    _place(shape, s)
    return s


def row(sec, n: str | None = None, ix: str | None = None, t: str | None = None, create: bool = True):
    for r in sec.findall(V + "Row"):
        if (n is not None and r.get("N") == n) or (n is None and ix is not None and r.get("IX") == ix):
            return r
    if not create:
        return None
    r = ET.SubElement(sec, V + "Row")
    if n is not None:
        r.set("N", n)
    if ix is not None:
        r.set("IX", ix)
    if t is not None:
        r.set("T", t)
    return r


def set_row_cell(shape, sec: str, rown: str, cell: str, v=None, f=None, u=None):
    return set_cell(row(section(shape, sec), rown), cell, v, f, u)


def get_text(shape) -> str | None:
    t = shape.find(V + "Text")
    return None if t is None else "".join(t.itertext())


def set_text(shape, text: str) -> None:
    """Plain text (Visio stores a trailing newline after the last paragraph); any run markup is dropped."""
    t = shape.find(V + "Text")
    if t is None:
        t = ET.Element(V + "Text")
        _place(shape, t)
    for ch in list(t):
        t.remove(ch)
    t.text = text + "\n" if text else ""


def shapes_box(shape, create: bool = True):
    box = shape.find(V + "Shapes")
    if box is None and create:
        box = ET.Element(V + "Shapes")
        _place(shape, box)
    return box


def iter_shapes(el):
    """Every Shape below `el` (page contents or shape), depth first, in document order."""
    box = el.find(V + "Shapes")
    if box is None:
        return
    for s in box.findall(V + "Shape"):
        yield s
        yield from iter_shapes(s)
