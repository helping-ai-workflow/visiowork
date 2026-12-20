"""Block-diagram lint rules B001-B016: read the .vsdx model only (Bk* Shape Data + geometry), never the draft yaml.

A page is a block page when any shape carries Bk* data. Rules self-select: a page without Bk data is never reported, and the
schematic / waveform rules still run on block pages (their shapes are Text-master instances, so a block page is not "free").
The figure is illustrative: nothing here demands completeness against an RTL or a document.
Scope-aware like the S-rules: each Scope on a page is linted on its own; `audit --scope NAME` lints only that one.
"""
from __future__ import annotations

import re

from .runner import LintCtx
from .common import _v
from .schem_rules import _g, _split, ORTHO_TOL
from visiowork.block.spec import MAX_CONTAINER_LEVELS
from visiowork.model import Document

PALETTE = {"datapath": "#f39e87", "control": "#ece6db", "safety": "#e1eee8", "neighbour": "#f9cec3",
           "service": "#c8b593", "frame": "#dacdb7"}
ROLES = tuple(PALETTE)
KINDS = ("block", "outside", "frame", "container", "band", "lane", "legend", "note", "port", "boundary")
ROLED = ("block", "outside", "frame", "container")          # kinds that must declare a role
STRUCT = ("block", "outside", "frame", "container", "band", "port", "boundary")  # kinds whose BkId must be unique
LAYERS = ("data", "control", "review")
MAX_LINES, MAX_NOTE, MAX_LABEL = 3, 24, 20
MAX_BLOCKS, MAX_EDGES = 12, 25
MAX_CHILD_CONTAINER_DEPTH = MAX_CONTAINER_LEVELS - 1     # containers enclosing a container (a block may sit one level deeper)
SERVICE_ROLE = "service"
INSIDE_TOL = 0.02


def _is_bk(s) -> bool:
    return any(k.lower().startswith("bk") for k in s.data)


def _kind(s) -> str:
    return _g(s, "BkKind")


def _is_edge(s) -> bool:
    return s.one_d and bool(_g(s, "BkEdge"))


def _is_block_page(p) -> bool:
    return any(_is_bk(s) for s in p.shapes.values())


def _pages(doc, ctx: LintCtx):
    """Block pages, split per Scope (only ctx.scope when given). Plain shapes (no Scope) are left on the page: B001 sees the whole page."""
    only = getattr(ctx, "scope", None) or None
    for p in doc.pages:
        if not _is_block_page(p):
            continue
        for sp in _split(p, only):
            if _is_block_page(sp):
                yield p, sp


def _rgb(txt):
    """'RGB(243, 158, 135)' / 'RGB(243,158,135)' / '#f39e87' -> (r, g, b); None when not a plain colour."""
    t = (txt or "").strip()
    m = re.fullmatch(r"RGB\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", t, re.I)
    if m:
        return tuple(int(x) for x in m.groups())
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", t)
    if m:
        h = m.group(1)
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return None


def _ends(p) -> dict:
    out: dict = {}
    for c in p.connects:
        out.setdefault(c.connector_id, {})[c.end] = c
    return out


def _area(p):
    """bbox of everything that carries Bk data (the drawn diagram), or None."""
    bs = [s.bbox() for s in p.shapes.values() if _is_bk(s) and not s.one_d]
    if not bs:
        return None
    return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)


# ---------------- B001 / B015 ----------------
def _text_only(s) -> bool:
    """No fill and no outline (read back as FillPattern 0 and LinePattern 0): a user annotation / callout text, not a block."""
    return str(s.style.get("FillPattern", "")).strip() == "0" and str(s.style.get("LinePattern", "")).strip() == "0"


def _plain_in_area(doc, ctx):
    """(page, shape id, shape) of every shape without Bk* data that lies inside the drawn diagram's area (bbox of the Bk shapes)."""
    only = getattr(ctx, "scope", None) or None
    for p in doc.pages:
        if not _is_block_page(p):
            continue
        scoped = [s for s in p.shapes.values() if _is_bk(s) and not s.one_d and (only is None or _g(s, "Scope") == only)]
        if not scoped:
            continue
        bs = [s.bbox() for s in scoped]
        area = (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))
        for sid, s in sorted(p.shapes.items()):
            if s.one_d or _is_bk(s):
                continue
            x0, y0, x1, y1 = s.bbox()
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            if area[0] <= cx <= area[2] and area[1] <= cy <= area[3] and (only is None or not _g(s, "Scope") or _g(s, "Scope") == only):
                yield p, sid, s


