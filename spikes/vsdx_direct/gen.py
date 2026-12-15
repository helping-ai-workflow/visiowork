"""Spike S1 generator: write .vsdx pages directly as XML (no Visio).

Template = a .vsdx Visio built once with the CURRENT path (masters already in its document stencil, page 1 = one WaveDiagram with
>= 3 lanes, used as the shape PROTOTYPES). The generator copies every package part, then writes new page XML:

* waveform: per lane, clone the prototype cluster [lane (+ its child), tail (+ nested spawner), name, phase spacer, cells...] of the
  same KIND (rows 1-2 = the master-less shapes the WaveDiagram ungroup leaves; rows >= 3 = what the lane's "insert below" builds),
  renumber IDs, rewrite every Sheet.<id>! reference, and set only the STATE cells (values that formulas / SETF never recompute:
  pins, list order caches, Shape Data, lane slots, registry slot formulas). Every cached result is left for Visio to recompute:
  docProps/custom.xml gets RecalcDocument.
* schematic: an offline interpreter of the existing `schem_ops` Ops (drop / connect / container_add): master instances with only
  the local overrides, container Relationships (DEPENDSON), glue = BeginX/EndX PAR(PNT(Sheet.n!Connections.cp.X ...)) formulas +
  a <Connect> row per glued end.
"""
from __future__ import annotations

import copy
import io
import re
import zipfile
import xml.etree.ElementTree as ET

from spikes.vsdx_direct.vsdxlib import NS, RNS, V, cellmap
from visiowork.wave import build as wbuild

ET.register_namespace("", NS)
ET.register_namespace("r", RNS)
SHEET = re.compile(r"Sheet\.(\d+)!")
DEP = re.compile(r"DEPENDSON\((\d+),")


def _q(s: str) -> str:
    return s


class Template:
    def __init__(self, path: str):
        with zipfile.ZipFile(path) as z:
            self.parts = {n: z.read(n) for n in z.namelist()}
            self.order = z.namelist()
        self.page1 = ET.fromstring(self.parts["visio/pages/page1.xml"])
        self.pages_xml = ET.fromstring(self.parts["visio/pages/pages.xml"])
        mx = ET.fromstring(self.parts["visio/masters/masters.xml"])
        rels = self.parts["visio/masters/_rels/masters.xml.rels"].decode()
        rmap = {a: b for a, b in re.findall(r'Id="(rId\d+)"[^>]*Target="([^"]+)"', rels)}
        rmap.update({a: b for b, a in re.findall(r'Target="([^"]+)"[^>]*Id="(rId\d+)"', rels)})
        self.masters = {}   # NameU -> (master id, top shape element)
        for m in mx.findall(V + "Master"):
            rid = m.find(V + "Rel").get("{%s}id" % RNS)
            root = ET.fromstring(self.parts["visio/masters/" + rmap[rid]])
            self.masters[m.get("NameU")] = (m.get("ID"), root.find(V + "Shapes")[0])
        self._protos()

    # ---------------------------------------------------------------- wave prototypes
    def _protos(self):
        top = list(self.page1.find(V + "Shapes"))
        self.by_id = {s.get("ID"): s for s in top}
        uval = lambda s, r: getv(s, ("User", r, "Value"))
        self.D = next(s for s in top if uval(s, "IsWD") == "1")
        lanes = [s for s in top if uval(s, "Join") is not None]
        self.lanes = {int(float(uval(s, "Row"))): s for s in lanes}
        self.proto = {}
        for kind, row in (("A", 1), ("B", 3)):
            L = self.lanes[row]
            mem = self.members(L)
            self.proto[kind] = dict(lane=L, row=row, tail=mem[0], name=mem[1], phase=mem[2], cell0=mem[3], cell=mem[4],
                                    ncells=len(mem) - 3)
        self.unit = float(cellmap(self.D)[("Property", "Unit", "Value")].get("V"))
        self.name_col = float(cellmap(self.D)[("Property", "NameCol", "Value")].get("V"))
        a = self.proto["A"]["lane"]
        self.porigin = (float(cellmap(a)[("", "", "PinX")].get("V")) + 5e-6, float(cellmap(a)[("", "", "PinY")].get("V")))

    def members(self, L):
        f = cellmap(L)[("", "", "Relationships")].get("F")
        return [self.by_id[i] for i in re.findall(r"Sheet\.(\d+)!SheetRef", f)]


