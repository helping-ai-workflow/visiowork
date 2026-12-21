"""The `vsdx` backend: interprets the same abstract Ops the COM layer (scripts/com/vw.ps1) applies, writing .vsdx XML instead of
driving Visio. Each op reproduces the document state the COM path leaves (master instances with their local overrides, Shape Data
rows, glue formulas + Connect rows, container relationships, layers, hyperlinks, connection points, page sheet); results Visio
computes from formulas are left for its open-time recalculation (the package carries RecalcDocument).

Wave ops (wave_*) live in visiowork.vsdx.wave and are dispatched from here."""
from __future__ import annotations

import copy
import json
import re
import xml.etree.ElementTree as ET

from visiowork.vsdx import formula as fm
from visiowork.vsdx.package import CONNECTOR, Doc, Page
from visiowork.vsdx.xml import V, find_cell, num, row, section, set_cell, set_text, shapes_box

# Shape Data row cells Visio writes for a row added through AddNamedRow (in this order)
PROP_ROW = (("Prompt", ""), ("Label", ""), ("Format", ""), ("SortKey", ""), ("Type", "0"), ("Invisible", "0"), ("Verify", "0"),
            ("DataLinked", "0"), ("LangID", "zh-TW"), ("Calendar", "0"))
LAYER_ROW = ("Name", "Color", "Status", "Visible", "Print", "Active", "Lock", "Snap", "Glue", "NameUniv", "ColorTrans")
_SECTIONS = {"Char": ("Character", "0"), "Para": ("Paragraph", "0")}


class OpError(ValueError):
    pass


def master_name(m: str) -> str:
    return m.split("!", 1)[-1]