def b001(doc, ctx: LintCtx):
    """Every block-like shape declares a known BkKind and (block / outside / frame / container) a known BkRole. A shape without
    Bk data inside the diagram that looks like a block (2-D with a fill or an outline) is reported, never skipped; text-only
    shapes are annotations (B015, info)."""
    out = []
    only = getattr(ctx, "scope", None) or None
    for p, sid, s in _plain_in_area(doc, ctx):
        if not _text_only(s):
            out.append(_v(f"unlabelled block: shape {sid} has no Bk* Shape Data (BkKind / BkRole): give it a role with "
                          f"`visiowork block adopt --shape {sid} --role <role>` or remove it", [sid], p.index))
    for p in doc.pages:
        if not _is_block_page(p):
            continue
        for sid, s in sorted(p.shapes.items()):
            if s.one_d or not _is_bk(s) or (only is not None and _g(s, "Scope") != only):
                continue
            k = _kind(s)
            if k not in KINDS:
                out.append(_v(f"shape {sid}: unknown BkKind {k!r} (one of {', '.join(KINDS)})", [sid], p.index))
            elif k in ROLED and _g(s, "BkRole") not in ROLES:
                out.append(_v(f"{k} shape {sid} ({_g(s, 'BkId') or s.text.splitlines()[0:1]}): missing / unknown BkRole {_g(s, 'BkRole')!r} "
                              f"(one of {', '.join(ROLES)})", [sid], p.index))
    return out


def b015(doc, ctx: LintCtx):
    """Info: a text-only shape without BkKind inside the diagram (a user annotation / callout) is fine."""
    return [_v(f"annotation without BkKind (ok): shape {sid} {s.text.strip()[:30]!r}", [sid], p.index)
            for p, sid, s in _plain_in_area(doc, ctx) if _text_only(s)]


# ---------------- B002 ----------------
def b002(doc, ctx: LintCtx):
    out = []
    for _, p in _pages(doc, ctx):
        for sid, s in sorted(p.shapes.items()):
            if s.one_d or _kind(s) not in ("block", "outside"):
                continue
            lines = [ln for ln in s.text.splitlines() if ln.strip()]
            if len(lines) > MAX_LINES:
                out.append(_v(f"block {sid} ({_g(s, 'BkId')}): label has {len(lines)} lines (at most {MAX_LINES}: id / name / note)", [sid], p.index))
            elif len(lines) == MAX_LINES and len(lines[-1]) > MAX_NOTE and (_g(s, "BkNote") or "BkNote" not in s.data):
                # the last line is a note only when the block has one (BkNote); without BkNote data (hand-drawn) it is assumed to be
                out.append(_v(f"block {sid} ({_g(s, 'BkId')}): note is {len(lines[-1])} chars (at most {MAX_NOTE})", [sid], p.index))
    return out


# ---------------- B003 ----------------
def _label(s) -> str:
    return (s.text or "").strip() or _g(s, "BkLabel")


def b003(doc, ctx: LintCtx):
    out = []
    for _, p in _pages(doc, ctx):
        for sid, s in sorted(p.shapes.items()):
            if not _is_edge(s) or _g(s, "BkPort"):         # a port's wire: its name is the port's (written beside the symbol)
                continue
            lab = _label(s)
            if not lab:
                out.append(_v(f"edge {sid}: no signal / bus name label", [sid], p.index))
            elif len(lab) > MAX_LABEL:
                out.append(_v(f"edge {sid}: label {lab!r} is {len(lab)} chars (at most {MAX_LABEL})", [sid], p.index))
    return out


