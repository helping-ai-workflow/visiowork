"""What a page SHOWS, read from the stored cells: every shape (nested ones too) with its outline, its text and its ends as page points.

The audit model (vsdx/read.py) keeps top-level shapes with an unrotated box, which is all a generated page needs. A page a person drew
holds groups, rotated and flipped shapes, wrapped text in any font. This reader places all of that on the page, for lint/hand.py.

Coordinates are inches on PAPER: a drawing scale (PageScale / DrawingScale) is applied, so a tolerance means the same on every page;
`Drawn.at(point)` prints a point as Visio's rulers show it. A cell stands for its stored value, which Visio keeps fresh; a cell an
instance leaves to its master is evaluated in the instance's own size where that differs from the master's. Cells found neither on the
shape nor on its master come from the style sheets.

Not modelled: a curve given as NURBS or spline is its chord (never judged as a straight piece), pictures, italics (upright widths),
paragraph indents, text on a shape's own children of another page."""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from functools import cached_property

from visiowork import fontw
from visiowork.vsdx.effective import raw_cells
from visiowork.vsdx.evaluate import evaluate
from visiowork.vsdx.xml import V

_LINE = {"LineWeight", "LineColor", "LinePattern", "LineColorTrans"}
_FILL = {"FillForegnd", "FillBkgnd", "FillPattern", "FillForegndTrans"}
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_SEC = {"user": "User", "prop": "Property", "connections": "Connection", "controls": "Control", "scratch": "Scratch"}
LETTERS = (0.25, 0.8)             # the letters of a line of text, as shares of its height from below (the rest is line spacing)
OUTLINE_ROWS = 10                 # a 1-D shape with more geometry rows than this is a drawn outline (a block arrow), not a line


def _f(v, default=0.0) -> float:
    try:
        x = float(v)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _mul(m, n) -> tuple:
    """m after n, for (a, b, c, d, e, f): x' = a x + c y + e, y' = b x + d y + f."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f


def _at(m, q) -> tuple:
    return m[0] * q[0] + m[2] * q[1] + m[4], m[1] * q[0] + m[3] * q[1] + m[5]


def _unit(x, y) -> tuple:
    n = math.hypot(x, y) or 1.0
    return x / n, y / n


class Styles:
    """The document's style sheets, font table and theme font."""

    def __init__(self, pkg) -> None:
        self.sheets, self.faces, self.theme = {}, {}, None
        if pkg.document_xml:
            root = ET.fromstring(pkg.document_xml)
            for s in root.iter(V + "StyleSheet"):
                self.sheets[s.get("ID")] = (raw_cells(s), s)
            for i, f in enumerate(root.iter(V + "FaceName")):
                self.faces[f.get("ID", str(i))] = f.get("NameU") or f.get("Name")
        if pkg.theme_xml:
            el = ET.fromstring(pkg.theme_xml).find(f".//{_A}minorFont/{_A}latin")
            self.theme = el.get("typeface") if el is not None else None

    def get(self, sid, kind: str, key: str):
        seen = set()
        while sid in self.sheets and sid not in seen:
            seen.add(sid)
            cells, el = self.sheets[sid]
            c = cells.get(key)
            if c is not None and c.get("V") is not None and c.get("F") != "Inh":
                return c.get("V")
            sid = el.get(kind)
        return None

    def font(self, v) -> str:
        v = (v or "").strip()
        if v.isdigit():
            v = self.faces.get(v) or ""
        return v if v and v.lower() != "themed" and not v.startswith("+") else self.theme or "Calibri"


