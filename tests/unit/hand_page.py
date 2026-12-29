"""A .vsdx as a person's Visio saves it, written part by part with the standard library: nothing in it comes from visiowork (own masters
Box, Plain, Dynamic connector; styles; a page scale). Neutral names only.

    d = HandDoc(); p = d.page("Overview")
    a = p.box(2, 5, 1.5, 0.8, "pipe_core"); b = p.box(6, 5, 1.5, 0.8, "check_unit")
    p.line((2.75, 5), (5.25, 5), "data", begin=(a, 2), end=(b, 1))
    d.save(path)

Coordinates are drawing inches. Every shape stores all its cells. `HandDoc(inherit=True)` writes a shape as Visio does: only what differs from
its master, whose outline, connection points and text place are formulas of its size (a computed cell Visio refreshes: F="Inh").
`HandDoc(theme=font)`: the style sheets' font is the theme's."""
from __future__ import annotations

import io
import math
import zipfile
from xml.sax.saxutils import escape, quoteattr

NS = 'xmlns="http://schemas.microsoft.com/office/visio/2012/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
REL = "http://schemas.microsoft.com/visio/2010/relationships/"
HEAD = '<?xml version="1.0" encoding="utf-8"?>\n'
# connection points of a box: X1 left, X2 right, X3 top, X4 bottom (as fractions of the size)
SIDES = ((0, .5), (1, .5), (.5, 1), (.5, 0))
MASTERS = {"Box": "2", "Plain": "3", "Dynamic connector": "4"}


def _cells(d: dict) -> str:
    out = []
    for k, v in d.items():
        f = ""
        if isinstance(v, tuple):
            v, f = v[0], f" F={quoteattr(v[1])}"
        out.append(f'<Cell N="{k}" V={quoteattr(str(v))}{f}/>')
    return "".join(out)


def _rect(w, h, nofill=0) -> str:
    pts = [(0, 0), (w, 0), (w, h), (0, h), (0, 0)]
    return geometry(pts, nofill)


def geometry(pts, nofill=0, ix=0, noline=0, rows_of_master=0) -> str:
    """`pts`: points of a polygon, or whole rows ("ArcTo", {"X": .., "Y": .., "A": ..}). `rows_of_master`: how many rows the master's section
    has; those the shape does not use are deleted, as Visio writes it."""
    typed = [q if isinstance(q[0], str) else ("LineTo" if i else "MoveTo", {"X": q[0], "Y": q[1]}) for i, q in enumerate(pts)]
    rows = "".join(f'<Row T="{t}" IX="{i + 1}">{_cells(c)}</Row>' for i, (t, c) in enumerate(typed))
    rows += "".join(f'<Row T="LineTo" IX="{i}" Del="1"/>' for i in range(len(pts) + 1, rows_of_master + 1))
    return f'<Section N="Geometry" IX="{ix}">{_cells({"NoFill": nofill, "NoLine": noline, "NoShow": 0})}{rows}</Section>'


def _char(font, size, bold=0) -> str:
    return f'<Section N="Character"><Row IX="0">{_cells({"Font": font, "Size": size / 72, "Style": bold})}</Row></Section>'


def _points(points, w, h, names=None) -> str:
    return "".join(f'<Row {f"N={quoteattr(names[i])}" if names else f"IX={quoteattr(str(i))}"} T="Connection">'
                   f'{_cells({"X": (a * w, f"Width*{a}"), "Y": (b * h, f"Height*{b}")})}</Row>' for i, (a, b) in enumerate(points))


# what the masters of an inheriting document give their shapes, beside place and size
GIVEN = {"Angle": 0.0, "FlipX": 0, "FlipY": 0, "FillPattern": 1, "LinePattern": 1, "VerticalAlign": 1}
_GIVEN_TEXT = _char("Arial", 8) + '<Section N="Paragraph"><Row IX="0"><Cell N="HorzAlign" V="1"/></Row></Section>'


def _differing(cells: dict) -> dict:
    """The cells a shape of an inheriting document stores: those its master does not give, the pin in its box refreshed."""
    return {k: (v[0], "Inh") if k.startswith("LocPin") and isinstance(v, tuple) else v for k, v in cells.items() if k not in GIVEN or GIVEN[k] != v}


def paragraphs(*rows) -> str:
    """The Paragraph section of a text whose paragraphs differ: a dict of cells each (their text: `runs`)."""
    return '<Section N="Paragraph">' + "".join(f'<Row IX="{i}">{_cells(r)}</Row>' for i, r in enumerate(rows)) + "</Section>"