class Backend:
    def __init__(self, doc: Doc | None = None) -> None:
        self.doc = doc or Doc()
        self.refs: dict = {}
        self.page_default = 1
        from visiowork.vsdx import wave  # local: wave imports this module
        self.wave = wave.WaveEngine(self)

    # ------------------------------------------------------------------ driving
    def run_steps(self, steps: list) -> list:
        """ops.json steps: [{"page": N, "ops": {"ops": [...]}}]; one result dict (ref -> shape id) per step (refs are per step)."""
        out = []
        for st in steps:
            out.append(self.apply(st["ops"]["ops"] if isinstance(st["ops"], dict) else st["ops"], st.get("page", 1)))
        return out

    def apply(self, ops: list, page: int = 1) -> dict:
        self.refs = {}
        self.page_default = page
        result = {}
        for op in ops:
            fn = getattr(self, "op_" + op["kind"], None) or getattr(self.wave, "op_" + op["kind"], None)
            if fn is None:
                raise OpError(f"vsdx backend: unsupported op {op['kind']}")
            r = fn(op)
            if r is not None:
                self.refs[op["ref"]] = r
                result[op["ref"]] = int(r[1].get("ID"))
        return result

    # ------------------------------------------------------------------ shape lookup
    def shape(self, v) -> tuple:
        """(page, element) of a ref or an int id on the step's page."""
        if isinstance(v, str):
            if v not in self.refs:
                raise OpError(f"undefined ref {v}")
            return self.refs[v]
        pg = self.doc.page(self.page_default)
        return pg, pg.by_id(v)

    # ------------------------------------------------------------------ cell writing
    def write_formula(self, s, name: str, formula: str) -> None:
        """FormulaForceU semantics on a ShapeSheet cell name (PinX, Char.Size, Para.HorzAlign, Prop.X, User.X, Connections.n.X)."""
        c = fm.parse(formula)
        target, cell = self.cell_target(s, name)
        el = set_cell(target, cell, c.v if c.v is not None else None, c.f if c.f is not None else "", c.u if c.u else "")

    def cell_target(self, s, name: str):
        parts = name.split(".")
        if len(parts) == 1:
            return s, name
        head = parts[0]
        if head in _SECTIONS:
            sec, ix = _SECTIONS[head]
            return row(section(s, sec), ix=ix), parts[1]
        if head in ("Prop", "User"):
            sec = "Property" if head == "Prop" else "User"
            r = row(section(s, sec), parts[1])
            return r, parts[2] if len(parts) > 2 else "Value"
        if head == "Connections":
            return row(section(s, "Connection"), parts[1], t="Connection"), parts[2]
        raise OpError(f"unsupported cell name {name}")

    def master_row(self, s, sec: str, rown: str):
        """The master row `rown` of section `sec` the instance `s` inherits (None when it has none)."""
        mid = s.get("Master")
        if mid is None:
            return None
        _, _, top, _ = self.doc.master_by_id(mid)
        ms = section(top, sec, create=False)
        if ms is None:
            return None
        for r in ms.findall(V + "Row"):
            if (r.get("N") or "").lower() == rown.lower():
                return r
        return None

    def has_row(self, s, sec: str, rown: str):
        loc = section(s, sec, create=False)
        if loc is not None:
            for r in loc.findall(V + "Row"):
                if (r.get("N") or "").lower() == rown.lower() and r.get("Del") != "1":
                    return r
        return self.master_row(s, sec, rown)

    def set_data(self, s, key: str, val) -> None:
        """SetDataCell: a numeric value goes in as a number only when the row is numeric (Type 2 / 6); otherwise a string."""
        rown = key[5:] if key.startswith("Prop.") else key
        r = self.has_row(s, "Property", rown)
        sval = val if isinstance(val, str) else (num(val) if not isinstance(val, bool) else str(val))
        if r is None:
            loc = row(section(s, "Property"), rown)
            set_cell(loc, "Value", sval, "", "STR")
            for n, v in PROP_ROW:
                set_cell(loc, n, v)
            return
        rown = r.get("N")
        typ = "0"
        tc = find_cell(r, "Type")
        if tc is not None:
            typ = tc.get("V") or "0"
        loc = row(section(s, "Property"), rown)
        if typ in ("2", "6") and fm._NUMU.match(sval) and not re.search(r"[A-Za-z]", sval):
            set_cell(loc, "Value", fm.parse(sval).v, "", "")
        else:
            set_cell(loc, "Value", sval, "", "STR")

    def set_user(self, s, key: str, val: str) -> None:
        rown = key[5:] if key.startswith("User.") else key
        r = self.has_row(s, "User", rown)
        if r is not None:
            rown = r.get("N")
        loc = row(section(s, "User"), rown)
        sval = str(val)
        if fm._NUMU.match(sval) and not re.search(r"[A-Za-z]", sval):
            set_cell(loc, "Value", fm.parse(sval).v, "", "")
        else:
            set_cell(loc, "Value", sval, "", "STR")
        if find_cell(loc, "Prompt") is None and self.master_row(s, "User", rown) is None:
            set_cell(loc, "Prompt", "", "No Formula")

    # ------------------------------------------------------------------ instancing
    def instance(self, pg: Page, master: str, x: float, y: float) -> ET.Element:
        mid, top, flat = self.doc.master(master)
        sid = pg.ids.take()
        s = ET.Element(V + "Shape", {"ID": str(sid)})
        if mid not in pg.name_seen:
            pg.name_seen.add(mid)
            mel = self.doc.masters[master][1]
            s.set("NameU", mel.get("NameU"))
            if mel.get("Name"):
                s.set("Name", mel.get("Name"))
        s.set("Type", top.get("Type") or "Shape")
        s.set("Master", mid)
        if find_cell(top, "BeginX") is not None and master != CONNECTOR:
            # a 1-D master keeps its pin formula: the drop moves its end points (by the offset of the pin)
            ox = float(x) - float(find_cell(top, "PinX").get("V"))
            oy = float(y) - float(find_cell(top, "PinY").get("V"))
            for n, o in (("BeginX", ox), ("EndX", ox), ("BeginY", oy), ("EndY", oy)):
                set_cell(s, n, float(find_cell(top, n).get("V")) + o)
        else:
            set_cell(s, "PinX", float(x))
            set_cell(s, "PinY", float(y))
        box = top.find(V + "Shapes")
        if box is not None:
            self._sub_instances(shapes_box(s), box, pg)
        self._master_layers(pg, master, s)
        return s

    def _master_layers(self, pg: Page, master: str, s) -> None:
        """A master that brings layers (its page sheet's Layer rows) adds them to the page, matched by universal name; the
        instance's LayerMember is renumbered to the page's rows."""
        mel = self.doc.masters[master][1]
        ps = mel.find(V + "PageSheet")
        msec = section(ps, "Layer", create=False) if ps is not None else None
        if msec is None:
            return
        mapping = {}
        for r in msec.findall(V + "Row"):
            uni = find_cell(r, "NameUniv").get("V")
            hit = None
            for pr in self.layer_rows(pg).findall(V + "Row"):
                c = find_cell(pr, "NameUniv")
                if c is not None and c.get("V") == uni and pr.get("Del") != "1":
                    hit = pr
            if hit is None:
                hit = copy.deepcopy(r)
                hit.set("IX", str(len(self.layer_rows(pg).findall(V + "Row"))))
                self.layer_rows(pg).append(hit)
            mapping[r.get("IX")] = hit.get("IX")
        _, top, _ = self.doc.master(master)
        lm = find_cell(top, "LayerMember")
        if master == CONNECTOR:
            # vw.ps1 takes every new connector off Visio's auto "Connector" layer and deletes the emptied layer: the page keeps a
            # deleted (blank) row for it
            for ix in mapping.values():
                r = next(x for x in self.layer_rows(pg).findall(V + "Row") if x.get("IX") == ix)
                for k, v in (("Name", ""), ("Color", "255"), ("Status", "1"), ("Visible", "0"), ("Print", "0"), ("Active", "0"),
                             ("Lock", "0"), ("Snap", "0"), ("Glue", "0"), ("NameUniv", ""), ("ColorTrans", "0")):
                    set_cell(r, k, v)
            return
        if lm is not None and lm.get("V"):
            set_cell(s, "LayerMember", ";".join(mapping.get(x, x) for x in lm.get("V").split(";") if x != ""), "")
        # nested sub-instances carry their layers locally too (an inherited master index is dropped when Visio opens the file)
        _, _, flat = self.doc.master(master)
        for e in s.iter(V + "Shape"):
            ms = flat.get(e.get("MasterShape")) if e is not s else None
            mlm = find_cell(ms, "LayerMember") if ms is not None else None
            if mlm is not None and mlm.get("V"):
                set_cell(e, "LayerMember", ";".join(mapping.get(x, x) for x in mlm.get("V").split(";") if x != ""), "")

    def _sub_instances(self, out_box, mbox, pg: Page) -> None:
        for ms in mbox.findall(V + "Shape"):
            e = ET.SubElement(out_box, V + "Shape", {"ID": str(pg.ids.take())})
            if ms.get("IsCustomNameU") == "1":
                for a in ("NameU", "IsCustomNameU", "Name", "IsCustomName"):
                    if ms.get(a) is not None:
                        e.set(a, ms.get(a))
            e.set("Type", ms.get("Type") or "Shape")
            e.set("MasterShape", ms.get("ID"))
            inner = ms.find(V + "Shapes")
            if inner is not None:
                self._sub_instances(shapes_box(e), inner, pg)

    # ------------------------------------------------------------------ ops: shapes
    def op_drop(self, op):
        pg = self.doc.page(int(op["page"]))
        name = master_name(op["master"])
        s = self.instance(pg, name, op["x"], op["y"])
        if self.is_container_master(name):
            pg.shapes.insert(self.container_slot(pg), s)
        else:
            pg.shapes.append(s)
        if "w" in op:
            self.write_formula(s, "Width", f"{float(op['w'])!r} in")
        if "h" in op:
            self.write_formula(s, "Height", f"{float(op['h'])!r} in")
        for k, v in (op.get("data") or {}).items():
            self.set_data(s, k, v)
        for k, f in (op.get("cells") or {}).items():
            self.write_formula(s, k, str(f))
        return pg, s

    def structure_type(self, s) -> str:
        """User.msvStructureType of a top-level shape: its local row, else its master's ('' when it has none)."""
        r = self.has_row(s, "User", "msvStructureType")
        c = find_cell(r, "Value") if r is not None else None
        return (c.get("V") or "") if c is not None else ""

    def is_container_master(self, master: str) -> bool:
        _, top, _ = self.doc.master(master)
        r = section(top, "User", create=False)
        for x in (r.findall(V + "Row") if r is not None else []):
            if x.get("N") == "msvStructureType":
                c = find_cell(x, "Value")
                return c is not None and c.get("V") == "Container"
        return False

    def container_slot(self, pg: Page) -> int:
        """Where Visio puts a dropped Container in the top-level z-order (issue #12): directly above the topmost existing
        top-level Container; on top of the page when there is none.

        Evidence: schem_sync2 page 2 (the second scope's Module #33 lands at index 1, right above Module #1, behind every
        shape of scope a) and every product drop order, where `schem build` drops each Module before its ports and adds
        members only at the end. Other drop orders are unverified: a free (non-member) shape between the containers, a List
        already on the page (Lists are not counted here), or a later Module of a multi-module spec. "Behind every
        non-container shape" or "behind the lowest container member" give the same index for schem_sync2 but can differ
        there. The COM reference that would settle it is described in issue #12 (comment 7612327893)."""
        top = -1
        for i, x in enumerate(pg.shapes):
            if self.structure_type(x) == "Container":
                top = i
        return top + 1 if top >= 0 else len(pg.shapes)

    def op_set_data(self, op):
        _, s = self.shape(op["shape"])
        for k, v in op["data"].items():
            self.set_data(s, k, v)

    op_set_data_deferred = op_set_data

    def op_set_user(self, op):
        _, s = self.shape(op["shape"])
        for k, v in op["user"].items():
            self.set_user(s, k, v)

    def op_set_text(self, op):
        _, s = self.shape(op["shape"])
        set_text(s, str(op["text"]))

    def op_set_cells(self, op):
        _, s = self.shape(op["shape"])
        for k, f in op["cells"].items():
            self.write_formula(s, k, str(f))

    def op_send_to_back(self, op):
        pg, s = self.shape(op["shape"])
        if s in pg.shapes:
            pg.shapes.remove(s)
            pg.shapes.insert(0, s)

    def op_geometry(self, op):
        _, s = self.shape(op["shape"])
        for sec in [x for x in s.findall(V + "Section") if x.get("N") == "Geometry"]:
            s.remove(sec)
        sec = ET.SubElement(s, V + "Section", {"N": "Geometry", "IX": "0"})
        for n, v in (("NoFill", "1"), ("NoLine", "0"), ("NoShow", "0"), ("NoSnap", "0"), ("NoQuickDrag", "0")):
            set_cell(sec, n, v)
        rows = op["rows"]
        for i, (t, x, y) in enumerate(rows, 1):
            r = ET.SubElement(sec, V + "Row", {"T": "MoveTo" if t == "M" else "LineTo", "IX": str(i)})
            for n, v in (("X", x), ("Y", y)):
                if isinstance(v, str):
                    set_cell(r, n, None, v, "IN")
                else:
                    set_cell(r, n, float(v), "", "IN")
        top = self.doc.master_by_id(s.get("Master"))[2] if s.get("Master") is not None else None
        for msec in ([] if top is None else top.findall(V + "Section")):
            if msec.get("N") != "Geometry":
                continue
            if msec.get("IX") != "0":
                ET.SubElement(s, V + "Section", {"N": "Geometry", "IX": msec.get("IX"), "Del": "1"})
                continue
            for r in msec.findall(V + "Row"):
                if int(r.get("IX", "0")) > len(rows):
                    ET.SubElement(sec, V + "Row", {"T": r.get("T", "LineTo"), "IX": r.get("IX"), "Del": "1"})

    def op_move(self, op):
        _, s = self.shape(op["shape"])
        if "w" in op:
            self.write_formula(s, "Width", f"{float(op['w'])!r} in")
        if "h" in op:
            self.write_formula(s, "Height", f"{float(op['h'])!r} in")
        self.write_formula(s, "PinX", f"{float(op['x'])!r} in")
        self.write_formula(s, "PinY", f"{float(op['y'])!r} in")

    # ------------------------------------------------------------------ ops: connection points, glue, connectors
    def op_cp_add(self, op):
        _, s = self.shape(op["shape"])
        n = op["name"]
        sec = section(s, "Connection")
        r = None
        for x in sec.findall(V + "Row"):
            if (x.get("N") or "").lower() == n.lower():
                r = x
        if r is None:
            r = ET.SubElement(sec, V + "Row", {"T": "Connection", "N": n})
        set_cell(r, "X", None, f"Width*{_r(op['fx'])}", "IN")
        set_cell(r, "Y", None, f"Height*{_r(op['fy'])}", "IN")
        if "dx" in op:
            set_cell(r, "DirX", -int(op["dx"]))
        if "dy" in op:
            set_cell(r, "DirY", -int(op["dy"]))
        for k, v, f in (("DirX", 0, None), ("DirY", 0, None), ("Type", 0, None), ("AutoGen", 0, None), ("Prompt", "", "No Formula")):
            if find_cell(r, k) is None:
                set_cell(r, k, v, f)

    def cp_rows(self, s) -> list:
        """Connection rows of a shape as Visio indexes them: master rows (by IX) then local named rows, in order."""
        rows: list = []
        mid = s.get("Master")
        if mid is not None:
            _, _, top, _ = self.doc.master_by_id(mid)
            ms = section(top, "Connection", create=False)
            if ms is not None:
                for i, r in enumerate(ms.findall(V + "Row")):
                    rows.append(r.get("N") or f"Row_{int(r.get('IX', i)) + 1}")
        loc = section(s, "Connection", create=False)
        if loc is not None:
            for r in loc.findall(V + "Row"):
                if r.get("N") and r.get("N") not in rows:
                    rows.append(r.get("N"))
        return rows

    def glue(self, pg: Page, conn, end: str, target, cp) -> None:
        b = end == "begin"
        tid = target.get("ID")
        xs, ys = ("BeginX", "BeginY") if b else ("EndX", "EndY")
        dynamic = conn.get("Master") == self.doc.master(CONNECTOR)[0] if CONNECTOR in self.doc.masters else False
        if dynamic:
            set_cell(conn, "BegTrigger" if b else "EndTrigger", 2, f"_XFTRIGGER(Sheet.{tid}!EventXFMod)")
        if cp is None or cp == "":
            f = "_WALKGLUE(BegTrigger,EndTrigger,WalkPreference)" if b else "_WALKGLUE(EndTrigger,BegTrigger,WalkPreference)"
            set_cell(conn, xs, None, f)
            set_cell(conn, ys, None, f)
            to_cell, to_part = "PinX", "3"
        else:
            name = re.sub(r"^Connections\.", "", str(cp))
            rows = self.cp_rows(target)
            low = [r.lower() for r in rows]
            if name.lower() not in low:
                raise OpError(f"connection point not found: {cp} on shape {tid}")
            ix = low.index(name.lower())
            name = rows[ix]
            ref = f"Connections.{name}" if not name.startswith("Row_") else f"Connections.X{ix + 1}"
            refy = f"Connections.{name}.Y" if not name.startswith("Row_") else f"Connections.Y{ix + 1}"
            refx = f"{ref}.X" if not name.startswith("Row_") else ref
            f = f"PAR(PNT(Sheet.{tid}!{refx},Sheet.{tid}!{refy}))"
            set_cell(conn, xs, None, f)
            set_cell(conn, ys, None, f)
            to_cell, to_part = refx, str(100 + ix)
        if dynamic and target.get("Master") is not None and find_cell(target, "ObjType") is None:
            set_cell(target, "ObjType", 1)      # Visio marks a dynamic connector's glue target placeable
        fcell = "BeginX" if b else "EndX"
        cid = conn.get("ID")
        pg.connects = [c for c in pg.connects if not (c["FromSheet"] == cid and c["FromCell"] == fcell)]
        pg.connects.append({"FromSheet": cid, "FromCell": fcell, "FromPart": "9" if b else "12", "ToSheet": tid,
                            "ToCell": to_cell, "ToPart": to_part})

    def op_glue(self, op):
        pg, c = self.shape(op["connector"])
        _, s = self.shape(op["shape"])
        self.glue(pg, c, op["end"], s, op.get("cp"))

    def op_connect(self, op):
        pa, a = self.shape(op["from_shape"])
        _, b = self.shape(op["to_shape"])
        c = self.instance(pa, CONNECTOR, 0, 0)
        for k in ("PinX", "PinY"):
            c.remove(find_cell(c, k))
        pa.shapes.append(c)
        set_cell(c, "LayerMember", "", "")
        self.glue(pa, c, "begin", a, op.get("from_cp"))
        self.glue(pa, c, "end", b, op.get("to_cp"))
        for k, v in (op.get("data") or {}).items():
            self.set_data(c, k, v)
        self.apply_line(c, op)
        for k, f in (op.get("cells") or {}).items():
            self.write_formula(c, k, str(f))
        self.wave.on_connect(pa, c, a, b)
        return pa, c

    def op_route(self, op):
        """The connector's stored route (page points) and label centre: recalc writes them as its Geometry / text position once the
        connector's own frame is known."""
        _, c = self.shape(op["shape"])
        if not hasattr(self.doc, "fixed_routes"):
            self.doc.fixed_routes = {}
        self.doc.fixed_routes[c] = ([tuple(p) for p in op["points"]], tuple(op["label_at"]) if op.get("label_at") else None, op.get("label_w"))

    def apply_line(self, c, op) -> None:
        if "line_weight_pt" in op:
            self.write_formula(c, "LineWeight", f"{_r(op['line_weight_pt'])} pt")
        if "line_pattern" in op:
            self.write_formula(c, "LinePattern", str(int(op["line_pattern"])))
        if "line_color" in op:
            h = op["line_color"].lstrip("#")
            self.write_formula(c, "LineColor", "RGB({},{},{})".format(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))
        if "end_arrow" in op:
            self.write_formula(c, "EndArrow", str(int(op["end_arrow"])))

    def op_set_line(self, op):
        _, s = self.shape(op["shape"])
        self.apply_line(s, op)

    # ------------------------------------------------------------------ ops: containers
    def op_container_add(self, op):
        pg, cont = self.shape(op["container"])
        _, s = self.shape(op["shape"])
        self.containers(pg).setdefault(cont.get("ID"), []).append(s.get("ID"))

    def containers(self, pg: Page) -> dict:
        if not hasattr(pg, "_containers"):
            pg._containers = {}
        return pg._containers

    # ------------------------------------------------------------------ ops: layers, links
    def layer_rows(self, pg: Page):
        return section(pg.sheet, "Layer")

    def find_layer(self, pg: Page, name: str):
        for r in self.layer_rows(pg).findall(V + "Row"):
            c = find_cell(r, "Name")
            if c is not None and c.get("V", "").lower() == name.lower() and r.get("Del") != "1":
                return r
        return None

    def op_layer_add(self, op):
        pg = self.doc.page(int(op["page"]))
        if self.find_layer(pg, op["name"]) is not None:
            raise OpError(f"layer_add: layer '{op['name']}' already exists on page {op['page']}")
        sec = self.layer_rows(pg)
        ix = len(sec.findall(V + "Row"))
        r = ET.SubElement(sec, V + "Row", {"IX": str(ix)})
        vals = {"Name": op["name"], "Color": "255", "Status": "0", "Visible": "1" if op["visible"] else "0",
                "Print": "1" if op.get("printable", True) else "0", "Active": "0", "Lock": "0", "Snap": "1", "Glue": "1",
                "NameUniv": op["name"], "ColorTrans": "0"}
        for k in LAYER_ROW:
            set_cell(r, k, vals[k])

    def layer_index(self, pg: Page, name: str) -> str:
        r = self.find_layer(pg, name)
        if r is None:
            raise OpError(f"no layer '{name}' on page {pg.name}")
        return r.get("IX")

    def op_layer_assign(self, op):
        pg, s = self.shape(op["shape"])
        ix = self.layer_index(pg, op["layer"])
        c = find_cell(s, "LayerMember")
        cur = [x for x in ((c.get("V") if c is not None else "") or "").split(";") if x != ""]
        if ix not in cur:
            cur.append(ix)
        set_cell(s, "LayerMember", ";".join(cur), "")

    def op_layer_set(self, op):
        pg, s = self.shape(op["shape"])
        ix = self.layer_index(pg, op["layer"])
        own = {"data", "control", "review", "connector"}
        c = find_cell(s, "LayerMember")
        cur = [x for x in ((c.get("V") if c is not None else "") or "").split(";") if x != ""]
        names = {r.get("IX"): (find_cell(r, "NameUniv").get("V") or find_cell(r, "Name").get("V") or "").lower()
                 for r in self.layer_rows(pg).findall(V + "Row")}
        cur = [x for x in cur if x == ix or names.get(x) not in own]
        if ix not in cur:
            cur.append(ix)
        set_cell(s, "LayerMember", ";".join(cur), "")

    def op_hyperlink(self, op):
        pg, s = self.shape(op["shape"])
        pn = op["page_name"]
        if op.get("address"):
            self._file_link(s, op["address"], pn)
            return
        if not any(p.name == pn or p.el.get("Name") == pn for p in self.doc.pages):
            raise OpError(f"hyperlink: no page named '{pn}'")
        sec = section(s, "Hyperlink")
        for r in list(sec.findall(V + "Row")):
            sec.remove(r)
        r = ET.SubElement(sec, V + "Row", {"N": "Row_1"})
        for k, v in (("Description", pn), ("Address", ""), ("SubAddress", pn), ("ExtraInfo", ""), ("Frame", ""),
                     ("SortKey", ""), ("NewWindow", "0"), ("Default", "0"), ("Invisible", "0")):
            set_cell(r, k, v)
        # Visio turns a link to a page of the same document into a formula that follows a page rename
        set_cell(r, "SubAddress", pn, f"Pages[{pn}]!ThePage!PAGENAME()")

    def _file_link(self, s, address: str, pn: str) -> None:
        """A link to page `pn` of another file: Address = the file (relative to this document), SubAddress = the page (a plain value:
        Visio has no formula for a page of another document)."""
        sec = section(s, "Hyperlink")
        for r in list(sec.findall(V + "Row")):
            sec.remove(r)
        r = ET.SubElement(sec, V + "Row", {"N": "Row_1"})
        for k, v in (("Description", f"{address}#{pn}"), ("Address", address), ("SubAddress", pn), ("ExtraInfo", ""), ("Frame", ""),
                     ("SortKey", ""), ("NewWindow", "0"), ("Default", "0"), ("Invisible", "0")):
            set_cell(r, k, v)

    def op_unlink(self, op):
        _, s = self.shape(op["shape"])
        sec = section(s, "Hyperlink", create=False)
        if sec is not None:
            s.remove(sec)

    # ------------------------------------------------------------------ ops: pages
    def op_add_page(self, op):
        self.doc.add_page(op["name"], op["width"], op["height"])

    def op_set_page_size(self, op):
        self.doc.page(int(op["page"])).set_size(op["width"], op["height"])

    def op_set_page_cells(self, op):
        sheet = self.doc.page(int(op["page"])).sheet
        for k, v in op["cells"].items():
            set_cell(sheet, k, v)

    # ------------------------------------------------------------------ finishing
    def finish(self) -> Doc:
        """Settle what Visio's engines settle after the ops (container membership / growth, wave registries)."""
        from visiowork.vsdx import containers
        for pg in self.doc.pages:
            containers.settle(self, pg)
        self.wave.finish()
        return self.doc


def _r(x) -> str:
    """A number in a formula the way PowerShell's ToString('R') prints it (0.7846, 1, 0.5)."""
    x = float(x)
    return str(int(x)) if x == int(x) else repr(x)


def generate(steps: list, template=None) -> Doc:
    be = Backend(Doc(template) if template else None)
    be.run_steps(steps)
    return be.finish()


def generate_from_ops_json(path: str, template=None) -> Doc:
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return generate(d["steps"], template)
