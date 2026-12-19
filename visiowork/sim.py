"""Simulated Visio: apply an Ops list to an in-memory model Document (no COM). Used by tests and `--dry-run`.

Mimics just enough of the list-based wave structure the builder depends on: ungrouped instances carry no master, so D
(User.IsWD), a lane (ONE list [tail, pad, phase, cells...], User.Join, its text is the signal name) and a cell (User.Mat) are found by
their User cells. D publishes the live slot registry (P / I / N / W / A / Q / R per slot, NL / Free / Max); a lane's menu actions are the
ops `wave_lane_add` / `wave_lane_delete` (soft delete: Del = 1, no slot, the lane stays until `wave_sweep`); every block carries its own
value and publishes User.Val / Lbl / Sig, its lane the slots Sl<i>; list positions are counted from the left over the non-1-D members;
connectors are recorded as Connects. Layout (sizes and positions) is recomputed once at the end of every `apply`.
"""
from __future__ import annotations

from visiowork.model import Connect, Container, Document, Page, Shape
from visiowork.ops import Ops

DEFAULTS = {
    "WaveFrame": {"Unit": "0.5", "NameCol": "1.5"},
    "WaveLane": {"Lane": "", "Period": "1", "Phase": "0", "Src": "", "Async": "0", "Lead": "", "Group": "", "UnitNs": "",
                 "Color": "", "Weight": "1"},
    "WaveBlock": {"Value": "", "Label": "", "Node": ""},
    "WaveEdge": {"Label": "", "Arrow": ""},
    "WaveSpan": {"Label": "", "Color": ""},
    "WaveHeader": {"Title": "", "Depth": "0", "Rows": "1", "Sep": "0", "Color": ""},
    "Text": {"Role": ""},
}
ONE_D = {"WaveEdge", "WaveSpan"}
PORTS = {"PortIn", "PortOut", "PortInOut", "port"}
CAP = 400
SLOTS = 32
LANE_H = 0.4
MARGIN = 0.1
TAIL_W = 1e-5
BIG = 1e9
LEVEL_TEXT = "01xzpn|"
# the WaveDiagram master: a group [D + clk + rst_n] (what the real master builds); ungrouped on drop, so no master survives
DEFAULT_LANES = (("clk", "p"), ("rst_n", "0"))
RST_N = "00111111"


def effective(b: Shape) -> tuple:
    """(Val, Lbl) of a block as the WaveBlock master computes them: typed text wins over Prop.Value."""
    tx = b.user.get("Tx", "").strip()
    if tx and tx != b.user.get("Ign", ""):
        if len(tx) == 1 and tx.lower() in LEVEL_TEXT:
            return tx.lower(), ""
        return "=", (tx[1:] if tx.startswith("=") else tx)
    v = b.data.get("Value", "")
    return v[:1], (b.data.get("Label", "") if v.startswith("=") else "")


def _is_cell(s: Shape) -> bool:
    return "Mat" in s.user


