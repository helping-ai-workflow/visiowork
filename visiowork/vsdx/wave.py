"""Waveform ops for the vsdx backend: the list-based wave structure the COM path builds, written directly.

What the COM path does, and what is written here instead:
* `wave_diagram` drops the WaveDiagram master, a group [D + 2 lanes] whose EventDrop ungroups it: the group's id is used and freed,
  its children become master-less page shapes (every cell local, as an ungroup leaves them; Sheet references renumbered; the
  xform cells that referred to the group become values) - here: the master's sub-shapes are copied in the same id order.
* `wave_lane_fill` grows a lane with the last cell's InsNext (a copy of that cell, next id) and shrinks it by deleting the last cell.
* `wave_lane_add` fires the lane's InsBelow / InsAbove: one transient id, then the spawner lane nested in the clicked lane's tail
  pops out as the new lane (master-less copy) with master instances of WaveTail / WaveName / WaveBlockPhase and min(longest
  lane, 64) WaveBlock cells, all "0".
* Every state value the list engine / SETF triggers settle (pins, sizes, list orders, lane slots, D's registry, the lanes' row
  references) is computed in `finish`; everything else stays a formula for Visio's open-time recalculation.

The lane slots are written CORRECTLY (`User.Sl<i>` = the signal of the cell with Idx i); the COM path leaves some stale."""
from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET

from visiowork.vsdx.effective import remap_formula
from visiowork.vsdx.xml import V, find_cell, row, section, set_cell, set_text

CAP = 400                # slots per lane (stencil User.Sl1..Sl400)
SPAWN_MAX = 64           # cells a new lane is spawned with at most (seen in the COM references); a fill grows / shrinks it
U_TAIL = 1e-5            # width of a lane's tail
MARGIN = 0.1             # D's margin around its lanes (User.M)
ROW_H = 0.4              # lane height = row pitch
SLOT_PATCH_LEN = None


def _f(x) -> float:
    return float(x)


class Lane:
    def __init__(self, el, kind: str, diagram: "Diagram") -> None:
        self.el = el                 # the lane shape
        self.kind = kind             # "A": an ungrouped lane of the WaveDiagram master; "B": spawned by InsBelow / InsAbove
        self.d = diagram
        self.tail = None
        self.name = None
        self.phase = None
        self.cells: list = []        # cell shapes, left to right
        self.from_id = None          # the clicked lane (B lanes)
        self.pre_row = None
        self.hist: dict = {}         # slot index -> the signal last written there (a deleted cell leaves its slot behind)

    @property
    def members(self) -> list:
        return [self.tail, self.name, self.phase] + self.cells


class Diagram:
    def __init__(self, page, d_el, x: float, y: float) -> None:
        self.page = page
        self.D = d_el
        self.x, self.y = x, y
        self.lanes: list = []        # top to bottom


