"""Cell-level equivalence of two .vsdx packages on their EFFECTIVE cells (see effective.py): the offline acceptance check of the
generator against the COM-built references in tests/fixtures/vsdx_ref.

    python3 -m visiowork.vsdx.compare ref.vsdx generated.vsdx [--slots slots.json] [--all]

What is compared, per page: page size cells, every shape matched by id (master, parent, type, name, text, every effective cell),
the Connects. A formula cell is compared by its formula (ids mapped), a constant by its value (numbers within TOL). Differences the
fixture README allows are classified, not hidden: `history` (lane build history User.Sp*), `stale` (a slot / Join cell the COM path
left stale, from slots.json: the generated value is the correct one), `visio` (cells only Visio's engines produce: the dynamic
connector router's path, the page layer rows Visio adds for its own use). Anything else is `unexplained`."""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass

from visiowork.vsdx.effective import Package, remap_formula

TOL = 1e-3
_NUM = re.compile(r"^-?\d+(\.\d+)?([eE][-+]?\d+)?$")
# page sheet cells that are part of the result (the rest is view / print state)
PAGE_CELLS = ("PageWidth", "PageHeight", "DrawingSizeType", "DrawingResizeType")


@dataclass(frozen=True)
class Diff:
    page: int
    shape: str          # ref shape id ("" = page level)
    cell: str
    ref: object
    gen: object
    category: str = "unexplained"
    master: str | None = None


def _eqv(a, b) -> bool:
    if a == b:
        return True
    if a is None or b is None:
        return False
    if a[0] != b[0]:
        return False
    if a[0] == "V":
        x, y = a[1] or "", b[1] or ""
        if _NUM.match(x) and _NUM.match(y):
            return abs(float(x) - float(y)) <= TOL
        return x == y
    return a[1] == b[1]


def _stale(slots: dict | None) -> dict:
    """{page: {lane id: set(slot index)}} from slots.json (keys 'page1:lane208')."""
    out: dict = {}
    for k, v in (slots or {}).items():
        m = re.match(r"page(\d+):lane(\d+)$", k)
        if m and v.get("stale"):
            out.setdefault(int(m.group(1)), {})[m.group(2)] = {int(i) for i in v.get("examples", {})}
    return out


# caches derived from the slots / Join strings of a lane (README): stale in the COM reference wherever a slot is
_SLOT_DERIVED = re.compile(r"^User/(Sl\d+|Join\w*|Pb|Pi|Cur|Kp|Bd|X0|Show|Out)/")
_HISTORY = re.compile(r"^User/Sp\w*/")
_ROUTER = re.compile(r"^(ConFixedCode$|Geometry\[\d+\]/|Control/TextPosition/|TxtPin|TxtWidth|TxtHeight|TxtLocPin)")


def classify(d: Diff, ref_shape: dict | None, stale: dict) -> str:
    c = d.cell
    if d.category == "page":
        return "page"
    if _HISTORY.match(c):
        return "history"
    if ref_shape is not None:
        if d.shape in stale.get(d.page, {}) and _SLOT_DERIVED.match(c):
            return "stale"
        if ref_shape.get("master") == "Dynamic connector" and (_ROUTER.match(c) or c in ("Width", "Height", "PinX", "PinY")):
            return "visio"
    if d.shape == "" and c.startswith("Layer/") and d.master == "unnamed":
        return "visio"
    return "unexplained"


