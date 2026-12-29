"""The EFFECTIVE cell model of a .vsdx: every shape's cells with master inheritance resolved, read from the XML (no Visio).

A page shape that names a Master (or a nested shape that names a MasterShape) inherits every cell it does not write itself; a local
cell with F="Inh" keeps the master's formula (Visio writes it with a fresh cached value). Each effective cell is one of
  ("F", formula)  - a formula: its value is Visio's to compute, so two documents are equal when the formulas are,
  ("V", value)    - a constant (no formula, or "No Formula"): the value itself is the state and must be equal.
This makes a generated package (pre-Visio, caches stale) comparable to a Visio-saved one (caches fresh) on everything a recalc
cannot change."""
from __future__ import annotations

import hashlib
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from collections import OrderedDict
from typing import NamedTuple

from visiowork.vsdx.xml import RID, V, rels

_SHEET = re.compile(r"Sheet\.(\d+)!")


class Lost(NamedTuple):
    """A master shapes of a page name and the document does not hold, or holds without a shape in it."""
    mid: str | None             # its ID, as the shapes name it
    name: str | None            # its NameU, when masters.xml lists it
    ids: list                   # the shapes of the page that name it


def master_contents(data: bytes | None) -> tuple | None:
    """({shape id: element}, top element) of a master's part; None when there is no part, no shape in it, or it is cut off (no XML)."""
    try:
        root = ET.fromstring(data) if data else None
    except ET.ParseError:
        return None
    top = root.find(V + "Shapes/" + V + "Shape") if root is not None else None
    return None if top is None else ({s.get("ID"): s for s in root.iter(V + "Shape")}, top)


def missing_inside(masters: dict) -> dict:
    """{master ID: [IDs]}: the masters whose own shapes name a master that is not in `masters` ({ID: (NameU, {shape id: element}, top)}), directly
    or through another one."""
    names = {i: {s.get("Master") for s in flat.values()} - {None} for i, (_, flat, _) in masters.items()}
    out = {}
    for i in names:
        seen, todo = set(), [i]
        while todo:
            for m in names.get(todo.pop(), set()) - seen:
                seen.add(m)
                todo.append(m)
        if seen - set(names):
            out[i] = sorted(seen - set(names))
    return out


def drop_missing_masters(root, masters: dict) -> tuple:
    """A shape that names a master the document does not have (or that has no shape in it) stands as a shape without one, and so do the
    children it took from that master. Changes the parsed page (never the file), so every reader sees the same. Returns what was dropped, for
    `check` and `audit` to report (C014): {master ID: [ids of the shapes that name it]}, and {master ID, None without one: [ids of the
    top-level shapes with a child that names a shape the master does not have]}."""
    dropped: dict = {}
    torn: dict = {}

    def walk(el, mid, lost, top):
        for s in el.findall(V + "Shapes/" + V + "Shape"):
            m, gone = mid, lost
            if s.get("Master") is not None:
                m, gone = s.get("Master"), s.get("Master") not in masters
                if gone:
                    dropped.setdefault(m, []).append(int(s.get("ID")))
                    del s.attrib["Master"]
            head = top or int(s.get("ID"))
            if s.get("MasterShape") is not None and (gone or m not in masters or s.get("MasterShape") not in masters[m][1]):
                if not gone and head not in torn.setdefault(m, []):
                    torn[m].append(head)
                del s.attrib["MasterShape"]
            walk(s, m, gone, head)
    walk(root, None, False, None)
    return dropped, torn


def _cellmap(el, out: dict, prefix: str = "") -> None:
    for c in el.findall(V + "Cell"):
        out[prefix + c.get("N")] = c


def raw_cells(shape) -> dict:
    """key -> Cell element for a shape's own cells. Keys: 'PinX', 'Section[IX]/RowKey/Cell' (RowKey = row N, else IX)."""
    out: dict = {}
    _cellmap(shape, out)
    for sec in shape.findall(V + "Section"):
        sk = sec.get("N") + (f"[{sec.get('IX')}]" if sec.get("IX") is not None else "")
        _cellmap(sec, out, sk + "//")
        for i, r in enumerate(sec.findall(V + "Row")):
            rk = r.get("N") or r.get("IX") or f"#{i}"
            _cellmap(r, out, f"{sk}/{rk}/")
            if r.get("Del") == "1":
                out[f"{sk}/{rk}/__del__"] = ET.Element(V + "Cell", {"N": "__del__", "V": "1"})
        if sec.get("Del") == "1":
            out[f"{sk}//__del__"] = ET.Element(V + "Cell", {"N": "__del__", "V": "1"})
    return out


