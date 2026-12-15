"""Equivalence of two visiowork read models (the reader's own view of a document), modulo shape-ID allocation.

Wave pages: shapes are keyed by role (diagram index, lane row, list position); schematic pages: by id (the generator allocates ids
in op order, as Visio does). Id-valued / build-history cells are normalised (listed in HISTORY)."""
from __future__ import annotations

import json
import re
import sys

from visiowork.model import load_model
from visiowork.wave import readback
from visiowork.wave import struct as st

# user cells that hold shape ids (renumbered) or record build history (which lane spawned which, scratch clipboard)
IDVAL = re.compile(r"^(MyID|DID|I\d+|From|IdRef|Key)$")
HISTORY = re.compile(r"^(Clip|From|PreRow|Pos|Lo)$")


def keys(pg):
    k = {}
    for di, d in enumerate(st.diagrams(pg)):
        k[d.id] = ("D", di)
        for ln in st.live_lanes(pg, d):
            row = int(float(ln.user.get("Row", 0)))
            k[ln.id] = ("L", di, row)
            for j, m in enumerate(pg.list_blocks(ln.id)):
                k[m] = ("M", di, row, j)
    for s in pg.shapes.values():
        k.setdefault(s.id, ("S", s.id))
    return k


def canon(pg):
    k = keys(pg)
    rid = lambda i: k.get(int(i), ("?", i)) if str(i).lstrip("-").isdigit() else i
    shapes = {}
    for s in pg.shapes.values():
        user = {}
        for n, v in s.user.items():
            if IDVAL.match(n) or HISTORY.match(n):
                continue
            user[n] = v
        shapes[k[s.id]] = dict(master=s.master, text=s.text, data=dict(s.data), user=user, pin=tuple(round(x, 4) for x in s.pin),
                              size=tuple(round(x, 4) for x in s.size), loc=tuple(round(x, 4) for x in s.loc) if s.loc else None,
                              one_d=s.one_d, hidden=s.hidden, style=dict(s.style),
                              verts=[tuple(round(c, 3) for c in v) for v in (s.verts or [])], dynamic=s.dynamic)
    conts = {k[c.id]: (c.kind, [k.get(m, m) for m in c.members] if c.kind == "list" else sorted(map(str, (k.get(m, m) for m in c.members))),
                       c.direction) for c in pg.containers.values()}
    conns = sorted((str(k[c.connector_id]), c.end, str(k[c.to_id]), c.to_cp, round(c.x or 0, 3), round(c.y or 0, 3)) for c in pg.connects)
    return shapes, conts, conns


def diff(a, b, page=1, show=30) -> list:
    pa, pb = a.pages[page - 1], b.pages[page - 1]
    sa, ca, na = canon(pa)
    sb, cb, nb = canon(pb)
    out = []
    if (pa.width, pa.height) != (pb.width, pb.height):
        out.append(("page size", (pa.width, pa.height), (pb.width, pb.height)))
    for key in sorted(set(sa) | set(sb), key=str):
        if key not in sa or key not in sb:
            out.append(("shape only in " + ("B" if key not in sa else "A"), key, (sa.get(key) or sb.get(key))["master"]))
            continue
        x, y = sa[key], sb[key]
        for f in x:
            if f in ("data", "user", "style"):
                for n in sorted(set(x[f]) | set(y[f])):
                    if x[f].get(n) != y[f].get(n):
                        out.append((key, f"{f}.{n}", x[f].get(n), y[f].get(n)))
            elif x[f] != y[f]:
                out.append((key, f, x[f], y[f]))
    for key in sorted(set(ca) | set(cb), key=str):
        if ca.get(key) != cb.get(key):
            out.append(("container", key, ca.get(key), cb.get(key)))
    if na != nb:
        out.append(("connects", sorted(set(na) - set(nb))[:5], sorted(set(nb) - set(na))[:5]))
    return out


def summary(out) -> dict:
    by = {}
    for o in out:
        f = o[1] if isinstance(o[0], tuple) else o[0]
        f = re.sub(r"\d+$", "#", str(f))
        by[f] = by.get(f, 0) + 1
    return by


if __name__ == "__main__":
    A, B = load_model(sys.argv[1]), load_model(sys.argv[2])
    for p in range(1, min(len(A.pages), len(B.pages)) + 1):
        d = diff(A, B, p)
        print(f"== page {p}: {len(d)} differences; by field: {summary(d)}")
        for o in d[: int(sys.argv[3]) if len(sys.argv) > 3 else 40]:
            print("  ", str(o)[:300])
        if p == 1:
            wa, wb = readback.to_wavedoc(A.pages[0]), readback.to_wavedoc(B.pages[0])
            print("wave readback equal:", wa == wb)