# ---------------------------------------------------------------- XML helpers
def setc(shape, n, v, f=None, u=None):
    """Top-level cell N of `shape`: set V (and F when given, '' = drop F)."""
    for c in shape.findall(V + "Cell"):
        if c.get("N") == n:
            break
    else:
        c = ET.SubElement(shape, V + "Cell", {"N": n})
        # cells must precede Sections / Text / Shapes: move it up
        shape.remove(c)
        idx = next((i for i, el in enumerate(shape) if el.tag != V + "Cell"), len(shape))
        shape.insert(idx, c)
    c.set("V", str(v))
    if f is not None:
        if f == "":
            c.attrib.pop("F", None)
        else:
            c.set("F", f)
    if u:
        c.set("U", u)
    return c


def section(shape, name):
    for s in shape.findall(V + "Section"):
        if s.get("N") == name:
            return s
    s = ET.Element(V + "Section", {"N": name})
    idx = next((i for i, el in enumerate(shape) if el.tag in (V + "Text", V + "Shapes")), len(shape))
    shape.insert(idx, s)
    return s


def setrow(shape, sec, row, v, f=None, u=None, cell="Value"):
    s = section(shape, sec)
    for r in s.findall(V + "Row"):
        if r.get("N") == row:
            break
    else:
        r = ET.SubElement(s, V + "Row", {"N": row})
    for c in r.findall(V + "Cell"):
        if c.get("N") == cell:
            break
    else:
        c = ET.SubElement(r, V + "Cell", {"N": cell})
    c.set("V", str(v))
    if f is not None:
        if f == "":
            c.attrib.pop("F", None)
        else:
            c.set("F", f)
    if u:
        c.set("U", u)
    return c


def getv(shape, key):
    c = cellmap(shape).get(key)
    return None if c is None else c.get("V")


def remap(shape, idmap: dict):
    """Rewrite every Sheet.<id>! reference in every formula of the subtree; renumber nested shape ids."""
    for el in shape.iter():
        f = el.get("F")
        if f and "Sheet." in f:
            el.set("F", SHEET.sub(lambda m: f"Sheet.{idmap.get(m.group(1), m.group(1))}!", f))


def set_text(shape, text):
    t = shape.find(V + "Text")
    if t is None:
        t = ET.SubElement(shape, V + "Text")
    kids = list(t)
    last = kids[-1] if kids else None
    if last is not None:
        last.tail = text + "\n"
    else:
        t.text = text + "\n"


class Ids:
    def __init__(self, start=1):
        self.n = start - 1

    def take(self) -> int:
        self.n += 1
        return self.n


def clone(proto, ids: Ids, idmap: dict) -> ET.Element:
    """Deep copy with fresh ids for the shape and every nested shape (old -> new recorded in idmap)."""
    s = copy.deepcopy(proto)
    for el in s.iter(V + "Shape"):
        new = str(ids.take())
        idmap[el.get("ID")] = new
        el.set("ID", new)
    return s


def rename(s, seen: dict):
    """NameU / Name: Visio's '<base>.<id>' for the 2nd+ shape of a base name on the page (master-less shapes carry it)."""
    nu = s.get("NameU")
    if not nu:
        return
    base = re.sub(r"\.\d+$", "", nu)
    if base in seen:
        s.set("NameU", f"{base}.{s.get('ID')}")
        if s.get("Name"):
            s.set("Name", re.sub(r"\.\d+$", "", s.get("Name")) + f".{s.get('ID')}")
    else:
        s.set("NameU", base)
        if s.get("Name"):
            s.set("Name", re.sub(r"\.\d+$", "", s.get("Name")))
    seen[base] = 1


def _f(x: float) -> str:
    return repr(float(x))


XK = ("PX", "Tx", "LL", "DPX", "DL")
YK_OWN = ("PT", "TY")
YK_D = ("DPT", "Dt")


def shift_cached(s, ps, dx, dy_own, dy_d):
    """Translate the CACHED position results (and SETF-written position caches) so that no relayout trigger sees a stale position
    on load (a trigger that fires against a stale cache moves the shape to a wrong place: seen in the first generated document)."""
    for keys, d in ((XK, dx), (YK_OWN, dy_own), (YK_D, dy_d)):
        for k in keys:
            v = getv(ps, ("User", k, "Value"))
            if v not in (None, ""):
                try:
                    setrow(s, "User", k, _f(float(v) + d))
                except ValueError:
                    pass