# ---------------- B004 / B005 / B014 ----------------
def b004(doc, ctx: LintCtx):
    out = []
    for _, p in _pages(doc, ctx):
        for sid, s in sorted(p.shapes.items()):
            if not _is_edge(s):
                continue
            if s.verts:
                bad = [(a, b) for a, b in zip(s.verts, s.verts[1:]) if abs(a[0] - b[0]) > ORTHO_TOL and abs(a[1] - b[1]) > ORTHO_TOL]
                if bad:
                    out.append(_v(f"edge {sid} ({_label(s)}) has a diagonal segment {bad[0][0]} -> {bad[0][1]}: routes are horizontal / vertical only",
                                  [sid], p.index))
                    continue
            if s.dynamic is False:
                out.append(_v(f"edge {sid} ({_label(s)}) is not a dynamic connector: it will not re-route when a block moves", [sid], p.index))
    return out


def _hits(a, b, r, tol=INSIDE_TOL) -> bool:
    """Does segment a-b enter the interior of rect r = (x0, y0, x1, y1), shrunk by tol? (Liang-Barsky clip)"""
    x0, y0, x1, y1 = r[0] + tol, r[1] + tol, r[2] - tol, r[3] - tol
    if x0 >= x1 or y0 >= y1:
        return False
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
        if abs(pp) < 1e-12:
            if qq < 0:
                return False
            continue
        t = qq / pp
        if pp < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 >= t1:
            return False
    return t1 - t0 > 1e-9


def b005(doc, ctx: LintCtx):
    out = []
    for _, p in _pages(doc, ctx):
        ends = _ends(p)
        blocks = {sid: s.bbox() for sid, s in p.shapes.items() if not s.one_d and _kind(s) in ("block", "outside", "port")}
        for sid, s in sorted(p.shapes.items()):
            if not _is_edge(s) or not s.verts or len(s.verts) < 2:
                continue
            own = {c.to_id for c in ends.get(sid, {}).values()}
            for bid, rect in sorted(blocks.items()):
                if bid in own:
                    continue
                if any(_hits(a, b, rect) for a, b in zip(s.verts, s.verts[1:])):
                    what = "port" if _kind(p.shapes[bid]) == "port" else "block"
                    out.append(_v(f"edge {sid} ({_label(s)}) passes through {what} {bid} ({_g(p.shapes[bid], 'BkId')})", [sid, bid], p.index))
                    break
    return out


def b014(doc, ctx: LintCtx):
    """Route data missing (hand-built model, older reader): B004 / B005 could not check these edges. Info only, like S014."""
    out = []
    for _, p in _pages(doc, ctx):
        miss = [sid for sid, s in sorted(p.shapes.items()) if _is_edge(s) and (not s.verts or len(s.verts) < 2)]
        if miss:
            out.append(_v(f"{len(miss)} edge(s) have no route data: the orthogonal / through-block rules (B004, B005) could not check them", miss, p.index))
    return out


# ---------------- B006 ----------------
def _used(p) -> set:
    keys = set()
    for s in p.shapes.values():
        if s.one_d:
            if _is_edge(s):
                flow = _g(s, "BkFlow") or "data"
                keys.add(f"line.{flow}" + (".bus" if _g(s, "BkBus") == "1" else ""))
            continue
        k = _kind(s)
        if k in ROLED and _g(s, "BkRole") in ROLES:
            if _g(s, "BkClass"):                       # a style class: the legend lists the class, not the role
                keys.add("class." + _g(s, "BkClass"))
            elif k in ("frame", "container"):
                if not _g(s, "BkFill"):                # a fill by nesting depth (style.container_fills) has no legend row
                    keys.add("frame")
            else:
                keys.add(_g(s, "BkRole"))
        if k == "block":
            if _g(s, "BkShared") == "1":
                keys.add("shared")
            if _g(s, "BkGated"):
                keys.add("gated")
    return keys


def _listed(p) -> set:
    keys = set()
    for s in p.shapes.values():
        if s.one_d or _kind(s) != "legend":
            continue
        i = _g(s, "BkId")
        if i == "legend" or not i.startswith("legend."):
            continue
        keys.add(re.sub(r"\.(swatch|sample)$", "", i[len("legend."):]))
    return keys