def _num(v, d=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _part_size(master: str, data: dict):
    """(w, h) of a schematic part master (gate / flip-flop / sync cell / junction) as Visio sizes it; None for other masters."""
    from visiowork.schem.build import size_of
    from visiowork.schem.spec import Instance, SpecError
    try:
        return size_of(Instance(data.get("Inst", ""), master, (0.0, 0.0), dict(data)))
    except SpecError:
        return None


def _fmt(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else repr(float(x))


class FakeVisio:
    def __init__(self, pages: int = 1):
        self.doc = Document("fake.vsdx", [Page(i + 1, f"Page-{i + 1}", 11, 8.5) for i in range(pages)])
        self._id = 0
        self.refs: dict = {}
        self.calls: list = []
        self.cps: dict = {}        # shape id -> {connection point name: (fx, fy, dx, dy)} added by cp_add
        self.page_cells: dict = {} # page index -> {page sheet cell: value} written by set_page_cells
        self.order: dict = {}      # D id -> lane ids top to bottom (live and soft-deleted ones)
        self.slot: dict = {}       # D id -> {slot: lane id} of the live lanes
        self.tl: dict = {}         # D id -> (left, top) of D (its top-left never moves)

    # ---- helpers
    def _new(self, pg: Page, master, x: float, y: float, data=None, kind=None) -> Shape:
        self._id += 1
        kind = kind or master or "Shape"
        s = Shape(self._id, f"{kind}.{self._id}", master, "", dict(DEFAULTS.get(kind, {})), {},
                  (x, y), (0.5, 0.4), master in ONE_D, pg.index)
        if data:
            s.data.update({k.removeprefix("Prop."): str(v) for k, v in data.items()})
        pg.shapes[s.id] = s
        return s

    def _page(self, n: int) -> Page:
        return self.doc.pages[n - 1]

    def _shape(self, v, page: int) -> tuple:
        if isinstance(v, str):
            pg, sid = self.refs[v]
            return self._page(pg), self._page(pg).shapes[sid]
        for pg in self.doc.pages:
            if v in pg.shapes and pg.index == page:
                return pg, pg.shapes[v]
        raise KeyError(v)

    @staticmethod
    def _cells(pg: Page, lane: Shape) -> list:
        return [pg.shapes[m] for m in pg.list_blocks(lane.id) if _is_cell(pg.shapes[m])]

    def _alive(self, pg: Page, d: Shape) -> list:
        return [pg.shapes[i] for i in self.order[d.id] if _num(pg.shapes[i].user.get("Del")) == 0]

    # ---- structure
    def _make_cell(self, pg: Page, lane: Shape, value: str, label: str = "", node: str = "", at=None) -> Shape:
        m = self._new(pg, None, 0, lane.pin[1], {"Value": value, "Label": label, "Node": node}, "WaveBlock")
        m.user["Mat"] = "0"
        c = pg.containers[lane.id]
        c.members.insert(len(c.members) if at is None else at, m.id)
        return m

    def _make_lane(self, pg: Page, d: Shape, name: str, cells: list, at: int) -> Shape:
        lane = self._new(pg, None, d.pin[0], d.pin[1], None, "WaveLane")
        lane.data.update(DEFAULTS["WaveLane"])
        lane.text = name
        lane.size = (1.0, LANE_H)
        slots = self.slot[d.id]
        k = min(i for i in range(1, SLOTS + 2) if i not in slots)
        if k > SLOTS:
            raise ValueError(f"diagram {d.id} already has {SLOTS} lanes")
        slots[k] = lane.id
        lane.user.update({"Join": "", "Booted": "1", "Del": "0", "DID": str(d.id), "Slot": str(k), "Cap": str(CAP), "Clip": "0"})
        pg.containers[lane.id] = Container(lane.id, "list", [], 0)
        for i, nm in enumerate(("WaveTail", "WaveName", "WaveBlockPhase"), 1):
            m = self._new(pg, None, 0, lane.pin[1], None, nm)
            m.user["Ord"] = str(i)
            pg.containers[lane.id].members.append(m.id)
        for v in cells:
            self._make_cell(pg, lane, v)
        self.order[d.id].insert(at, lane.id)
        return lane

    def _frame(self, pg: Page, x: float, y: float) -> Shape:
        d = self._new(pg, None, x, y, None, "WaveFrame")
        d.data.update(DEFAULTS["WaveFrame"])
        d.user["IsWD"] = "1"
        self.order[d.id], self.slot[d.id] = [], {}
        for i, (nm, v) in enumerate(DEFAULT_LANES):
            self._make_lane(pg, d, nm, list("pppppppp") if v == "p" else list(RST_N), i)
        unit, nc = _num(d.data.get("Unit"), 0.5), _num(d.data.get("NameCol"), 1.5)
        w = 2 * MARGIN + TAIL_W + nc + 8 * unit                  # the dropped group: D around two 8-cell lanes
        h = 2 * MARGIN + len(DEFAULT_LANES) * LANE_H
        d.size = (w, h)
        self.tl[d.id] = (x - w / 2, y + h / 2)
        d.pin = (x - w / 2, y + h / 2)
        d.loc = (0.0, h)
        self._layout(pg)
        return d

    # ---- layout (once per apply)
    def _layout(self, pg: Page) -> None:
        for d in [s for s in pg.shapes.values() if "IsWD" in s.user]:
            unit, nc = _num(d.data.get("Unit"), 0.5), _num(d.data.get("NameCol"), 1.5)
            left, top = self.tl.get(d.id, d.pin)
            widest = 0.0
            rows = self._alive(pg, d)
            for r, lane in enumerate(rows):
                period, phase = _num(lane.data.get("Period"), 1), _num(lane.data.get("Phase"), 0)
                x = left + MARGIN
                ytop = top - MARGIN - r * LANE_H
                cy = ytop - LANE_H / 2
                for m in pg.list_blocks(lane.id):
                    sh = pg.shapes[m]
                    w = TAIL_W if sh.name.startswith("WaveTail") else nc if sh.name.startswith("WaveName") \
                        else phase * unit if sh.name.startswith("WaveBlockPhase") \
                        else _num(sh.data.get("Dur"), period) * unit
                    sh.size = (w, LANE_H)
                    sh.pin = (x + w / 2, cy)
                    x += w
                w = max(x - (left + MARGIN), 0.1)
                lane.size = (w, LANE_H)
                lane.pin = (left + MARGIN, ytop)               # a list lane and D are pinned at their top-left (LocPin 0, Height)
                lane.loc = (0.0, LANE_H)
                widest = max(widest, w)
            w, h = 2 * MARGIN + max(widest, 1.0), 2 * MARGIN + max(len(rows), 1) * LANE_H
            d.size = (w, h)
            d.pin = (left, top)
            d.loc = (0.0, h)

    def _refresh(self, pg: Page) -> None:
        """What the master formulas publish: a new (empty) block takes the lane clipboard, then User.Val / Lbl / Sig per block, Sl<i> and
        Join per lane, the rows, and D's live slot registry."""
        for sid, c in pg.containers.items():
            s = pg.shapes.get(sid)
            if s is None or "Join" not in s.user or c.kind != "list":
                continue
            cap = int(_num(s.user.get("Cap"), CAP))
            bl = self._cells(pg, s)
            for i, b in enumerate(bl, 1):
                if b.data.get("Value", "") == "":
                    clip = s.user.get("Clip", "0")
                    b.data["Value"], b.data["Label"] = clip[:1], clip[1:]
                val, lbl = effective(b)
                sig = (val + (lbl if val == "=" else "")).strip() if len(val) == 1 else ""
                b.user.update({"Idx": str(i), "Ord": str(i + 3), "Val": val, "Lbl": lbl, "Sig": sig})
                if i <= cap and sig:
                    s.user[f"Sl{i}"] = sig
            for k in [k for k in s.user if k.startswith("Sl") and k[2:].isdigit() and int(k[2:]) > len(bl)]:
                del s.user[k]
            s.user["Join"] = "~".join(s.user.get(f"Sl{i}", ".") for i in range(1, min(len(bl), cap) + 1))
        for d in [s for s in pg.shapes.values() if "IsWD" in s.user]:
            alive = self._alive(pg, d)
            for r, lane in enumerate(alive, 1):
                lane.user["Row"], lane.user["NL"] = str(r), str(len(alive))
            for lane in (pg.shapes[i] for i in self.order[d.id] if _num(pg.shapes[i].user.get("Del")) == 1):
                lane.user["Row"] = "0"
            slots = self.slot[d.id]
            n_max, w_max = 0, 0.0
            for k in range(1, SLOTS + 1):
                lane = pg.shapes.get(slots.get(k)) if k in slots else None
                if lane is not None and _num(lane.user.get("Del")) == 0:
                    row = alive.index(lane) + 1
                    n, w = len(self._cells(pg, lane)), lane.size[0]
                    d.user.update({f"A{k}": "1", f"I{k}": str(lane.id), f"P{k}": str(1000 + 100 * row), f"Q{k}": str(100.0 * row),
                                   f"R{k}": str(row), f"N{k}": str(n), f"W{k}": str(w)})
                    n_max, w_max = max(n_max, n), max(w_max, w)
                else:
                    d.user.update({f"A{k}": "0", f"I{k}": "-", f"P{k}": "-", f"Q{k}": str(BIG), f"R{k}": "0", f"N{k}": "0", f"W{k}": "0"})
            dead = [k for k in range(1, SLOTS + 1) if d.user[f"A{k}"] == "0"]
            d.user.update({"NL": str(len(alive)), "Free": str(min(dead) if dead else 99), "Max": str(n_max), "MaxW": str(w_max)})

    def _finish(self, pg: Page) -> None:
        self._layout(pg)
        self._refresh(pg)

    # ---- ops
    def apply(self, ops: Ops, page: int = 1) -> dict:
        out: dict = {}
        for op in ops.ops:
            kind, ref = op["kind"], op["ref"]
            self.calls.append(kind)
            if kind == "drop":
                pg = self._page(op["page"])
                name = op["master"].split("!")[-1]
                s = self._new(pg, name, op["x"], op["y"], op.get("data"))
                s.style.update(op.get("cells") or {})
                if "w" in op and "h" in op:
                    s.size = (op["w"], op["h"])
                elif name in PORTS:                        # the port master's own width formula (label-dependent), 0.2 in tall
                    lbl = s.data.get("Port", "port") + (" NC" if s.data.get("NC") == "1" else "")
                    s.size = (max(0.7, len(lbl) * 0.09 + 0.3), 0.2)
                else:                                      # a schematic part: the master's fixed size (gates grow with their inputs)
                    s.size = _part_size(name, s.data) or s.size
                if name == "Module":
                    pg.containers[s.id] = Container(s.id, "plain", [], None)
                self.refs[ref] = (pg.index, s.id)
                out[ref] = s.id
            elif kind == "wave_diagram":
                pg = self._page(op["page"])
                d = self._frame(pg, op["x"], op["y"])
                if op.get("data"):
                    d.data.update({k.removeprefix("Prop."): str(v) for k, v in op["data"].items()})
                self._layout(pg)
                self.refs[ref] = (pg.index, d.id)
                out[ref] = d.id
            elif kind == "wave_lane":
                pg, d = self._shape(op["diagram"], page)
                self._finish(pg)
                rows = self._alive(pg, d)
                if not 1 <= op["row"] <= len(rows):
                    raise ValueError(f"wave_lane: diagram {d.id} has no live lane in row {op['row']}")
                self.refs[ref] = (pg.index, rows[op["row"] - 1].id)
                out[ref] = rows[op["row"] - 1].id
            elif kind == "wave_lane_add":
                pg, lane = self._shape(op["lane"], page)
                d = pg.shapes[int(lane.user["DID"])]
                at = self.order[d.id].index(lane.id) + (0 if op["where"] == "above" else 1)
                longest = max((len(self._cells(pg, x)) for x in self._alive(pg, d)), default=1)
                new = self._make_lane(pg, d, "Signal", ["0"] * max(longest, 1), at)
                self._finish(pg)
                self.refs[ref] = (pg.index, new.id)
                out[ref] = new.id
            elif kind == "wave_lane_delete":
                pg, lane = self._shape(op["lane"], page)
                d = pg.shapes[int(lane.user["DID"])]
                if len(self._alive(pg, d)) <= 1:
                    raise ValueError(f"wave_lane_delete: lane {lane.id} is the only lane of its diagram")
                lane.user["Del"] = "1"
                self.slot[d.id] = {k: v for k, v in self.slot[d.id].items() if v != lane.id}      # PubPos = 1e9 kills the slot: it is free again
                self._finish(pg)
            elif kind == "wave_sweep":
                pg, d = self._shape(op["diagram"], page)
                for i in [i for i in self.order[d.id] if _num(pg.shapes[i].user.get("Del")) == 1]:
                    for m in pg.containers[i].members:
                        pg.shapes.pop(m, None)
                    del pg.containers[i], pg.shapes[i]
                    self.order[d.id].remove(i)
                    self.slot[d.id] = {k: v for k, v in self.slot[d.id].items() if v != i}
                self._finish(pg)
            elif kind == "wave_cell":
                pg, lane = self._shape(op["lane"], page)
                cs = self._cells(pg, lane)
                if op["index"] >= len(cs):
                    raise ValueError(f"wave_cell: index {op['index']} out of range ({len(cs)} cells)")
                self.refs[ref] = (pg.index, cs[op["index"]].id)
                out[ref] = cs[op["index"]].id
            elif kind == "wave_lane_fill":
                pg, lane = self._shape(op["lane"], page)
                if op.get("data"):
                    lane.data.update({k.removeprefix("Prop."): str(v) for k, v in op["data"].items()})
                if "name" in op:
                    lane.text = op["name"]
                want = op["cells"]
                if not want:
                    raise ValueError("wave_lane_fill: a lane needs at least one cell")
                cs = self._cells(pg, lane)
                while len(cs) < len(want):
                    v, lb = effective(cs[-1])
                    self._make_cell(pg, lane, v, lb, "", pg.containers[lane.id].members.index(cs[-1].id) + 1)
                    cs = self._cells(pg, lane)
                while len(cs) > len(want):
                    pg.containers[lane.id].members.remove(cs[-1].id)
                    del pg.shapes[cs[-1].id]
                    cs = self._cells(pg, lane)
                for c, (v, lb, nd) in zip(cs, want):
                    c.data.update({"Value": v, "Label": lb, "Node": nd})
                start = 0.0
                for k, (c, d) in enumerate(zip(cs, op.get("durs") or [])):
                    c.data.update({"Dur": str(d), "Start": _fmt(start)})
                    h = (op.get("halves") or [None] * len(cs))[k] if k < len(op.get("halves") or []) else None
                    if h is not None:
                        c.data["Half"] = str(h)
                    start += float(d)
                self._finish(pg)
            elif kind in ("set_data", "set_user", "set_text"):
                pg, s = self._shape(op["shape"], page)
                if kind == "set_data":
                    s.data.update({k.removeprefix("Prop."): str(v) for k, v in op["data"].items()})
                elif kind == "set_user":
                    s.user.update({k.removeprefix("User."): str(v) for k, v in op["user"].items()})
                    if s.user.get("msvStructureType") == "Container":     # a shape made a container (a black box)
                        pg.containers.setdefault(s.id, Container(s.id, "plain", [], None))
                else:
                    s.text = op["text"]
                    if _is_cell(s):                          # typed text wins over Prop.Value (User.Tx)
                        s.user["Tx"] = op["text"].strip()
            elif kind == "set_data_deferred":
                _, s = self._shape(op["shape"], page)
                s.data.update({k.removeprefix("Prop."): str(v) for k, v in op["data"].items()})
            elif kind == "insert_cycle":
                pg, lane = self._shape(op["lane"], page)
                bl = self._cells(pg, lane)
                k = op["index"]
                if not bl or k > len(bl):
                    raise ValueError(f"insert_cycle: index {k} out of range ({len(bl)} cycles)")
                val, lbl = effective(bl[k - 1 if k >= 1 else 0])
                c = pg.containers[lane.id]
                at = c.members.index(bl[k].id) if k < len(bl) else c.members.index(bl[-1].id) + 1
                self._make_cell(pg, lane, val, lbl, "", at)
            elif kind in ("send_to_back", "geometry"):
                pass
            elif kind == "route":
                _, s = self._shape(op["shape"], page)
                s.verts = [tuple(p) for p in op["points"]]
            elif kind == "move":
                _, s = self._shape(op["shape"], page)
                s.pin = (op["x"], op["y"])
                if "w" in op or "h" in op:
                    s.size = (op.get("w", s.size[0]), op.get("h", s.size[1]))
            elif kind == "set_cells":
                _, s = self._shape(op["shape"], page)
                s.style.update(op["cells"])
            elif kind == "set_line":
                _, s = self._shape(op["shape"], page)
                for k, f in (("weight_pt", "line_weight_pt"), ("pattern", "line_pattern"), ("color", "line_color"), ("end_arrow", "end_arrow")):
                    if f in op:
                        s.line[k] = op[f].lower() if k == "color" else op[f]
            elif kind == "unlink":
                _, s = self._shape(op["shape"], page)
                s.link = None
            elif kind == "layer_set":
                pg, s = self._shape(op["shape"], page)
                if op["layer"] not in pg.layers:
                    raise ValueError(f"layer_set: no layer {op['layer']!r} on page {pg.index}")
                s.layers = [l for l in s.layers if l not in ("data", "control", "review", "Connector")] + [op["layer"]]   # the user's own layers stay
            elif kind == "list_insert":
                pg, lane = self._shape(op["list"], page)
                _, s = self._shape(op["shape"], page)
                c = pg.containers[lane.id]
                c.members = [m for m in c.members if m != s.id]
                blocks = pg.list_blocks(lane.id)
                before = blocks[op["index"]] if op["index"] < len(blocks) else None
                at = c.members.index(before) if before is not None else len(pg.list_blocks(lane.id))
                c.members.insert(at, s.id)
            elif kind == "glue":
                pg, conn = self._shape(op["connector"], page)
                _, tgt = self._shape(op["shape"], page)
                pg.connects = [c for c in pg.connects if not (c.connector_id == conn.id and c.end == op["end"])]
                pg.connects.append(Connect(conn.id, op["end"], tgt.id, op["cp"]))
            elif kind == "delete":
                pg, s = self._shape(op["shape"], page)
                for c in pg.containers.values():
                    if s.id in c.members:
                        c.members.remove(s.id)
                del pg.shapes[s.id]
            elif kind == "connect":
                pg = self._page(page)
                a, b = self._shape(op["from_shape"], page)[1], self._shape(op["to_shape"], page)[1]
                c = self._new(pg, "Connector", (a.pin[0] + b.pin[0]) / 2, (a.pin[1] + b.pin[1]) / 2, op.get("data"))
                c.one_d = True
                c.style.update(op.get("cells") or {})
                c.dynamic = True
                line = {k: op[f] for k, f in (("weight_pt", "line_weight_pt"), ("pattern", "line_pattern"),
                                              ("color", "line_color"), ("end_arrow", "end_arrow")) if f in op}
                if "color" in line:
                    line["color"] = line["color"].lower()
                c.line = line
                pg.connects.append(Connect(c.id, "begin", a.id, op["from_cp"]))
                pg.connects.append(Connect(c.id, "end", b.id, op["to_cp"]))
                self.refs[ref] = (pg.index, c.id)
                out[ref] = c.id
            elif kind == "container_add":
                pg, cont = self._shape(op["container"], page)
                _, s = self._shape(op["shape"], page)
                pg.containers.setdefault(cont.id, Container(cont.id, "plain", [], None)).members.append(s.id)
            elif kind == "add_page":
                n = len(self.doc.pages) + 1
                self.doc.pages.append(Page(n, op["name"] or f"Page-{n}", op["width"], op["height"]))
            elif kind == "layer_add":
                pg = self._page(op["page"])
                if op["name"] in pg.layers:
                    raise ValueError(f"layer_add: layer {op['name']!r} already exists on page {pg.index}")
                pg.layers[op["name"]] = {"visible": op["visible"], "printable": op.get("printable", True)}
            elif kind == "layer_assign":
                pg, s = self._shape(op["shape"], page)
                if op["layer"] not in pg.layers:
                    raise ValueError(f"layer_assign: no layer {op['layer']!r} on page {pg.index}")
                if op["layer"] not in s.layers:
                    s.layers.append(op["layer"])
            elif kind == "cp_add":
                _, s = self._shape(op["shape"], page)
                self.cps.setdefault(s.id, {})[op["name"]] = (op["fx"], op["fy"], op.get("dx", 0), op.get("dy", 0))
            elif kind == "hyperlink":
                _, s = self._shape(op["shape"], page)
                if "address" not in op and op["page_name"] not in [p.name for p in self.doc.pages]:
                    raise ValueError(f"hyperlink: no page named {op['page_name']!r}")
                s.link = op["page_name"]
            elif kind == "set_page_size":
                pg = self._page(op["page"])
                pg.width, pg.height = op["width"], op["height"]
            elif kind == "set_page_cells":
                self.page_cells.setdefault(self._page(op["page"]).index, {}).update(op["cells"])
            elif kind == "relayout":
                pass
            else:
                raise NotImplementedError(kind)
        for pg in self.doc.pages:
            self._finish(pg)
        return out