class HandPage:
    def __init__(self, doc, name, w=11.0, h=8.5, scale=1.0) -> None:
        self.doc, self.name, self.w, self.h, self.scale = doc, name, w, h, scale
        self.xml: dict = {}                    # id -> [open tag + cells, children ids]
        self.tops: list = []
        self.connects: list = []
        self.n = 0
        self.layers: list = []                 # (name, visible)

    def add(self, attrs: str, body: str, text: "str | tuple | None" = None, into: int | None = None) -> int:
        """`text` as a tuple: one string a paragraph, each set by its own Paragraph row."""
        self.n += 1
        self.xml[self.n] = [attrs, body, text, []]
        (self.tops if into is None else self.xml[into][3]).append(self.n)
        return self.n

    # ---- 2-D
    def box(self, x, y, w, h, text="", *, master="Box", font="Arial", size=8, bold=0, fill=1, line=1, angle=0.0, flipx=0, flipy=0, into=None,
            points=SIDES, names=None, geo=None, valign=1, halign=1, more=None, extra="") -> int:
        """A box with its centre at (x, y). `geo`: its outline in local inches; `names`: names of its connection points; `halign` as a tuple:
        the cells of a Paragraph row for each paragraph of a `text` given as a tuple; `font` None: that of the style sheet."""
        cells = {"PinX": x, "PinY": y, "Width": w, "Height": h, "LocPinX": (w / 2, "Width*0.5"), "LocPinY": (h / 2, "Height*0.5"),
                 "Angle": angle, "FlipX": flipx, "FlipY": flipy, "FillPattern": fill, "LinePattern": line, "VerticalAlign": valign, **(more or {})}
        cps = _points(points, w, h, names)
        m = f' Master="{MASTERS[master]}"' if master else ""
        own = not (master and self.doc.inherit)                 # it stores everything itself
        para = paragraphs(*halign) if isinstance(halign, tuple) else paragraphs({"HorzAlign": halign})
        body = _cells(cells if own else _differing(cells)) + \
            (_char(font, size, bold) if text and font and (own or (font, size, bold) != ("Arial", 8, 0)) else "") + (para if own or halign != 1 else "") + \
            (f'<Section N="Connection">{cps}</Section>' if cps and (own or points != SIDES or names) else "") + \
            (geometry(geo, rows_of_master=5 if master else 0) if geo else _rect(w, h) if own else "") + extra
        return self.add(f'Type="Shape"{m} LineStyle="3" FillStyle="3" TextStyle="3"', body, text, into)

    def note(self, x, y, w, h, text, **kw) -> int:
        """A text without a box."""
        return self.box(x, y, w, h, text, master=None, fill=0, line=0, points=(), **kw)

    def group(self, x, y, w, h, *, angle=0.0, flipx=0, flipy=0, into=None, text="") -> int:
        """A group; its children are drawn into it (`into=`) in its own coordinates (0, 0) .. (w, h)."""
        cells = {"PinX": x, "PinY": y, "Width": w, "Height": h, "LocPinX": w / 2, "LocPinY": h / 2, "Angle": angle, "FlipX": flipx,
                 "FlipY": flipy, "VerticalAlign": 0}
        return self.add('Type="Group" LineStyle="3" FillStyle="3" TextStyle="3"', _cells(cells), text, into)

    # ---- 1-D
    def line(self, a, b, text="", *, begin=None, end=None, via=(), font="Arial", size=8, bold=0, txt=None, txtw=None, txtangle=None, into=None,
             shift=(0.0, 0.0), loc=0.5, master="Dynamic connector", geo=None, fill=0, pattern=1, more=None, halign=1, txth=None) -> int:
        """A 1-D shape from a to b. Straight: turned by Angle, its text at `txt` (page point, default the middle) kept level. `via`: the
        bends of a connector (Angle 0, the box spans the ends). `begin` / `end`: (box id, connection point number or name, or "pin").
        `shift`: moves the Pin away from where the ends put it. `loc`: LocPinX as a share of the width."""
        (ax, ay), (bx, by) = a, b
        if via:
            w, h = bx - ax, by - ay
            ang, lx, ly = 0.0, w / 2, h / 2
            pin = ((ax + bx) / 2, (ay + by) / 2)
            pts = [(x - ax, y - ay) for x, y in (a, *via, b)]
        else:
            w, h, ang = math.dist(a, b), 0.0, math.atan2(by - ay, bx - ax)
            lx, ly = w * loc, 0.0
            pin = (ax + (bx - ax) * loc, ay + (by - ay) * loc)
            pts = geo or [(0, 0), (w, 0)]
            if geo:
                h = max(y for _, y in geo)
                ly = h / 2
        tx, ty = txt or ((ax + bx) / 2, (ay + by) / 2)
        dx, dy = tx - pin[0], ty - pin[1]                       # page -> local
        lx2, ly2 = dx * math.cos(-ang) - dy * math.sin(-ang) + lx, dx * math.sin(-ang) + dy * math.cos(-ang) + ly
        ta = -ang if txtangle is None else txtangle
        th = txth or size / 72 * 1.2 + 0.11
        cells = {"PinX": pin[0] + shift[0], "PinY": pin[1] + shift[1], "Width": w, "Height": h, "LocPinX": lx, "LocPinY": ly, "Angle": ang,
                 "BeginX": ax, "BeginY": ay, "EndX": bx, "EndY": by, "LinePattern": pattern, "FillPattern": fill,
                 "TxtPinX": lx2, "TxtPinY": ly2, "TxtWidth": txtw if txtw else (1.0, "MAX(TEXTWIDTH(TheText),5*Char.Size)"), "TxtHeight": th,
                 "TxtLocPinX": (txtw or 1.0) / 2, "TxtLocPinY": th / 2, "TxtAngle": ta, **(more or {})}
        m = f' Master="{MASTERS[master]}"' if master else ""
        if master and self.doc.inherit:
            cells = {k: v for k, v in cells.items() if k not in ("Angle", "LinePattern") or v != GIVEN[k]}
        para = paragraphs(*halign) if isinstance(halign, tuple) else paragraphs({"HorzAlign": halign})
        body = _cells(cells) + (_char(font, size, bold) if text else "") + para + geometry(pts, 0 if fill else 1, rows_of_master=3 if master else 0)
        sid = self.add(f'Type="Shape"{m} LineStyle="3" FillStyle="3" TextStyle="3"', body, text, into)
        for spec, part, cell in ((begin, 9, "BeginX"), (end, 12, "EndX")):
            if spec is not None:
                to, cp = spec if isinstance(spec, tuple) else (spec, "pin")
                tc, tp = ("PinX", 3) if cp == "pin" else (f"Connections.X{cp}", 99 + cp) if isinstance(cp, int) else (f"Connections.{cp}.X", 100)
                self.connects.append(f'<Connect FromSheet="{sid}" FromCell="{cell}" FromPart="{part}" ToSheet="{to}" ToCell="{tc}" ToPart="{tp}"/>')
        return sid

    def arrow(self, a, b, text="", thick=0.4, **kw) -> int:
        """A block arrow: a 1-D shape that is a closed, filled outline."""
        w, t = math.dist(a, b), thick
        geo = [(0, t * .25), (w - t * .6, t * .25), (w - t * .6, 0), (w, t / 2), (w - t * .6, t), (w - t * .6, t * .75), (0, t * .75), (0, t * .25)]
        return self.line(a, b, text, geo=geo, fill=1, master=None, txtw=kw.pop("txtw", w), **kw)

    def _shape(self, sid) -> str:
        attrs, body, text, kids = self.xml[sid]
        if isinstance(text, tuple):
            t = "<Text>" + "".join(f'<pp IX="{i}"/>{escape(x)}\n' for i, x in enumerate(text)) + "</Text>"
        else:
            t = f"<Text>{escape(text)}\n</Text>" if text else ""
        k = f'<Shapes>{"".join(self._shape(i) for i in kids)}</Shapes>' if kids else ""
        return f'<Shape ID="{sid}" {attrs}>{body}{t}{k}</Shape>'

    def contents(self) -> str:
        c = f'<Connects>{"".join(self.connects)}</Connects>' if self.connects else ""
        s = f'<Shapes>{"".join(self._shape(i) for i in self.tops)}</Shapes>' if self.tops else ""
        return f'{HEAD}<PageContents {NS} xml:space="preserve">{s}{c}</PageContents>'

    def sheet(self) -> str:
        rows = "".join(f'<Row IX="{i}">{_cells({"Name": n, "Visible": v, "Print": v})}</Row>' for i, (n, v) in enumerate(self.layers))
        return _cells({"PageWidth": self.w, "PageHeight": self.h, "PageScale": self.scale, "DrawingScale": 1}) + \
            (f'<Section N="Layer">{rows}</Section>' if rows else "")


