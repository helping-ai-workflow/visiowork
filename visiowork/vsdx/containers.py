"""Container membership and growth as Visio's container engine leaves them after the COM path's AddMember calls.

* Membership (Relationships): the container lists DEPENDSON(1, members...) newest first; a member lists DEPENDSON(4, container).
  When a shape joins, every connector whose two ends are then glued to members (or the container) joins right after it, in id
  order (Visio adds a connector to the container that holds both its ends). A container that is itself a member (a black box in a
  module) carries both, membership first as Visio writes it: SUM(DEPENDSON(4, its container), DEPENDSON(1, its members)).
* Growth (msvSDContainerResize = 1, "expand as needed"): the container's rectangle becomes the union of itself and every non-1-D
  member's bounding box plus User.msvSDContainerMargin; it never shrinks."""
from __future__ import annotations

from visiowork.vsdx.evaluate import EvalError
from visiowork.vsdx.view import ShapeView
from visiowork.vsdx.xml import find_cell, set_cell


def _glued(pg) -> dict:
    """connector id -> set of shape ids its ends are glued to."""
    out: dict = {}
    for c in pg.connects:
        out.setdefault(c["FromSheet"], set()).add(c["ToSheet"])
    return out


def _nested(conts: dict, sid: str, seen=None) -> set:
    """Every shape inside the container `sid` through nested containers (a black box's ports inside a module)."""
    seen = seen if seen is not None else set()
    out: set = set()
    for m in conts.get(sid, []):
        if m not in seen:
            seen.add(m)
            out |= {m} | _nested(conts, m, seen)
    return out


def settle(be, pg) -> None:
    conts = getattr(pg, "_containers", {})
    if not conts:
        return
    glued = _glued(pg)
    conn_ids = sorted((int(k) for k in glued), key=int)
    rel: dict = {}                  # shape id -> [DEPENDSON(1, members) as a container, DEPENDSON(4, container) as a member]
    for cid, adds in conts.items():
        cont = pg.by_id(cid)
        members: list = []          # newest first
        for sid in adds:
            if sid in members:
                continue
            members.insert(0, sid)
            # a connector joins once both its ends are inside (a nested container's members count as inside)
            inside = set(members) | {cid} | {x for m in members for x in _nested(conts, m)}
            for k in conn_ids:
                k = str(k)
                if k not in members and glued[k] <= inside:
                    members.insert(0, k)
        rel.setdefault(cid, [None, None])[0] = "DEPENDSON(1," + ",".join(f"Sheet.{m}!SheetRef()" for m in members) + ")"
        for m in members:
            rel.setdefault(m, [None, None])[1] = f"DEPENDSON(4,Sheet.{cid}!SheetRef())"
        grow(be, pg, cont, [pg.by_id(m) for m in members if m not in glued])
    for sid, parts in rel.items():
        # Visio's order for a nested container: its own membership first, then its members
        set_cell(pg.by_id(sid), "Relationships", 0, "SUM(" + ",".join(x for x in (parts[1], parts[0]) if x) + ")")


def bbox(doc, s) -> tuple:
    v = ShapeView(doc, s)
    px, py = v.num("PinX"), v.num("PinY")
    w, h = v.num("Width"), v.num("Height")
    lx, ly = v.num("LocPinX", w / 2), v.num("LocPinY", h / 2)
    return px - lx, py - ly, px - lx + w, py - ly + h


def grow(be, pg, cont, members) -> None:
    v = ShapeView(be.doc, cont)
    try:
        if v.num("User.msvSDContainerResize", 0) != 1:
            return
        margin = v.num("User.msvSDContainerMargin", 0.0)
    except EvalError:
        return
    x0, y0, x1, y1 = bbox(be.doc, cont)
    nx0, ny0, nx1, ny1 = x0, y0, x1, y1
    for m in members:
        a, b, c, d = bbox(be.doc, m)
        nx0, ny0, nx1, ny1 = min(nx0, a - margin), min(ny0, b - margin), max(nx1, c + margin), max(ny1, d + margin)
    if (nx0, ny0, nx1, ny1) == (x0, y0, x1, y1):
        return
    w, h = nx1 - nx0, ny1 - ny0
    fx = v.num("LocPinX") / v.num("Width") if v.num("Width") else 0.5
    fy = v.num("LocPinY") / v.num("Height") if v.num("Height") else 0.5
    if (nx0, nx1) != (x0, x1):
        set_cell(cont, "Width", w, "", "")
        set_cell(cont, "PinX", nx0 + w * fx, "")
    if (ny0, ny1) != (y0, y1):
        set_cell(cont, "Height", h, "", "")
        set_cell(cont, "PinY", ny0 + h * fy, "")