class Text:
    """A text as drawn: `lines` (their text), `font`, `parts` = [(text, its four page corners)] of each line that shows something, as wide as
    that line, `letters` = the same for the band its letters stand in, `rect` = the corners round all of them. `spans`: (from, to, from, to) of each line along the text and up it, from `center`."""

    def __init__(self, center, u, v, spans, lines, font) -> None:
        self.lines, self.font = lines, font

        def corners(x0, x1, y0, y1):
            return [(center[0] + a * u[0] + b * v[0], center[1] + a * u[1] + b * v[1]) for a, b in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        self.parts = [(t, corners(*s)) for t, s in zip(lines, spans) if t.strip()]
        shown = [s for t, s in zip(lines, spans) if t.strip()]
        lo, hi = LETTERS
        self.letters = [(t, corners(x0, x1, y0 + (y1 - y0) * lo, y0 + (y1 - y0) * hi)) for (t, _), (x0, x1, y0, y1) in zip(self.parts, shown)]
        self.rect = corners(*(f(s[i] for s in shown) for i, f in enumerate((min, max, min, max))))


class Path:
    """One path of a shape's geometry: page points, `straight[i]` = the piece from point i is a straight line; how it is painted."""

    def __init__(self, pts, straight, filled, lined) -> None:
        self.pts, self.straight, self.lined = pts, straight, lined
        self.closed = len(pts) > 2 and math.dist(pts[0], pts[-1]) < 1e-3
        self.filled = filled and self.closed


class Drawn:
    def __init__(self, page: "DrawnPage", sid: int, one_d: bool, parent: "Drawn | None" = None) -> None:
        self.page, self.id, self.one_d, self.parent = page, sid, one_d, parent
        self.kids: list = []
        self.z = 0

    @property
    def top(self) -> "Drawn":
        return self if self.parent is None else self.parent.top

    def at(self, q) -> str:
        k = self.page.scale
        return f"({q[0] / k:.2f}, {q[1] / k:.2f})"

    @cached_property
    def box(self) -> tuple | None:
        """(x0, y0, x1, y1) of what is drawn: the outline; a text without one: the text; a group: its children too."""
        pts = [q for p in self.paths for q in p.pts] or (list(self.text_box.rect) if self.text_box else [])
        for k in self.kids:
            if k.visible and k.box:
                pts += [k.box[:2], k.box[2:]]
        return (min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts)) if pts else None

    @cached_property
    def filled(self) -> bool:
        return any(p.filled for p in self.paths)

    @cached_property
    def lined(self) -> bool:
        return any(p.lined for p in self.paths)

    @cached_property
    def bodies(self) -> list:
        """The closed paths that are painted (filled, or outlined): the area the shape takes."""
        return [p.pts for p in self.paths if p.closed and (p.filled or p.lined)]

    @cached_property
    def outline(self) -> bool:
        """A 1-D shape that is a drawn outline (block arrow, brace of many rows, one built as a group), not a line. A connector is a line
        however many bends it has."""
        return self.one_d and (bool(self.kids) or not self.dynamic and (self.rows > OUTLINE_ROWS or any(p.closed for p in self.paths)))

    @cached_property
    def unrouted(self) -> bool:
        """A connector stored without a route (another program wrote it): Visio draws one when it opens the file."""
        return self.one_d and self.dynamic and self.visible and not self.paths and not self._own_route

    @cached_property
    def shown(self) -> bool:
        """Something of it can be seen."""
        return self.visible and bool(self.paths or self.text_box or any(k.shown for k in self.kids))


