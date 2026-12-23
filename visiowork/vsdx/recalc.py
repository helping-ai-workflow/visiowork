"""Stored values of a generated document: evaluate the formulas the generator wrote (and the ones the shapes inherit from their masters)
and write the results as the cells' cached values, as Visio does when it recalculates and saves.

A generated package used to carry the cached values copied from the masters / the inserted cells (stale: a cell's User.Val of the
cell it was copied from, a gate's bubbles at the master's default, a sync cell's "CLR" field when ResetValue = 1, ...). Visio
recalculates on open (RecalcDocument), but the file as stored is what other viewers, `audit --via xml`, the preview and readback read.
`recalc(doc)` makes it right: every formula cell of every shape on the generated pages is evaluated in its shape's context and

* a local cell gets its V updated;
* an inherited cell whose value differs from the master's cached one is written locally as F="Inh" with the fresh V (Visio's own way
  of storing an inherited formula's instance value);
* a text field (<fld>) gets the evaluated value of its Field row.

Resolved names: the shape's cells (local, else its master shape's: nested sub-shapes through MasterShape), `Sheet.N!X` of any shape
of the page, `LISTSHEETREF()!X` (the list container holding the shape), `ThePage!X`; functions: Visio's string / logic / maths set
used by the stencil, ID(), LISTORDER(), SHAPETEXT(), TEXTWIDTH (visiowork.textw's estimate plus the margins), PNT / PAR / PNTX / PNTY (connector ends); SETF / DEPENDSON / DOCMD are side
effects and evaluate to 0 (the state they settle is written by the generator itself). A formula built on a theme value or on the
walking glue is Visio's to compute: its cell stands for the value it stores, and the cells that depend on it are evaluated with that.
Any other formula that cannot be evaluated keeps its stored value, and so does every cell that depends on it (`Stats.skipped` counts
them)."""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from visiowork.vsdx.evaluate import EvalError, StoredValue, evaluate
from visiowork.vsdx.xml import V, find_cell, num, section, set_cell

_SEC = {"prop": "Property", "user": "User", "char": "Character", "para": "Paragraph", "connections": "Connection",
        "controls": "Control", "actions": "Actions", "geometry": "Geometry", "fields": "Field", "scratch": "Scratch",
        "layer": "Layer", "hyperlink": "Hyperlink"}
_LISTREF = re.compile(r"LISTSHEETREF\(\)!", re.I)
_CONTREF = re.compile(r"CONTAINERSHEETREF\(\s*1\s*\)!", re.I)
# cells nobody wrote whose default is not "no cell" / 0
_DEFAULTS = {"para.flags": 0.0, "shapeshdwscalefactor": 1.0}
_GEOM = re.compile(r"^Geometry(\d+)\.(.+)$", re.I)


def _row_key(sec: str, r, i: int) -> str:
    """How a formula names row `r` (the i-th) of section `sec`: its name, else its index (an unnamed connection point: Row_<n>). A Field
    row written by 0.11.0 and earlier carries its index as the name (<Row N="0">): the same key."""
    return r.get("N") or (f"Row_{int(r.get('IX', i)) + 1}" if sec == "Connection" else r.get("IX")) or ""


@dataclass
class Stats:
    evaluated: int = 0
    written: int = 0
    skipped: int = 0
    errors: dict = field(default_factory=dict)


def _sval(v):
    """A cached V as a value: a number when it reads as one, else the string."""
    if v is None:
        return 0.0
    try:
        return float(v)
    except ValueError:
        return v


def _rgb(*a):
    r, g, b = (int(round(float(x))) for x in a[:3])
    return f"#{r & 255:02x}{g & 255:02x}{b & 255:02x}".upper()


def _s(x) -> str:
    if isinstance(x, float):
        return num(x)
    return "" if x is None else str(x)


def _funcs(ctx) -> dict:
    def find(needle, hay, start=1, *_):
        i = _s(hay).find(_s(needle), int(float(start)) - 1)
        return float(i + 1) if i >= 0 else 0.0

    def mid(s, start, n=None):
        s = _s(s)
        a = max(int(float(start)) - 1, 0)
        return s[a:] if n is None else s[a:a + max(int(float(n)), 0)]

    def zero(*_):
        return 0.0

    return {
        "TRIM": lambda s: _s(s).strip(), "LOWER": lambda s: _s(s).lower(), "UPPER": lambda s: _s(s).upper(),
        "LEFT": lambda s, n=1: _s(s)[:max(int(float(n)), 0)], "RIGHT": lambda s, n=1: _s(s)[-int(float(n)):] if int(float(n)) else "",
        "MID": mid, "FIND": find, "SUBSTITUTE": lambda s, a, b, *_: _s(s).replace(_s(a), _s(b)),
        "REPT": lambda s, n: _s(s) * max(int(float(n)), 0), "RGB": _rgb, "SUM": lambda *a: float(sum(float(x) for x in a)),
        "CHAR": lambda n: chr(int(float(n))), "CEILING": lambda x, m=1: math.ceil(float(x) / float(m)) * float(m),
        "FLOOR": lambda x, m=1: math.floor(float(x) / float(m)) * float(m), "SIGN": lambda x: math.copysign(1.0, float(x)) if float(x) else 0.0,
        "SETF": zero, "GETREF": zero, "DEPENDSON": zero, "DOCMD": zero, "OPENTEXTWIN": zero, "RUNADDON": zero, "CALLTHIS": zero,
        "SETATREF": zero, "SETATREFEXPR": zero, "SETATREFEVAL": zero, "USE": lambda s: _s(s), "STRSAMEEX": lambda a, b, *_: float(_s(a) == _s(b)),
        "ID": lambda: float(ctx.cur_id()), "LISTORDER": lambda: float(ctx.list_order()), "SHAPETEXT": lambda *_: ctx.cur_text(),
        # TEXTWIDTH(TheText): the width the shape's text needs, its left / right margins included (Visio's Dynamic connector sizes its
        # text block TxtWidth = MAX(TEXTWIDTH(TheText), ...) and does not wrap), at visiowork.textw's estimate of Arial
        "TEXTWIDTH": lambda *_: ctx.text_width(),
        "PNT": lambda x, y: (float(x), float(y)),
        "PAGEPNT": lambda sid, x, y: ctx.to_page(str(int(float(sid))), float(x), float(y)),
        # the stencil uses LOCTOLOC(PNT(x, y), Width, ThePage!PageWidth): a point of this shape on the page
        "LOCTOLOC": lambda p, *_: ctx.to_page(ctx.cur_id(), p[0], p[1]) if isinstance(p, tuple) else (_ for _ in ()).throw(EvalError("LOCTOLOC")), "PNTX": lambda p: p[0] if isinstance(p, tuple) else float(p),
        "PNTY": lambda p: p[1] if isinstance(p, tuple) else float(p), "PAR": lambda p: ctx.par(p),
        # Visio's ATAN2(y, x): radians; a 1-D shape's Angle / Width come from these (a stale Angle drew arrows / spans slanted)
        "ATAN2": lambda y, x: math.atan2(float(y), float(x)), "ATAN": lambda x: math.atan(float(x)),
        "COS": lambda a: math.cos(float(a)), "SIN": lambda a: math.sin(float(a)), "TAN": lambda a: math.tan(float(a)),
        "PI": lambda: math.pi, "ANG360": lambda a: math.fmod(float(a), 2 * math.pi) % (2 * math.pi),
        "THEMEGUARD": lambda x: x, "BITAND": lambda a, b: float(int(float(a)) & int(float(b))),
        "BITOR": lambda a, b: float(int(float(a)) | int(float(b))), "INDEX": lambda i, s, d=";", *_: (_s(s).split(_s(d)) + [""])[int(float(i))]
        if 0 <= int(float(i)) < len(_s(s).split(_s(d))) else "",
    }


