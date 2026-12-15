"""PR #10 Finding A: Visio turns explicit fill cells of generated wave pages into V='Themed' on a RecalcDocument open. Cross the
generated package with the COM reference to find which part decides it.

    python3 spikes/vsdx_direct/themed_bisect.py make OUTDIR [fixture]     # writes the variants (no Visio)
    python3 spikes/vsdx_direct/themed_bisect.py count DIR                 # counts V="Themed" cells per .vsdx in DIR

Variants (all carry RecalcDocument unless named otherwise):
  v0_gen             the generated package as the vsdx backend writes it
  v1_keep_masters    v0 without master pruning (the ref keeps WaveDiagram in its document stencil, v0 drops it)
  v2_gen_page_in_ref the ref package with page1.xml replaced by the generated page (master ids mapped by NameU)
  v3_ref_page_in_gen v1 with page1.xml replaced by the ref's page (master ids mapped by NameU)
  v4_themeguard      v0 with every local constant fill cell written as F="THEMEGUARD(<v>)"
  v5_no_recalc       v0 without RecalcDocument (control: 0 Themed in the local phase)
  v6_gen_ref_values  v0 with every cached V (and U) that the ref also stores copied from the ref (same shape ID and cell
                     path): the generated structure with Visio's settled values. Clean here and Themed in v0 → stale
                     cached values decide it.
  v7_ref_gen_values  the ref (with RecalcDocument) with the cached V (and U) of v0 copied in: the reverse check.
Round 2 (v3 clean, v6 Themed: the page structure decides it). Every hN is the ref package (with RecalcDocument) whose
page1 has ONE part taken from v0's page (master ids mapped by NameU); the Themed one holds the cause:
  h0_ref_reserialized  control: the ref page parsed and written back unchanged (our XML writer, no content change)
  h1_gen_diagram       top-level shapes 2..99 from v0 (the ungrouped WaveDiagram: frame, lanes, tails, names, blocks)
  h2_gen_members       top-level shapes 100..145 from v0 (the list members: tail / name / phase / block instances)
  h3_gen_annotations   every other top-level shape from v0 (title text, edge, span, note)
  h4_gen_order         the ref's shapes in v0's top-level order
  h5_gen_connects      v0's Connects
Round 3 (only h1 Themed: the cause is in v0's top-level shapes 2..99). By range, the ref page with these v0 top-level
shapes (nested shapes included):
  r1_frame       3 (WaveFrame)
  r2_lane1       4 6 9 10 11..18 (lane 1 as first built: lane, tail, name, phase, blocks)
  r3_lane2       19 21 24..33 (lane 2 as first built)
  r4_spawned     34..97 (blocks spawned by later edits, both lanes)
  r5_lane99      99 (the third lane)
By kind, the ref page with ONE kind of v0's difference applied to shapes 2..99 (nested included):
  c1_names       v0's NameU / Name / IsCustomName* attributes
  c2_fields      v0's field text (<fld> cached text: empty in v0, 'D0'.. in the ref)
  c3_text        v0's <Text> elements (no <cp>/<pp> runs)
  c4_units       v0's U attributes on cells
  c5_rest        h1 with c1..c4 reverted to the ref: only cell / row order and cached values left from v0
  ref_recalc         the ref with RecalcDocument (control: 0 Themed in the local phase)
Then for each: com.finalize(v, v.replace('.vsdx', '.fin.vsdx')) and `count`."""
from __future__ import annotations

import copy
import pathlib
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from visiowork.vsdx.interp import generate_from_ops_json, generate  # noqa: E402
from visiowork.vsdx.package import _with_recalc  # noqa: E402
from visiowork.vsdx.xml import RID, V  # noqa: E402

FILL = ("FillForegnd", "FillPattern", "FillForegndTrans", "FillBkgnd", "FillBkgndTrans")
MREL = "http://schemas.microsoft.com/visio/2010/relationships/master"