# ---------------------------------------------------------------- waveform page
D_LAST = False
PI_MODE = False       # no RecalcDocument: mark only the edited input cells with <?NewValue V?> (a local recalc, like an edit)


def mark(c):
    if PI_MODE and c is not None and not any(x.tag is ET.PI for x in c):
        c.append(ET.PI("NewValue", "V"))
    return c
NO_AUTOSIZE = True
PATCH = ""


def wave_page(t: Template, diagrams: list, ids: Ids) -> list:
    """diagrams: [(WaveDoc, (ox, oy))]. Returns the top-level shape elements (z-order)."""
    out, seen = [], {}
    U, NC = t.unit, t.name_col
    pox, poy = t.porigin
    for doc, (ox, oy) in diagrams:
        n = len(doc.lanes)
        assert 1 <= n <= 32
        for ln in doc.lanes:
            assert ln.period == 1 and ln.phase == 0, "spike: period 1 / phase 0 only"
        dmap: dict = {}
        D = clone(t.D, ids, dmap)
        did = D.get("ID")
        dx, dy = ox - pox, oy - poy
        for k in ("PinX", "PinY"):
            pv = float(getv(t.D, ("", "", k)))
            setc(D, k, _f(pv + (dx if k == "PinX" else dy)))
        lane_ids, lane_w = [], []
        clusters, local = [], []
        for row in range(1, n + 1):
            kind = "A" if row <= 2 else "B"
            P = t.proto[kind]
            lane = doc.lanes[row - 1]
            ncell = len(lane.cells)
            m: dict = {t.D.get("ID"): did}
            L = clone(P["lane"], ids, m)
            tail = clone(P["tail"], ids, m)
            name = clone(P["name"], ids, m)
            ph = clone(P["phase"], ids, m)
            cells = [clone(P["cell0"] if i == 0 else P["cell"], ids, dict()) for i in range(ncell)]
            # every cell clone refers to the prototype lane: map it to the new lane
            lid = L.get("ID")
            clusters.append((row, kind, P, lane, L, tail, name, ph, cells, m))
            lane_ids.append(lid)
            lane_w.append(NC + ncell * U + 1e-5)
        for (row, kind, P, lane, L, tail, name, ph, cells, m) in clusters:
            lid = L.get("ID")
            pl = P["lane"]
            # translation of this lane cluster from its prototype
            ddx = dx
            ddy = (oy - (row - 1) * wbuild.LANE_PITCH) - (poy - (P["row"] - 1) * wbuild.LANE_PITCH)
            for s, ps in ((L, pl), (tail, P["tail"]), (name, P["name"]), (ph, P["phase"])):
                remap(s, m)
                for k in ("PinX", "PinY"):
                    pv = float(getv(ps, ("", "", k)))
                    setc(s, k, _f(pv + (ddx if k == "PinX" else ddy)))
                shift_cached(s, ps, ddx, ddy, dy)
            # lane: size, data, text, slots, registry slot
            ncell = len(cells)
            W = NC + ncell * U + 1e-5
            lx = float(getv(pl, ("", "", "PinX"))) + ddx - float(getv(pl, ("", "", "LocPinX")))
            setc(L, "Width", _f(W))
            if kind == "B":
                setc(L, "PinX", _f(lx + W / 2))
                setc(L, "LocPinX", _f(W / 2))
            for k, v in wbuild._lane_data(lane, doc).items():
                pv = cellmap(pl).get(("Property", k, "Value"))
                mark(setrow(L, "Property", k, v, u=pv.get("U") if pv is not None else "STR"))
            set_text(L, lane.name)
            eff = wbuild.effective_cells(lane.cells)
            sig = [(v if v != "=" else "=" + lab) for v, lab, _ in eff]
            for i in range(1, wbuild.CAP + 1):
                c = setrow(L, "User", f"Sl{i}", sig[i - 1] if i <= ncell else ".")
                if i <= max(ncell, P["ncells"]):
                    mark(c)
            for r in ("IdRef", "RowRef", "NxRef", "PvRef", "QRef"):
                c = cellmap(L)[("User", r, "Value")]
                c.set("F", re.sub(r"(\d+)$", str(row), c.get("F")))
            q = lambda k: k + k * 1e-12
            for r, v in (("Slot", row), ("Pos", row), ("Row", row), ("RowRef", row), ("PubPos", 1000 + row), ("MyID", lid),
                         ("DID", did), ("Key", row), ("QRef", _f(q(row))), ("NL", n), ("DNL", n), ("DFree", n + 1 if n < 32 else 99),
                         ("PvRef", _f(q(row - 1)) if row > 1 else "-1000000000"),
                         ("NxRef", _f(q(row + 1)) if row < n else "1000000000")):
                setrow(L, "User", r, v)
            if kind == "B":
                setrow(L, "User", "PreRow", row)
                setrow(L, "User", "From", lane_ids[row - 2])
            setrow(L, "User", "Clip", sig[0][:1] if sig else "0")
            if PATCH == "pubpos":   # spike experiment: no LISTMEMBERCOUNT() transient in the lane's published position
                c = cellmap(L)[("User", "PubPos", "Value")]
                c.set("F", "IF(User.Del=1,1000000000,IF(User.HP=1,User.Pos+1000,0))")
            if PATCH == "hold":     # spike experiment: lane position triggers frozen until D's User.Hold is cleared after open
                for r in ("Fx", "Fy"):
                    c = cellmap(L)[("User", r, "Value")]
                    c.set("F", c.get("F").replace("IF(AND(User.Live=1,", f"IF(AND(User.Live=1,Sheet.{did}!User.Hold=0,", 1))
            # list membership, in list order
            mem = [tail, name, ph] + cells
            setc(L, "Relationships", "0", "SUM(DEPENDSON(2," + ",".join(f"Sheet.{x.get('ID')}!SheetRef()" for x in mem) + "))")
            for x in mem:
                setc(x, "Relationships", "0", f"SUM(DEPENDSON(5,Sheet.{lid}!SheetRef()))")
            # cells: pins + list-order caches + Shape Data
            pc0x = float(getv(P["cell0"], ("", "", "PinX")))
            pcy = float(getv(P["cell0"], ("", "", "PinY")))
            ll = float(getv(P["cell0"], ("User", "LL", "Value"))) + ddx
            for i, (c, (v, lab, node)) in enumerate(zip(cells, eff)):
                remap(c, {pl.get("ID"): lid})
                setc(c, "PinX", _f(pc0x + ddx + i * U))
                setc(c, "PinY", _f(pcy + ddy))
                setrow(c, "User", "LL", _f(ll))
                setrow(c, "User", "Lo", 4 + i)
                setrow(c, "User", "Ord", 4 + i)
                setrow(c, "User", "Idx", 1 + i)
                setrow(c, "User", "PX", _f(pc0x + ddx + i * U - U / 2))
                pt = getv(P["cell0"], ("User", "PT", "Value"))
                setrow(c, "User", "PT", _f(float(pt) + ddy))
                mark(setrow(c, "Property", "Value", v, u="STR"))
                if lab or getv(c, ("Property", "Label", "Value")) is not None:
                    mark(setrow(c, "Property", "Label", lab, u="STR"))
                if node or getv(c, ("Property", "Node", "Value")) is not None:
                    mark(setrow(c, "Property", "Node", node, u="STR"))
            for s in (L, tail, name, ph, *cells):
                rename(s, seen)
            local += [L, tail, name, ph] + cells
        # D registry (+ the cached ranks so that nothing re-sorts on load)
        shift_cached(D, t.D, dx, dy, dy)
        q = lambda k: k + k * 1e-12
        for r, v in (("NL", n), ("Free", n + 1 if n < 32 else 99), ("Max", max(len(l.cells) for l in doc.lanes)),
                     ("MaxW", _f(max(lane_w)))):
            setrow(D, "User", r, v)
        for k in range(1, 33):
            on = k <= n
            setrow(D, "User", f"A{k}", 1 if on else 0)
            setrow(D, "User", f"Q{k}", _f(q(k)) if on else "1000000000")
            setrow(D, "User", f"R{k}", k if on else 0)
            setrow(D, "User", f"Nx{k}", _f(q(k + 1)) if k < n else "1000000000")
            setrow(D, "User", f"Pv{k}", _f(q(k - 1)) if (on and k > 1) else ("-1000000000" if on else _f(q(n))))
        for k in range(1, 33):
            if k <= n:
                setrow(D, "User", f"P{k}", 1000 + k, f=f"Sheet.{lane_ids[k - 1]}!User.PubPos")
                setrow(D, "User", f"I{k}", lane_ids[k - 1], f=f"Sheet.{lane_ids[k - 1]}!User.MyID")
                setrow(D, "User", f"N{k}", len(doc.lanes[k - 1].cells))
                setrow(D, "User", f"W{k}", _f(lane_w[k - 1]))
            else:
                setrow(D, "User", f"P{k}", "-", f="", u="STR")
                setrow(D, "User", f"I{k}", "-", f="", u="STR")
                setrow(D, "User", f"N{k}", 0)
                setrow(D, "User", f"W{k}", 0)
        if PATCH == "hold":
            setrow(D, "User", "Hold", 1)
        rename(D, seen)
        out += (local + [D]) if D_LAST else ([D] + local)
    return out


