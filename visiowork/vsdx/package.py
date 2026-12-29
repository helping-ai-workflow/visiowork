"""A .vsdx package being generated: starts from stencil/template.vsdx (blank document whose document stencil holds every visiowork
master), adds pages and shapes as XML, writes a new package. stdlib only (zipfile + ElementTree), no Visio.

Pages keep their shapes as ElementTree elements (top level, z-order = list order) plus their Connect rows; ids are allocated per
page from 1, as Visio does. Masters are referenced by their template ID. Every visiowork master is kept in the output (the document
stencil is complete: the Shapes pane offers every part, not just the ones the pages use), and windows.xml docks the visiowork stencil
in the Shapes pane (see `with_stencil_window`)."""
from __future__ import annotations

import copy
import io
import pathlib
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from functools import cached_property
from xml.sax.saxutils import quoteattr

from visiowork.vsdx.effective import drop_missing_masters, master_contents, missing_inside
from visiowork.vsdx.xml import NS, PRNS, RID, RNS, V, group_cells, num, part_name, set_cell

ROOT = pathlib.Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "stencil" / "template.vsdx"
DATA = pathlib.Path(__file__).resolve().parent / "data"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
MASTER_REL = "http://schemas.microsoft.com/visio/2010/relationships/master"
PAGE_REL = "http://schemas.microsoft.com/visio/2010/relationships/page"
PAGE_CT = "application/vnd.ms-visio.page+xml"
MASTER_CT = "application/vnd.ms-visio.master+xml"
MASTERS_REL = "http://schemas.microsoft.com/visio/2010/relationships/masters"
MASTERS_CT = "application/vnd.ms-visio.masters+xml"
HEAD = b"<?xml version='1.0' encoding='utf-8' ?>\n"
CONNECTOR = "Dynamic connector"


def _xml(el) -> bytes:
    return HEAD + ET.tostring(el, encoding="utf-8", xml_declaration=False)


def _opc(el) -> bytes:
    """A package-level part (relationships, content types) with its namespace as the DEFAULT one, as Visio writes it. ElementTree
    would prefix every element (`<ns0:Relationship>`): Visio resolves that, libvisio (LibreOffice) matches the element names as
    written and then finds no master and no page behind a relationship id, so it drew shapes without what they inherit."""
    ns = el.tag[1:].split("}")[0]

    def attrs(e) -> str:
        return "".join(f" {k}={quoteattr(v)}" for k, v in e.attrib.items())

    kids = "".join(f"<{c.tag.split('}')[1]}{attrs(c)}/>" for c in el)        # these parts are flat: a root and its entries
    tag = el.tag.split("}")[1]
    return HEAD + f"<{tag} xmlns={quoteattr(ns)}{attrs(el)}>{kids}</{tag}>".encode("utf-8")


def _rels_name(part: str) -> str:
    d, f = part.rsplit("/", 1)
    return f"{d}/_rels/{f}.rels"


class Ids:
    """Per-page shape id allocator (Visio: 1, 2, ... in creation order; `skip` reserves ids of transient shapes)."""

    def __init__(self) -> None:
        self.n = 0

    def take(self) -> int:
        self.n += 1
        return self.n

    def skip(self, k: int = 1) -> None:
        self.n += k