def b006(doc, ctx: LintCtx):
    out = []
    for _, p in _pages(doc, ctx):
        used = _used(p)
        if not any(_kind(s) in ROLED for s in p.shapes.values()):
            continue
        if not any(_kind(s) == "legend" and _g(s, "BkId") == "legend" for s in p.shapes.values()):
            out.append(_v("no legend on the page (bottom right: the roles and line styles used)", [], p.index))
            continue
        listed = _listed(p)
        missing, extra = sorted(used - listed), sorted(listed - used)
        if missing:
            out.append(_v(f"legend does not list what the page uses: {', '.join(missing)}", [], p.index))
        if extra:
            out.append(_v(f"legend lists what the page does not use: {', '.join(extra)}", [], p.index))
    return out


# ---------------- B007 ----------------
def b007(doc, ctx: LintCtx):
    out = []
    for _, p in _pages(doc, ctx):
        seen: dict = {}
        for sid, s in sorted(p.shapes.items()):
            if not s.one_d and _kind(s) in STRUCT and _g(s, "BkId"):
                seen.setdefault(_g(s, "BkId"), []).append(sid)
        for i, ids in sorted(seen.items()):
            if len(ids) > 1:
                out.append(_v(f"BkId {i!r} is used by {len(ids)} shapes {ids}: ids are unique per page", ids, p.index))
    return out


# ---------------- B008 ----------------
def b008(doc, ctx: LintCtx):
    out = []
    for _, p in _pages(doc, ctx):
        if not any(_g(s, "BkDiagram") == "small" for s in p.shapes.values()):
            continue
        blocks = [sid for sid, s in p.shapes.items() if not s.one_d and _kind(s) == "block"]
        edges = [sid for sid, s in p.shapes.items() if _is_edge(s)]
        if len(blocks) > MAX_BLOCKS:
            out.append(_v(f"small diagram has {len(blocks)} sub-blocks (at most {MAX_BLOCKS}): split one into its own page", sorted(blocks), p.index))
        if len(edges) > MAX_EDGES:
            out.append(_v(f"small diagram has {len(edges)} edges (at most {MAX_EDGES}): split one sub-block into its own page", sorted(edges), p.index))
    return out


# ---------------- B009 ----------------
def _inside(a, b) -> bool:
    """box a lies inside box b (b strictly larger)."""
    return (a[0] >= b[0] - INSIDE_TOL and a[1] >= b[1] - INSIDE_TOL and a[2] <= b[2] + INSIDE_TOL and a[3] <= b[3] + INSIDE_TOL
            and (b[2] - b[0]) * (b[3] - b[1]) > (a[2] - a[0]) * (a[3] - a[1]) + 1e-6)


def b009(doc, ctx: LintCtx):
    out = []
    for _, p in _pages(doc, ctx):
        if not any(_g(s, "BkDiagram") == "large" for s in p.shapes.values()):
            continue
        conts = {sid: s.bbox() for sid, s in p.shapes.items() if not s.one_d and _kind(s) == "container"}
        for sid, s in sorted(p.shapes.items()):
            if s.one_d or _kind(s) not in ("container", "block"):
                continue
            depth = sum(1 for cid, cb in conts.items() if cid != sid and _inside(s.bbox(), cb))
            limit = MAX_CHILD_CONTAINER_DEPTH if _kind(s) == "container" else MAX_CHILD_CONTAINER_DEPTH + 1
            if depth > limit:
                out.append(_v(f"{_kind(s)} {sid} ({_g(s, 'BkId')}) is nested {depth} containers deep: at most "
                              f"{MAX_CONTAINER_LEVELS} container levels (link deeper levels to their own page)", [sid], p.index))
    return out


# ---------------- B010 ----------------
def b010(doc, ctx: LintCtx):
    names = set(getattr(ctx, "page_names", None) or ()) or {pg.name for pg in doc.pages}
    out = []
    for _, p in _pages(doc, ctx):
        for sid, s in sorted(p.shapes.items()):
            for tgt in {t for t in (_g(s, "BkLink"), s.link or "") if t}:
                if tgt not in names:
                    out.append(_v(f"block {sid} ({_g(s, 'BkId')}) links to page {tgt!r}, which does not exist in the document", [sid], p.index))
            want = _g(s, "BkLink")
            if want and want in names and (s.link or "") != want and not s.one_d:
                out.append(_v(f"block {sid} ({_g(s, 'BkId')}) has BkLink {want!r} but no hyperlink to it (the page did not exist when the link was set): "
                              f"run `block set --id {_g(s, 'BkId')} --link {want}`", [sid], p.index))
    return out