class WaveEngine:
    def __init__(self, be) -> None:
        self.be = be
        self.diagrams: list = []
        self.lane_of: dict = {}      # id(lane element) -> Lane
        self.cell_lane: dict = {}    # id(cell element) -> Lane

    @property
    def doc(self):
        return self.be.doc

    # ------------------------------------------------------------------ helpers
    def _materialise(self, pg, msub, idmap: dict) -> ET.Element:
        """A master sub-shape (with its nested shapes) as a master-less page shape: ids from idmap (master id -> page id), every
        Sheet.<id>! of every formula renumbered."""
        s = copy.deepcopy(msub)
        for el in s.iter(V + "Shape"):
            el.set("ID", str(idmap[el.get("ID")]))
        for el in s.iter(V + "Cell"):
            f = el.get("F")
            if f and "Sheet." in f:
                f = remap_formula(f, {k: str(v) for k, v in idmap.items()})
                if "Sheet.None!" in f:          # referred to the ungrouped group: Visio keeps the value only
                    el.attrib.pop("F")
                else:
                    el.set("F", f)
        return s

    def _localize_go(self, tail) -> None:
        """A lane spawned from a tail that is a master instance: the spawn re-evaluates the tail's Go and Visio writes it back
        locally, its Sheet.<id> renumbered to the tail's own nested lane."""
        go = self.be.master_row(tail, "User", "Go")
        cell = find_cell(go, "Value") if go is not None else None
        if cell is None or not cell.get("F"):
            return
        sub = tail.find(V + "Shapes").find(V + "Shape")
        set_cell(row(section(tail, "User"), "Go"), "Value", cell.get("V"),
                 remap_formula(cell.get("F"), {sub.get("MasterShape"): sub.get("ID")}))

    def _alloc(self, pg, msub, idmap: dict) -> None:
        for el in msub.iter(V + "Shape"):
            idmap[el.get("ID")] = pg.ids.take()

    @staticmethod
    def _to_value(s, names) -> None:
        for n in names:
            c = find_cell(s, n)
            if c is not None:
                c.attrib.pop("F", None)

    def lane(self, el) -> Lane:
        ln = self.lane_of.get(id(el))
        if ln is None:
            raise ValueError(f"shape {el.get('ID')} is not a wave lane")
        return ln

    # ------------------------------------------------------------------ ops
    def op_wave_diagram(self, op):
        pg = self.doc.page(int(op["page"]))
        mid, top, flat = self.doc.master(op["master"].split("!", 1)[-1])
        pg.ids.skip(1)                                   # the dropped group: ungrouped and gone
        idmap = {top.get("ID"): None}
        children = top.find(V + "Shapes").findall(V + "Shape")
        for ch in children:
            self._alloc(pg, ch, idmap)
        els = []
        taken = {x.get("NameU") for x in pg.shapes if x.get("NameU")}
        for ch in children:
            s = self._materialise(pg, ch, idmap)
            nu = s.get("NameU")
            if nu and nu in taken:                      # a name already on the page: Visio renames to <base>.<id>
                base = re.sub(r"\.\d+$", "", nu)
                s.set("NameU", f"{base}.{s.get('ID')}")
                if s.get("Name") is not None:
                    s.set("Name", f"{re.sub(r'[.]\d+$', '', s.get('Name'))}.{s.get('ID')}")
            set_cell(s, "ShapeShdwShow", 2)
            els.append(s)
        pg.shapes.extend(els)
        byname = {}
        D = next(s for s in els if _user(s, "IsWD") == "1")
        dg = Diagram(pg, D, float(op["x"]), float(op["y"]))
        lanes = [s for s in els if _user(s, "Join") is not None]
        for L in lanes:
            ln = Lane(L, "A", dg)
            mem = _members(L, {s.get("ID"): s for s in els})
            ln.tail, ln.name, ln.phase, ln.cells = mem[0], mem[1], mem[2], mem[3:]
            dg.lanes.append(ln)
            self.lane_of[id(L)] = ln
            for c in ln.cells:
                self.cell_lane[id(c)] = ln
        self.diagrams.append(dg)
        for k, v in (op.get("data") or {}).items():
            self.be.set_data(D, k, v)
        return pg, D

    def op_wave_lane(self, op):
        pg, D = self.be.shape(op["diagram"])
        dg = next(d for d in self.diagrams if d.D is D)
        r = int(op["row"])
        if not 1 <= r <= len(dg.lanes):
            raise ValueError(f"wave_lane: diagram {D.get('ID')} has no live lane in row {r}")
        return pg, dg.lanes[r - 1].el

    def op_wave_cell(self, op):
        pg, L = self.be.shape(op["lane"])
        ln = self.lane(L)
        i = int(op["index"])
        if i >= len(ln.cells):
            raise ValueError(f"wave_cell: index {i} out of range ({len(ln.cells)} cells)")
        return pg, ln.cells[i]

    def op_wave_lane_fill(self, op):
        pg, L = self.be.shape(op["lane"])
        ln = self.lane(L)
        for k, v in (op.get("data") or {}).items():
            self.be.set_data(L, k, v)
        if "name" in op:
            set_text(L, str(op["name"]))
        want = op["cells"]
        if len(want) < 1:
            raise ValueError("wave_lane_fill: a lane needs at least one cell")
        while len(ln.cells) < len(want):
            self._ins_next(pg, ln)
        while len(ln.cells) > len(want):
            c = ln.cells.pop()
            pg.shapes.remove(c)
        for i, (c, (v, lab, node)) in enumerate(zip(ln.cells, want), 1):
            self.be.set_data(c, "Value", str(v))
            self.be.set_data(c, "Label", str(lab))
            self.be.set_data(c, "Node", str(node))
            ln.hist[i] = _sig(c)
        durs = op.get("durs")
        if durs:
            self._runs(ln, [float(d) for d in durs], op.get("halves"))

    def _runs(self, ln: Lane, durs: list, halves=None) -> None:
        """A run lane: each cell its own duration (Shape Data Dur, base units) and start (Start, from the phase spacer). Instance-level
        formulas replace the master's fixed cell width (Unit x the lane's Period) and slot position ((Idx - 1) x Width), so the cell keeps
        its exact time when the diagram's Unit changes or the lane moves."""
        _, top, _ = self.doc.master("WaveBlock")
        fx = find_cell(row(section(top, "User"), "Fx"), "Value").get("F")
        fx_run = fx.replace("(User.Idx-1)*Width", "Prop.Start*LISTSHEETREF()!User.U")
        if fx_run == fx:
            raise ValueError("WaveBlock User.Fx no longer has the (User.Idx-1)*Width slot term: update vsdx/wave.py _runs")
        start = 0.0
        for k, (c, d) in enumerate(zip(ln.cells, durs)):
            self.be.set_data(c, "Dur", d)
            self.be.set_data(c, "Start", start)
            set_cell(c, "Width", d * 0.5, "GUARD(IFERROR(User.One*LISTSHEETREF()!User.U*Prop.Dur,0.5))")
            set_cell(row(section(c, "User"), "Fx"), "Value", 0, fx_run)
            v = (_prop(c, "Value") or "")[:1]
            if halves and k < len(halves) and halves[k] is not None and v in "pPnN":
                self._clipped_clock(c, v, float(halves[k]))
            start += d

    def _clipped_clock(self, c, v: str, half: float) -> None:
        """A clock's last cycle cut at the window end: its mid edge stays half a PERIOD in (Prop.Half, base units), and when the cut
        comes before that edge none is drawn (the master's clock_p / clock_n geometry puts it at Width*0.5)."""
        self.be.set_data(c, "Half", half)
        ix = "10" if v in "pP" else "11"                    # stencil/src/wave_block.yaml geometry: clock_p, clock_n
        on, off = ("Height*0.8", "Height*0.2") if v in "pP" else ("Height*0.2", "Height*0.8")
        xm = "MIN(Width,Prop.Half*LISTSHEETREF()!User.U)"
        after = f"IF(Prop.Half*LISTSHEETREF()!User.U<Width-0.0001,{off},{on})"
        sec = section(c, "Geometry", ix)
        for rix, cells in (("3", {"X": xm}), ("4", {"X": xm, "Y": after}), ("5", {"Y": after})):
            r = next((x for x in sec.findall(V + "Row") if x.get("IX") == rix), None)
            if r is None:
                r = ET.SubElement(sec, V + "Row", {"T": "LineTo", "IX": rix})
            for n, f in cells.items():
                set_cell(r, n, 0, f)

    def _ins_next(self, pg, ln: Lane) -> None:
        src = ln.cells[-1]
        # InsNext first SETFs the lane clipboard with the clicked cell's signal
        set_cell(row(section(ln.el, "User"), "Clip"), "Value", _sig(src), "", "STR")
        c = copy.deepcopy(src)
        sid = pg.ids.take()
        c.set("ID", str(sid))
        if c.get("Master") is None:
            c.set("NameU", f"WaveBlock.{sid}")
            if c.get("Name") is not None:
                c.set("Name", f"WaveBlock.{sid}")
        else:
            for a in ("NameU", "Name", "IsCustomNameU", "IsCustomName"):
                c.attrib.pop(a, None)
        pg.shapes.append(c)                              # a Visio duplicate goes on top of the z-order
        ln.cells.append(c)
        ln.hist[len(ln.cells)] = _sig(src)
        self.cell_lane[id(c)] = ln

    def _spawner_state(self, sp, dg: Diagram, from_id: str, new_row: int, spawn: int) -> None:
        """What InsBelow / InsAbove SETFs into the spawner lane (nested in the clicked lane's tail) before it is copied out."""
        did = dg.D.get("ID")
        user = lambda name, v, f=None: set_cell(row(section(sp, "User"), name), "Value", v, f)
        for nm, f in _D_REFS:
            c = find_cell(row(section(sp, "User"), nm), "Value")
            user(nm, c.get("V") if c is not None else 0, f"Sheet.{did}!{f}")
        user("From", int(from_id))
        user("GN", spawn + 4)
        user("HP", 1)
        user("Pos", new_row)
        user("PreRow", new_row)

    def op_wave_lane_add(self, op):
        pg, R = self.be.shape(op["lane"])
        rl = self.lane(R)
        dg = rl.d
        pg.ids.skip(1)                                   # the transient spawner copy
        new_row = dg.lanes.index(rl) + (2 if op["where"] == "below" else 1)
        spawn = min(max(len(x.cells) for x in dg.lanes), SPAWN_MAX)
        # the spawner: the lane nested in the clicked lane's tail
        if rl.tail.get("Master") is None:
            sp = rl.tail.find(V + "Shapes").find(V + "Shape")
        else:
            sp = rl.tail.find(V + "Shapes").find(V + "Shape")      # the tail instance's nested lane (local overrides)
        self._spawner_state(sp, dg, R.get("ID"), new_row, spawn)
        if rl.tail.get("Master") is None:
            src = copy.deepcopy(sp)
            ids_old = [e.get("ID") for e in src.iter(V + "Shape")]
            idmap = {o: pg.ids.take() for o in ids_old}
            for e in src.iter(V + "Shape"):
                e.set("ID", str(idmap[e.get("ID")]))
            for e in src.iter(V + "Cell"):
                f = e.get("F")
                if f and "Sheet." in f:
                    e.set("F", remap_formula(f, {k: str(v) for k, v in idmap.items()}))
            L = src
        else:
            _, ttop, tflat = self.doc.master("WaveTail")
            msub = ttop.find(V + "Shapes").find(V + "Shape")
            idmap = {}
            self._alloc(pg, msub, idmap)
            idmap[ttop.get("ID")] = int(rl.tail.get("ID"))
            L = self._materialise(pg, msub, idmap)
            self._spawner_state(L, dg, R.get("ID"), new_row, spawn)
        set_cell(row(section(L, "User"), "GN"), "Value", 0)
        for a in ("NameU", "Name"):
            if L.get(a) is not None:
                L.set(a, f"WaveLane.{L.get('ID')}")
        self._to_value(L, ("PinX", "PinY", "Width", "Height"))
        set_cell(L, "ShapeShdwShow", 2)
        self._localize_go(rl.tail)
        # InsBelow / InsAbove leave the clicked lane's tail behind its lane in the z-order (every COM build; PR #10 finding
        # G: a tail left above its lane made Visio hit the wrong lane after a later insert / delete in the UI)
        if rl.tail in pg.shapes and rl.el in pg.shapes and pg.shapes.index(rl.tail) > pg.shapes.index(rl.el):
            pg.shapes.remove(rl.tail)
            pg.shapes.insert(pg.shapes.index(rl.el), rl.tail)
        ln = Lane(L, "B", dg)
        ln.from_id = R.get("ID")
        ln.tail = self.be.instance(pg, "WaveTail", 0, 0)
        ln.name = self.be.instance(pg, "WaveName", 0, 0)
        ln.phase = self.be.instance(pg, "WaveBlockPhase", 0, 0)
        for s in (ln.tail, ln.name, ln.phase):
            for a in ("NameU", "Name"):
                s.attrib.pop(a, None)
        for _ in range(spawn):
            c = self.be.instance(pg, "WaveBlock", 0, 0)
            for a in ("NameU", "Name"):
                c.attrib.pop(a, None)
            self.be.set_data(c, "Value", "0")
            ln.cells.append(c)
            ln.hist[len(ln.cells)] = "0"
            self.cell_lane[id(c)] = ln
        pg.shapes.extend([L] + ln.members)
        row_ix = dg.lanes.index(rl) + (1 if op["where"] == "below" else 0)
        dg.lanes.insert(row_ix, ln)
        ln.pre_row = row_ix + 1
        self.lane_of[id(L)] = ln
        return pg, L

    def op_wave_lane_delete(self, op):
        raise ValueError("vsdx backend: wave_lane_delete edits an existing page (use --via com)")

    op_wave_sweep = op_wave_lane_delete
    op_insert_cycle = op_wave_lane_delete

    def on_connect(self, pg, conn, a, b) -> None:
        pass

    # ------------------------------------------------------------------ settle
    def finish(self) -> None:
        for dg in self.diagrams:
            self._settle(dg)

    def _settle(self, dg: Diagram) -> None:
        be = self.be
        D = dg.D
        did = D.get("ID")
        _, gtop, _ = self.doc.master("WaveDiagram")
        gv = _cellv(gtop)
        dx = dg.x - gv("LocPinX")
        dtop = dg.y - gv("LocPinY") + gv("Height")
        set_cell(D, "PinX", dx)
        set_cell(D, "PinY", dtop)
        unit = float(_prop(D, "Unit") or 0.5)
        nc = float(_prop(D, "NameCol") or 1.5)
        left = dx + MARGIN
        n = len(dg.lanes)
        widths = []
        for r, ln in enumerate(dg.lanes, 1):
            L = ln.el
            per = float(_prop(L, "Period") or 1)
            ph = float(_prop(L, "Phase") or 0)
            runs = any(_prop(c, "Dur") not in (None, "") for c in ln.cells)
            cw = [float(_prop(c, "Dur") or per) * unit for c in ln.cells] if runs else [per * unit] * len(ln.cells)
            W = nc + ph * unit + sum(cw) + U_TAIL
            widths.append(W)
            top = dtop - MARGIN - (r - 1) * ROW_H
            lx = _cellf(L, "LocPinX", W, ROW_H)
            ly = _cellf(L, "LocPinY", W, ROW_H)
            set_cell(L, "Width", W)
            set_cell(L, "Height", ROW_H)
            set_cell(L, "PinX", left + lx)
            set_cell(L, "PinY", top - ROW_H + ly)
            # members, left to right
            x = left
            ws = [U_TAIL, nc, ph * unit] + cw
            lid = L.get("ID")
            for k, (m, w) in enumerate(zip(ln.members, ws), 1):
                if k > 3 and runs:          # a run cell's own width (its formula is Dur x Unit, written by _runs)
                    set_cell(m, "Width", w, find_cell(m, "Width").get("F"))
                set_cell(m, "PinX", x + w / 2)
                set_cell(m, "PinY", top - ROW_H / 2)
                be_user = lambda name, v: set_cell(row(section(m, "User"), name), "Value", v)
                be_user("LL", left)
                be_user("Lo", k)
                if ln.kind == "B":
                    be_user("LK", 0)
                    be_user("LP", 3)
                    set_cell(m, "ShapeFixedCode", 1)
                    set_cell(m, "Relationships", 0, f"SUM(DEPENDSON(5,Sheet.{lid}!SheetRef()))")
                x += w
            set_cell(L, "Relationships", 0, "SUM(DEPENDSON(2," + ",".join(f"Sheet.{m.get('ID')}!SheetRef()" for m in ln.members) + "))")
            # lane slots: the signal of each cell (index = Idx), "." past the last cell
            sig = [_sig(c) for c in ln.cells]
            hist = dict(ln.hist)
            hist.update({i: v for i, v in enumerate(sig, 1)})
            for i, v in hist.items():
                set_cell(row(section(L, "User"), f"Sl{i}"), "Value", v, "", "STR")
            user = lambda name, v, f=None: set_cell(row(section(L, "User"), name), "Value", v, f)
            user("Pos", r)
            user("Slot", r)
            for nm, reg in (("IdRef", "I"), ("RowRef", "R"), ("NxRef", "Nx"), ("PvRef", "Pv"), ("QRef", "Q")):
                c = find_cell(row(section(L, "User"), nm), "Value")
                user(nm, c.get("V") if c is not None else 0, f"Sheet.{did}!User.{reg}{r}")
            if ln.kind == "B":
                user("Fresh", 0)
        for k, ln in enumerate(dg.lanes, 1):
            dset = lambda name, v, f=None: set_cell(row(section(D, "User"), name), "Value", v, f)
            dset(f"N{k}", len(ln.cells))
            dset(f"W{k}", widths[k - 1])
            dset(f"I{k}", int(ln.el.get("ID")), f"Sheet.{ln.el.get('ID')}!User.MyID")
            dset(f"P{k}", 1000 + k, f"Sheet.{ln.el.get('ID')}!User.PubPos")