class Page:
    def __init__(self, doc: "Doc", el, part: str) -> None:
        self.doc = doc
        self.el = el                  # <Page> of pages.xml
        self.part = part              # visio/pages/pageN.xml
        self.shapes: list = []        # top-level <Shape> elements, z-order
        self.connects: list = []      # dicts of <Connect> attributes
        self.ids = Ids()
        self.name_seen: set = set()   # master ids whose first instance on this page already carries the name
        self.frozen = False           # a page of an opened document that already has shapes: kept byte for byte, never written to

    @property
    def sheet(self):
        return self.el.find(V + "PageSheet")

    @property
    def name(self) -> str:
        return self.el.get("NameU") or self.el.get("Name")

    def set_size(self, w: float, h: float) -> None:
        """Pin the page size: DrawingSizeType 3 (custom) and no auto-resize, else Visio's recalc sets it back to the printer
        paper (or grows it to the content)."""
        set_cell(self.sheet, "PageWidth", float(w))
        set_cell(self.sheet, "PageHeight", float(h))
        set_cell(self.sheet, "DrawingSizeType", 3)
        set_cell(self.sheet, "DrawingResizeType", 0)

    def by_id(self, sid) -> ET.Element:
        sid = str(sid)
        for s in self.iter_all():
            if s.get("ID") == sid:
                return s
        raise KeyError(f"no shape {sid} on page {self.name}")

    def iter_all(self):
        def walk(lst):
            for s in lst:
                yield s
                box = s.find(V + "Shapes")
                if box is not None:
                    yield from walk(box.findall(V + "Shape"))
        yield from walk(self.shapes)

    def contents(self) -> ET.Element:
        root = ET.Element(V + "PageContents", {"{http://www.w3.org/XML/1998/namespace}space": "preserve"})
        for s in self.iter_all():
            group_cells(s)          # Visio's cell groups contiguous, see xml.CELL_GROUPS (PR #10 finding A)
        if self.shapes:
            ET.SubElement(root, V + "Shapes").extend(self.shapes)
        if self.connects:
            box = ET.SubElement(root, V + "Connects")
            for c in self.connects:
                ET.SubElement(box, V + "Connect", c)
        return root