# ---------------------------------------------------------------- schematic page (offline Ops interpreter)
def _master_cp_rows(mshape) -> dict:
    out = {}
    for s in mshape.findall(V + "Section"):
        if s.get("N") == "Connection":
            for i, r in enumerate(s.findall(V + "Row")):
                ix = int(r.get("IX")) if r.get("IX") is not None else i
                out[r.get("N") or f"Row_{ix + 1}"] = ix
    return out


def _master_prop_rows(mshape) -> dict:
    out = {}
    for s in mshape.findall(V + "Section"):
        if s.get("N") == "Property":
            for r in s.findall(V + "Row"):
                c = {x.get("N"): x for x in r.findall(V + "Cell")}
                out[r.get("N").lower()] = (r.get("N"), c.get("Type").get("V") if c.get("Type") is not None else "0",
                                           c["Value"].get("V") if "Value" in c else "")
    return out


def _nsub(el) -> int:
    return sum(1 for _ in el.iter(V + "Shape")) - 1


def schem_page(t: Template, ops, ids: Ids):
    """Interpret drop / connect / container_add ops into master instances; returns (shapes, connects)."""
    import json
    refs, shapes, connects = {}, [], []
    members: dict = {}
    for op in json.loads(ops.to_json())["ops"]:
        k = op["kind"]
        if k == "drop":
            mname = op["master"].split("!", 1)[-1]
            mid, ms = t.masters[mname]
            sid = ids.take()
            s = ET.Element(V + "Shape", {"ID": str(sid), "NameU": mname, "Type": ms.get("Type"), "Master": mid})
            setc(s, "PinX", _f(op["x"]))
            setc(s, "PinY", _f(op["y"]))
            if "w" in op:
                setc(s, "Width", _f(op["w"]), u="IN")
            if "h" in op:
                setc(s, "Height", _f(op["h"]), u="IN")
            _data(s, ms, op.get("data") or {})
            _cells(s, op.get("cells") or {})
            # nested master shapes: one instance child per master sub-shape (ids follow the parent, as Visio allocates them)
            subs = list(ms.iter(V + "Shape"))[1:]
            if subs:
                box = ET.SubElement(s, V + "Shapes")
                _subs(box, ms.find(V + "Shapes"), ids)
            refs[op["ref"]] = s
            shapes.append(s)
        elif k == "connect":
            mid, ms = t.masters["Dynamic connector"]
            sid = ids.take()
            c = ET.Element(V + "Shape", {"ID": str(sid), "NameU": "Dynamic connector", "Type": "Shape", "Master": mid})
            a, b = refs[op["from_shape"]], refs[op["to_shape"]]
            for end, sh, cp in (("Begin", a, op["from_cp"]), ("End", b, op["to_cp"])):
                x, y = _cp_page(t, sh, cp)
                f = f"PAR(PNT(Sheet.{sh.get('ID')}!Connections.{cp}.X,Sheet.{sh.get('ID')}!Connections.{cp}.Y))"
                setc(c, end + "X", _f(x), f)
                setc(c, end + "Y", _f(y), f)
                setc(c, ("Beg" if end == "Begin" else "End") + "Trigger", "2", f"_XFTRIGGER(Sheet.{sh.get('ID')}!EventXFMod)")
                ix = _master_cp_rows(t.masters[_mname(t, sh)][1])[cp]
                connects.append({"FromSheet": str(sid), "FromCell": end + "X", "FromPart": "9" if end == "Begin" else "12",
                                 "ToSheet": sh.get("ID"), "ToCell": f"Connections.{cp}.X", "ToPart": str(100 + ix)})
            setc(c, "LayerMember", "1")
            bx, by = float(getv(c, ("", "", "BeginX"))), float(getv(c, ("", "", "BeginY")))
            ex, ey = float(getv(c, ("", "", "EndX"))), float(getv(c, ("", "", "EndY")))
            setc(c, "PinX", _f((bx + ex) / 2), "Inh")       # a settled cached frame: no transient extents on load
            setc(c, "PinY", _f((by + ey) / 2), "Inh")
            setc(c, "Width", _f(ex - bx), "GUARD(EndX-BeginX)")
            _data(c, ms, op.get("data") or {})
            _cells(c, op.get("cells") or {})
            refs[op["ref"]] = c
            shapes.append(c)
            # a connector between two members of a container joins it (Visio does this on glue)
            for cont, mem in members.items():
                pass
        elif k == "container_add":
            members.setdefault(op["container"], []).append(refs[op["shape"]])
        else:
            raise ValueError(f"spike schem: unsupported op {k}")
    # containers: members + every connector whose both ends sit on members
    conns = [s for s in shapes if s.get("NameU") == "Dynamic connector"]
    for cref, mem in members.items():
        C = refs[cref]
        ids_in = {m.get("ID") for m in mem}
        allm = list(mem)
        for c in conns:
            ends = {x["ToSheet"] for x in connects if x["FromSheet"] == c.get("ID")}
            if ends <= ids_in | {C.get("ID")}:
                allm.append(c)
        setc(C, "Relationships", "0", "SUM(DEPENDSON(1," + ",".join(f"Sheet.{m.get('ID')}!SheetRef()" for m in allm) + "))")
        _fit(t, C, mem)
        setc(C, "LayerMember", "0")
        for m in allm:
            setc(m, "Relationships", "0", f"SUM(DEPENDSON(4,Sheet.{C.get('ID')}!SheetRef()))")
    seen: dict = {}
    for s in shapes:
        rename(s, seen)
    return shapes, connects