def _parts(path) -> dict:
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def _write(parts: dict, path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", parts["[Content_Types].xml"])
        for n, b in parts.items():
            if n != "[Content_Types].xml":
                z.writestr(n, b)


def _masters(parts: dict) -> dict:
    """NameU -> (ID, part target relative to visio/masters/)."""
    mx = ET.fromstring(parts["visio/masters/masters.xml"])
    rel = {r.get("Id"): r.get("Target") for r in ET.fromstring(parts["visio/masters/_rels/masters.xml.rels"])}
    return {m.get("NameU"): (m.get("ID"), rel[m.find(V + "Rel").get(RID)]) for m in mx.findall(V + "Master")}


def _transplant(page_xml: bytes, src_parts: dict, dst_parts: dict) -> dict:
    """dst package with page1.xml = page_xml (written against src's masters), master ids and page rels mapped by NameU."""
    src = {i: n for n, (i, _) in _masters(src_parts).items()}
    dst = _masters(dst_parts)
    used = []

    def sub(m):
        name = src[m.group(1).decode()]
        if name not in dst:
            raise SystemExit(f"master {name} missing in the target package")
        used.append(name)
        return f'Master="{dst[name][0]}"'.encode()

    page = re.sub(rb"""Master=["'](\d+)["']""", sub, page_xml)        # Visio writes single-quoted attributes
    out = dict(dst_parts)
    out["visio/pages/page1.xml"] = page
    rels = ['<?xml version="1.0" encoding="utf-8"?>',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    for k, name in enumerate(dict.fromkeys(used), 1):
        rels.append(f'<Relationship Id="rId{k}" Type="{MREL}" Target="../masters/{dst[name][1]}"/>')
    rels.append("</Relationships>")
    out["visio/pages/_rels/page1.xml.rels"] = "".join(rels).encode()
    return out


def _themeguard(parts: dict) -> dict:
    root = ET.fromstring(parts["visio/pages/page1.xml"])
    for c in root.iter(V + "Cell"):
        if c.get("N") in FILL and c.get("F") in (None, "No Formula") and c.get("V") is not None:
            c.set("F", f"THEMEGUARD({c.get('V')})")
    ET.register_namespace("", V[1:-1])
    ET.register_namespace("r", "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
    out = dict(parts)
    out["visio/pages/page1.xml"] = b"<?xml version='1.0' encoding='utf-8' ?>\n" + ET.tostring(root, encoding="utf-8")
    return out


def _cell_map(root) -> dict:
    """(shape ID, section N/IX, row N/IX, cell N) -> Cell element, for every cell of every shape on the page."""
    out = {}

    def walk(e, sid, sec, row):
        for c in e:
            t = c.tag[len(V):]
            if t == "Shape":
                walk(c, c.get("ID"), "", "")
            elif t == "Shapes":
                walk(c, sid, sec, row)
            elif t == "Section":
                walk(c, sid, f"{c.get('N')}:{c.get('IX')}", "")
            elif t == "Row":
                walk(c, sid, sec, f"{c.get('N')}:{c.get('IX')}")
            elif t == "Cell" and sid is not None:
                out[(sid, sec, row, c.get("N"))] = c
    walk(root, None, "", "")
    return out


def _with_values(dst_page: bytes, src_page: bytes) -> bytes:
    """dst_page with the cached V / U of every cell src_page also stores (formulas and structure stay dst's)."""
    dst, src = ET.fromstring(dst_page), ET.fromstring(src_page)
    sm = _cell_map(src)
    n = 0
    for k, c in _cell_map(dst).items():
        s = sm.get(k)
        if s is None or s.get("V") is None:
            continue
        if c.get("V") != s.get("V"):
            n += 1
        c.set("V", s.get("V"))
        if s.get("U") is not None:
            c.set("U", s.get("U"))
    print(f"  {n} cached values replaced", file=sys.stderr)
    ET.register_namespace("", V[1:-1])
    ET.register_namespace("r", "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
    return b"<?xml version='1.0' encoding='utf-8' ?>\n" + ET.tostring(dst, encoding="utf-8")


def _ser(root) -> bytes:
    ET.register_namespace("", V[1:-1])
    ET.register_namespace("r", "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
    return b"<?xml version='1.0' encoding='utf-8' ?>\n" + ET.tostring(root, encoding="utf-8")


def _page_rels(page: bytes, parts: dict) -> bytes:
    by_id = {i: t for i, t in _masters(parts).values()}
    used = dict.fromkeys(m.decode() for m in re.findall(rb"""Master=["'](\d+)["']""", page))
    rels = ['<?xml version="1.0" encoding="utf-8"?>',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    for k, i in enumerate(used, 1):
        rels.append(f'<Relationship Id="rId{k}" Type="{MREL}" Target="../masters/{by_id[i]}"/>')
    rels.append("</Relationships>")
    return "".join(rels).encode()


def _hybrid(ref: dict, gen: dict, pick=None, order=False, connects=False) -> dict:
    """ref package; page1 = ref page with the top-level shapes for which pick(ID) holds taken from gen's page (Master
    ids mapped by NameU, nested shapes included), optionally gen's top-level order and gen's Connects."""
    rmap = {n: i for n, (i, _) in _masters(ref).items()}
    gname = {i: n for n, (i, _) in _masters(gen).items()}
    R, G = ET.fromstring(ref["visio/pages/page1.xml"]), ET.fromstring(gen["visio/pages/page1.xml"])
    rs, gs = R.find(V + "Shapes"), G.find(V + "Shapes")
    gtop = {e.get("ID"): e for e in gs}
    if pick is not None:
        for k, e in enumerate(list(rs)):
            sid = e.get("ID")
            if pick(int(sid)) and sid in gtop:
                new = gtop[sid]
                for sh in new.iter(V + "Shape"):
                    if sh.get("Master") is not None:
                        name = gname[sh.get("Master")]
                        if name not in rmap:
                            raise SystemExit(f"master {name} missing in the ref package")
                        sh.set("Master", rmap[name])
                rs.remove(e)
                rs.insert(k, new)
    if order:
        pos = {e.get("ID"): k for k, e in enumerate(gs)}
        kids = sorted(list(rs), key=lambda e: pos.get(e.get("ID"), 10**6))
        for e in list(rs):
            rs.remove(e)
        rs.extend(kids)
    if connects:
        rc, gc = R.find(V + "Connects"), G.find(V + "Connects")
        if rc is not None:
            R.remove(rc)
        if gc is not None:
            R.append(gc)
    out = dict(ref)
    out["visio/pages/page1.xml"] = _ser(R)
    out["visio/pages/_rels/page1.xml.rels"] = _page_rels(out["visio/pages/page1.xml"], ref)
    return out


KINDS = ("names", "fields", "text", "units")


def _elems(shape) -> dict:
    """path -> element for the shape's own sheet (cells, rows, sections, Text), not its sub-shapes."""
    out = {}

    def walk(e, p):
        for c in e:
            t = c.tag[len(V):]
            if t == "Shapes":
                continue
            k = p + "/" + t + "".join(f"[{a}={c.get(a)}]" for a in ("N", "IX", "T") if c.get(a) is not None)
            out[k] = c
            if t != "Text":
                walk(c, k)
    walk(shape, "")
    return out


def _apply_kinds(dst_root, src_root, lo: int, hi: int, kinds) -> None:
    """Copy the given kinds of difference from src's shapes to dst's for the top-level shapes lo..hi (and sub-shapes)."""
    def shapes(root):
        out = {}
        for top in root.find(V + "Shapes"):
            if lo <= int(top.get("ID")) <= hi:
                for sh in top.iter(V + "Shape"):
                    out[sh.get("ID")] = sh
        return out
    src = shapes(src_root)
    for sid, d in shapes(dst_root).items():
        s = src.get(sid)
        if s is None:
            continue
        if "names" in kinds:
            for a in ("NameU", "Name", "IsCustomNameU", "IsCustomName"):
                if s.get(a) is None:
                    d.attrib.pop(a, None)
                else:
                    d.set(a, s.get(a))
        de, se = _elems(d), _elems(s)
        if "text" in kinds:
            dt, st = d.find(V + "Text"), s.find(V + "Text")
            if dt is not None:
                d.remove(dt)
            if st is not None:
                d.append(copy.deepcopy(st))
            de = _elems(d)
        if "fields" in kinds:
            dt, st = d.find(V + "Text"), s.find(V + "Text")
            if dt is not None and st is not None:
                sf = {f.get("IX"): f for f in st.iter(V + "fld")}
                for f in dt.iter(V + "fld"):
                    if f.get("IX") in sf:
                        f.text = sf[f.get("IX")].text
        if "units" in kinds:
            for k, c in de.items():
                if c.tag == V + "Cell" and k in se:
                    u = se[k].get("U")
                    if u is None:
                        c.attrib.pop("U", None)
                    else:
                        c.set("U", u)


def _variant_kinds(ref: dict, gen: dict, kinds, base_gen=False) -> dict:
    """base_gen False: the ref page with v0's kinds applied to shapes 2..99. base_gen True: h1 (v0's shapes 2..99 in
    the ref page) with the ref's kinds put back, i.e. everything from v0 except those kinds."""
    if base_gen:
        out = _hybrid(ref, gen, pick=lambda i: 2 <= i <= 99)
        dst, src = ET.fromstring(out["visio/pages/page1.xml"]), ET.fromstring(ref["visio/pages/page1.xml"])
    else:
        out = dict(ref)
        dst, src = ET.fromstring(ref["visio/pages/page1.xml"]), ET.fromstring(gen["visio/pages/page1.xml"])
    _apply_kinds(dst, src, 2, 99, kinds)
    out["visio/pages/page1.xml"] = _ser(dst)
    return out


def make(outdir: str, fixture: str = "wave_small") -> None:
    out = pathlib.Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    ops = ROOT / "tests" / "fixtures" / "vsdx_ref" / fixture / "ops.json"
    ref = _parts(ROOT / "tests" / "fixtures" / "vsdx_ref" / fixture / "ref.vsdx")
    ref["docProps/custom.xml"] = _with_recalc(ref["docProps/custom.xml"])
    d0 = generate_from_ops_json(str(ops))
    v0 = d0.to_bytes()
    (out / "v0_gen.vsdx").write_bytes(v0)
    d1 = generate_from_ops_json(str(ops))
    d1.prune_masters = False
    (out / "v1_keep_masters.vsdx").write_bytes(d1.to_bytes())
    p0, p1 = _parts(out / "v0_gen.vsdx"), _parts(out / "v1_keep_masters.vsdx")
    _write(_transplant(p0["visio/pages/page1.xml"], p0, ref), out / "v2_gen_page_in_ref.vsdx")
    _write(_transplant(ref["visio/pages/page1.xml"], ref, p1), out / "v3_ref_page_in_gen.vsdx")
    _write(_themeguard(p0), out / "v4_themeguard.vsdx")
    d5 = generate_from_ops_json(str(ops))
    d5.recalc_on_open = False
    (out / "v5_no_recalc.vsdx").write_bytes(d5.to_bytes())
    v6 = dict(p0)
    v6["visio/pages/page1.xml"] = _with_values(p0["visio/pages/page1.xml"], ref["visio/pages/page1.xml"])
    _write(v6, out / "v6_gen_ref_values.vsdx")
    v7 = dict(ref)
    v7["visio/pages/page1.xml"] = _with_values(ref["visio/pages/page1.xml"], p0["visio/pages/page1.xml"])
    _write(v7, out / "v7_ref_gen_values.vsdx")
    _write(_hybrid(ref, p0), out / "h0_ref_reserialized.vsdx")
    _write(_hybrid(ref, p0, pick=lambda i: 2 <= i <= 99), out / "h1_gen_diagram.vsdx")
    _write(_hybrid(ref, p0, pick=lambda i: 100 <= i <= 145), out / "h2_gen_members.vsdx")
    _write(_hybrid(ref, p0, pick=lambda i: not 2 <= i <= 145), out / "h3_gen_annotations.vsdx")
    _write(_hybrid(ref, p0, order=True), out / "h4_gen_order.vsdx")
    _write(_hybrid(ref, p0, connects=True), out / "h5_gen_connects.vsdx")
    for name, ids in (("r1_frame", {3}), ("r2_lane1", {4, 6, 9, 10, *range(11, 19)}),
                      ("r3_lane2", {19, 21, *range(24, 34)}), ("r4_spawned", set(range(34, 98))), ("r5_lane99", {99})):
        _write(_hybrid(ref, p0, pick=lambda i, ids=ids: i in ids), out / f"{name}.vsdx")
    for k, kind in enumerate(KINDS, 1):
        _write(_variant_kinds(ref, p0, (kind,)), out / f"c{k}_{kind}.vsdx")
    _write(_variant_kinds(ref, p0, KINDS, base_gen=True), out / "c5_rest.vsdx")
    _write(ref, out / "ref_recalc.vsdx")
    for p in sorted(out.glob("*.vsdx")):
        print(p)


def count(d: str) -> None:
    for p in sorted(pathlib.Path(d).glob("*.vsdx")):
        with zipfile.ZipFile(p) as z:
            n = sum(z.read(x).count(b'V="Themed"') + z.read(x).count(b"V='Themed'")
                    for x in z.namelist() if x.startswith("visio/pages/page"))
        print(f"{n:6d}  {p.name}")


if __name__ == "__main__":
    {"make": make, "count": count}[sys.argv[1]](*sys.argv[2:])