# ---------------- B011 ----------------
def b011(doc, ctx: LintCtx):
    out = []
    for _, p in _pages(doc, ctx):
        for sid, s in sorted(p.shapes.items()):
            if s.one_d or _kind(s) not in ROLED or _g(s, "BkRole") not in PALETTE:
                continue
            got = _rgb(s.style.get("FillForegnd"))
            if got is None:
                continue
            own = _g(s, "BkFill")                      # the fill the page's style gave it (a class, a nesting depth)
            want = _rgb(own or PALETTE[_g(s, "BkRole")])
            if got != want:
                what = "its style colour " + own if own else f"the {_g(s, 'BkRole')} role colour {PALETTE[_g(s, 'BkRole')]}"
                out.append(_v(f"{_kind(s)} {sid} ({_g(s, 'BkId')}): fill {s.style.get('FillForegnd')} is not {what}", [sid], p.index))
    return out


# ---------------- B012 ----------------
def b012(doc, ctx: LintCtx):
    """Every edge is on exactly one of the data / control / review layers. A connector glued to block shapes but without BkEdge
    data is an edge nobody described: reported too."""
    out = []
    only = getattr(ctx, "scope", None) or None
    for p in doc.pages:
        if not _is_block_page(p):
            continue
        ends = _ends(p)
        for sid, s in sorted(p.shapes.items()):
            if not s.one_d:
                continue
            glued = [p.shapes[c.to_id] for c in ends.get(sid, {}).values() if c.to_id in p.shapes]
            bk = [g for g in glued if _is_bk(g) and not g.one_d]
            if only is not None and not any(_g(g, "Scope") == only for g in bk):
                continue
            if not _is_edge(s):
                if bk:
                    out.append(_v(f"connector {sid} joins block shapes but has no BkEdge data (BkLabel / BkFlow / layer): not a drawn edge the rules can check",
                                  [sid], p.index))
                continue
            n = [l for l in s.layers if l in LAYERS]
            if len(set(n)) != 1:
                out.append(_v(f"edge {sid} ({_label(s)}) is on {len(set(n))} of the data / control / review layers: exactly one", [sid], p.index))
    return out


# ---------------- B013 ----------------
def b013(doc, ctx: LintCtx):
    out = []
    for _, p in _pages(doc, ctx):
        ends = _ends(p)
        for sid, s in sorted(p.shapes.items()):
            if not _is_edge(s):
                continue
            e = ends.get(sid, {})
            ts = [p.shapes.get(c.to_id) for c in e.values()]
            if len(ts) != 2 or None in ts:
                continue
            svc = [t for t in ts if _kind(t) == "outside" and _g(t, "BkRole") == SERVICE_ROLE]
            blk = [t for t in ts if _kind(t) == "block"]
            if svc and blk:
                out.append(_v(f"service edge {sid} ({_label(s)}) from {_g(svc[0], 'BkId')} ends on sub-block {_g(blk[0], 'BkId')}: "
                              f"one edge to the frame instead", [sid, blk[0].id], p.index))
    return out


# ---------------- B016 ----------------
OVERLAP_TOL = 0.03
ALONG_TOL, ALONG_RUN = 0.08, 0.1     # an edge this near a boundary line, for longer than this, runs along it


def _overlap(a, b) -> bool:
    return a[0] < b[2] - OVERLAP_TOL and b[0] < a[2] - OVERLAP_TOL and a[1] < b[3] - OVERLAP_TOL and b[1] < a[3] - OVERLAP_TOL


def _contains(o, i) -> bool:
    return i[0] >= o[0] - INSIDE_TOL and i[1] >= o[1] - INSIDE_TOL and i[2] <= o[2] + INSIDE_TOL and i[3] <= o[3] + INSIDE_TOL