def _local(c):
    f = c.get("F")
    if f is None or f == "No Formula":
        return ("V", c.get("V"))
    if f == "Inh":
        return None
    return ("F", f)


class Package:
    """Read-only view of a .vsdx: masters (by ID), pages, and what its pages name in vain: `lost`, [(page index, Lost)], masters;
    `torn`, the same for shapes of a master that is there (mid None: of no master at all), `ids` the top-level shapes they stand in;
    `nested`, [(page index, Lost, [IDs])], masters that are there and hold shapes of masters (IDs) that are not."""

    def __init__(self, path_or_bytes):
        src = path_or_bytes if isinstance(path_or_bytes, str) else __import__("io").BytesIO(path_or_bytes)
        with zipfile.ZipFile(src) as z:
            names = set(z.namelist())
            self.masters: dict = {}          # master ID -> (NameU, {shape id: element}, top element)
            said: dict = {}                  # master ID -> NameU, the empty ones too
            if "visio/masters/masters.xml" in names:
                rel = rels(z, "visio/masters/masters.xml")
                for m in ET.fromstring(z.read("visio/masters/masters.xml")).findall(V + "Master"):
                    said[m.get("ID")] = m.get("NameU") or m.get("Name")
                    part = rel.get(m.find(V + "Rel").get(RID)) if m.find(V + "Rel") is not None else None
                    held = master_contents(z.read(part) if part in names else None)
                    if held is not None:         # an empty master has no cells to give
                        self.masters[m.get("ID")] = (m.get("NameU"), *held)
            inside = missing_inside(self.masters)
            rel = rels(z, "visio/pages/pages.xml")
            self.pages = []
            self.lost: list = []
            self.torn: list = []
            self.nested: list = []
            for i, p in enumerate(ET.fromstring(z.read("visio/pages/pages.xml")).findall(V + "Page"), 1):
                root = ET.fromstring(z.read(rel[p.find(V + "Rel").get(RID)]))
                for into, found in zip((self.lost, self.torn), drop_missing_masters(root, self.masters)):
                    into += [(i, Lost(mid, said.get(mid), ids)) for mid, ids in found.items()]
                for mid, gone in inside.items():
                    ids = [int(s.get("ID")) for s in root.iter(V + "Shape") if s.get("Master") == mid]
                    if ids:
                        self.nested.append((i, Lost(mid, said.get(mid), ids), gone))
                self.pages.append((p, root))
            self.document_xml = z.read("visio/document.xml") if "visio/document.xml" in names else None      # styles and fonts,
            self.theme_xml = z.read("visio/theme/theme1.xml") if "visio/theme/theme1.xml" in names else None  # read by vsdx/drawn.py
        self._eff: dict = {}
        self._raw: dict = {}                 # id(master element) -> (element, raw_cells)

    def master_cells(self, el) -> dict:
        """raw_cells(el) of an element of one of this package's masters, computed once (the masters never change). Read only."""
        hit = self._raw.get(id(el))
        if hit is None or hit[0] is not el:
            hit = self._raw[id(el)] = (el, raw_cells(el))
        return hit[1]

    # ---- effective cells
    def master_eff(self, mid: str, sid: str) -> dict:
        key = (mid, sid)
        if key not in self._eff:
            el = self.masters[mid][1][sid]
            self._eff[key] = {k: _local(c) or ("F", "?Inh") for k, c in raw_cells(el).items()}
        return self._eff[key]

    def shape_eff(self, shape, mid: str | None) -> dict:
        """Effective cells of a page shape; `mid` = the master that the shape (or its nearest ancestor) instances."""
        base: dict = {}
        if shape.get("Master") is not None:
            base = self.master_eff(shape.get("Master"), self.masters[shape.get("Master")][2].get("ID"))
        elif shape.get("MasterShape") is not None and mid is not None:
            base = self.master_eff(mid, shape.get("MasterShape"))
        out = dict(base)
        for k, c in raw_cells(shape).items():
            loc = _local(c)
            if loc is not None:
                out[k] = loc
            elif k not in out:
                out[k] = ("F", "?Inh")
        # rows / sections deleted locally take their master cells with them
        for k in [k for k in out if k.endswith("/__del__")]:
            pre = k[: -len("__del__")]
            for kk in [kk for kk in out if kk.startswith(pre) and kk != k]:
                del out[kk]
            del out[k]
        return out

    def shape_text(self, shape, mid: str | None):
        t = shape.find(V + "Text")
        if t is not None:
            return text_of(t)
        if shape.get("Master") is not None:
            m = self.masters[shape.get("Master")][2]
        elif shape.get("MasterShape") is not None and mid is not None:
            m = self.masters[mid][1][shape.get("MasterShape")]
        else:
            return ""
        t = m.find(V + "Text")
        return text_of(t) if t is not None else ""

    def page_shapes(self, index: int) -> list:
        """[(element, parent id, master id in force)] of page `index` (1-based), depth first."""
        out: list = []

        def walk(el, parent, mid):
            box = el.find(V + "Shapes")
            if box is None:
                return
            for s in box.findall(V + "Shape"):
                m = s.get("Master") or mid
                out.append((s, parent, m))
                walk(s, s.get("ID"), m)

        walk(self.pages[index - 1][1], None, None)
        return out

    def model(self) -> list:
        """Per page: {"name", "sheet": {cell: (kind, v)}, "shapes": {id: {...}}, "connects": [...]}."""
        pages = []
        for i, (p, root) in enumerate(self.pages, 1):
            ps = p.find(V + "PageSheet")
            sheet = {k: _local(c) or ("F", "?Inh") for k, c in raw_cells(ps).items()} if ps is not None else {}
            shapes = {}
            for s, parent, mid in self.page_shapes(i):
                mname = self.masters[s.get("Master")][0] if s.get("Master") else None
                nu = s.get("NameU") or s.get("Name")
                if nu is None and s.get("Master"):
                    nu = self.masters[s.get("Master")][2].get("NameU")
                elif nu is None and s.get("MasterShape") and mid:
                    nu = self.masters[mid][1][s.get("MasterShape")].get("NameU")
                shapes[s.get("ID")] = {"id": s.get("ID"), "parent": parent, "master": mname, "master_shape": s.get("MasterShape"),
                                       "type": s.get("Type"), "name": nu, "text": self.shape_text(s, mid),
                                       "styles": tuple(s.get(a) for a in ("LineStyle", "FillStyle", "TextStyle")),
                                       "cells": self.shape_eff(s, mid), "order": len(shapes)}
            conns = [tuple(c.get(k) for k in ("FromSheet", "FromCell", "FromPart", "ToSheet", "ToCell", "ToPart"))
                     for c in root.findall(V + "Connects/" + V + "Connect")]
            pages.append({"name": p.get("NameU") or p.get("Name"), "sheet": sheet, "shapes": shapes, "connects": conns})
        return pages