class _Page:
    """Index of one generated page: shapes by id (nested included), their master shapes, parents and list containers."""

    def __init__(self, doc, pg, page_sheet) -> None:
        self.doc = doc
        self.pg = pg
        self.sheet = page_sheet
        self.by_id: dict = {}
        self.master_of: dict = {}
        self.parent: dict = {}
        self.list_of: dict = {}      # member id -> (list id, 1-based order)

        def walk(lst, parent, mflat):
            for s in lst:
                sid = s.get("ID")
                self.by_id[sid] = s
                self.parent[sid] = parent
                flat = mflat
                if s.get("Master") is not None:
                    try:
                        _, _, top, flat = doc.master_by_id(s.get("Master"))
                        self.master_of[sid] = top
                    except KeyError:
                        flat = None
                elif s.get("MasterShape") is not None and mflat is not None:
                    self.master_of[sid] = mflat.get(s.get("MasterShape"))
                box = s.find(V + "Shapes")
                if box is not None:
                    walk(box.findall(V + "Shape"), sid, flat)
        walk(pg.shapes, None, None)
        for sid, s in self.by_id.items():
            c = find_cell(s, "Relationships")
            f = c.get("F") if c is not None else None
            m = re.match(r"\s*SUM\(DEPENDSON\(\s*2\s*,(.*)\)\)\s*$", f or "")
            if m:
                for k, mid in enumerate(re.findall(r"Sheet\.(\d+)!SheetRef\(\)", m.group(1)), 1):
                    self.list_of.setdefault(mid, (sid, k))