PORT_MASTER = {"PortIn": "in", "PortOut": "out", "PortInOut": "inout"}
PORT_END_TOL = 0.05


def _port_rules(p, holders: list) -> list:
    """A port (BkKind port) has exactly one wire (a BkEdge connector with BkPort = its id) and that wire ends on the symbol; its
    BkDir is its master's; `at` a frame / container (BkAt) it stands outside that box, on its declared side (BkSide). A boundary
    has both of its names (the texts <id>.left / <id>.right)."""
    out = []
    ends = _ends(p)
    box = {bid: (sid, r) for sid, _, bid, r in holders}
    for sid, s in sorted(p.shapes.items()):
        if s.one_d:
            continue
        bid = _g(s, "BkId")
        if _kind(s) == "boundary":
            for side in ("left", "right"):
                if not any(not t.one_d and (_g(t, "BkId") == f"{bid}.{side}" or _g(t, "BkId").startswith(f"{bid}.{side}.")) and (t.text or "").strip()
                           for t in p.shapes.values()):
                    out.append(_v(f"boundary {bid!r} (shape {sid}) has no {side} name: a boundary shows the two names it separates", [sid], p.index))
            continue
        if _kind(s) != "port":
            continue
        m = (s.master or "").split(".")[0]
        if m in PORT_MASTER and _g(s, "BkDir") != PORT_MASTER[m]:
            out.append(_v(f"port {bid!r} (shape {sid}): BkDir {_g(s, 'BkDir')!r} is not its master's ({m} = {PORT_MASTER[m]})", [sid], p.index))
        wires = [e for e in p.shapes.values() if _is_edge(e) and _g(e, "BkPort") == bid]
        if len(wires) != 1:
            out.append(_v(f"port {bid!r} (shape {sid}) has {'no wire' if not wires else f'{len(wires)} wires'}: a port has exactly one wire, "
                          "from its symbol to its box", [sid] + [e.id for e in wires], p.index))
        x0, y0, x1, y1 = s.bbox()
        for e in wires:
            glued = [c.end for c in ends.get(e.id, {}).values() if c.to_id == sid]
            pt = None if not e.verts else (e.verts[0] if "begin" in glued else e.verts[-1] if "end" in glued else None)
            if not glued:
                out.append(_v(f"port {bid!r} (shape {sid}): its wire {e.id} is not glued to the symbol", [sid, e.id], p.index))
            elif pt is not None and not (x0 - PORT_END_TOL <= pt[0] <= x1 + PORT_END_TOL and y0 - PORT_END_TOL <= pt[1] <= y1 + PORT_END_TOL):
                out.append(_v(f"port {bid!r} (shape {sid}): its wire {e.id} does not end on the symbol (the wire ends at "
                              f"({pt[0]:.2f}, {pt[1]:.2f})): move the symbol back onto the end of its stub", [sid, e.id], p.index))
        at, side = _g(s, "BkAt"), _g(s, "BkSide")
        if at in box:
            hid, r = box[at]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            on = {"left": x1 <= r[0] + OVERLAP_TOL and r[1] <= cy <= r[3], "right": x0 >= r[2] - OVERLAP_TOL and r[1] <= cy <= r[3],
                  "top": y0 >= r[3] - OVERLAP_TOL and r[0] <= cx <= r[2], "bottom": y1 <= r[1] + OVERLAP_TOL and r[0] <= cx <= r[2]}
            if side in on and not on[side]:
                out.append(_v(f"port {bid!r} (shape {sid}) is a port of {at!r}: it stands outside that box, on its {side} side "
                              "(the signal crosses that edge)", [sid, hid], p.index))
            elif side not in on and _overlap((x0, y0, x1, y1), r):
                out.append(_v(f"port {bid!r} (shape {sid}) is a port of {at!r}: it stands outside that box", [sid, hid], p.index))
    return out