class XmlShape(Drawn):
    def __init__(self, page, el, mid, parent, m) -> None:
        self.el, self.mid = el, mid
        pkg = page.pkg
        self.mel = None
        if el.get("Master") is not None and el.get("Master") in pkg.masters:
            self.mel = pkg.masters[el.get("Master")][2]
        elif el.get("MasterShape") is not None and mid in pkg.masters:
            self.mel = pkg.masters[mid][1].get(el.get("MasterShape"))
        self.own = raw_cells(el)
        self.base = pkg.master_cells(self.mel) if self.mel is not None else {}
        self.type = el.get("Type") or "Shape"
        super().__init__(page, int(el.get("ID")), "BeginX" in self.own or "BeginX" in self.base, parent)
        self._busy: set = set()
        self.resized = any(n in self.own and n in self.base and abs(_f(self.own[n].get("V")) - _f(self.base[n].get("V"))) > 1e-9
                           for n in ("Width", "Height"))
        self.m = _mul(m, self._matrix())

    # ---- cells
    def raw(self, key: str):
        """The stored value of a cell (raw_cells key): the shape's own, else its master's (evaluated when the instance has another
        size), else its style's; None when nowhere."""
        c = self.own.get(key)
        if c is not None and c.get("V") is not None:
            return c.get("V")
        c = self.base.get(key)
        if c is not None:
            f = c.get("F")
            if self.resized and f not in (None, "Inh", "No Formula"):
                try:
                    return evaluate(f, self._name)
                except (ValueError, TypeError, KeyError, ZeroDivisionError, OverflowError, RecursionError):
                    pass
            return c.get("V")
        return self._style(key)

    def _style(self, key: str):
        kind = "LineStyle" if key in _LINE else "FillStyle" if key in _FILL else "TextStyle"
        sid = self.el.get(kind) or (self.mel.get(kind) if self.mel is not None else None)
        return self.page.styles.get(sid, kind, key)

    def num(self, key: str, default: float = 0.0) -> float:
        return _f(self.raw(key), default)

    def formula(self, key: str) -> str:
        for cells in (self.own, self.base):
            c = cells.get(key)
            if c is not None and c.get("F") != "Inh":
                return c.get("F") or ""
        return ""

    def _name(self, name: str):
        """A cell named in a master's formula, in this instance."""
        if name in self._busy:
            raise ValueError(f"circular reference {name}")
        parts = name.split(".")
        if "!" in name:
            raise ValueError(name)
        key = name
        if len(parts) > 1:
            m = re.fullmatch(r"geometry(\d+)", parts[0], re.I)
            if m:
                r = re.fullmatch(r"([A-Za-z]+)(\d+)", parts[1])
                key = f"Geometry[{int(m.group(1)) - 1}]/" + (f"{r.group(2)}/{r.group(1)}" if r else f"/{parts[1]}")
            elif parts[0].lower() in _SEC:
                key = f"{_SEC[parts[0].lower()]}/{parts[1]}/" + (parts[2] if len(parts) > 2 else
                                                              "X" if parts[0].lower() in ("controls", "connections") else "Value")
            else:
                raise ValueError(name)
        self._busy.add(name)
        try:
            v = self.raw(key)
        finally:
            self._busy.discard(name)
        if v is None:
            raise ValueError(name)
        try:
            return float(v)
        except ValueError:
            return v

    # ---- place
    def _matrix(self) -> tuple:
        n = self.num
        a = n("Angle")
        w, h = n("Width"), n("Height")
        lx, ly = n("LocPinX", w / 2), n("LocPinY", h / 2)
        fx, fy = (-1.0 if n("FlipX") else 1.0), (-1.0 if n("FlipY") else 1.0)
        c, s = math.cos(a), math.sin(a)
        A, B, C, D = c * fx, s * fx, -s * fy, c * fy
        return A, B, C, D, n("PinX") - A * lx - C * ly, n("PinY") - B * lx - D * ly

    @cached_property
    def outer(self) -> tuple:
        """The parent's coordinates -> page (a shape's Pin / Begin / End are given in them)."""
        return self.page.root if self.parent is None else self.parent.m

    @cached_property
    def ends(self) -> tuple:
        """(begin, end) as page points."""
        return tuple(_at(self.outer, (self.num(a), self.num(b))) for a, b in (("BeginX", "BeginY"), ("EndX", "EndY")))

    @cached_property
    def pin(self) -> tuple:
        return _at(self.outer, (self.num("PinX"), self.num("PinY")))

    @cached_property
    def visible(self) -> bool:
        """Not on hidden layers only (a group's child: nor its group)."""
        if self.parent is not None and not self.parent.visible:
            return False
        ls = [x for x in str(self.raw("LayerMember") or "").split(";") if x.strip()]
        return not ls or any(x not in self.page.off for x in ls)

    @cached_property
    def dynamic(self) -> bool:
        return self.num("ObjType") == 2 or "ConFixedCode" in self.own or \
            (self.el.get("Master") in self.page.pkg.masters and self.page.pkg.masters[self.el.get("Master")][0] == "Dynamic connector")

    @cached_property
    def _own_route(self) -> bool:
        return any(k.startswith("Geometry") for k in self.own)

    # ---- outline
    def _sections(self) -> list:
        """[(IX, [(row IX, T)])]: the master's Geometry rows under the shape's own, deleted ones left out."""
        out: dict = {}
        for el in (self.mel, self.el):
            for sec in (el.findall(V + "Section") if el is not None else []):
                if sec.get("N") != "Geometry":
                    continue
                ix = sec.get("IX") or "0"
                if sec.get("Del") == "1":
                    out.pop(ix, None)
                    continue
                rows = out.setdefault(ix, {})
                for r in sec.findall(V + "Row"):
                    if r.get("Del") == "1":
                        rows.pop(r.get("IX"), None)
                    elif r.get("T"):
                        rows[r.get("IX")] = r.get("T")
        return [(ix, sorted(rs.items(), key=lambda kv: int(kv[0] or 0))) for ix, rs in sorted(out.items(), key=lambda kv: int(kv[0]))]

    @cached_property
    def rows(self) -> int:
        return sum(len(rs) for ix, rs in self._sections() if not self.num(f"Geometry[{ix}]//NoShow"))

    @cached_property
    def paths(self) -> list:
        if self.one_d and self.dynamic and not self._own_route:
            return []                                       # a connector nobody has routed yet: the master's bend is a placeholder
        line_on = self.num("LinePattern", 1) != 0 and self.num("LineColorTrans") < 1
        fill_on = self.num("FillPattern", 1) != 0 and self.num("FillForegndTrans") < 1
        out = []
        for ix, rs in self._sections():
            g = f"Geometry[{ix}]"
            if self.num(f"{g}//NoShow"):
                continue
            filled, lined = fill_on and not self.num(f"{g}//NoFill"), line_on and not self.num(f"{g}//NoLine")
            if not (filled or lined):
                continue
            for pts, straight in self._trace(g, rs):
                p = Path([_at(self.m, q) for q in pts], straight, filled, lined)
                if p.filled or p.lined:
                    out.append(p)
        return out

    def _trace(self, g: str, rs: list) -> list:
        from visiowork.preview import _arc3, _ell_arc
        w, h = self.num("Width"), self.num("Height")
        out: list = []
        pts: list = []
        flag: list = []

        def done():
            if len(pts) > 1:
                out.append((list(pts), list(flag)))

        def to(new, straight=False):
            if not pts:
                pts.append((0.0, 0.0))
            for q in new:
                pts.append(q)
                flag.append(straight)
        for rk, t in rs:
            v = {c: self.num(f"{g}/{rk}/{c}") for c in ("X", "Y", "A", "B", "C", "D")}
            if t.startswith("Rel"):
                t = t[3:]
                for c in ("X", "Y", "A", "B") + (("C", "D") if t == "CubBezTo" else ()):
                    v[c] *= w if c in "XAC" else h
            q = (v["X"], v["Y"])
            p0 = pts[-1] if pts else (0.0, 0.0)
            if t in ("MoveTo", "SplineStart"):
                if t == "MoveTo":
                    done()
                    pts, flag = [q], []
                else:
                    to([q])
            elif t == "LineTo":
                to([q], True)
            elif t == "ArcTo" and abs(v["A"]) > 1e-9:
                dx, dy = q[0] - p0[0], q[1] - p0[1]
                ln = math.hypot(dx, dy) or 1.0
                to(_arc3(p0, ((p0[0] + q[0]) / 2 + v["A"] * dy / ln, (p0[1] + q[1]) / 2 - v["A"] * dx / ln), q))
            elif t == "ArcTo":
                to([q], True)
            elif t == "EllipticalArcTo":
                to(_ell_arc(p0, v))
            elif t == "CubBezTo":
                a, b = (v["A"], v["B"]), (v["C"], v["D"])
                to([tuple((1 - u) ** 3 * p0[i] + 3 * u * (1 - u) ** 2 * a[i] + 3 * u * u * (1 - u) * b[i] + u ** 3 * q[i] for i in (0, 1))
                    for u in (j / 8 for j in range(1, 9))])
            elif t == "QuadBezTo":
                a = (v["A"], v["B"])
                to([tuple((1 - u) ** 2 * p0[i] + 2 * u * (1 - u) * a[i] + u * u * q[i] for i in (0, 1)) for u in (j / 8 for j in range(1, 9))])
            elif t == "PolylineTo":
                n = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", str(self.raw(f"{g}/{rk}/A") or ""))]
                kx, ky = (1.0 if n[:1] == [1.0] else w), (1.0 if n[1:2] == [1.0] else h)
                to([(x * kx, y * ky) for x, y in zip(n[2::2], n[3::2])] + [q], True)
            elif t == "Ellipse":
                ax, ay, bx, by = v["A"] - q[0], v["B"] - q[1], v["C"] - q[0], v["D"] - q[1]
                out.append(([(q[0] + math.cos(u) * ax + math.sin(u) * bx, q[1] + math.cos(u) * ay + math.sin(u) * by)
                             for u in (2 * math.pi * j / 32 for j in range(33))], [False] * 32))
            elif t != "InfiniteLine":                       # NURBSTo, SplineKnot: the chord
                to([q])
        done()
        return out

    # ---- text
    @cached_property
    def text(self) -> str:
        return "".join(c[0] for c in self._runs).strip()

    @cached_property
    def _runs(self) -> list:
        """[(character, Character row, Paragraph row)] of the shape's text as shown (fields by their stored value)."""
        t = self.el.find(V + "Text")
        if t is None and self.mel is not None:
            t = self.mel.find(V + "Text")
        if t is None:
            return []
        cp = pp = "0"
        out = [(c, cp, pp) for c in t.text or ""]
        for ch in t:
            if ch.tag == V + "cp":
                cp = ch.get("IX", "0")
            elif ch.tag == V + "pp":
                pp = ch.get("IX", "0")
            out += [(c, cp, pp) for c in "".join(ch.itertext()) + (ch.tail or "")]
        while out and out[-1][0] in "\r\n":
            out.pop()
        return out

    @cached_property
    def text_box(self) -> Text | None:
        """Where the text stands on the page, line by line, wrapped at the width of its block; None when nothing is shown. A font without a
        width table wraps by its plain estimate and is as wide as its low one (fontw). Each paragraph is aligned and spaced by its own
        Paragraph row (that of its first character); its SpBefore / SpAfter count for the first and the last paragraph too."""
        if not self.text or self.num("HideText") or not self.visible:
            return None
        n = self.num
        look = {}
        for ix in {c[1] for c in self._runs}:
            def ch(cell, _ix=ix):
                v = self.raw(f"Character/{_ix}/{cell}")
                return v if v is not None or _ix == "0" else self._style(f"Character/0/{cell}")
            if _f(ch("ColorTrans")) >= 1:
                return None
            look[ix] = (self.page.styles.font(ch("Font")), bool(int(_f(ch("Style"))) & 1), _f(ch("Size"), 1 / 9) or 1 / 9,
                        _f(ch("Case")) == 1)
        fk = {ix: fontw.known(f) for ix, (f, *_) in look.items()}
        paras = [([], self._runs[0][2])]                      # [(its characters, its Paragraph row)]
        for i, (c, ix, _) in enumerate(self._runs):
            if c in "\n\u2029":
                paras.append(([], self._runs[min(i + 1, len(self._runs) - 1)][2]))
                continue
            f, bold, size, caps = look[ix]
            for x in c.upper() if caps else c:
                paras[-1][0].append((x, 0.0, 0.0, size) if x in "\r\n\v\u2028\u2029" else
                             (x, fontw.char_em(x, f, bold) * size, fontw.char_em(x, f, bold, True) * size, size))
        k = self.page.scale
        tw = n("TxtWidth", abs(n("Width")))
        th = n("TxtHeight", abs(n("Height")))
        lm, rm, tm, bm = (n(c, 1 / 18) for c in ("LeftMargin", "RightMargin", "TopMargin", "BottomMargin"))
        vertical = n("TextDirection") == 1
        f = self.formula("TxtWidth").upper().replace(" ", "")
        fits = "TEXTWIDTH(THETEXT)" in f and "MIN(" not in f          # a block as wide as its text: never wrapped
        room = None if fits or n("TxtWidth", 1.0) <= 0 else max((th if vertical else tw) * k - (tm + bm if vertical else lm + rm), 0.0)
        if room is not None and "TxtWidth" not in self.own and "TxtWidth" not in self.base and self.one_d and abs(tw) * k < lm + rm:
            room = None                                      # a line without a text block of its own that is shorter than its margins
        size = max(s for _, _, s, _ in look.values())
        lines, hs, aligned, gaps = [], [], [], []             # gaps: the space above each line
        after = 0.0
        for cs, ix in paras:
            def para(cell, default, _ix=ix):
                v = self.raw(f"Paragraph/{_ix}/{cell}")
                return _f(v if v is not None or _ix == "0" else self._style(f"Paragraph/0/{cell}"), default)
            sp, ha = para("SpLine", -1.2), int(para("HorzAlign", 1))
            for i, ln in enumerate(fontw.wrap(cs, room)):
                lines.append(ln)
                hs.append(sp if sp > 0 else (-sp or 1.0) * max((c[3] for c in ln), default=size))
                aligned.append(ha)
                gaps.append(0.0 if i else after + para("SpBefore", 0.0))
            after = para("SpAfter", 0.0)
        ws = [sum(c[2] for c in ln) for ln in lines]
        w = max(ws, default=0.0)
        h = sum(hs) + sum(gaps) + after
        if w <= 0:
            return None
        ta = n("TxtAngle")
        tx, ty = n("TxtPinX", n("Width") / 2), n("TxtPinY", n("Height") / 2)
        ox, oy = tw / 2 - n("TxtLocPinX", tw / 2), th / 2 - n("TxtLocPinY", th / 2)
        c, s = math.cos(ta), math.sin(ta)
        mid = _at(self.m, (tx + ox * c - oy * s, ty + ox * s + oy * c))
        m = self.m
        u, v = _unit(m[0] * c + m[2] * s, m[1] * c + m[3] * s), _unit(-m[0] * s + m[2] * c, -m[1] * s + m[3] * c)
        said = ["".join(c[0] for c in ln) for ln in lines]
        if vertical:                                          # columns: judged as one block
            said, spans = [" ".join(said)], [(-h / 2, h / 2, -w / 2, w / 2)]
        else:
            va = int(n("VerticalAlign", 1))
            y = {0: th * k / 2 - tm, 2: -th * k / 2 + bm + h}.get(va, (bm - tm + h) / 2)              # the top of the first line
            turn = -1 if m[0] * m[3] - m[1] * m[2] < 0 else 1   # mirrored: the block moves with the shape, the letters stay readable
            spans = []
            for lw, lh, ha, gap in zip(ws, hs, aligned, gaps):
                y -= gap
                x = turn * {0: -tw * k / 2 + lm + lw / 2, 3: -tw * k / 2 + lm + lw / 2, 2: tw * k / 2 - rm - lw / 2}.get(ha, (lm - rm) / 2)
                spans.append((x - lw / 2, x + lw / 2, y - lh, y))
                y -= lh
        t = Text(mid, u, v, spans, said, look[self._runs[0][1]][0])
        t.exact = all(fk.values())
        return t

    # ---- connection points
    def connection(self, cell: str, part: str | None = None):
        """Page position of the connection point a Connect names (`ToCell`: Connections.X3, Connections.name.X; `ToPart` = 100 + row);
        None when the shape has no such row."""
        keys: dict = {}
        for el in (self.mel, self.el):
            for sec in (el.findall(V + "Section") if el is not None else []):
                if sec.get("N") != "Connection":
                    continue
                for i, r in enumerate(sec.findall(V + "Row")):
                    k = r.get("N") or r.get("IX") or f"#{i}"
                    if r.get("Del") == "1":
                        keys.pop(k, None)
                    else:
                        keys.setdefault(k, r.get("IX"))
        bits = cell.split(".")
        if len(bits) < 2 or not keys:
            return None
        want = next((k for k in keys if k.lower() == bits[1].lower()), None) if len(bits) > 2 else None
        if want is None:
            m = re.fullmatch(r"(?:X|Y|Row_)(\d+)", bits[1], re.I)
            row = int(m.group(1)) - 1 if m else int(part) - 100 if len(bits) == 2 and (part or "").isdigit() and int(part) >= 100 else None
            if row is None or row < 0:
                return None
            want = next((k for k, ix in keys.items() if ix == str(row)), None)
            if want is None and row < len(keys) and list(keys.values())[row] is None:
                want = list(keys)[row]                        # named rows carry no index: they count in order
            if want is None:
                return None
        return _at(self.m, (self.num(f"Connection/{want}/X"), self.num(f"Connection/{want}/Y")))