class _Eval:
    def __init__(self, page: _Page, stats: Stats) -> None:
        self.P = page
        self.memo: dict = {}
        self.busy: set = set()
        self.stack: list = []
        self.stats = stats
        self.funcs = _funcs(self)

    # -- context helpers used by the functions
    def cur_id(self) -> str:
        return self.stack[-1]

    def cur_text(self) -> str:
        s = self.P.by_id.get(self.cur_id())
        t = s.find(V + "Text") if s is not None else None
        if t is None:
            m = self.P.master_of.get(self.cur_id())
            t = m.find(V + "Text") if m is not None else None
        return "".join(t.itertext()) if t is not None else ""

    def text_width(self) -> float:
        from visiowork.textw import text_w
        sid = self.cur_id()

        def get(name, default):
            try:
                return float(self.cell(sid, name))
            except (EvalError, ValueError, TypeError):
                return default
        size = get("Char.Size", 8 / 72) * 72
        return text_w(self.cur_text(), size) + get("LeftMargin", 0.0) + get("RightMargin", 0.0)

    def list_order(self) -> float:
        lo = self.P.list_of.get(self.cur_id())
        return float(lo[1]) if lo else 0.0

    def par(self, p):
        """Local coordinates of the current shape -> its parent's, the page's for a top-level shape (angle / flip ignored)."""
        if not isinstance(p, tuple):
            raise EvalError("PAR needs a point")
        sid = self.cur_id()
        return p[0] + self.cell(sid, "PinX") - self.cell(sid, "LocPinX"), p[1] + self.cell(sid, "PinY") - self.cell(sid, "LocPinY")

    def to_page(self, sid: str, x: float, y: float) -> tuple:
        while sid is not None:
            s = self.P.by_id.get(sid)
            if s is None:
                break
            x += self.cell(sid, "PinX") - self.cell(sid, "LocPinX")
            y += self.cell(sid, "PinY") - self.cell(sid, "LocPinY")
            sid = self.P.parent.get(sid)
        return x, y

    # -- cells
    def _locate(self, el, name: str):
        """The Cell element `name` of shape element `el` ('PinX', 'User.X', 'Prop.X.Format', 'Geometry1.X2', 'Connections.d.X')."""
        if el is None:
            return None
        gm = _GEOM.match(name)
        if gm:
            ix = str(int(gm.group(1)) - 1)
            rest = gm.group(2)
            m = re.match(r"([A-Za-z]+)(\d+)$", rest)
            for sec in el.findall(V + "Section"):
                if sec.get("N") == "Geometry" and sec.get("IX") == ix:
                    if not m:
                        return find_cell(sec, rest)
                    for r in sec.findall(V + "Row"):
                        if r.get("IX") == str(int(m.group(2))):
                            return find_cell(r, m.group(1))
            return None
        parts = name.split(".")
        if len(parts) == 1:
            return find_cell(el, name)
        sec = _SEC.get(parts[0].lower())
        if sec is None:
            return None
        for s in el.findall(V + "Section"):
            if s.get("N") != sec:
                continue
            rows = s.findall(V + "Row")
            if sec in ("Character", "Paragraph"):
                for r in rows:
                    if r.get("IX", "0") == "0":
                        return find_cell(r, parts[1])
                return None
            for i, r in enumerate(rows):
                if _row_key(sec, r, i).lower() == parts[1].lower():
                    return find_cell(r, parts[2] if len(parts) > 2 else "Value")
        return None

    def cell_el(self, sid: str, name: str):
        """(cell element, owner 'local' | 'master') of `name` on shape `sid`."""
        s = self.P.by_id.get(sid)
        c = self._locate(s, name)
        if c is not None and c.get("F") != "Inh":
            return c, "local"
        m = self.P.master_of.get(sid)
        mc = self._locate(m, name)
        if mc is not None:
            return (c if c is not None else mc), ("inh" if c is not None else "master")
        return c, "local" if c is not None else None

    def formula(self, sid: str, name: str):
        """(formula, cell): the local formula, else the master shape's, its Sheet.N references (the MASTER's sheet ids) mapped to the
        instance's own shapes."""
        s = self.P.by_id.get(sid)
        c = self._locate(s, name)
        if c is not None and c.get("F") not in (None, "Inh"):
            return c.get("F"), c
        if c is not None and c.get("F") is None:
            return None, c
        mc = self._locate(self.P.master_of.get(sid), name)
        if mc is not None:
            f = mc.get("F")
            if f and "Sheet." in f:
                f = self._remap(sid, f)
            return f, (c if c is not None else mc)
        return None, c

    def _remap(self, sid: str, f: str) -> str:
        """Sheet.<master shape id> -> Sheet.<instance shape id> within the instance tree of `sid`."""
        root = sid
        while root is not None and self.P.by_id[root].get("Master") is None:
            root = self.P.parent.get(root)
        if root is None:
            return f
        key = ("map", root)
        mp = self.memo.get(key)
        if mp is None:
            mp = {}
            top = self.P.master_of.get(root)
            if top is not None:
                mp[top.get("ID")] = root

            def walk(x):
                box = x.find(V + "Shapes")
                for ch in (box if box is not None else []):
                    if ch.get("MasterShape") is not None:
                        mp[ch.get("MasterShape")] = ch.get("ID")
                    walk(ch)
            walk(self.P.by_id[root])
            self.memo[key] = mp
        return re.sub(r"Sheet\.(\d+)!", lambda m: f"Sheet.{mp.get(m.group(1), m.group(1))}!", f)

    def cell(self, sid: str, name: str):
        key = (sid, name.lower())
        if key in self.memo:
            return self.memo[key]
        f, c = self.formula(sid, name)
        if key in self.busy:              # a cycle (Visio tolerates some, e.g. User.TL <-> Height): the stored value, as Visio's
            if c is None:                 # previous-value semantics give
                raise EvalError(f"circular {name}")
            return _sval(c.get("V"))
        if c is None:
            if name.lower() in ("pagescale", "drawingscale", "droponpagescale"):
                return 1.0
            if name.lower() in _DEFAULTS and sid in self.P.by_id:
                return _DEFAULTS[name.lower()]
            if "." not in name and sid in self.P.by_id:
                return 0.0                # a shape cell nobody wrote: Visio's default
            raise EvalError(f"no cell {name} on {sid}")
        if f in (None, "No Formula", "Inh") or f == "":
            v = c.get("V") if self._is_string(sid, name, c) else _sval(c.get("V"))
            if v is None:
                v = ""
            self.memo[key] = v
            return v
        self.busy.add(key)
        self.stack.append(sid)
        try:
            v = evaluate(self._prep(sid, f), lambda n: self.name(sid, n), self.funcs)
        except StoredValue:
            # a theme value read as 0 made the Connector style's TextBkgnd (THEMEVAL("BackgroundColor")+1, cached white) a stored 1 =
            # colour 0: a black box behind a span / arrow label for every reader that does not recalculate
            v = (c.get("V") or "") if self._is_string(sid, name, c) else _sval(c.get("V"))
        finally:
            self.stack.pop()
            self.busy.discard(key)
        if isinstance(v, tuple) and len(v) == 2:          # a point assigned to an X / Y cell takes that component
            v = v[1] if name.upper().endswith("Y") else v[0]
        self.memo[key] = v
        return v

    def _is_string(self, sid: str, name: str, c) -> bool:
        """A string cell keeps its text ("00", "0a" are labels, not numbers): U="STR", or a Shape Data row whose Type is a string one
        (0 string, 1 fixed list, 4 variable list; 2 number, 3 boolean, 5 date, 6 duration, 7 currency are not)."""
        if c.get("U") == "STR":
            return True
        if name.lower().startswith("prop.") and name.count(".") == 1:
            for el in (self.P.by_id.get(sid), self.P.master_of.get(sid)):
                t = self._locate(el, name + ".Type")
                if t is not None:
                    return (t.get("V") or "0") in ("0", "1", "4")
            return True
        return False

    def _prep(self, sid: str, f: str) -> str:
        if "LISTSHEETREF" in f.upper():
            lo = self.P.list_of.get(sid)
            if lo is None:
                raise EvalError("not in a list")
            f = _LISTREF.sub(f"Sheet.{lo[0]}!", f)
        if "CONTAINERSHEETREF" in f.upper():
            raise EvalError("container reference")
        f = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)%", r"(\1/100)", f)
        # PAR(PNT(Sheet.N!x, Sheet.N!y)): a point of sheet N in page coordinates (a connector end glued to shape N)
        f = re.sub(r"PAR\(\s*PNT\(\s*Sheet\.(\d+)!([\w.]+)\s*,\s*Sheet\.\1!([\w.]+)\s*\)\s*\)",
                   r"PAGEPNT(\1,Sheet.\1!\2,Sheet.\1!\3)", f, flags=re.I)
        f = re.sub(r"Sheet\.(\d+)!ID\(\)", r"\1", f, flags=re.I)
        f = re.sub(r"(?:Sheet\.\d+!)?SheetRef\(\)", "0", f, flags=re.I)
        return f

    def name(self, sid: str, n: str):
        if "!" in n:
            ref, _, cell = n.partition("!")
            m = re.fullmatch(r"Sheet\.(\d+)", ref, re.I)
            if m:
                return self.cell(m.group(1), cell)
            if ref.lower() == "thepage":
                return self.page_cell(cell)
            raise EvalError(f"unknown sheet {ref}")
        up = n.upper()
        if up in ("THETEXT", "THEDATA"):
            return 0.0
        return self.cell(sid, n)

    def page_cell(self, cell: str):
        c = find_cell(self.P.sheet, cell) if self.P.sheet is not None else None
        if c is None:
            return 1.0
        return _sval(c.get("V"))


def _write(c_owner, s, name, val, ev: _Eval, stats: Stats) -> None:
    """Store `val` as the cached value of cell `name` of shape element `s`."""
    if isinstance(val, tuple):
        return
    sv = num(val) if isinstance(val, float) else _s(val)
    c = ev._locate(s, name)
    if c is not None:
        if c.get("V") != sv:
            c.set("V", sv)
            if isinstance(val, str) and c.get("U") is None:
                c.set("U", "STR")
            stats.written += 1
        return
    mc = ev._locate(ev.P.master_of.get(s.get("ID")), name)
    if mc is None or mc.get("V") == sv:
        return
    loc = _local_cell(s, name, mc, ev)
    if loc is not None:
        loc.set("V", sv)
        loc.set("F", "Inh")
        if mc.get("U") is not None:
            loc.set("U", mc.get("U"))
        elif isinstance(val, str):
            loc.set("U", "STR")
        stats.written += 1