# the spawner's references to its diagram D (User row -> formula on D)
_D_REFS = (("DFree", "User.Free"), ("DID", "ID()"), ("DM", "User.M"), ("DMax", "User.Max"), ("DNC", "Prop.NameCol"),
           ("DNL", "User.NL"), ("DPT", "User.PT"), ("DPX", "User.PX"), ("DSeq", "User.On"), ("DTL", "User.TL"),
           ("DU", "Prop.Unit"))


def _user(s, name):
    sec = section(s, "User", create=False)
    if sec is None:
        return None
    r = row(sec, name, create=False)
    if r is None:
        return None
    c = find_cell(r, "Value")
    return c.get("V") if c is not None else None


def _prop(s, name):
    sec = section(s, "Property", create=False)
    if sec is None:
        return None
    for r in sec.findall(V + "Row"):
        if (r.get("N") or "").lower() == name.lower():
            c = find_cell(r, "Value")
            return c.get("V") if c is not None else None
    return None


def _cellv(el):
    def g(n):
        return float(find_cell(el, n).get("V"))
    return g


def _cellf(el, n, w, h) -> float:
    """LocPinX / LocPinY of a lane: Width*k / Height*k formulas, evaluated for the lane's size."""
    c = find_cell(el, n)
    f = c.get("F") or ""
    m = re.fullmatch(r"(Width|Height)\*([\d.]+)", f)
    if m:
        return (w if m.group(1) == "Width" else h) * float(m.group(2))
    return float(c.get("V"))


def _sig(c) -> str:
    v = _prop(c, "Value") or ""
    lab = _prop(c, "Label") or ""
    return "=" + lab if v == "=" else v


def _members(L, by_id: dict) -> list:
    f = find_cell(L, "Relationships").get("F")
    return [by_id[i] for i in re.findall(r"Sheet\.(\d+)!SheetRef", f)]