class DrawnPage:
    """The drawn shapes of one page, by id, in drawing order (later = in front); `glue`: {(line id, "begin" / "end"): (target id, ToCell,
    ToPart)}; `exact`: read from a file (False: made from the audit model, which has no nested shapes, no text places)."""

    def __init__(self, index: int, name: str, width: float, height: float, scale: float = 1.0) -> None:
        self.index, self.name, self.scale = index, name, scale
        self.width, self.height = width * scale, height * scale
        self.shapes: dict = {}
        self.glue: dict = {}
        self.exact = True

    def add(self, s: Drawn) -> None:
        s.z = len(self.shapes)
        self.shapes[s.id] = s
        if s.parent is not None:
            s.parent.kids.append(s)

    @cached_property
    def glued(self) -> set:
        """The shapes a line is glued to."""
        return {t[0] for t in self.glue.values()}

    @property
    def tops(self) -> list:
        return [s for s in self.shapes.values() if s.parent is None]


def _from_package(pkg, index: int) -> DrawnPage:
    p, root = pkg.pages[index - 1]
    ps = p.find(V + "PageSheet")
    cells = raw_cells(ps) if ps is not None else {}

    def pv(n, d=0.0):
        return _f(cells[n].get("V"), d) if n in cells else d
    ds = pv("DrawingScale", 1.0)
    k = pv("PageScale", 1.0) / ds if ds > 0 and pv("PageScale", 1.0) > 0 else 1.0
    pg = DrawnPage(index, p.get("Name") or p.get("NameU") or "", pv("PageWidth"), pv("PageHeight"), k)
    pg.pkg = pkg
    pg.root = (k, 0.0, 0.0, k, 0.0, 0.0)
    pg.styles = pkg.__dict__.get("_styles") or pkg.__dict__.setdefault("_styles", Styles(pkg))
    pg.off = {key.split("/")[1] for key, c in cells.items() if key.startswith("Layer/") and key.endswith("/Visible") and _f(c.get("V"), 1) == 0}

    def walk(el, parent, mid):
        box = el.find(V + "Shapes")
        for s in (box.findall(V + "Shape") if box is not None else []):
            if s.get("Del") == "1" or s.get("Type") == "Guide":
                continue
            m = s.get("Master") or mid
            d = XmlShape(pg, s, m, parent, pg.root if parent is None else parent.m)
            pg.add(d)
            walk(s, d, m)
    walk(root, None, None)
    for c in root.findall(V + "Connects/" + V + "Connect"):
        end = {"9": "begin", "12": "end"}.get(c.get("FromPart")) or {"B": "begin", "E": "end"}.get((c.get("FromCell") or " ")[0])
        if end:
            pg.glue[(int(c.get("FromSheet")), end)] = (int(c.get("ToSheet")), c.get("ToCell") or "", c.get("ToPart"))
    return pg