def _local_cell(s, name: str, mc, ev):
    """A local copy of the master cell `name` (F="Inh") in the same section / row as the master's."""
    from visiowork.vsdx.xml import section, set_cell
    gm = _GEOM.match(name)
    if gm:
        ix = str(int(gm.group(1)) - 1)
        m = re.match(r"([A-Za-z]+)(\d+)$", gm.group(2))
        sec = section(s, "Geometry", ix)
        if not m:
            return set_cell(sec, gm.group(2), mc.get("V"), "Inh")
        mrow = None
        m_el = ev.P.master_of.get(s.get("ID"))
        for msec in (m_el.findall(V + "Section") if m_el is not None else []):
            if msec.get("N") == "Geometry" and msec.get("IX") == ix:
                mrow = next((x for x in msec.findall(V + "Row") if x.get("IX") == m.group(2)), None)
        r = None
        for x in sec.findall(V + "Row"):
            if x.get("IX") == m.group(2):
                r = x
        if r is None:
            r = ET.SubElement(sec, V + "Row", {"T": mrow.get("T") if mrow is not None else "LineTo", "IX": m.group(2)})
        return set_cell(r, m.group(1), mc.get("V"), "Inh")
    parts = name.split(".")
    if len(parts) == 1:
        return set_cell(s, name, mc.get("V"), "Inh")
    secname = _SEC.get(parts[0].lower())
    if secname in ("Character", "Paragraph"):                 # formulas mean the first row (Char.Size)
        sec = section(s, secname)
        r = next((x for x in sec.findall(V + "Row") if x.get("IX") == "0"), None)
        if r is None:
            r = ET.Element(V + "Row", {"IX": "0"})
            sec.insert(0, r)                                  # counted rows stand in order: before an IX="1" the shape has
        return set_cell(r, parts[1], mc.get("V"), "Inh")
    if secname is None:
        return None
    return set_cell(_local_row(s, secname, parts[1], ev), parts[2] if len(parts) > 2 else "Value", mc.get("V"), "Inh")


def _local_row(s, secname: str, key: str, ev):
    """The local row `key` of a section, created the way the master keys it: Visio names the rows of User, Property, Control, Actions,
    Hyperlink and most connection points (N), and counts those of Field, Scratch, Layer and an unnamed connection point (IX). A
    reader looks a counted row up by IX only."""
    sec = section(s, secname)
    for i, r in enumerate(sec.findall(V + "Row")):
        if _row_key(secname, r, i).lower() == key.lower():
            return r
    m = ev.P.master_of.get(s.get("ID"))
    msec = section(m, secname, create=False) if m is not None else None
    mrow, ix = None, 0
    for i, r in enumerate(msec.findall(V + "Row") if msec is not None else []):
        if _row_key(secname, r, i).lower() == key.lower():
            mrow, ix = r, int(r.get("IX", i))
            break
    if mrow is None or mrow.get("N"):
        return ET.SubElement(sec, V + "Row", {"N": mrow.get("N") if mrow is not None else key})
    r = ET.Element(V + "Row", {**({"T": mrow.get("T")} if mrow.get("T") else {}), "IX": str(ix)})
    at = sum(1 for x in sec.findall(V + "Row") if x.get("IX") is not None and int(x.get("IX")) < ix)     # counted rows first, in order
    sec.insert(at, r)
    return r


def _cells_of(el) -> list:
    """(name, cell element) of every cell of a shape element, named as formulas name them."""
    out = []
    for c in el.findall(V + "Cell"):
        out.append((c.get("N"), c))
    for sec in el.findall(V + "Section"):
        n = sec.get("N")
        if n == "Geometry":
            gi = int(sec.get("IX", "0")) + 1
            for c in sec.findall(V + "Cell"):
                out.append((f"Geometry{gi}.{c.get('N')}", c))
            for r in sec.findall(V + "Row"):
                for c in r.findall(V + "Cell"):
                    out.append((f"Geometry{gi}.{c.get('N')}{r.get('IX')}", c))
            continue
        pre = {v: k for k, v in _SEC.items()}.get(n)
        if pre is None:
            continue
        pre = {"prop": "Prop", "user": "User", "char": "Char", "para": "Para", "connections": "Connections", "controls": "Controls",
               "actions": "Actions", "fields": "Fields", "scratch": "Scratch", "layer": "Layer", "hyperlink": "Hyperlink"}[pre]
        for i, r in enumerate(sec.findall(V + "Row")):
            if n in ("Character", "Paragraph"):
                if r.get("IX", "0") != "0":
                    continue
                for c in r.findall(V + "Cell"):
                    out.append((f"{pre}.{c.get('N')}", c))
                continue
            key = _row_key(n, r, i)
            if not key:
                continue
            for c in r.findall(V + "Cell"):
                out.append((f"{pre}.{key}" + ("" if c.get("N") == "Value" else f".{c.get('N')}"), c))
    return out


def recalc_page(doc, pg, stats: Stats | None = None) -> Stats:
    stats = stats or Stats()
    P = _Page(doc, pg, pg.sheet)
    ev = _Eval(P, stats)
    walked = _walk(ev, stats)            # before anything reads a connector's ends
    for sid, s in P.by_id.items():
        names = {}
        for n, c in _cells_of(s):
            names[n] = c
        m = P.master_of.get(sid)
        if m is not None:
            for n, c in _cells_of(m):
                names.setdefault(n, c)
        for n in names:
            f, _ = ev.formula(sid, n)
            if f in (None, "", "No Formula", "Inh"):
                continue
            try:
                val = ev.cell(sid, n)
            except (EvalError, ValueError, TypeError, ZeroDivisionError, IndexError, OverflowError) as e:
                stats.skipped += 1
                k = str(e).split(" ")[0:3]
                stats.errors[" ".join(k)] = stats.errors.get(" ".join(k), 0) + 1
                continue
            stats.evaluated += 1
            _write(None, s, n, val, ev, stats)
        _fields(ev, sid, s, stats)
    obstacles = _obstacles(ev)
    dots = _junction_dots(ev)
    taken: dict = {}
    def straight_first(item):          # trunks (one straight piece) before the branches that leave them
        sid = item[0]
        try:
            a = (float(ev.cell(sid, "BeginX")), float(ev.cell(sid, "BeginY")))
            z = (float(ev.cell(sid, "EndX")), float(ev.cell(sid, "EndY")))
            return 0 if abs(a[0] - z[0]) < 1e-6 or abs(a[1] - z[1]) < 1e-6 else 1
        except (EvalError, ValueError, TypeError):
            return 2
    paths: dict = {}
    for sid, s in sorted(P.by_id.items(), key=straight_first):
        _route(ev, sid, s, stats, obstacles, taken, dots, paths, walked.get(sid))
    _place_inst_names(ev, P, paths, stats)
    return stats


