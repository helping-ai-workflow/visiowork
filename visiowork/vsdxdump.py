"""Cell-level dump of a .vsdx package (stdlib only, no Visio): the oracle format of tests/fixtures/vsdx_ref and the audit reader.

    python3 -m visiowork.vsdxdump <file.vsdx> [out.json]

Per page: the page sheet (cells + sections such as Layer), every shape (nested shapes included, flat list with `parent`): id, type,
master NameU, name, text, top-level cells, every section row (User / Prop = Shape Data / Geometry / Connection / Hyperlink / Actions /
Char ...) with all its cells, plus the derived `members` (ids of every DEPENDSON group of the Relationships cell, in order: list /
container membership), `layers` (names) and `links` (hyperlinks); the page's `connects`. A cell is `[V, F]` (F = null when it has no
formula). Read from the saved XML, so it costs milliseconds, not the ~0.08 s per shape of a COM read."""
from __future__ import annotations

import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

NS = "http://schemas.microsoft.com/office/visio/2012/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
V = "{%s}" % NS
_DEP = re.compile(r"DEPENDSON\((\d+),(.*?)(?=DEPENDSON\(|$)")
_SHEET = re.compile(r"Sheet\.(\d+)!")


def _cell(c) -> list:
    return [c.get("V"), c.get("F")]


def _cells(el) -> dict:
    return {c.get("N"): _cell(c) for c in el.findall(V + "Cell")}


def _sections(el) -> dict:
    out = {}
    for sec in el.findall(V + "Section"):
        rows = []
        for r in sec.findall(V + "Row"):
            row = {"cells": _cells(r)}
            for k in ("N", "IX", "T", "LocalName"):
                if r.get(k) is not None:
                    row[k] = r.get(k)
            rows.append(row)
        out[sec.get("N")] = rows
    return out


def _members(cells: dict) -> list:
    f = (cells.get("Relationships") or [None, None])[1] or ""
    return [{"kind": int(m.group(1)), "ids": [int(x) for x in _SHEET.findall(m.group(2))]} for m in _DEP.finditer(f)]


def _shape(s, parent, master_names, layer_names) -> dict:
    cells = _cells(s)
    t = s.find(V + "Text")
    lm = (cells.get("LayerMember") or [""])[0] or ""
    secs = _sections(s)
    return {"id": int(s.get("ID")), "parent": parent, "type": s.get("Type"), "master": master_names.get(s.get("Master")),
            "master_shape": s.get("MasterShape"), "name": s.get("NameU") or s.get("Name"),
            "text": "".join(t.itertext()) if t is not None else "", "cells": cells, "sections": secs,
            "members": _members(cells),
            "layers": [layer_names.get(x, x) for x in lm.split(";") if x != ""],
            "links": [{c: v[0] for c, v in r["cells"].items() if v[0]} for r in secs.get("Hyperlink", [])]}


def _walk(shapes_el, parent, out, master_names, layer_names) -> None:
    for s in shapes_el.findall(V + "Shape"):
        out.append(_shape(s, parent, master_names, layer_names))
        sub = s.find(V + "Shapes")
        if sub is not None:
            _walk(sub, int(s.get("ID")), out, master_names, layer_names)


def dump_vsdx(path: str) -> dict:
    with zipfile.ZipFile(path) as z:
        rd = lambda n: ET.fromstring(z.read(n))
        masters = rd("visio/masters/masters.xml") if "visio/masters/masters.xml" in z.namelist() else None
        master_names = {m.get("ID"): m.get("NameU") for m in masters.findall(V + "Master")} if masters is not None else {}
        pages_el = rd("visio/pages/pages.xml")
        rels = ET.fromstring(z.read("visio/pages/_rels/pages.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels}
        pages = []
        for i, p in enumerate(pages_el.findall(V + "Page"), 1):
            ps = p.find(V + "PageSheet")
            psd = {"cells": _cells(ps), "sections": _sections(ps)} if ps is not None else {"cells": {}, "sections": {}}
            layer_names = {}
            for r in psd["sections"].get("Layer", []):
                layer_names[r["IX"] if "IX" in r else str(len(layer_names))] = (r["cells"].get("Name") or [""])[0]
            root = rd("visio/pages/" + target[p.find(V + "Rel").get("{%s}id" % RNS)])
            shapes: list = []
            sh = root.find(V + "Shapes")
            if sh is not None:
                _walk(sh, None, shapes, master_names, layer_names)
            conns = [{k: c.get(k) for k in ("FromSheet", "FromCell", "FromPart", "ToSheet", "ToCell", "ToPart")}
                     for c in root.findall(V + "Connects/" + V + "Connect")]
            pages.append({"index": i, "id": p.get("ID"), "name": p.get("NameU") or p.get("Name"), "page_sheet": psd,
                          "layers": [layer_names[k] for k in layer_names], "shapes": shapes, "connects": conns})
    return {"format": 1, "pages": pages}


def dumps(d: dict) -> str:
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"), sort_keys=False)


def main(argv=None) -> None:
    a = list(sys.argv[1:] if argv is None else argv)
    d = dump_vsdx(a[0])
    if len(a) > 1:
        with open(a[1], "w", encoding="utf-8") as f:
            f.write(dumps(d))
    else:
        print(dumps(d))


if __name__ == "__main__":
    main()