def _size(t, sh):
    """Width / height of a dropped master instance (ports widen with their label: the master's own formula)."""
    ms = t.masters[_mname(t, sh)][1]
    w, h = getv(sh, ("", "", "Width")), getv(sh, ("", "", "Height"))
    if w is None:
        f = cellmap(ms)[("", "", "Width")].get("F") or ""
        w = getv(ms, ("", "", "Width"))
        if "LEN(Prop.port" in f:
            port = getv(sh, ("Property", "port", "Value")) or ""
            w = max(0.7, len(port) * 0.09 + 0.3)
    if h is None:
        h = getv(ms, ("", "", "Height"))
    return float(w), float(h)


def _fit(t, C, mem):
    """Container 'expand as needed' (msvSDContainerResize=1): grow to the members' bbox + msvSDContainerMargin (centre kept by
    the union), as Visio's container engine does when a member is added."""
    ms = t.masters[_mname(t, C)][1]
    margin = float(getv(ms, ("User", "msvSDContainerMargin", "Value")))
    cw, ch = _size(t, C)
    cx, cy = float(getv(C, ("", "", "PinX"))), float(getv(C, ("", "", "PinY")))
    x0, y0, x1, y1 = cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2
    for m in mem:
        w, h = _size(t, m)
        px, py = float(getv(m, ("", "", "PinX"))), float(getv(m, ("", "", "PinY")))
        x0, x1 = min(x0, px - w / 2 - margin), max(x1, px + w / 2 + margin)
        y0, y1 = min(y0, py - h / 2 - margin), max(y1, py + h / 2 + margin)
    setc(C, "PinX", _f((x0 + x1) / 2))
    setc(C, "PinY", _f((y0 + y1) / 2))
    setc(C, "Width", _f(x1 - x0))
    setc(C, "Height", _f(y1 - y0), u="IN")


