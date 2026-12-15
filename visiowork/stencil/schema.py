"""Typed form of one stencil master source (stencil/src/<family>.yaml), after template expansion.

All geometry / cell values are Visio formulas (strings). Numbers are internal units (inch).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional


class StencilSrcError(ValueError):
    """A stencil source file is malformed."""


PROP_TYPES = {"string": 0, "list": 1, "number": 2, "bool": 3}
ROW_TYPES = {"moveto", "lineto", "arc", "ellarc", "ellipse"}
_CP_NAME = re.compile(r"[a-z][a-z0-9]*$")
_ROW_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*$")


def _f(v) -> str:
    """YAML scalar -> formula text."""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    return str(v)


@dataclass(frozen=True)
class Prop:
    name: str
    label: str
    type: str  # string | list | number | bool
    default: str
    format: str = ""
    prompt: str = ""


@dataclass(frozen=True)
class GeoRow:
    t: str
    x: str
    y: str
    a: Optional[str] = None
    b: Optional[str] = None
    c: Optional[str] = None
    d: Optional[str] = None


@dataclass(frozen=True)
class Geometry:
    role: str
    rows: tuple
    noshow: str = "FALSE"
    nofill: str = "FALSE"
    noline: str = "FALSE"


@dataclass(frozen=True)
class Cp:
    name: str
    x: str
    y: str
    noshow: Optional[str] = None  # formula: TRUE when the point is unused (it is parked, never deleted)
    dx: Optional[str] = None  # DirX / DirY formulas: the direction a wire leaves the point (-1 / 0 / 1); None = unspecified (the router picks)
    dy: Optional[str] = None


@dataclass(frozen=True)
class Action:
    name: str
    menu: str
    action: str = ""
    checked: Optional[str] = None
    invisible: Optional[str] = None
    flyout: bool = False
    begin_group: bool = False
    sort: Optional[str] = None  # SortKey (menu order inside the shape's right-click menu / its flyout)


@dataclass(frozen=True)
class Label:
    """Pin-name / caption text; becomes a text-only sub-shape of a group master. `{P}` = the group sheet."""
    name: str
    x: str
    y: str
    text: Optional[str] = None
    field: Optional[str] = None  # formula shown as text (instead of static text)
    show: Optional[str] = None
    align: str = "left"
    w: str = "0.4"
    h: str = "0.14"


@dataclass
class Preset:
    name: str
    props: dict
    label: Optional[str] = None
    prompt: Optional[str] = None
    raw: dict = field(default_factory=dict)


@dataclass
class MasterSrc:
    name: str
    label: str
    prompt: str
    hidden: bool
    size: dict  # {w: formula, h: formula}
    props: dict  # name -> Prop (ordered)
    user: dict  # name -> formula (ordered)
    cells: dict  # ShapeSheet cell -> formula (ordered)
    geometry: list
    cps: list
    actions: list
    text: dict  # {field: formula, cells: {...}}
    labels: list
    presets: list
    family: str = ""
    icon_w: Optional[str] = None  # width the icon is rendered at (for long thin masters); the icon is then frozen
    base: Optional[dict] = None  # {stencil, master, delete_subshapes}: start from a copy of a built-in master (e.g. Entity)
    kind: str = "shape"  # "shape" | "1d" (a line-based master: connectors, spans)
    icon_cells: Optional[dict] = None  # cells set only while the icon is rendered, then restored (e.g. LineWeight for a thin line)
    line: tuple = (0.0, 0.0, 1.0, 0.0)  # kind "1d": the line the master is drawn from (a slanted default gives a readable icon)
    icon_draw: Optional[dict] = None  # {color: [r,g,b], strokes: [[[x,y],...],...]} on a 32x32 grid: hand-drawn icon
    after: Optional[str] = None  # build this master after the named one (a USE("...") row needs it to exist)
    composite: Optional[dict] = None  # {kind: wave_tail | wave_diagram, ...}: built by a dedicated routine in stencil.ps1 (group masters)

    def cp(self, name: str) -> Cp:
        return next(c for c in self.cps if c.name == name)


def _req(d: dict, key: str, where: str):
    if key not in d:
        raise StencilSrcError(f"{where}: missing '{key}'")
    return d[key]


def parse_master(d: dict, where: str) -> MasterSrc:
    name = _req(d, "name", where)
    where = f"{where} ({name})"
    size = _req(d, "size", where)
    if set(size) != {"w", "h"}:
        raise StencilSrcError(f"{where}: size must have w and h")
    props = {}
    for pn, p in (d.get("props") or {}).items():
        if not _ROW_NAME.match(pn):
            raise StencilSrcError(f"{where}: bad prop name {pn!r}")
        t = p.get("type", "string")
        if t not in PROP_TYPES:
            raise StencilSrcError(f"{where}: prop {pn} has unknown type {t!r}")
        fmt = str(p.get("format", ""))
        default = _f(p.get("default", ""))
        if t == "list" and default and default not in fmt.split(";"):   # an empty default = "not chosen yet"; the master fills it in
            raise StencilSrcError(f"{where}: prop {pn} default {default!r} not in format {fmt!r}")
        props[pn] = Prop(pn, str(_req(p, "label", f"{where} prop {pn}")), t, default, fmt, str(p.get("prompt", "")))
    user = {}
    for un, v in (d.get("user") or {}).items():
        if not _ROW_NAME.match(un):
            raise StencilSrcError(f"{where}: bad user row name {un!r}")
        user[un] = _f(v)
    geometry = []
    for i, g in enumerate(d.get("geometry") or []):
        rows = []
        for r in _req(g, "rows", f"{where} geometry[{i}]"):
            if r.get("t") not in ROW_TYPES:
                raise StencilSrcError(f"{where} geometry[{i}]: bad row type {r.get('t')!r}")
            rows.append(GeoRow(r["t"], _f(r["x"]), _f(r["y"]),
                               *(None if r.get(k) is None else _f(r[k]) for k in "abcd")))
        if rows[0].t != "ellipse" and rows[0].t != "moveto":
            raise StencilSrcError(f"{where} geometry[{i}]: must start with moveto (or be one ellipse)")
        geometry.append(Geometry(str(g.get("role", f"g{i}")), tuple(rows), _f(g.get("noshow", False)),
                                 _f(g.get("nofill", False)), _f(g.get("noline", False))))
    cps, seen = [], set()
    for c in d.get("cps") or []:
        cn = str(_req(c, "name", where))
        if not _CP_NAME.match(cn):
            raise StencilSrcError(f"{where}: bad connection point name {cn!r}")
        if cn in seen:
            raise StencilSrcError(f"{where}: duplicate connection point {cn}")
        seen.add(cn)
        cps.append(Cp(cn, _f(c["x"]), _f(c["y"]), None if c.get("noshow") is None else _f(c["noshow"]),
                      None if c.get("dx") is None else _f(c["dx"]), None if c.get("dy") is None else _f(c["dy"])))
    actions, aseen = [], set()
    for a in d.get("actions") or []:
        an = str(_req(a, "name", where))
        if not _ROW_NAME.match(an) or an in aseen:
            raise StencilSrcError(f"{where}: bad or duplicate action name {an!r}")
        aseen.add(an)
        actions.append(Action(an, str(_req(a, "menu", where)), str(a.get("action", "") or ""),
                              None if a.get("checked") is None else _f(a["checked"]),
                              None if a.get("invisible") is None else _f(a["invisible"]),
                              bool(a.get("flyout", False)), bool(a.get("begin_group", False)),
                              None if a.get("sort") is None else str(a["sort"])))
    labels = []
    for l in d.get("labels") or []:
        labels.append(Label(str(_req(l, "name", where)), _f(l["x"]), _f(l["y"]),
                            None if l.get("text") is None else str(l["text"]),
                            None if l.get("field") is None else _f(l["field"]),
                            None if l.get("show") is None else _f(l["show"]),
                            str(l.get("align", "left")), _f(l.get("w", "0.4")), _f(l.get("h", "0.14"))))
    presets = []
    for p in d.get("presets") or []:
        pn = str(_req(p, "name", where))
        presets.append(Preset(pn, {k: _f(v) for k, v in (p.get("props") or {}).items()},
                              p.get("label"), p.get("prompt"), dict(p)))
    for p in presets:
        for k, v in p.props.items():
            if k not in props:
                raise StencilSrcError(f"{where} preset {p.name}: unknown prop {k}")
            if props[k].type == "list" and v not in props[k].format.split(";"):
                raise StencilSrcError(f"{where} preset {p.name}: {k}={v!r} not in {props[k].format!r}")
    text = d.get("text") or {}
    kind = str(d.get("kind", "shape"))
    if kind not in ("shape", "1d"):
        raise StencilSrcError(f"{where}: unknown kind {kind!r}")
    base = d.get("base")
    if base is not None:
        if not isinstance(base, dict) or not base.get("stencil") or not base.get("master"):
            raise StencilSrcError(f"{where}: base needs stencil and master")
        base = {"stencil": str(base["stencil"]), "master": str(base["master"]),
                "delete_subshapes": [int(i) for i in base.get("delete_subshapes", [])],
                # cells set on the sub-shapes that are kept (index after the deletions -> {cell: formula})
                "subshape_cells": {str(k): {str(c): str(f) for c, f in v.items()}
                                   for k, v in (base.get("subshape_cells") or {}).items()},
                # text of a kept sub-shape = this formula (a custom field; {P} = the base shape's sheet)
                "subshape_fields": {str(k): str(v) for k, v in (base.get("subshape_fields") or {}).items()},
                # User rows of the base master that are removed again (e.g. list item-master rows the copy does not use)
                "delete_user_rows": [str(x) for x in base.get("delete_user_rows", [])],
                # removed BEFORE the spec is applied (glob patterns, e.g. msvSDListItemMaster*): the spec then rebuilds them
                "pre_delete_user_rows": [str(x) for x in base.get("pre_delete_user_rows", [])],
                "delete_all_actions": bool(base.get("delete_all_actions", False))}
        if geometry:
            raise StencilSrcError(f"{where}: a base master keeps its own geometry")
    line = tuple(float(v) for v in d.get("line", (0, 0, 1, 0)))
    if len(line) != 4:
        raise StencilSrcError(f"{where}: line needs x1,y1,x2,y2")
    icon = d.get("icon") or {}
    icon_cells = {str(k): _f(v) for k, v in (icon.get("cells") or {}).items()} or None
    icon_draw = None
    if icon.get("strokes") is not None:
        color = [int(c) for c in icon.get("color", [0, 84, 166])]
        strokes = [[[float(x), float(y)] for x, y in poly] for poly in icon["strokes"]]
        if len(color) != 3 or not strokes:
            raise StencilSrcError(f"{where}: bad icon (color r,g,b + strokes)")
        icon_draw = {"color": color, "strokes": strokes}
    composite = d.get("composite")
    if composite is not None:
        if not isinstance(composite, dict) or composite.get("kind") not in ("wave_tail", "wave_diagram"):
            raise StencilSrcError(f"{where}: composite.kind must be wave_tail or wave_diagram")
        if geometry or base:
            raise StencilSrcError(f"{where}: a composite master has no geometry / base of its own")
    return MasterSrc(name, str(d.get("label", name)), str(d.get("prompt", "")), bool(d.get("hidden", False)),
                     {"w": _f(size["w"]), "h": _f(size["h"])}, props, user,
                     {k: _f(v) for k, v in (d.get("cells") or {}).items()}, geometry, cps, actions,
                     {"field": text.get("field"), "static": text.get("static"), "clear": bool(text.get("clear", False)),
                      "cells": {k: _f(v) for k, v in (text.get("cells") or {}).items()}},
                     labels, presets, icon_w=None if icon.get("w") is None else _f(icon["w"]),
                     base=base, kind=kind, line=line, icon_cells=icon_cells, icon_draw=icon_draw,
                     after=None if d.get("after") is None else str(d["after"]), composite=composite)