# ---- a flip-flop's instance name clear of the wires (lint S023): it sat 0.06 in left of its clr / set wire, so on a clr pin ending its
# net's trunk (one straight vertical drop) the name read as a label on the reset wire
INST_CLEAR = 0.1          # inches kept between an instance name and any wire
INST_GAP = 0.12           # inches between the pin's centre line and the name beside it (left / right)
INST_CH_W = 0.075         # inches per character of the 8 pt name (lint CH_W)
INST_NEAR = 0.08          # inches: lint S023's threshold (a name nearer a wire reads as its label)
INST_DROPS = (0.0, 0.16, 0.32)    # inches the name may drop below its usual row (under the part's bottom edge)
INST_SLIDE, INST_SLIDE_MAX = 0.05, 1.2   # inches per step / at most, that the name may slide sideways off its usual spot


def _prop(ev: _Eval, sid: str, s, name: str) -> str:
    for el in (s, ev.P.master_of.get(sid)):
        if el is None:
            continue
        for sec in el.findall(V + "Section"):
            if sec.get("N") == "Property":
                for r in sec.findall(V + "Row"):
                    if (r.get("N") or "").lower() == name.lower():
                        c = find_cell(r, "Value")
                        if c is not None and c.get("V") not in (None, ""):
                            return c.get("V")
    return ""


def _user(s, name: str) -> str:
    for sec in s.findall(V + "Section"):
        if sec.get("N") == "User":
            for r in sec.findall(V + "Row"):
                if r.get("N") == name:
                    c = find_cell(r, "Value")
                    return (c.get("V") or "") if c is not None else ""
    return ""


def inst_name_boxes(cx: float, y0: float, w: float) -> dict:
    """The name's box (x0, y0, x1, y1) under a part whose bottom edge is at y0 and centre at cx, per side: left / right of the pin's
    centre line (INST_GAP off it), below-centre."""
    y = (y0 - 0.18, y0 - 0.02)
    return {"left": (cx - INST_GAP - w, y[0], cx - INST_GAP, y[1]), "right": (cx + INST_GAP, y[0], cx + INST_GAP + w, y[1]),
            "below": (cx - w / 2, y[0], cx + w / 2, y[1])}


def _box_seg(box, a, b) -> float:
    """Distance between box and an axis-parallel (or any) segment a-b."""
    from visiowork.wave.build import _box_seg_dist
    return _box_seg_dist(box, a, b)


def inst_name_spots(boxes: dict) -> list:
    """[(side, dx, dy, box)] where a flip-flop's name may go, cheapest first: left / right of the pin's centre line or below-centre,
    then those dropped INST_DROPS lower and slid sideways (left further left, right further right, below-centre either way) in
    INST_SLIDE steps; the cost is the slide plus twice the drop (a name far below its part reads as another part's)."""
    out = []
    for dy in INST_DROPS:
        for k in ("left", "right", "below"):
            out.append((0.0 + 2 * dy, len(out), k, 0.0, dy))
        for j in range(1, int(round(INST_SLIDE_MAX / INST_SLIDE)) + 1):
            d = j * INST_SLIDE
            for k, dx in (("left", -d), ("right", d), ("below", -d), ("below", d)):
                out.append((d + 2 * dy, len(out), k, dx, dy))
    out.sort()
    return [(k, dx, dy, (boxes[k][0] + dx, boxes[k][1] - dy, boxes[k][2] + dx, boxes[k][3] - dy)) for _, _, k, dx, dy in out]