def _mname(t, sh):
    mid = sh.get("Master")
    return next(n for n, (i, _) in t.masters.items() if i == mid)


def _subs(box, mshapes, ids):
    for ms in mshapes.findall(V + "Shape"):
        e = ET.SubElement(box, V + "Shape", {"ID": str(ids.take()), "Type": ms.get("Type"), "MasterShape": ms.get("ID")})
        for a in ("NameU", "IsCustomNameU", "Name", "IsCustomName"):
            if ms.get(a):
                e.set(a, ms.get(a))
        inner = ms.find(V + "Shapes")
        if inner is not None:
            _subs(ET.SubElement(e, V + "Shapes"), inner, ids)


def _data(s, ms, data):
    rows = _master_prop_rows(ms)
    for k, v in data.items():
        name, typ, default = rows.get(k.lower(), (k, "0", None))
        if default is not None and str(default) == str(v):
            continue            # equal to the master value: Visio keeps it inherited
        setrow(s, "Property", name, v, u=None if typ in ("2", "6") else "STR")


def _cells(s, cells):
    for k, f in cells.items():
        setc(s, k, "0", f)   # value unknown here: RecalcDocument recomputes it


def _cp_page(t, sh, cp):
    ms = t.masters[_mname(t, sh)][1]
    cm = cellmap(ms)
    ix = _master_cp_rows(ms)[cp]
    for s in ms.findall(V + "Section"):
        if s.get("N") == "Connection":
            for i, r in enumerate(s.findall(V + "Row")):
                if (int(r.get("IX")) if r.get("IX") is not None else i) == ix:
                    c = {x.get("N"): x.get("V") for x in r.findall(V + "Cell")}
                    lx = float(cm[("", "", "LocPinX")].get("V"))
                    ly = float(cm[("", "", "LocPinY")].get("V"))
                    px, py = float(getv(sh, ("", "", "PinX"))), float(getv(sh, ("", "", "PinY")))
                    return px - lx + float(c.get("X", 0)), py - ly + float(c.get("Y", 0))
    raise KeyError(cp)