_LOADED: OrderedDict = OrderedDict()   # content digest -> Package (most recent last)
_LOADED_MAX = 2                         # a check holds one document; a build reads the one it writes


def load(src) -> Package:
    """The Package of a .vsdx (path or bytes), parsed once per process for the same content: a check reads one document many
    times (every rule, the preview of every page). Keyed by a digest of the file's bytes, so a file rewritten in place (even within
    one mtime tick, at the same size) is parsed afresh. A Package is read-only; nothing may change its elements."""
    data = src if isinstance(src, (bytes, bytearray)) else open(os.fspath(src), "rb").read()
    key = hashlib.blake2b(data, digest_size=20).digest()
    pkg = _LOADED.get(key)
    if pkg is None:
        pkg = Package(bytes(data))
        _LOADED[key] = pkg
        while len(_LOADED) > _LOADED_MAX:
            _LOADED.popitem(last=False)
    else:
        _LOADED.move_to_end(key)
    return pkg


def text_of(t) -> str:
    """A shape's text with every field shown as {fld<IX>} (its displayed value is a cached formula result) and CRLF as LF."""
    out = [t.text or ""]
    for ch in t:
        if ch.tag == V + "fld":
            out.append("{fld%s}" % ch.get("IX", "0"))
        else:
            out.append(ch.text or "")
        out.append(ch.tail or "")
    return "".join(out).replace("\r\n", "\n")


def remap_formula(f: str, idmap: dict) -> str:
    return _SHEET.sub(lambda m: f"Sheet.{idmap.get(m.group(1), m.group(1))}!", f)