def _place_inst_names(ev: _Eval, P, paths: dict, stats: Stats) -> None:
    """Each flip-flop's instance name where no stored wire runs within INST_CLEAR: its own spot (below-centre, or left of a clr wire /
    stub: User.InstLeft) when that is clear, else the cheapest spot of inst_name_spots (left, right, below-centre; then dropped lower
    and slid sideways) that keeps INST_CLEAR from every wire, stays off every part body and does not cross a module frame; else the cheapest keeping INST_NEAR
    (lint S023); else the farthest from a wire. The chosen spot is written as the name's text-block cells and User.InstSide /
    InstDX / InstDY (inches the name is moved right / down from its side's spot)."""
    from visiowork.vsdx.xml import row, section, set_cell
    segs = [(a, b) for pts in paths.values() for a, b in zip(pts, pts[1:])]
    if not segs:
        return
    bodies = _obstacles(ev)
    frames = []                           # module frames: a name stays inside its module (crossing the frame it reads as outside)
    for fid in P.by_id:
        if re.match(r"^module", _master_name(ev, fid), re.I):
            try:
                fx = float(ev.cell(fid, "PinX")) - float(ev.cell(fid, "LocPinX"))
                fy = float(ev.cell(fid, "PinY")) - float(ev.cell(fid, "LocPinY"))
                frames.append((fx, fy, fx + float(ev.cell(fid, "Width")), fy + float(ev.cell(fid, "Height"))))
            except (EvalError, ValueError, TypeError):
                continue
    for sid, s in P.by_id.items():
        m = _master_name(ev, sid)
        if not (m.startswith("DFF") or m == "ff"):
            continue
        name = _prop(ev, sid, s, "Label") or _prop(ev, sid, s, "Inst")
        if not name.strip():
            continue
        try:
            w, h = float(ev.cell(sid, "Width")), float(ev.cell(sid, "Height"))
            x0 = float(ev.cell(sid, "PinX")) - float(ev.cell(sid, "LocPinX"))
            y0 = float(ev.cell(sid, "PinY")) - float(ev.cell(sid, "LocPinY"))
        except (EvalError, ValueError, TypeError):
            continue
        cx = x0 + w / 2
        tw = len(name) * INST_CH_W + 0.05
        boxes = inst_name_boxes(cx, y0, tw)
        side = _user(s, "InstSide") or ("left" if _user(s, "InstLeft") in ("1", "1.0") else "below")
        here = boxes[side] if side != "left" or _user(s, "InstSide") else (cx - 0.06 - tw, y0 - 0.18, cx - 0.06, y0 - 0.02)
        try:
            hx, hy = float(_user(s, "InstDX") or 0), float(_user(s, "InstDY") or 0)
        except ValueError:
            hx = hy = 0.0
        here = (here[0] + hx, here[1] - hy, here[2] + hx, here[3] - hy)

        def clear(box):
            return min(_box_seg(box, a, b) for a, b in segs)
        if clear(here) >= INST_CLEAR - 1e-6:
            continue

        def on_body(box):
            if any(box[0] < q[2] - 0.01 and q[0] < box[2] - 0.01 and box[1] < q[3] - 0.01 and q[1] < box[3] - 0.01 for q in bodies):
                return True
            return any(box[0] < q[2] and q[0] < box[2] and box[1] < q[3] and q[1] < box[3] and
                       not (q[0] + 0.05 <= box[0] and box[2] <= q[2] - 0.05 and q[1] + 0.05 <= box[1] and box[3] <= q[3] - 0.05)
                       for q in frames)
        spots = [(k, dx, dy, b, clear(b)) for k, dx, dy, b in inst_name_spots(boxes) if not on_body(b)]
        if not spots:
            continue
        best = next((x for need in (INST_CLEAR, INST_NEAR) for x in spots if x[4] >= need - 1e-6), None) or \
            max(spots, key=lambda x: x[4])
        side, dx, dy, _, got = best
        if got <= clear(here):
            continue
        cells = {"left": ("2 in", f"Width*0.5-{1 + INST_GAP:g} in", w * 0.5 - 1 - INST_GAP, 2, 2.0),
                 "right": ("2 in", f"Width*0.5+{1 + INST_GAP:g} in", w * 0.5 + 1 + INST_GAP, 0, 2.0),
                 "below": ("Width", "Width*0.5", w * 0.5, 1, w)}[side]
        px = cells[1] if abs(dx) < 1e-9 else f"{cells[1]}{'+' if dx > 0 else '-'}{abs(round(dx, 4)):g} in"
        set_cell(s, "TxtWidth", cells[4], cells[0], "IN")
        set_cell(s, "TxtPinX", cells[2] + dx, px, "IN")
        if dy > 1e-9:
            set_cell(s, "TxtPinY", -0.1 - dy, f"-{0.1 + dy:g} in", "IN")
        set_cell(row(section(s, "Paragraph"), ix="0"), "HorzAlign", cells[3], "", "")
        set_cell(row(section(s, "User"), "InstSide"), "Value", side, "", "STR")
        set_cell(row(section(s, "User"), "InstLeft"), "Value", 1 if side == "left" else 0, "", "")
        if abs(dx) > 1e-9 or dy > 1e-9:
            set_cell(row(section(s, "User"), "InstDX"), "Value", round(dx, 4), "", "")
            set_cell(row(section(s, "User"), "InstDY"), "Value", round(dy, 4), "", "")
        stats.written += 1


def _net_of(s) -> str:
    for sec in s.findall(V + "Section"):
        if sec.get("N") == "Property":
            for r in sec.findall(V + "Row"):
                if (r.get("N") or "").lower() == "net":
                    c = find_cell(r, "Value")
                    return (c.get("V") if c is not None else "") or ""
    return ""


def _junction_dots(ev: _Eval) -> list:
    """[(box, nets)] of the junction dots: a route of another net must not pass through one (it would read as a connection)."""
    nets: dict = {}
    for c in ev.P.pg.connects:
        con = ev.P.by_id.get(str(c.get("FromSheet")))
        if con is not None:
            nets.setdefault(str(c.get("ToSheet")), set()).add(_net_of(con))
    out = []
    for sid, s in ev.P.by_id.items():
        if not _master_name(ev, sid).lower().endswith("junction"):
            continue
        try:
            x, y = float(ev.cell(sid, "PinX")), float(ev.cell(sid, "PinY"))
        except (EvalError, ValueError, TypeError):
            continue
        out.append(((x - 0.08, y - 0.08, x + 0.08, y + 0.08), nets.get(sid, set())))
    return out


_PART = re.compile(r"^(DFF|SYNC|AND|NAND|OR|NOR|XOR|XNOR|INV|BUF|gate|ff|sync_cell|Port|port)", re.I)


def _master_name(ev: _Eval, sid: str) -> str:
    s = ev.P.by_id[sid]
    if s.get("Master") is None:
        return ""
    try:
        return ev.P.doc.master_by_id(s.get("Master"))[0]
    except KeyError:
        return ""


def _obstacles(ev: _Eval) -> list:
    """Page boxes of the part bodies (gates, flip-flops, sync cells, ports) and black boxes a route may not cross."""
    out = []
    for sid, s in ev.P.by_id.items():
        if ev.P.parent.get(sid) is not None:
            continue
        name = _master_name(ev, sid)
        role = ""
        for sec in s.findall(V + "Section"):
            if sec.get("N") == "Property":
                for r in sec.findall(V + "Row"):
                    if (r.get("N") or "").lower() == "role":
                        c = find_cell(r, "Value")
                        role = (c.get("V") if c is not None else "") or ""
        if not (_PART.match(name) or role.lower() == "blackbox"):
            continue
        try:
            x0 = float(ev.cell(sid, "PinX")) - float(ev.cell(sid, "LocPinX"))
            y0 = float(ev.cell(sid, "PinY")) - float(ev.cell(sid, "LocPinY"))
            out.append((x0, y0, x0 + float(ev.cell(sid, "Width")), y0 + float(ev.cell(sid, "Height"))))
        except (EvalError, ValueError, TypeError):
            continue
    return out


_END = re.compile(r"PAR\(\s*PNT\(\s*Sheet\.(\d+)!Connections\.([\w]+)\.X", re.I)


def _page_box(ev: _Eval, sid: str) -> tuple:
    x0 = float(ev.cell(sid, "PinX")) - float(ev.cell(sid, "LocPinX"))
    y0 = float(ev.cell(sid, "PinY")) - float(ev.cell(sid, "LocPinY"))
    return x0, y0, x0 + float(ev.cell(sid, "Width")), y0 + float(ev.cell(sid, "Height"))