def b016(doc, ctx: LintCtx):
    """No two of block / outside box / port symbol / legend / title overlap; frame / containers overlap none of outside / legend /
    title and no other container unless nested; every block lies inside its (innermost) frame / container. A boundary line
    (BkKind boundary) separates: no block, outside box or port symbol lies across it, and no edge runs along it (an edge crosses
    it at right angles). Ports and boundaries: `_port_rules`."""
    out = []
    for _, p in _pages(doc, ctx):
        flat, holders, bands = [], [], []
        for sid, s in sorted(p.shapes.items()):
            if s.one_d:
                continue
            k, bid = _kind(s), _g(s, "BkId")
            if k in ("block", "outside", "port") or (k == "legend" and bid == "legend") or (k == "note" and bid == "title"):
                flat.append((sid, k if k != "note" else "title", bid, s.bbox()))
            elif k in ("frame", "container"):
                holders.append((sid, k, bid, s.bbox()))
            elif k == "band":
                bands.append((sid, bid, s.bbox()))
        for sid, s in sorted(p.shapes.items()):
            if s.one_d or _kind(s) != "boundary":
                continue
            x0, y0, x1, y1 = s.bbox()
            lx = (x0 + x1) / 2
            for a in flat:
                r = a[3]
                if a[1] in ("block", "outside", "port") and r[0] < lx - OVERLAP_TOL and r[2] > lx + OVERLAP_TOL and r[1] < y1 and r[3] > y0:
                    out.append(_v(f"{a[1]} {a[2]!r} (shape {a[0]}) lies across boundary {_g(s, 'BkId')!r} (shape {sid}): a boundary "
                                  f"separates two regions, move the {a[1]} to one side", [a[0], sid], p.index))
            for eid, e in sorted(p.shapes.items()):
                if not _is_edge(e) or not e.verts:
                    continue
                for a, b in zip(e.verts, e.verts[1:]):
                    if abs(a[0] - b[0]) < 1e-6 and abs(a[0] - lx) < ALONG_TOL and min(max(a[1], b[1]), y1) - max(min(a[1], b[1]), y0) > ALONG_RUN:
                        out.append(_v(f"edge {eid} ({_label(e)}) runs along boundary {_g(s, 'BkId')!r} (shape {sid}): cross it at a right angle",
                                      [eid, sid], p.index))
                        break
        out += _port_rules(p, holders)
        for i, a in enumerate(flat):
            for b in flat[i + 1:]:
                if _overlap(a[3], b[3]):
                    out.append(_v(f"{a[1]} {a[2]!r} (shape {a[0]}) overlaps {b[1]} {b[2]!r} (shape {b[0]})", [a[0], b[0]], p.index))
            for h in holders:
                if a[1] not in ("block", "port") and _overlap(a[3], h[3]):
                    out.append(_v(f"{a[1]} {a[2]!r} (shape {a[0]}) overlaps {h[1]} {h[2]!r} (shape {h[0]})", [a[0], h[0]], p.index))
        for i, a in enumerate(holders):
            for b in holders[i + 1:]:
                if _overlap(a[3], b[3]) and not (_contains(a[3], b[3]) or _contains(b[3], a[3])):
                    out.append(_v(f"{a[1]} {a[2]!r} (shape {a[0]}) overlaps {b[1]} {b[2]!r} (shape {b[0]})", [a[0], b[0]], p.index))
        if bands:       # a depth-0 container of a banded large page lies fully inside one band (R15)
            for sid, k, bid, r in holders:
                if k != "container" or any(h[0] != sid and _contains(h[3], r) and h[3] != r for h in holders):
                    continue
                if not any(_contains(b[2], r) for b in bands):
                    out.append(_v(f"container {bid!r} (shape {sid}) is not fully inside one band", [sid], p.index))
        if holders:
            for sid, k, bid, r in flat:
                if k != "block":
                    continue
                cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
                hit = [h for h in holders if h[3][0] <= cx <= h[3][2] and h[3][1] <= cy <= h[3][3]]
                if not hit:
                    out.append(_v(f"block {bid!r} (shape {sid}) is not inside any frame / container", [sid], p.index))
                    continue
                h = min(hit, key=lambda h: (h[3][2] - h[3][0]) * (h[3][3] - h[3][1]))
                if not _contains(h[3], r):
                    out.append(_v(f"block {bid!r} (shape {sid}) sticks out of its {h[1]} {h[2]!r} (shape {h[0]})", [sid, h[0]], p.index))
    return out
