"""Spike S1: tiny helpers over the .vsdx XML (stdlib ElementTree)."""
from __future__ import annotations

import xml.etree.ElementTree as ET

NS = "http://schemas.microsoft.com/office/visio/2012/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
V = "{%s}" % NS
ET.register_namespace("", NS)
ET.register_namespace("r", RNS)


def cellmap(shape) -> dict:
    """(section, row, cell) -> element for every Cell of the shape itself (not sub-shapes). Top-level cells: ('', '', N)."""
    out = {}
    for el in shape:
        t = el.tag[len(V):]
        if t == "Cell":
            out[("", "", el.get("N"))] = el
        elif t == "Section":
            sec = el.get("N") + (("[" + el.get("IX") + "]") if el.get("IX") is not None else "")
            for c in el.findall(V + "Cell"):
                out[(sec, "", c.get("N"))] = c
            for row in el.findall(V + "Row"):
                rk = row.get("N") or ("#" + (row.get("IX") or "?"))
                for c in row.findall(V + "Cell"):
                    out[(sec, rk, c.get("N"))] = c
    return out


def shapes_by_id(root) -> dict:
    return {s.get("ID"): s for s in root.iter(V + "Shape")}


def load(path):
    return ET.parse(path).getroot()