def _walk(ev: _Eval, stats: Stats) -> dict:
    """The stored ends of every connector with an end glued to a whole shape (_WALKGLUE: Visio picks the side when it opens the file):
    written as the cached values of BeginX .. EndY, the formulas kept. Returns {connector id: (path, label centre, None)} for _route."""
    from visiowork.vsdx.walk import middle, straight, walk
    P, todo = ev.P, []
    glued: dict = {}
    for c in P.pg.connects:
        glued.setdefault(str(c["FromSheet"]), {})[c["FromCell"]] = str(c["ToSheet"])
    for sid in P.by_id:
        g = glued.get(sid, {})
        if _master_name(ev, sid) != "Dynamic connector" or "BeginX" not in g or "EndX" not in g:
            continue
        walks = [(ev.formula(sid, n)[0] or "").upper().startswith("_WALKGLUE(") for n in ("BeginX", "EndX")]
        if any(walks):
            todo.append((sid, g, walks))
    if not todo:
        return {}
    boxes = {}                           # what a connector should not run through: other ends, blocks, CDC tags; a box around an end holds it
    ends = {t for g in glued.values() for t in g.values()}
    for sid, s in P.by_id.items():
        if P.parent.get(sid) is None and (sid in ends or _prop(ev, sid, s, "BkKind") in ("block", "outside")
                                               or _prop(ev, sid, s, "BkId").startswith("cdc.")):
            try:
                boxes[sid] = _page_box(ev, sid)
            except (EvalError, ValueError, TypeError):
                continue

    def holds(b, q):
        return b[0] <= q[0] + 1e-6 and b[1] <= q[1] + 1e-6 and b[2] >= q[2] - 1e-6 and b[3] >= q[3] - 1e-6
    out: dict = {}
    placed: list = []
    ready = []
    for sid, g, walks in todo:
        try:
            two = []
            for n, walking in zip(("Begin", "End"), walks):
                b = boxes[g[n + "X"]]
                if walking:
                    two.append(b)
                    continue
                x, y = float(ev.cell(sid, n + "X")), float(ev.cell(sid, n + "Y"))       # the end that has its own connection point
                side = min(((abs(x - b[0]), (-1.0, 0.0)), (abs(x - b[2]), (1.0, 0.0)), (abs(y - b[1]), (0.0, -1.0)),
                            (abs(y - b[3]), (0.0, 1.0))))[1]
                other = boxes[g["EndX" if n == "Begin" else "BeginX"]]
                two.append(((x, y), (-side[0], -side[1]) if holds(b, other) else side))  # a frame's point is entered from inside
        except (KeyError, EvalError, ValueError, TypeError):
            continue
        order = 2 if g["BeginX"] == g["EndX"] else 0 if straight(*two) else 1
        ready.append((order, len(ready), sid, g, walks, two))
    for _o, _n, sid, g, walks, two in sorted(ready, key=lambda x: x[:2]):      # the straight hops first, a block's loop to itself last
        s = P.by_id[sid]
        mine = [boxes[g["BeginX"]], boxes[g["EndX"]]]
        solid = [b for k, b in boxes.items() if k not in (g["BeginX"], g["EndX"]) and not any(holds(b, q) for q in mine)]
        pts = walk(two[0], two[1], solid, placed)
        placed += list(zip(pts, pts[1:]))
        for n, walking, (x, y) in (("Begin", walks[0], pts[0]), ("End", walks[1], pts[-1])):
            for ax, val in (("X", x), ("Y", y)) if walking else ():
                find_cell(s, n + ax).set("V", num(float(val)))
        out[sid] = (pts, middle(pts), None)
        stats.written += 1
    return out


def _route(ev: _Eval, sid: str, s, stats: Stats, obstacles=(), taken=None, dots=(), paths=None, walked=None) -> None:
    """A connector glued at both ends gets its stored route: an orthogonal path between its end points (straight on one row / column,
    else one or two bends, a pin facing up / down entered vertically), as Geometry rows in its own frame. Visio re-routes a dynamic
    connector when it opens the file; the stored route is what every other reader sees."""
    if _master_name(ev, sid) != "Dynamic connector":       # WaveSpan / WaveEdge draw their own geometry between their glue points
        return
    fb, _ = ev.formula(sid, "BeginX")
    fe, _ = ev.formula(sid, "EndX")
    mb, me = _END.search(fb or ""), _END.search(fe or "")
    if not (mb and me) and walked is None:
        return
    try:
        a = (float(ev.cell(sid, "BeginX")), float(ev.cell(sid, "BeginY")))
        z = (float(ev.cell(sid, "EndX")), float(ev.cell(sid, "EndY")))
        ox = float(ev.cell(sid, "PinX")) - float(ev.cell(sid, "LocPinX"))
        oy = float(ev.cell(sid, "PinY")) - float(ev.cell(sid, "LocPinY"))
    except (EvalError, ValueError, TypeError):
        return

    def direction(m):
        sh, cp = m.group(1), m.group(2)
        try:
            if max(float(ev.cell(sh, "Width")), float(ev.cell(sh, "Height"))) <= 0.1:
                return 0.0, 0.0           # a junction dot / bend waypoint has no side: a wire may leave it any way
        except (EvalError, ValueError, TypeError):
            pass
        try:
            d = (float(ev.cell(sh, f"Connections.{cp}.DirX")), float(ev.cell(sh, f"Connections.{cp}.DirY")))
        except (EvalError, ValueError, TypeError):
            d = (0.0, 0.0)
        if d == (0.0, 0.0):          # no direction stored: the body edge the pin sits on (left / right / bottom / top)
            try:
                x, y = float(ev.cell(sh, f"Connections.{cp}.X")), float(ev.cell(sh, f"Connections.{cp}.Y"))
                w, h = float(ev.cell(sh, "Width")), float(ev.cell(sh, "Height"))
                if w > 0.1 and h > 0.1:           # a junction / bend (tiny) has no side
                    d = ((-1.0, 0.0) if abs(x) < 1e-6 else (1.0, 0.0) if abs(x - w) < 1e-6 else
                         (0.0, -1.0) if abs(y) < 1e-6 else (0.0, 1.0) if abs(y - h) < 1e-6 else (0.0, 0.0))
            except (EvalError, ValueError, TypeError):
                pass
        return d

    from visiowork.vsdx.route import route
    fixed = getattr(ev.P.doc, "fixed_routes", {}).get(s) or walked
    net = ""
    for sec in s.findall(V + "Section"):
        if sec.get("N") == "Property":
            for r in sec.findall(V + "Row"):
                if (r.get("N") or "").lower() == "net":
                    c = find_cell(r, "Value")
                    net = (c.get("V") if c is not None else "") or ""
    mine = taken.setdefault(net, []) if (taken is not None and net) else []
    foreign = [box for box, nets in dots if net not in nets]       # other nets' dots: never routed through
    sig = re.sub(r"\s*\[[^\]]*\]$", "", net).strip()          # `toggle_s [fb]` is a piece of `toggle_s`: not another net
    others = [seg for n, segs in (taken or {}).items() if re.sub(r"\s*\[[^\]]*\]$", "", n).strip() != sig for seg in segs]
    if fixed:               # the builder's own route (block `routes: fixed`) or _walk's: begin / end sit on its end points
        pts = [a] + list(fixed[0][1:-1]) + [z]
    else:
        pts = route(a, z, direction(mb), direction(me), list(obstacles) + foreign, mine, others)
    mine += list(zip(pts, pts[1:]))
    if paths is not None:
        paths[sid] = list(pts)
    for sec in [x for x in s.findall(V + "Section") if x.get("N") == "Geometry"]:
        s.remove(sec)
    sec = ET.SubElement(s, V + "Section", {"N": "Geometry", "IX": "0"})
    for n, v in (("NoFill", "1"), ("NoLine", "0"), ("NoShow", "0"), ("NoSnap", "0"), ("NoQuickDrag", "0")):
        ET.SubElement(sec, V + "Cell", {"N": n, "V": v})
    for i, (x, y) in enumerate(pts, 1):
        r = ET.SubElement(sec, V + "Row", {"T": "MoveTo" if i == 1 else "LineTo", "IX": str(i)})
        ET.SubElement(r, V + "Cell", {"N": "X", "V": num(round(x - ox, 6))})
        ET.SubElement(r, V + "Cell", {"N": "Y", "V": num(round(y - oy, 6))})
    m = ev.P.master_of.get(sid)
    for msec in (m.findall(V + "Section") if m is not None else []):
        if msec.get("N") == "Geometry":
            if msec.get("IX") != "0":
                ET.SubElement(s, V + "Section", {"N": "Geometry", "IX": msec.get("IX"), "Del": "1"})
                continue
            for r in msec.findall(V + "Row"):
                if int(r.get("IX", "0")) > len(pts):
                    ET.SubElement(sec, V + "Row", {"T": r.get("T", "LineTo"), "IX": r.get("IX"), "Del": "1"})
    if fixed and fixed[1]:          # the label beside the route, where the builder found room
        lx, ly = num(round(fixed[1][0] - ox, 6)), num(round(fixed[1][1] - oy, 6))
        if walked is None:          # a walking connector's label is Visio's to place: only the cached TxtPin is written for it
            ctl = section(s, "Control")
            r = next((x for x in ctl.findall(V + "Row") if x.get("N") == "TextPosition"), None)
            if r is None:
                r = ET.SubElement(ctl, V + "Row", {"N": "TextPosition"})
            for n, v in (("X", lx), ("Y", ly)):
                set_cell(r, n, float(v))
        for n, v in (("TxtPinX", lx), ("TxtPinY", ly)):
            set_cell(s, n, float(v), "Inh")
        if len(fixed) > 2 and fixed[2]:          # wide enough for the label on one line
            set_cell(s, "TxtWidth", float(fixed[2]), "Inh")
            set_cell(s, "TxtLocPinX", float(fixed[2]) / 2, "Inh")
    stats.written += 1


