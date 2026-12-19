"""`block style`: the look of a reference page, as the `style:` block of a block.yaml.

A team's drawings have their own look (corner rounding, outline, font size, what each fill means). The builder's defaults are the
plugin's house look; this reads the reference page instead, so a new page drawn from a spec matches the drawings beside it. Only
counts and colours are derived; which fill means what is the author's call (the classes come out named by use count, each with
example texts in a comment, to rename)."""
from __future__ import annotations

import collections
import re
import xml.etree.ElementTree as ET
import zipfile

from visiowork.vsdx.xml import V

REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
BIG = 6.0            # square inches: a box larger than this holds other boxes (a container / a strip), a smaller one is a block


def _local(path: str, index: int) -> tuple:
    """Most common local Rounding (inches) and Character Size (points) of the page's 2-D shapes; None when no shape sets one."""
    with zipfile.ZipFile(path) as z:
        pages = ET.fromstring(z.read("visio/pages/pages.xml")).findall(V + "Page")
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("visio/pages/_rels/pages.xml.rels"))}
        root = ET.fromstring(z.read("visio/pages/" + rels[pages[index - 1].find(V + "Rel").get(REL)]))
    rnd, size = collections.Counter(), collections.Counter()
    for s in root.iter(V + "Shape"):
        if any(c.get("N") == "BeginX" for c in s.findall(V + "Cell")):
            continue
        for c in s.findall(V + "Cell"):
            if c.get("N") == "Rounding" and c.get("V"):
                rnd[round(float(c.get("V")), 4)] += 1
        for sec in s.findall(V + "Section"):
            if sec.get("N") == "Character":
                for c in sec.iter(V + "Cell"):
                    if c.get("N") == "Size" and c.get("V"):
                        size[round(float(c.get("V")) * 72, 2)] += 1
    top = lambda c: c.most_common(1)[0][0] if c else None       # noqa: E731
    return top(rnd), top(size)


def headings(path: str, index: int) -> list:
    """Texts that sit INSIDE a group (a Visio container keeps its name in a heading sub-shape): the names of the page's containers,
    which a top-level read of the page does not see. In page order, without repeats."""
    with zipfile.ZipFile(path) as z:
        pages = ET.fromstring(z.read("visio/pages/pages.xml")).findall(V + "Page")
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("visio/pages/_rels/pages.xml.rels"))}
        root = ET.fromstring(z.read("visio/pages/" + rels[pages[index - 1].find(V + "Rel").get(REL)]))
    out: list = []

    def walk(shapes, depth):
        for s in shapes:
            t = s.find(V + "Text")
            text = " ".join("".join(t.itertext()).split()) if t is not None else ""
            if depth and text and text not in out:
                out.append(text)
            sub = s.find(V + "Shapes")
            if sub is not None:
                walk(sub.findall(V + "Shape"), depth + 1)
    box = root.find(V + "Shapes")
    walk(box.findall(V + "Shape") if box is not None else [], 0)
    return out


def _hex(v) -> str | None:
    return v.lower() if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) else None


def extract(path: str, pg) -> dict:
    boxes = [s for s in pg.shapes.values() if not s.one_d and not s.hidden]
    wires = [s for s in pg.shapes.values() if s.one_d]
    if not boxes:
        raise ValueError(f"page {pg.index} has no boxes to read a look from")
    top = lambda it: collections.Counter(x for x in it if x is not None).most_common(1)       # noqa: E731
    out: dict = {}
    rnd, size = _local(path, pg.index)
    if rnd:
        out["rounding"] = rnd
    lc = top(_hex(s.style.get("LineColor")) for s in boxes)
    if lc:
        out["line_color"] = lc[0][0]
    lw = top(s.style.get("LineWeight") for s in boxes)
    if lw:
        out["line_weight"] = round(float(lw[0][0]) * 72, 2)
    if size:
        out["font_size"] = size
    ew = top(s.style.get("LineWeight") for s in wires)
    if ew:
        out["edge_weight"] = round(float(ew[0][0]) * 72, 2)
    ar = top((s.line or {}).get("end_arrow") for s in wires)
    if ar:
        out["arrow"] = int(ar[0][0])
    small, big = collections.Counter(), {}
    examples: dict = {}
    for s in boxes:
        f = _hex(s.style.get("FillForegnd"))
        if f is None or s.style.get("FillPattern") == "0":
            continue
        area = s.size[0] * s.size[1]
        if area > BIG:
            big[f] = max(big.get(f, 0.0), area)
        else:
            small[f] += 1
            t = " ".join(s.text.split())
            if t and len(examples.setdefault(f, [])) < 3 and t not in examples[f]:
                examples[f].append(t[:24])
    if big:              # outermost (largest) first: the fill of each nesting depth
        out["container_fills"] = [f for f, _ in sorted(big.items(), key=lambda kv: -kv[1])]
    names = headings(path, pg.index)
    if names:
        out["_headings"] = names
    if small:
        out["classes"] = {f"c{i + 1}": {"fill": f, "_count": n, "_examples": examples.get(f, [])}
                          for i, (f, n) in enumerate(small.most_common())}
    return out


def to_yaml(st: dict) -> str:
    lines = ["style:"]
    for k in ("rounding", "line_color", "line_weight", "font_size", "edge_weight", "arrow"):
        if k in st:
            v = st[k]
            lines.append(f"  {k}: " + (f'"{v}"' if isinstance(v, str) else f"{v:g}"))
    if st.get("container_fills"):
        lines.append("  container_fills: [" + ", ".join(f'"{f}"' for f in st["container_fills"]) + "]    # outermost first")
    if st.get("classes"):
        lines.append("  classes:                 # rename c1.. to what each fill means on the reference page")
        for name, c in st["classes"].items():
            eg = "; ".join(c["_examples"])
            lines.append(f'    {name}: {{fill: "{c["fill"]}"}}    # {c["_count"]} boxes' + (f": {eg}" if eg else ""))
    if st.get("_headings"):
        lines.append("# container names on the reference page (kept in group headings): " + ", ".join(st["_headings"]))
    return "\n".join(lines) + "\n"