def diff_models(ref: list, gen: list, idmap: dict | None = None, slots: dict | None = None) -> list:
    """idmap: generated id -> ref id per page ({page: {gid: rid}}); default identity."""
    out: list = []
    stale = _stale(slots)
    if len(ref) != len(gen):
        out.append(Diff(0, "", "page count", len(ref), len(gen)))
    for pi, (rp, gp) in enumerate(zip(ref, gen), 1):
        m = (idmap or {}).get(pi, {})
        if rp["name"] != gp["name"]:
            out.append(Diff(pi, "", "page name", rp["name"], gp["name"]))
        for c in PAGE_CELLS:
            a, b = rp["sheet"].get(c), gp["sheet"].get(c)
            if not _eqv(a, b):
                # page size: a pinned generated page keeps its requested size, where the COM build let it snap to the printer paper
                # or grow to the content; a page no op sized is Visio's to size when it opens the file (both after a Visio open)
                out.append(Diff(pi, "", c, a, b, category="page"))
        rl = {k: v for k, v in rp["sheet"].items() if k.startswith("Layer")}
        gl = {k: v for k, v in gp["sheet"].items() if k.startswith("Layer")}
        for k in sorted(set(rl) | set(gl)):
            if not _eqv(rl.get(k), gl.get(k)):
                ix = k.split("/")[1]
                names = {(x.get(f"Layer/{ix}/Name") or ("V", ""))[1] for x in (rl, gl)}
                # rows with an empty name are Visio's own (its auto Connector layer, emptied and deleted by the COM path)
                out.append(Diff(pi, "", k, rl.get(k), gl.get(k), master="unnamed" if names == {""} else None))
        gshapes = {m.get(k, k): v for k, v in gp["shapes"].items()}
        for sid in sorted(set(rp["shapes"]) | set(gshapes), key=lambda x: int(x)):
            r, g = rp["shapes"].get(sid), gshapes.get(sid)
            if r is None or g is None:
                out.append(Diff(pi, sid, "shape", (r or {}).get("master") or (r or {}).get("name"),
                                (g or {}).get("master") or (g or {}).get("name"), master=(r or g).get("master")))
                continue
            for f in ("master", "type", "name", "text"):
                if r[f] != g[f]:
                    out.append(Diff(pi, sid, ":" + f, r[f], g[f], master=r["master"]))
            gp_parent = m.get(g["parent"], g["parent"]) if g["parent"] else None
            if r["parent"] != gp_parent:
                out.append(Diff(pi, sid, ":parent", r["parent"], gp_parent, master=r["master"]))
            gc = {k: (v if v[0] == "V" else ("F", remap_formula(v[1], m))) for k, v in g["cells"].items()}
            for k in sorted(set(r["cells"]) | set(gc)):
                a, b = r["cells"].get(k), gc.get(k)
                if not _eqv(a, b):
                    out.append(Diff(pi, sid, k.replace("//", "/"), a, b, master=r["master"]))
        rc = sorted(rp["connects"])
        gc2 = sorted(tuple(m.get(x, x) if i in (0, 3) else x for i, x in enumerate(c)) for c in gp["connects"])
        if rc != gc2:
            out.append(Diff(pi, "", "connects", sorted(set(rc) - set(gc2)), sorted(set(gc2) - set(rc))))
    return [Diff(d.page, d.shape, d.cell, d.ref, d.gen,
                 classify(d, (ref[d.page - 1]["shapes"].get(d.shape) if 0 < d.page <= len(ref) else None), stale), d.master)
            for d in out]


def diff_files(ref_path, gen_path, idmap=None, slots=None) -> list:
    return diff_models(Package(ref_path).model(), Package(gen_path).model(), idmap, slots)


def summary(diffs: list) -> dict:
    by: dict = {}
    for d in diffs:
        cell = re.sub(r"\d+", "#", d.cell)
        k = (d.category, d.master or "", cell)
        by[k] = by.get(k, 0) + 1
    return by


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    slots = None
    if "--slots" in a:
        i = a.index("--slots")
        slots = json.load(open(a[i + 1], encoding="utf-8"))
        del a[i:i + 2]
    show_all = "--all" in a
    a = [x for x in a if x != "--all"]
    diffs = diff_files(a[0], a[1], slots=slots)
    for (cat, master, cell), n in sorted(summary(diffs).items()):
        print(f"{cat:12s} {n:6d}  {master:20s} {cell}")
    for d in diffs:
        if show_all or d.category == "unexplained":
            print(f"  p{d.page} #{d.shape} {d.cell}: ref={str(d.ref)[:120]} gen={str(d.gen)[:120]}")
    return 1 if any(d.category == "unexplained" for d in diffs) else 0


if __name__ == "__main__":
    sys.exit(main())