class Doc:
    def __init__(self, template: str | pathlib.Path = TEMPLATE, existing: bool = False) -> None:
        """`existing`: open a document to add pages to (its pages with shapes are kept as they are); masters it lacks come from
        the template."""
        self.path = pathlib.Path(template)
        with zipfile.ZipFile(template) as z:
            self.parts = {n: z.read(n) for n in z.namelist()}
            self.order = z.namelist()
        self.ct = ET.fromstring(self.parts["[Content_Types].xml"])
        self.document = ET.fromstring(self.parts["visio/document.xml"])
        if "visio/masters/masters.xml" not in self.parts:
            # Visio saves a document that uses no master without a masters part: start an empty one (masters come on first use)
            self.parts["visio/masters/masters.xml"] = _xml(ET.Element(V + "Masters"))
            self.parts[_rels_name("visio/masters/masters.xml")] = _opc(ET.Element("{%s}Relationships" % PRNS))
            self.order += ["visio/masters/masters.xml", _rels_name("visio/masters/masters.xml")]
            self._add_rel("visio/document.xml", MASTERS_REL, "masters/masters.xml")
            self._add_override("/visio/masters/masters.xml", MASTERS_CT)
        self.masters_xml = ET.fromstring(self.parts["visio/masters/masters.xml"])
        mrel = self._rels("visio/masters/masters.xml")
        self.masters: dict = {}       # NameU -> (master ID, <Master>, part name, top <Shape>, {shape id: <Shape>})
        whole: dict = {}              # ID -> (NameU, {shape id: <Shape>}, top <Shape>) of the masters with a shape in them (a NameU may be there twice)
        self.empty: dict = {}         # NameU -> <Master> of a master without a shape in it (or without a readable part): no page uses it
        for m in self.masters_xml.findall(V + "Master"):
            rel = m.find(V + "Rel")
            part = mrel.get(rel.get(RID)) if rel is not None else None
            held = master_contents(self.parts.get(part))
            if held is None:
                self.empty[m.get("NameU")] = m
                continue
            flat, top = held
            whole[m.get("ID")] = (m.get("NameU"), flat, top)
            self.masters[m.get("NameU")] = (m.get("ID"), m, part, top, flat)
        self.pages_xml = ET.fromstring(self.parts["visio/pages/pages.xml"])
        prel = self._rels("visio/pages/pages.xml")
        inside = missing_inside(whole)
        names = {m.get("ID"): n for n, m in self.empty.items()}
        harm: list = []               # what `check` reports as C014, a text each
        torn: list = []               # [(page number, text)]: on a hand-drawn page no damage (nor for C014)
        self.pages: list = []
        for p in self.pages_xml.findall(V + "Page"):
            part = prel[p.find(V + "Rel").get(RID)]
            pg = Page(self, p, part)
            root = ET.fromstring(self.parts[part])
            box = root.find(V + "Shapes")
            if box is not None and len(box):
                if not existing:
                    raise ValueError(f"template page {pg.name} is not empty")
                pg.frozen = True
                pg.frozen_masters = [m for m in dict.fromkeys(e.get("Master") for e in root.iter(V + "Shape")) if m is not None]
                uses = f"page {pg.name!r} uses"
                harm += [f"{uses} the master {names[m]!r}, which has no shape in it" if m in names else
                         f"{uses} a master (ID {m}) the document does not have" for m in pg.frozen_masters if m not in whole]
                harm += [f"{uses} the master {whole[m][0]!r}, which holds shapes of a master that is missing or empty (ID {', '.join(inside[m])})"
                         for m in pg.frozen_masters if m in inside]
                torn += [(len(self.pages) + 1, f"{uses} the master {whole[m][0]!r}, which lacks inner shapes" if m is not None else
                          f"page {pg.name!r} has shapes that lost the link to a master") for m in drop_missing_masters(root, whole)[1]]
            self.pages.append(pg)
        if torn:
            from visiowork.lint.hand import is_foreign
            from visiowork.vsdx.read import read
            pages = read(str(self.path)).pages
            harm += [t for i, t in torn if not is_foreign(pages[i - 1])]
        if harm:
            # a master added now could take the ID those shapes name, and they would silently become instances of it
            raise ValueError(f"{self.path.name} is damaged, nothing was written: " + "; ".join(harm) + " (`check` lists the shapes)")
        self.recalc_on_open = True
        self.prune_masters = False    # True: keep only the masters the pages use (the document stencil then lacks the other parts)
        self._template = None

    def _rels(self, part: str) -> dict:
        """{relationship id: name of the part it leads to}, wherever the target is written from (xml.part_name). Empty
        when the part has no relationships."""
        if _rels_name(part) not in self.parts:
            return {}
        root = ET.fromstring(self.parts[_rels_name(part)])
        return {r.get("Id"): part_name(part, r.get("Target")) for r in root.findall("{%s}Relationship" % PRNS)}

    def _place_master(self, name: str, m, data: bytes) -> tuple:
        """(ID, part name) of a <Master> element that joins the document with the contents `data`. It takes the place of an empty one of its
        name (ID, relationship and part stay, so the document never holds two of one name); else it gets an ID no master has and nothing names."""
        old = self.empty.pop(name, None)
        rel = m.find(V + "Rel")
        if old is not None:
            at = list(self.masters_xml).index(old)
            orel = old.find(V + "Rel")
            rid = orel.get(RID) if orel is not None else None
            part = self._rels("visio/masters/masters.xml").get(rid)
            mid = old.get("ID")
            self.masters_xml[at] = m
        else:
            part = None
            free = max([int(x.get("ID")) for x in self.masters_xml.findall(V + "Master")] + [0]) + 1
            while free in self._named_inside:
                free += 1
            mid = str(free)
            self.masters_xml.append(m)
        if part is None:
            n = 1
            while f"visio/masters/master{n}.xml" in self.parts:
                n += 1
            part = f"visio/masters/master{n}.xml"
            rid = self._add_rel("visio/masters/masters.xml", MASTER_REL, f"master{n}.xml")
        m.set("ID", mid)
        rel.set(RID, rid)
        self.parts[part] = data
        if part not in self.order:
            self.order.append(part)
        self._add_override("/" + part, MASTER_CT)
        return mid, part

    @cached_property
    def _named_inside(self) -> set:
        """The master IDs named in the masters' parts, also in one that is cut off or that masters.xml does not list: searched as text, so
        nothing has to be readable. (A page names none that is missing: such a file is refused.)"""
        return {int(i) for n, b in self.parts.items() if n.endswith(".xml") and not n.startswith("visio/pages/")
                for i in re.findall(rb"""\sMaster\s*=\s*["'](\d+)["']""", b.replace(b"\0", b""))}

    # ---- masters
    def master(self, name: str):
        """(master id, top shape, {id: shape}) of a master by NameU; the dynamic connector is added on first use."""
        if name not in self.masters and name == CONNECTOR:
            self._add_connector()
        if name not in self.masters and self.path != TEMPLATE:
            self._import_master(name)
        if name not in self.masters:
            raise KeyError(f"no master {name!r} in the template")
        mid, _, _, top, flat = self.masters[name]
        return mid, top, flat

    def _import_master(self, name: str) -> None:
        """A visiowork master the opened document's stencil does not hold yet, copied from the template. Its style ids must mean
        the same styles here (a document the generator made, or Visio saved from one); otherwise the document is not ours."""
        if self._template is None:
            self._template = Doc(TEMPLATE)
        t = self._template
        if name not in t.masters:
            return
        _, tm, tpart, ttop, _ = t.masters[name]
        theirs = {x.get("ID"): x.get("NameU") for x in t.document.find(V + "StyleSheets")}
        ours = {x.get("ID"): x.get("NameU") for x in self.document.find(V + "StyleSheets")}
        root = ET.fromstring(t.parts[tpart])
        for e in root.iter(V + "Shape"):
            for a in ("LineStyle", "FillStyle", "TextStyle"):
                sid = e.get(a)
                if sid is not None and ours.get(sid) != theirs.get(sid):
                    raise ValueError(f"{self.path.name}: its styles differ from the visiowork template (style {sid}); it was not "
                                     "generated by visiowork: draw into it with --via com")
        m = copy.deepcopy(tm)
        mid, part = self._place_master(name, m, t.parts[tpart])
        top = root.find(V + "Shapes").find(V + "Shape")
        self.masters[name] = (mid, m, part, top, {e.get("ID"): e for e in root.iter(V + "Shape")})

    def master_by_id(self, mid: str):
        for name, (i, m, part, top, flat) in self.masters.items():
            if i == mid:
                return name, m, top, flat
        raise KeyError(mid)

    def _add_connector(self) -> None:
        """Visio's own Dynamic connector master + its 'Connector' style, captured from a Visio-saved document (data/connector.xml,
        written by scripts/extract_connector.py): the COM path draws connectors with Application.ConnectorToolDataObject."""
        root = ET.fromstring((DATA / "connector.xml").read_bytes())
        m = root.find(V + "Master")
        contents = root.find(V + "MasterContents")
        style = root.find(V + "StyleSheet")
        mid, part = self._place_master(CONNECTOR, m, _xml(contents))
        sheets = self.document.find(V + "StyleSheets")
        if style is not None and not any(s.get("NameU") == style.get("NameU") for s in sheets):
            sheets.append(style)
        top = contents.find(V + "Shapes").find(V + "Shape")
        sid = next(s.get("ID") for s in sheets if s.get("NameU") == style.get("NameU")) if style is not None else None
        if sid is not None:
            for a in ("LineStyle", "FillStyle", "TextStyle"):
                if top.get(a) == style.get("ID"):
                    top.set(a, sid)
        self.masters[CONNECTOR] = (mid, m, part, top, {s.get("ID"): s for s in contents.iter(V + "Shape")})

    # ---- package plumbing
    def _add_rel(self, part: str, typ: str, target: str) -> str:
        name = _rels_name(part)
        root = ET.fromstring(self.parts[name]) if name in self.parts else ET.Element("{%s}Relationships" % PRNS)
        ids = {r.get("Id") for r in root}
        k = 1
        while f"rId{k}" in ids:
            k += 1
        ET.SubElement(root, "{%s}Relationship" % PRNS, {"Id": f"rId{k}", "Type": typ, "Target": target})
        if name not in self.parts:
            self.order.append(name)
        self.parts[name] = _opc(root)
        return f"rId{k}"

    def _add_override(self, partname: str, ct: str) -> None:
        if not any(o.get("PartName") == partname for o in self.ct.findall("{%s}Override" % CT)):
            ET.SubElement(self.ct, "{%s}Override" % CT, {"PartName": partname, "ContentType": ct})

    # ---- pages
    def page(self, index: int) -> Page:
        if not 1 <= index <= len(self.pages):
            raise IndexError(f"page {index} out of range ({len(self.pages)} pages)")
        return self.pages[index - 1]

    def add_page(self, name: str, width: float, height: float) -> Page:
        first = self.pages[0].el
        el = copy.deepcopy(first)
        for k in list(el.attrib):
            if k not in ("ViewScale", "ViewCenterX", "ViewCenterY"):
                del el.attrib[k]
        pid = max(int(p.el.get("ID")) for p in self.pages) + 1
        n = len(self.pages) + 1
        label = name or f"Page-{n}"
        el.set("ID", str(pid))
        el.set("NameU", label)
        if name:
            el.set("IsCustomNameU", "1")
        el.set("Name", label)
        if name:
            el.set("IsCustomName", "1")
        for a in ("ViewScale", "ViewCenterX", "ViewCenterY"):
            if first.get(a) is not None:
                el.set(a, first.get(a))
        ps = el.find(V + "PageSheet")
        for sec in ps.findall(V + "Section"):
            ps.remove(sec)
        k = 1
        while f"visio/pages/page{k}.xml" in self.parts or any(p.part == f"visio/pages/page{k}.xml" for p in self.pages):
            k += 1
        part = f"visio/pages/page{k}.xml"
        rid = self._add_rel("visio/pages/pages.xml", PAGE_REL, f"page{k}.xml")
        el.find(V + "Rel").set(RID, rid)
        # Rel must stay the Page's last child
        rel = el.find(V + "Rel")
        el.remove(rel)
        el.append(rel)
        self.pages_xml.append(el)
        self._add_override("/" + part, PAGE_CT)
        pg = Page(self, el, part)
        pg.set_size(width, height)
        self.pages.append(pg)
        return pg

    # ---- output
    def _used_masters(self, pg: Page) -> list:
        used = []
        for s in pg.iter_all():
            m = s.get("Master")
            if m is not None and m not in used:
                used.append(m)
        return used

    def _complete_stencil(self) -> None:
        """An opened document gets every visiowork master it lacks (a file written while the generator still pruned its stencil).
        A document whose styles are not visiowork's is left as it is (`_import_master` refuses it)."""
        if self.path == TEMPLATE:
            return
        if self._template is None:
            self._template = Doc(TEMPLATE)
        for name in self._template.masters:
            if name not in self.masters:
                try:
                    self._import_master(name)
                except ValueError:
                    return

    def to_bytes(self) -> bytes:
        if not self.prune_masters:
            self._complete_stencil()
        parts = dict(self.parts)
        order = list(self.order)
        ct = copy.deepcopy(self.ct)
        used_all: list = []
        for pg in self.pages:
            if pg.frozen:
                used_all += [m for m in pg.frozen_masters if m not in used_all]
                continue
            used = self._used_masters(pg)
            used_all += [m for m in used if m not in used_all]
            parts[pg.part] = _xml(pg.contents())
            if pg.part not in order:
                order.append(pg.part)
            rname = _rels_name(pg.part)
            if used:
                root = ET.Element("{%s}Relationships" % PRNS)
                for i, mid in enumerate(used, 1):
                    mpart = next(p for (i2, _, p, _, _) in self.masters.values() if i2 == mid)
                    ET.SubElement(root, "{%s}Relationship" % PRNS, {"Id": f"rId{i}", "Type": MASTER_REL,
                                                                     "Target": posixpath.relpath(mpart, pg.part.rsplit("/", 1)[0])})
                parts[rname] = _opc(root)
                if rname not in order:
                    order.append(rname)
            else:
                parts.pop(rname, None)
                if rname in order:
                    order.remove(rname)
        # keep only the masters the pages use (Visio's document stencil holds what was dropped)
        mx = copy.deepcopy(self.masters_xml)
        rname = _rels_name("visio/masters/masters.xml")
        mrels = ET.fromstring(self.parts[rname]) if rname in self.parts else ET.Element("{%s}Relationships" % PRNS)
        for m in list(mx.findall(V + "Master")):
            if m.get("ID") in used_all or not self.prune_masters:
                continue
            mx.remove(m)
            rid = m.find(V + "Rel").get(RID)
            for r in list(mrels):
                if r.get("Id") == rid:
                    mrels.remove(r)
                    mpart = part_name("visio/masters/masters.xml", r.get("Target"))
                    parts.pop(mpart, None)
                    if mpart in order:
                        order.remove(mpart)
                    for o in list(ct.findall("{%s}Override" % CT)):
                        if o.get("PartName") == "/" + mpart:
                            ct.remove(o)
        parts["visio/masters/masters.xml"] = _xml(mx)
        if rname in parts:
            parts[rname] = _opc(mrels)
        parts["visio/pages/pages.xml"] = _xml(self.pages_xml)
        parts["visio/document.xml"] = _xml(self.document)
        parts["[Content_Types].xml"] = _opc(ct)
        if "visio/windows.xml" in parts:
            parts["visio/windows.xml"] = with_stencil_window(parts["visio/windows.xml"])
        if self.recalc_on_open and "docProps/custom.xml" in parts:
            parts["docProps/custom.xml"] = _with_recalc(parts["docProps/custom.xml"])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", parts["[Content_Types].xml"])
            for n in order:
                if n != "[Content_Types].xml" and n in parts:
                    z.writestr(n, parts[n])
        return buf.getvalue()

    def save(self, path) -> None:
        pathlib.Path(path).write_bytes(self.to_bytes())