class HandDoc:
    def __init__(self, inherit: bool = False, theme: str | None = None) -> None:
        self.pages: list = []
        self.inherit, self.theme = inherit, theme

    def page(self, name="Overview", w=11.0, h=8.5, scale=1.0) -> HandPage:
        self.pages.append(HandPage(self, name, w, h, scale))
        return self.pages[-1]

    def parts(self) -> dict:
        def rels(items):
            return HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + \
                "".join(f'<Relationship Id="rId{i + 1}" Type="{t}" Target="{x}"/>' for i, (t, x) in enumerate(items)) + "</Relationships>"
        n = len(self.pages)
        ct = [("/visio/document.xml", "drawing.main"), ("/visio/masters/masters.xml", "masters"), ("/visio/pages/pages.xml", "pages")]
        ct += [(f"/visio/masters/master{i}.xml", "master") for i in (1, 2, 3)] + [(f"/visio/pages/page{i + 1}.xml", "page") for i in range(n)]
        out = {"[Content_Types].xml": HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
               '<Default Extension="xml" ContentType="application/xml"/>'
               + "".join(f'<Override PartName="{p}" ContentType="application/vnd.ms-visio.{t}+xml"/>' for p, t in ct) + "</Types>"}
        out["_rels/.rels"] = rels([(REL + "document", "visio/document.xml")])
        style = _cells({"LinePattern": 1, "LineWeight": 0.01, "FillPattern": 1, "LeftMargin": 4 / 72, "RightMargin": 4 / 72, "TopMargin": 4 / 72,
                        "BottomMargin": 4 / 72, "VerticalAlign": 1}) + _char("Themed" if self.theme else "Calibri", 12)
        if self.theme:
            out["visio/theme/theme1.xml"] = f'{HEAD}<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:themeElements>' \
                f'<a:fontScheme name="t"><a:minorFont><a:latin typeface={quoteattr(self.theme)}/></a:minorFont></a:fontScheme></a:themeElements></a:theme>'
        out["visio/document.xml"] = f'{HEAD}<VisioDocument {NS}><StyleSheets><StyleSheet ID="0" NameU="No Style">{style}</StyleSheet>' \
            '<StyleSheet ID="3" NameU="Normal" LineStyle="0" FillStyle="0" TextStyle="0"/></StyleSheets></VisioDocument>'
        out["visio/_rels/document.xml.rels"] = rels([(REL + "masters", "masters/masters.xml"), (REL + "pages", "pages/pages.xml")])
        out["visio/masters/masters.xml"] = f'{HEAD}<Masters {NS}>' + "".join(
            f'<Master ID="{i}" NameU="{nm}" Name="{nm}"><Rel r:id="rId{k + 1}"/></Master>' for k, (nm, i) in enumerate(MASTERS.items())) + "</Masters>"
        out["visio/masters/_rels/masters.xml.rels"] = rels([(REL + "master", f"master{i}.xml") for i in (1, 2, 3)])
        xf = {"PinX": .5, "PinY": .5, "Width": 1, "Height": 1, "LocPinX": (.5, "Width*0.5"), "LocPinY": (.5, "Height*0.5"), "Angle": 0}
        conn = {**xf, "BeginX": 0, "BeginY": 0, "EndX": 1, "EndY": 1, "ObjType": 2}
        for k, (nm, cells) in enumerate((("Box", xf), ("Plain", xf), ("Dynamic connector", conn))):
            geo = geometry([(0, 0), (0, 1), (1, 1)], 1) if k == 2 else _rect(1, 1)
            if self.inherit and k < 2:
                size = ((0, 0), (1, 0), (1, 1), (0, 1), (0, 0))
                geo = geometry([("LineTo" if i else "MoveTo", {"X": (a, f"Width*{a}"), "Y": (b, f"Height*{b}")}) for i, (a, b) in enumerate(size)])
                geo = _GIVEN_TEXT + f'<Section N="Connection">{_points(SIDES, 1, 1)}</Section>' + geo
                cells = {**cells, **GIVEN}
            out[f"visio/masters/master{k + 1}.xml"] = f'{HEAD}<MasterContents {NS}><Shapes><Shape ID="5" NameU="{nm}" Type="Shape" LineStyle="3" ' \
                f'FillStyle="3" TextStyle="3">{_cells(cells)}{geo}</Shape></Shapes></MasterContents>'
        out["visio/pages/pages.xml"] = f'{HEAD}<Pages {NS}>' + "".join(
            f'<Page ID="{i}" NameU={quoteattr(p.name)} Name={quoteattr(p.name)}><PageSheet LineStyle="0" FillStyle="0" TextStyle="0">{p.sheet()}'
            f'</PageSheet><Rel r:id="rId{i + 1}"/></Page>' for i, p in enumerate(self.pages)) + "</Pages>"
        out["visio/pages/_rels/pages.xml.rels"] = rels([(REL + "page", f"page{i + 1}.xml") for i in range(n)])
        for i, p in enumerate(self.pages):
            out[f"visio/pages/page{i + 1}.xml"] = p.contents()
            out[f"visio/pages/_rels/page{i + 1}.xml.rels"] = rels([(REL + "master", f"../masters/master{k}.xml") for k in (1, 2, 3)])
        return out

    def data(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, t in self.parts().items():
                z.writestr(n, t)
        return buf.getvalue()

    def save(self, path) -> str:
        with open(path, "wb") as f:
            f.write(self.data())
        return str(path)