def _fields(ev: _Eval, sid: str, s, stats: Stats) -> None:
    """Text fields: <fld IX=n> takes the evaluated Value of Field row n (formatted as Visio shows a plain value)."""
    t = s.find(V + "Text")
    local = t is not None
    if t is None:                       # an inherited text: evaluate the master's fields, keep a local copy only when one differs
        m = ev.P.master_of.get(sid)
        mt = m.find(V + "Text") if m is not None else None
        if mt is None or mt.find(V + "fld") is None:
            return
        import copy
        t = copy.deepcopy(mt)
    changed = False
    for fld in t.findall(V + "fld"):
        ix = fld.get("IX")
        f, c, from_master = None, None, False
        for el in (s, ev.P.master_of.get(sid)):
            from_master = el is not s
            if el is None:
                continue
            for sec in el.findall(V + "Section"):
                if sec.get("N") == "Field":
                    for r in sec.findall(V + "Row"):
                        if _row_key("Field", r, 0) == ix:
                            c = find_cell(r, "Value")
                            f = c.get("F") if c is not None else None
            if f not in (None, "Inh"):
                break
        if not f:
            continue
        if from_master and "Sheet." in f:
            f = ev._remap(sid, f)
        ev.stack.append(sid)
        try:
            v = evaluate(ev._prep(sid, f), lambda n: ev.name(sid, n), ev.funcs)
        except (EvalError, ValueError, TypeError, ZeroDivisionError):
            continue
        finally:
            ev.stack.pop()
        txt = num(v) if isinstance(v, float) else _s(v)
        if fld.text != txt:
            fld.text = txt
            changed = True
            stats.written += 1
    if changed and not local:
        from visiowork.vsdx.xml import _place
        _place(s, t)


FIT_MARGIN = 0.25        # inches kept free around the content when a page grows to fit it


def fit_page(doc, pg) -> tuple | None:
    """Grow the page (never shrink it) so every top-level shape lies inside it with FIT_MARGIN around: a page the user sized too small
    for what was generated on it (a waveform wider than the page, a title above its top) would cut the figure in Visio and print.
    Returns the new (width, height) or None when it already fits. Shapes left of / below the origin are not moved (the spec put them
    there); the lint reports them."""
    ev = _Eval(_Page(doc, pg, pg.sheet), Stats())
    x1 = y1 = 0.0
    for s in pg.shapes:
        sid = s.get("ID")
        try:
            if find_cell(s, "BeginX") is not None or ev.formula(sid, "BeginX")[0]:
                xs = [float(ev.cell(sid, "BeginX")), float(ev.cell(sid, "EndX"))]
                ys = [float(ev.cell(sid, "BeginY")), float(ev.cell(sid, "EndY"))]
            else:
                x0 = float(ev.cell(sid, "PinX")) - float(ev.cell(sid, "LocPinX"))
                y0 = float(ev.cell(sid, "PinY")) - float(ev.cell(sid, "LocPinY"))
                xs, ys = [x0 + float(ev.cell(sid, "Width"))], [y0 + float(ev.cell(sid, "Height"))]
        except (EvalError, ValueError, TypeError):
            continue
        x1, y1 = max(x1, *xs), max(y1, *ys)
    w = float(find_cell(pg.sheet, "PageWidth").get("V"))
    h = float(find_cell(pg.sheet, "PageHeight").get("V"))
    nw, nh = max(w, round(x1 + FIT_MARGIN, 3)), max(h, round(y1 + FIT_MARGIN, 3))
    if (nw, nh) == (w, h):
        return None
    pg.set_size(nw, nh)
    return nw, nh


def recalc(doc) -> Stats:
    """Every generated (non-frozen) page of `doc` (a vsdx.package.Doc)."""
    stats = Stats()
    for pg in doc.pages:
        if not pg.frozen:
            recalc_page(doc, pg, stats)
            fit_page(doc, pg)
    return stats