STENCIL_FILE = "visiowork.vssx"
# The Shapes-pane window Visio saves for a stencil docked by hand (measured from a reference file): docked left in the Drawing
# window (ParentWindow 0), stencil group 10, first in the group; sized wide enough to show the parts (P9).
STENCIL_WINDOW = {"WindowType": "Stencil", "WindowState": "67109889", "WindowLeft": "0", "WindowTop": "0", "WindowWidth": "230",
                  "WindowHeight": "600"}
STENCIL_MIN_WIDTH = 150         # a docked window narrower than this (the reference's collapsed 42 px at Left -46) may open hidden


def with_stencil_window(xml: bytes) -> bytes:
    """windows.xml with the visiowork stencil docked in the Shapes pane of the first Drawing window.

    `Document` is the bare file name `visiowork.vssx`, never a path from the machine that wrote the file. Visio looks a bare name up
    next to the drawing when it opens it (checked in the real-UI harness, tests/visio_ui/patch_dock.py), and `deliver.write` puts a
    copy of the stencil there. Any other window for a visiowork.vssx (an absolute path Visio saved during finalize) is replaced. The
    document stencil holds every visiowork master as well, so More Shapes > Show Document Stencil offers the same parts when the file
    is not next to the drawing."""
    root = ET.fromstring(xml)
    for w in list(root.findall(V + "Window")):
        doc = (w.get("Document") or "").replace("/", "\\").rsplit("\\", 1)[-1]
        if w.get("WindowType") == "Stencil" and doc.lower() == STENCIL_FILE:
            root.remove(w)
    wins = root.findall(V + "Window")
    drawing = next((w for w in wins if w.get("WindowType") == "Drawing"), None)
    if drawing is None:
        return xml
    wid = str(max([int(w.get("ID", "0")) for w in wins] + [0]) + 1)
    el = ET.Element(V + "Window", {"ID": wid, **STENCIL_WINDOW, "Document": STENCIL_FILE, "ParentWindow": drawing.get("ID", "0")})
    ET.SubElement(el, V + "StencilGroup").text = "10"
    ET.SubElement(el, V + "StencilGroupPos").text = "1"
    # a Stencil window comes right after its parent Drawing window (Visio XML schema)
    root.insert(list(root).index(drawing) + 1, el)
    return _xml(root)


def _with_recalc(xml: bytes) -> bytes:
    """docProps/custom.xml + RecalcDocument=true: Visio recalculates every formula when it opens the file (the generator writes
    formulas and state, not cached results)."""
    s = xml.decode("utf-8")
    if 'name="RecalcDocument"' in s:
        return xml
    pids = [int(x) for x in re.findall(r'pid="(\d+)"', s)] or [1]
    prop = (f'<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="{max(pids) + 1}" name="RecalcDocument">'
            '<vt:bool>true</vt:bool></property>')
    return s.replace("</Properties>", prop + "</Properties>").encode("utf-8")


__all__ = ["Doc", "Page", "Ids", "TEMPLATE", "CONNECTOR", "NS", "RNS", "num", "STENCIL_FILE", "with_stencil_window"]