def _from_model(p) -> DrawnPage:
    """The same page as far as the audit model knows it (read through COM, or simulated)."""
    pg = DrawnPage(p.index, p.name, p.width, p.height)
    pg.exact = False
    for s in p.shapes.values():
        d = Drawn(pg, s.id, s.one_d)
        off = bool(s.layers) and all((p.layers.get(n) or {}).get("visible") is False for n in s.layers)
        d.visible, d.text, d.text_box = not s.hidden and not off, (s.text or "").strip(), None
        d.dynamic, d._own_route = bool(s.dynamic), True
        plain = all(str(s.style.get(c, "1")).strip() == "0" for c in ("FillPattern", "LinePattern"))          # a text without a box
        x0, y0, x1, y1 = s.bbox()
        ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
        if s.one_d:
            pts = [tuple(q) for q in s.verts or []]
            d.paths = [Path(pts, [True] * (len(pts) - 1), False, True)] if len(pts) > 1 else []
            d.shown = d.visible
        else:
            d.paths = [Path(ring, [True] * 4, True, True)] if d.visible and not plain else []
        d.rows = sum(len(q.pts) for q in d.paths)
        pg.add(d)
    for c in p.connects:
        pg.glue[(c.connector_id, c.end)] = (c.to_id, f"Connections.{c.to_cp}.X" if c.to_cp else "PinX", None)
    return pg


def drawn(page) -> DrawnPage:
    """The DrawnPage of a model Page. Built once per page of a parsed file; a page that came another way may be changed between two
    calls and is read again each time."""
    src = page.__dict__.get("_source")
    if src is None:
        return _from_model(page)
    cache = src.pkg.__dict__.setdefault("_drawn", {})
    if src.index not in cache:
        cache[src.index] = _from_package(src.pkg, src.index)
    return cache[src.index]


__all__ = ["drawn", "Drawn", "DrawnPage"]