# ---------------------------------------------------------------- package
PAGE_HEAD = ("<?xml version='1.0' encoding='utf-8' ?>\n")


def page_xml(shapes, connects=()) -> bytes:
    root = ET.Element(V + "PageContents", {"{http://www.w3.org/XML/1998/namespace}space": "preserve"})
    box = ET.SubElement(root, V + "Shapes")
    box.extend(shapes)
    if connects:
        cb = ET.SubElement(root, V + "Connects")
        for c in connects:
            ET.SubElement(cb, V + "Connect", c)
    return PAGE_HEAD.encode() + ET.tostring(root, encoding="utf-8", xml_declaration=False)


def custom_with_recalc(xml: bytes) -> bytes:
    s = xml.decode("utf-8")
    if "RecalcDocument" in s:
        return xml
    pids = [int(x) for x in re.findall(r'pid="(\d+)"', s)] or [1]
    prop = (f'<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="{max(pids) + 1}" name="RecalcDocument">'
            '<vt:bool>true</vt:bool></property>')
    if "</Properties>" in s:
        s = s.replace("</Properties>", prop + "</Properties>")
    return s.encode("utf-8")


def write(t: Template, out: str, pages: dict, sizes: dict, recalc=True) -> None:
    """pages: {1: bytes, 2: bytes}; sizes: {page: (w, h)}."""
    parts = dict(t.parts)
    for n, xml in pages.items():
        parts[f"visio/pages/page{n}.xml"] = xml
    px = copy.deepcopy(t.pages_xml)
    for i, pg in enumerate(px.findall(V + "Page"), 1):
        if i in sizes:
            ps = pg.find(V + "PageSheet")
            setc(ps, "PageWidth", _f(sizes[i][0]))
            setc(ps, "PageHeight", _f(sizes[i][1]))
            if NO_AUTOSIZE:     # RecalcDocument re-runs Auto Size on load (seen: 11 x 8.5 -> 2 x 1 A4 tiles): pin the page size
                setc(ps, "DrawingResizeType", "0")
                setc(ps, "DrawingSizeType", "3")     # custom size (0 = follow the printer paper, re-applied on RecalcDocument)
    parts["visio/pages/pages.xml"] = PAGE_HEAD.encode() + ET.tostring(px, encoding="utf-8", xml_declaration=False)
    if recalc:
        parts["docProps/custom.xml"] = custom_with_recalc(parts["docProps/custom.xml"])
    parts.pop("docProps/thumbnail.emf", None) if False else None
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n in t.order:
            z.writestr(n, parts[n])
    with open(out, "wb") as f:
        f.write(buf.getvalue())
