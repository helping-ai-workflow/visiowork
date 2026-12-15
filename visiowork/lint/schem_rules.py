"""Schematic lint rules S001-S024 (unconnected part pins, net-label tags clear of text, junction dots, junctions / fixed wire segments clear of part bodies, sync cell / qualified CDC crossings, RTL cross-check incl. black-box sub-modules, straight data paths, dynamic
connectors).

A black box (schem spec `submodules:`) is a Text-master box with Shape Data Role = BlackBox, Inst, Module, Parent (and Omit); its ports
carry Box = <its Inst> and BoxParent = <its Parent> (an RTL instance name is unique only within its parent, so a box is identified by
(Parent, Inst); a port without BoxParent is matched by the box container holding it). The box is a container (User.msvStructureType) holding its ports, nested in its parent module container; nothing
else is drawn inside it."""
from __future__ import annotations

import functools
import re

from .common import _is_bend, _is_junction, _is_label, _passes, _v
from .runner import LintCtx
from visiowork.model import Container, Document, Page

_DIR = {"in": "input", "out": "output", "inout": "inout"}
_STAGES = ("stages", "stage", "nstages", "sync_stages", "num_stages", "sync_stage", "f_sync_type")   # sync_stage: sync chain RTL
_RESET = ("reset_value", "reset_val", "rst_val", "rst_value", "resetvalue")


def _g(s, key: str, default: str = "") -> str:
    """Shape Data value by row name, case-insensitive (a Visio row reads back as e.g. lowercase `port`)."""
    k = key.lower()
    for n, v in s.data.items():
        if n.lower() == k:
            return (v or "").strip()
    return default


def _is(s, prefix: str) -> bool:
    return bool(s.master) and s.master.lower().startswith(prefix)


def _is_sync(s) -> bool:
    return _is(s, "sync")


def _is_box(s) -> bool:
    """A black-box sub-module instance (an RTL instance drawn as one box, its contents on another page or not at all)."""
    return _g(s, "Role").lower() == "blackbox"


def _ends(p) -> dict:
    """connector id -> {"begin": Connect, "end": Connect}"""
    out: dict = {}
    for c in p.connects:
        out.setdefault(c.connector_id, {})[c.end] = c
    return out


def _dots(p):
    return [s for s in p.shapes.values() if _is_junction(s)]


def _legs(p, dot) -> list:
    """(connector id, far shape) of every line glued to the dot (far = the shape at its other end, if known)."""
    ends = _ends(p)
    out = []
    for cid, e in ends.items():
        for me, other in (("begin", "end"), ("end", "begin")):
            if me in e and e[me].to_id == dot.id:
                o = e.get(other)
                out.append((cid, p.shapes.get(o.to_id) if o else None))
    return out


def _dir(dot, far):
    """left/right/up/down of the line from the dot towards `far` (dominant axis of the centre offset)."""
    if far is None:
        return None
    dx, dy = far.pin[0] - dot.pin[0], far.pin[1] - dot.pin[1]
    if abs(dx) >= abs(dy):
        return "right" if dx >= 0 else "left"
    return "up" if dy >= 0 else "down"


def _opposite(ds) -> bool:
    return ("left" in ds and "right" in ds) or ("up" in ds and "down" in ds)


def _stage(s) -> int:
    """SyncStage of a flip-flop (0 = not a synchronizer stage)."""
    return _int(_g(s, "SyncStage")) or 0


def _next_stages(p, s) -> list:
    """Shapes fed by `s`.q (through junction dots) that carry SyncStage == s's stage + 1."""
    ends = _ends(p)
    out, seen = [], set()
    todo = [s.id]
    first = True
    while todo:
        cur = todo.pop()
        for e in ends.values():
            b, en = e.get("begin"), e.get("end")
            if b is None or en is None or b.to_id != cur:
                continue
            if first and (b.to_cp or "").lower() != "q":
                continue
            dst = p.shapes.get(en.to_id)
            if dst is None or dst.id in seen:
                continue
            seen.add(dst.id)
            if _passes(dst):
                todo.append(dst.id)
            elif _is_label(dst):                       # a label net: continue at every tag with that name
                todo += [t.id for t in p.shapes.values() if _is_label(t) and _g(t, "Net") == _g(dst, "Net") and t.id not in seen]
                seen.update(todo)
            elif _stage(dst) == _stage(s) + 1 and (en.to_cp or "d").lower() == "d":
                out.append(dst)
        first = False
    return out


def sync_chain(p, head) -> list:
    """[stage 1, stage 2, ...] flip-flops chained Q->D from `head` (SyncStage=1); length 1 = no second stage."""
    chain, seen = [head], {head.id}
    while True:
        nxt = [n for n in _next_stages(p, chain[-1]) if n.id not in seen]
        if not nxt:
            return chain
        chain.append(nxt[0])
        seen.add(nxt[0].id)


def _is_sync_head(p, s) -> bool:
    """A flip-flop that starts a >= 2-stage discrete synchronizer chain."""
    return _stage(s) == 1 and len(sync_chain(p, s)) >= 2


# ---------------- scope (several schematics on one page) ----------------
def scope_of(p, shape) -> str:
    """Scope of a shape: its own Shape Data `Scope`; a connector without it takes the Scope of a shape it is glued to; else ''."""
    sc = _g(shape, "Scope")
    if sc or not shape.one_d:
        return sc
    for c in p.connects:
        if c.connector_id == shape.id and c.to_id in p.shapes:
            sc = _g(p.shapes[c.to_id], "Scope")
            if sc:
                return sc
    return ""


def _scope_page(p, sc: str, scopes: dict):
    """The part of page `p` that belongs to scope `sc`: its shapes, the connects of its connectors, its containers."""
    shapes = {i: s for i, s in p.shapes.items() if scopes[i] == sc}
    return Page(p.index, p.name, p.width, p.height, shapes,
                [c for c in p.connects if c.connector_id in shapes],
                {i: Container(c.id, c.kind, [m for m in c.members if m in shapes], c.direction)
                 for i, c in p.containers.items() if i in shapes})


def _split(p, only):
    """[p] when no shape of the page has a Scope and no scope is asked for (unchanged behaviour); else one sub-page per scope
    (each scope is its own namespace for net / inst names), only `only` when given."""
    scopes = {i: scope_of(p, s) for i, s in p.shapes.items()}
    if only is None and not any(scopes.values()):
        return [p]
    names = sorted(set(scopes.values()))
    if only is not None:
        names = [n for n in names if n == only]
    return [_scope_page(p, n, scopes) for n in names]


def _scoped(fn):
    """Run a schematic rule once per scope of every page (net / inst names never meet across scopes); with ctx.scope only that scope."""
    @functools.wraps(fn)
    def run(doc, ctx: LintCtx):
        only = getattr(ctx, "scope", None) or None
        pages = [sp for p in doc.pages for sp in _split(p, only)]
        return fn(Document(doc.path, pages), ctx)
    return run


@_scoped
def s001(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        for d in _dots(p):
            n = len(_legs(p, d))
            if n < 3:
                out.append(_v(f"dot {d.id} joins only {n} line(s): a dot needs at least 3", [d.id], p.index))
    return out


def _vertical_entry(shape, cp) -> bool:
    """True when the pin `cp` is entered from above/below (ff set / async clr, sync-cell rst): the straight
    driver -> primary line is a horizontal run into a side pin, so it is undefined for these pins."""
    cp = (cp or "").lower()
    if _is_sync(shape):
        return cp == "rst"
    if _is(shape, "dff") or _is(shape, "ff"):
        return cp == "set" or (cp == "clr" and _g(shape, "Reset").upper() != "SYNC")
    return False


@_scoped
def s002(doc, ctx: LintCtx):
    """The dot is on the straight line driver -> Primary: the driver line and the Primary line leave it in
    opposite directions. Skipped when the Primary sink can not be identified, or enters its pin from
    above/below (reset / set pins): no straight horizontal main path exists for those."""
    out = []
    for p in doc.pages:
        for d in _dots(p):
            legs = _legs(p, d)
            ends = _ends(p)
            drv = [(c, f) for c, f in legs if ends[c].get("end") is not None and ends[c]["end"].to_id == d.id]
            sinks = [(c, f) for c, f in legs if ends[c].get("begin") is not None and ends[c]["begin"].to_id == d.id]
            if len(drv) != 1 or len(sinks) < 2:
                continue
            if _g(p.shapes[sinks[0][0]], "Spine"):
                continue                        # a vertical trunk (spine_x): the main line is the spine itself
            prim = _g(p.shapes[sinks[0][0]], "Primary")
            tgt = [(c, f) for c, f in sinks if f is not None and _match_pin(p, f, prim)] if prim else []
            if len(tgt) != 1 or drv[0][1] is None:
                continue
            end = ends[tgt[0][0]].get("end")
            if end is not None and _vertical_entry(tgt[0][1], end.to_cp):
                continue
            if end is not None and end.y is not None and abs(end.y - d.pin[1]) > 0.05:
                continue                        # the main sink is on another row than the trunk: no straight main line exists
            a, b = _dir(d, drv[0][1]), _dir(d, tgt[0][1])
            if not _opposite({a, b}) or a == b:
                out.append(_v(f"dot {d.id}: not on the straight driver -> Primary line ({prim}); "
                              "the main path must stay straight, branches leave it perpendicularly", [d.id], p.index))
    return out


def _match_pin(p, shape, pin: str) -> bool:
    owner, _, port = pin.rpartition(".")
    box = _g(shape, "Box")
    if box:                                     # a black-box port: "<box inst>.<port>" or "<parent>/<box inst>.<port>"
        bpar, _, binst = owner.rpartition("/")
        if not (port and _g(shape, "Port") == port and (box == binst or binst.endswith("." + box))):
            return False
        if not bpar:
            return True
        b = _box_of_port(p, shape)
        return bpar == (_g(b, "Parent") if b is not None else _g(shape, "BoxParent"))
    inst = _g(shape, "Inst")
    if inst and (inst == owner or owner.endswith("." + inst)):
        return True
    if _g(shape, "Port") == port and port:
        for c in p.containers.values():
            if shape.id in c.members and c.id in p.shapes:
                ci = _g(p.shapes[c.id], "Inst")
                if ci == owner or owner.endswith("." + ci):
                    return True
    return False


@_scoped
def s003(doc, ctx: LintCtx):
    """Corner: no two lines at the dot are opposite each other, i.e. the dot is where a line bends."""
    out = []
    for p in doc.pages:
        for d in _dots(p):
            ds = {_dir(d, f) for _, f in _legs(p, d)} - {None}
            if len(ds) >= 2 and not _opposite(ds):
                out.append(_v(f"dot {d.id} sits on a corner (lines leave {sorted(ds)}): put the dot on a straight "
                              "segment", [d.id], p.index))
    return out


@_scoped
def s004(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        for d in _dots(p):
            if len(_legs(p, d)) >= 4:
                out.append(_v(f"dot {d.id} is a four-way crossing: offset it into two T junctions", [d.id], p.index))
    return out


@_scoped
def s005(doc, ctx: LintCtx):
    """A sync cell has ONE async reset pin (`rst`); any other reset/stage connection point means per-stage reset."""
    out = []
    for p in doc.pages:
        for c in p.connects:
            s = p.shapes.get(c.to_id)
            if s is None or not _is_sync(s) or not c.to_cp:
                continue
            cp = c.to_cp.lower()
            if cp in ("d", "clk", "q", "rst"):
                continue
            if re.search(r"rst|reset|clr|set|stage", cp):
                out.append(_v(f"sync cell {s.id}: connection point {c.to_cp!r} resets/accesses a single stage; "
                              "a sync cell has one async reset pin (rst) for all stages", [s.id], p.index))
    return out


def _crossings(p):
    """(connector id, its ends, source shape, sink shape, source Domain, sink Domain) of every connector that ends on a component, its source
    traced back through junction dots and bends to the driving component (connectors whose ends cannot be resolved are left out)."""
    ends = _ends(p)
    drv_of = {}
    for cid, e in ends.items():
        if "begin" in e and "end" in e:
            drv_of.setdefault(e["end"].to_id, e["begin"].to_id)
    label_drv = _label_drivers(p, ends)
    for cid, e in ends.items():
        if "begin" not in e or "end" not in e:
            continue
        dst = p.shapes.get(e["end"].to_id)
        if dst is None or _passes(dst) or _is_label(dst):
            continue
        src = p.shapes.get(e["begin"].to_id)
        seen = set()
        while src is not None and (_passes(src) or _is_label(src)) and src.id not in seen:
            seen.add(src.id)
            if _is_label(src) and src.id not in drv_of:      # a sink's tag: the net continues at the driver's tag
                src = p.shapes.get(label_drv.get(_g(src, "Net")))
            else:
                src = p.shapes.get(drv_of.get(src.id))
        if src is None or _passes(src) or _is_label(src):
            continue
        yield cid, e, src, dst, _g(src, "Domain"), _g(dst, "Domain")


def _label_drivers(p, ends=None) -> dict:
    """{net name: id of its driver's label tag} (the tag a connector ENDS on: the driver's stub runs pin -> tag)."""
    ends = ends if ends is not None else _ends(p)
    out = {}
    for e in ends.values():
        t = p.shapes.get(e["end"].to_id) if "end" in e else None
        if t is not None and _is_label(t):
            out.setdefault(_g(t, "Net"), t.id)
    return out


def _qualified(p, cid) -> bool:
    """The connector belongs to a net marked `qualified: true` (Shape Data Qualified = 1)."""
    c = p.shapes.get(cid)
    return c is not None and _g(c, "Qualified").lower() in ("1", "true", "yes")


@_scoped
def s006(doc, ctx: LintCtx):
    """A connection between two different Domains must end in a sync cell (ports without Domain skipped). A connector of a qualified
    net (Qualified = 1: the source is held stable until a synchronized event loads the destination) is exempt."""
    out = []
    for p in doc.pages:
        for cid, e, src, dst, a, b in _crossings(p):
            # only the data pin `d` of a sync cell / of a stage-1 flip-flop heading a >= 2-stage chain is a valid entry
            entry_ok = (e["end"].to_cp or "").lower() == "d" and (_is_sync(dst) or _is_sync_head(p, dst))
            if a and b and a != b and not entry_ok and not _qualified(p, cid):
                out.append(_v(f"net crosses from domain {a} ({src.id}) to {b} ({dst.id}) without entering a sync cell / SyncStage chain at d",
                              [cid, src.id, dst.id], p.index))
    return out


@_scoped
def s018(doc, ctx: LintCtx):
    """A net marked qualified (Qualified = 1) must cross domains: when none of its connectors joins two different tagged Domains, the
    flag is stale (the crossing was removed, or a side lost its Domain tag) and would hide a future crossing from S006."""
    out = []
    for p in doc.pages:
        qual: dict = {}
        for cid, s in p.shapes.items():
            if s.one_d and _qualified(p, cid):
                qual.setdefault(_g(s, "Net") or f"#{cid}", []).append(cid)
        if not qual:
            continue
        crossing = {cid for cid, _e, _s, _d, a, b in _crossings(p) if a and b and a != b}
        for net, cids in sorted(qual.items()):
            if not crossing.intersection(cids):
                out.append(_v(f"net {net} is marked qualified but does not cross clock domains (no connector joins two different "
                              f"Domain tags): drop `qualified`, or tag both sides with their domain", sorted(cids), p.index))
    return out


# ---------------- RTL cross-check (S007-S009) ----------------
def _owner(p, shape_id, _seen=None):
    """Container (Module) shape holding shape_id, with an Inst. A black box is a container too (it holds its ports): a member of a box
    belongs to the module the box sits in."""
    seen = _seen or set()
    for c in p.containers.values():
        if shape_id in c.members and c.id in p.shapes and _g(p.shapes[c.id], "Inst"):
            if _is_box(p.shapes[c.id]):
                if c.id in seen:
                    continue
                seen.add(c.id)
                return _owner(p, c.id, seen)
            return p.shapes[c.id]
    return None


def _modules(p):
    """(container, module shape) of every module container with an Inst (black boxes are containers but not modules)."""
    for c in p.containers.values():
        mod = p.shapes.get(c.id)
        if mod is not None and _g(mod, "Inst") and not _is_box(mod):
            yield c, mod


def _find(rtl, inst: str, parent: str = None):
    """RtlInfo entry for a diagram `Inst`: <parent>.<inst>, else exact path, else a unique path ending in .<inst>."""
    if not inst:
        return None, None
    mods = rtl.modules
    for k in ([f"{parent}.{inst}"] if parent else []) + [inst]:
        if k in mods:
            return k, mods[k]
    hits = [k for k in mods if k.endswith("." + inst)]
    return (hits[0], mods[hits[0]]) if len(hits) == 1 else (None, None)


def _ports_of(p, cont):
    """The module's own port shapes (a black box's ports sit in the same container but belong to the box)."""
    return [p.shapes[m] for m in cont.members if m in p.shapes and _is(p.shapes[m], "port") and not _g(p.shapes[m], "Box")]


def _boxes(p) -> list:
    return [s for s in p.shapes.values() if _is_box(s) and _g(s, "Inst")]


def _box_parent(rtl, p, box):
    """(path, ModInfo) of the RTL module a black box sits in: its container's Inst, else its Parent data; (None, None) if unmapped."""
    own = _owner(p, box.id)
    for name in ([_g(own, "Inst")] if own is not None else []) + [_g(box, "Parent")]:
        path, info = _find(rtl, name)
        if info is not None:
            return path, info
    return None, None


def _box_of_port(p, ps):
    """The black box a port shape belongs to: Box = its Inst and BoxParent = its Parent; without BoxParent (or when that still leaves
    several boxes) the box container holding the port. None when it cannot be told."""
    inst = _g(ps, "Box")
    if not inst:
        return None
    cands = [b for b in _boxes(p) if _g(b, "Inst") == inst]
    par = _g(ps, "BoxParent")
    if par:
        cands = [b for b in cands if _g(b, "Parent") == par]
    if len(cands) > 1:
        cands = [b for b in cands if b.id in p.containers and ps.id in p.containers[b.id].members]
    return cands[0] if len(cands) == 1 else None


def _box_ports(p, box) -> list:
    out = []
    for s in p.shapes.values():
        if _is(s, "port") and _g(s, "Box") == _g(box, "Inst"):
            b = _box_of_port(p, s)
            if b is not None and b.id == box.id:
                out.append(s)
    return out


def _box_label(p, box) -> str:
    """"<inst>", or "<parent>/<inst>" when another box on the page has the same inst."""
    inst = _g(box, "Inst")
    twins = [b for b in _boxes(p) if _g(b, "Inst") == inst]
    return f"{_g(box, 'Parent')}/{inst}" if len(twins) > 1 else inst


def _check_ports(label: str, owner, drawn: dict, omit: set, rtl_ports: dict, page: int) -> list:
    """Drawn ports + Omit == RTL ports, same directions."""
    out = []
    for n in sorted(set(drawn) | omit):
        if n not in rtl_ports:
            out.append(_v(f"{label}: port {n!r} ({'Omit' if n not in drawn else 'drawn'}) is not an RTL port",
                          [owner.id] + ([drawn[n].id] if n in drawn else []), page))
    for n in sorted(set(rtl_ports) - set(drawn) - omit):
        out.append(_v(f"{label}: RTL port {n!r} is neither drawn nor in Omit", [owner.id], page))
    for n, ps in sorted(drawn.items()):
        want = rtl_ports.get(n)
        if want and _DIR.get(_g(ps, "Dir").lower()) != want:
            out.append(_v(f"{label}: port {n!r} direction {_g(ps, 'Dir')!r} differs from RTL {want}", [ps.id], page))
    return out


def _omit(s) -> set:
    return _omit_list(s, "Omit")


@_scoped
def s007(doc, ctx: LintCtx):
    if ctx.rtl is None:
        return []
    from visiowork.rtl.tree import module_name
    out = []
    for p in doc.pages:
        for c, mod in _modules(p):
            _, info = _find(ctx.rtl, _g(mod, "Inst"))
            if info is None:
                continue
            drawn = {_g(ps, "Port"): ps for ps in _ports_of(p, c)}
            out += _check_ports(f"module {_g(mod, 'Inst')}", mod, drawn, _omit(mod), info.ports, p.index)
        for box in _boxes(p):                    # a black box: its ports against the RTL sub-module the parent instantiates
            ppath, _ = _box_parent(ctx.rtl, p, box)
            if ppath is None:
                continue
            inst, label = _g(box, "Inst"), f"black box {_box_label(p, box)}"
            info = ctx.rtl.modules.get(f"{ppath}.{inst}")
            if info is None:
                out.append(_v(f"{label}: RTL module {ppath} has no sub-module instance {inst!r}", [box.id], p.index))
                continue
            rtl_mod = module_name(info.module)
            if _g(box, "Module") and _g(box, "Module") != rtl_mod:
                out.append(_v(f"{label}: drawn as module {_g(box, 'Module')!r} but the RTL instance is a {rtl_mod!r}", [box.id], p.index))
            drawn = {_g(ps, "Port"): ps for ps in _box_ports(p, box)}
            out += _check_ports(f"{label} ({rtl_mod})", box, drawn, _omit(box), info.ports, p.index)
    return out


def _int(v):
    try:
        return int(str(v).strip(), 0)
    except (TypeError, ValueError):
        return None


def _param(params: dict, names):
    for k, v in params.items():
        if k.lower() in names:
            return _int(v)
    return None


@_scoped
def s008(doc, ctx: LintCtx):
    if ctx.rtl is None:
        return []
    out = []
    for p in doc.pages:
        for s in p.shapes.values():
            if not _is_sync(s):
                continue
            own = _owner(p, s.id)
            parent = None
            if own is not None:
                parent, _ = _find(ctx.rtl, _g(own, "Inst"))
            _, info = _find(ctx.rtl, _g(s, "Inst"), parent)
            if info is None:
                continue
            stages = _int(_g(s, "Stages")) or {"sync2": 2, "sync3": 3}.get(s.master.lower())
            rv = _int(_g(s, "ResetValue") or "0")
            for label, mine, names in (("Stages", stages, _STAGES), ("ResetValue", rv, _RESET)):
                want = _param(info.params, names)
                if want is not None and mine != want:
                    out.append(_v(f"sync cell {_g(s, 'Inst')}: {label}={mine} but RTL parameter is {want}", [s.id], p.index))
    out += _s008_chains(doc, ctx)
    return out


def _s008_chains(doc, ctx: LintCtx):
    """Discrete-FF synchronizer: chain length vs RTL stage count; each stage's async reset kind vs RTL reset value."""
    out = []
    for p in doc.pages:
        for s in p.shapes.values():
            if _stage(s) != 1:
                continue
            chain = sync_chain(p, s)
            own = _owner(p, s.id)
            parent = None
            if own is not None:
                parent, _ = _find(ctx.rtl, _g(own, "Inst"))
            _, info = _find(ctx.rtl, _g(s, "Inst"), parent)
            if info is None and parent is not None and sum(
                    1 for m in own and p.containers[own.id].members or [] if m in p.shapes and _stage(p.shapes[m]) == 1) == 1:
                # RTL has the stages as plain regs: the enclosing module's parameters apply, but only when the module
                # holds exactly one chain (with several, which parameter belongs to which chain is ambiguous -> skip)
                info = ctx.rtl.modules[parent]
            if info is None:
                continue
            want = _param(info.params, _STAGES)
            if want is not None and len(chain) != want:
                out.append(_v(f"sync chain from {_g(s, 'Inst') or s.id}: {len(chain)} stage(s) drawn (SyncStage chain) "
                              f"but RTL parameter is {want}", [f.id for f in chain], p.index))
            rv = _param(info.params, _RESET)
            if rv is not None:     # stages without a drawn async reset (ACLR/ASET) are not compared with the RTL reset value
                for f in chain:
                    kind = _g(f, "Reset").upper()
                    if kind in ("ACLR", "ASET") and (1 if kind == "ASET" else 0) != rv:
                        out.append(_v(f"sync chain stage {_g(f, 'Inst') or f.id}: reset is {kind} "
                                      f"({'SET' if kind == 'ASET' else 'CLR'}) but RTL reset value is {rv}", [f.id], p.index))
    return out


def _box_conn(rtl, p, port_shape):
    """("<inst>.<port>", parent path, net names) the parent module connects to the black-box port `port_shape`; None when the RTL gives
    no connection data for it."""
    inst, name = _g(port_shape, "Box"), _g(port_shape, "Port")
    box = _box_of_port(p, port_shape)
    if box is None:
        return None
    ppath, pinfo = _box_parent(rtl, p, box)
    if pinfo is None or inst not in pinfo.cells or name not in pinfo.cells[inst]:
        return None
    return f"{_box_label(p, box)}.{name}", ppath, pinfo.cells[inst][name]


@_scoped
def s009(doc, ctx: LintCtx):
    """Net names exist in the RTL module the shape belongs to. A wire that ends on a black-box port carries the net the PARENT connects
    to that instance port (never a net inside the sub-module)."""
    if ctx.rtl is None:
        return []
    out = []
    for p in doc.pages:
        ends = _ends(p)
        seen: dict = {}
        for s in p.shapes.values():
            net = _g(s, "Net")
            if not net:
                continue
            base = re.sub(r"\s*\[.*\]$", "", net)
            conns = [x for x in (_box_conn(ctx.rtl, p, p.shapes[e.to_id]) for e in ends.get(s.id, {}).values()
                                 if e.to_id in p.shapes and _g(p.shapes[e.to_id], "Box")) if x is not None]
            if conns:
                for label, ppath, names in conns:
                    if base not in names and net not in names:
                        have = ", ".join(repr(n) for n in sorted(names)) or "no named net"
                        out.append(_v(f"net {net!r} ends on black-box port {label}, but RTL module {ppath} connects {have} there",
                                      [s.id], p.index))
                continue
            scopes = {s.id}
            for e in ends.get(s.id, {}).values():
                scopes.add(e.to_id)
            own = next((o for o in (_owner(p, i) for i in scopes) if o is not None), None)
            if own is not None:
                _, info = _find(ctx.rtl, _g(own, "Inst"))
                pool = info.nets if info is not None else None
            else:
                pool = set().union(*(m.nets for m in ctx.rtl.modules.values())) if ctx.rtl.modules else set()
            if pool is None or base in pool or net in pool:
                continue
            seen.setdefault((own.id if own else None, net), []).append(s.id)
        for (_, net), ids in seen.items():
            out.append(_v(f"net {net!r} is not an RTL net (renamed in RTL?)", ids, p.index))
    return out


# ---------------- appearance (S010) ----------------
STRAIGHT_TOL = 0.01     # inch: driver pin and primary sink pin of a data net may differ by this much in y (float noise only: a small jog shows)
ALIGN_TOL = 0.01        # inch: a junction and the vertical-entry pin it feeds may differ by this much in x


@_scoped
def s010(doc, ctx: LintCtx):
    """Data main line not straight: for a net whose Role is data or cdc, the driver pin and the primary sink pin differ
    in y by more than STRAIGHT_TOL. Reset / clock / enable nets, nets with an explicit lane (Lane) and nets marked AllowJog are not checked. The pin positions come from
    the glued ends of the connectors (Connect.x / .y); a net without them is skipped."""
    out = []
    for p in doc.pages:
        ends = _ends(p)
        nets: dict = {}
        for cid, e in ends.items():
            s = p.shapes.get(cid)
            if s is None or not s.one_d or _g(s, "Role").lower() not in ("data", "cdc"):
                continue
            net = _g(s, "Net")
            if net:
                nets.setdefault(net, []).append(cid)
        for net, cids in sorted(nets.items()):
            if any(_g(p.shapes[c], "Lane") or _g(p.shapes[c], "AllowJog") or _g(p.shapes[c], "Spine") or _g(p.shapes[c], "Label") for c in cids):
                continue
            if any(_is_bend(p.shapes[x.to_id]) for c in cids for x in ends[c].values() if x.to_id in p.shapes):
                continue                        # a net with bends (jog_x / via) changes rows by design
            drv_y, prim_y, ok = None, None, True
            for cid in cids:
                e = ends[cid]
                b, en = e.get("begin"), e.get("end")
                if b is None or en is None:
                    continue
                bs, es = p.shapes.get(b.to_id), p.shapes.get(en.to_id)
                if bs is None or es is None:
                    ok = False
                    break
                if not _passes(bs) and b.y is not None:
                    drv_y = b.y
                if not _passes(es) and en.y is not None:
                    prim = _g(p.shapes[cid], "Primary")
                    if prim and _match_pin(p, es, prim):
                        prim_y = en.y
            if ok and drv_y is not None and prim_y is not None and abs(drv_y - prim_y) > STRAIGHT_TOL + 1e-9:
                out.append(_v(f"net {net!r}: data main line is not straight (driver pin and primary sink pin differ by "
                              f"{abs(drv_y - prim_y):.2f} in)", list(cids), p.index))
    return out


@_scoped
def s011(doc, ctx: LintCtx):
    """A connector from a junction dot into a vertical-entry pin (ff set / async clr, sync-cell rst) whose
    X differs from the pin's X by more than ALIGN_TOL: the wire is not one straight vertical drop but jogs sideways.
    Uses the glued end positions (Connect.x); an end without a position is skipped."""
    out = []
    for p in doc.pages:
        for cid, e in sorted(_ends(p).items()):
            b, en = e.get("begin"), e.get("end")
            if b is None or en is None or b.x is None or en.x is None:
                continue
            for tap, pin in ((b, en), (en, b)):          # the connector may be drawn from the pin or from the tap / dot
                ts, ps_ = p.shapes.get(tap.to_id), p.shapes.get(pin.to_id)
                if ts is None or ps_ is None or not _is_junction(ts) or not _vertical_entry(ps_, pin.to_cp):
                    continue
                prim = _g(p.shapes[cid], "Primary") if cid in p.shapes else ""
                if prim and _match_pin(p, ps_, prim):
                    break                          # the trunk's own end (main sink): an L, not a branch drop
                if abs(tap.x - pin.x) > ALIGN_TOL + 1e-9:
                    net = _g(p.shapes[cid], "Net") if cid in p.shapes else ""
                    out.append(_v(f"net {net!r}: the tap / dot is {abs(tap.x - pin.x):.2f} in off the X of its vertical-entry pin "
                                  f"{pin.to_cp!r} (the drop is not a straight vertical line)", [cid], p.index))
                break
    return out


# ---------------- dynamic connectors (S012-S014) ----------------
OVERLAP_MIN = 0.15       # inch: two wires of one net that share more than this of a line run on top of each other (a router stub of ~0.1 in is not)
ORTHO_TOL = 0.02         # inch: a segment is horizontal / vertical within this
MAX_BENDS = 4            # more bends than this on one connector is a snake


def _bends(verts) -> int:
    pts = []
    for v in verts:
        if not pts or abs(v[0] - pts[-1][0]) > 1e-4 or abs(v[1] - pts[-1][1]) > 1e-4:
            pts.append(v)
    n = 0
    for a, b, c in zip(pts, pts[1:], pts[2:]):
        if abs((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])) > 1e-6:
            n += 1
    return n


@_scoped
def s012(doc, ctx: LintCtx):
    """No snake: every segment of a net connector's route is horizontal or vertical, and it bends at most MAX_BENDS times. A connector
    whose route was not read back is skipped (S014 reports that)."""
    out = []
    for p in doc.pages:
        for cid, sh in sorted(p.shapes.items()):
            if not sh.one_d or not sh.verts or not _g(sh, "Net"):
                continue
            bad = [(a, b) for a, b in zip(sh.verts, sh.verts[1:]) if abs(a[0] - b[0]) > ORTHO_TOL and abs(a[1] - b[1]) > ORTHO_TOL]
            if bad:
                out.append(_v(f"connector {cid} ({_g(sh, 'Net')}) has a diagonal segment {bad[0][0]} -> {bad[0][1]}: routes are horizontal / vertical only",
                              [cid], p.index))
            elif _bends(sh.verts) > MAX_BENDS:
                out.append(_v(f"connector {cid} ({_g(sh, 'Net')}) bends {_bends(sh.verts)} times (at most {MAX_BENDS}): a snake", [cid], p.index))
    return out


@_scoped
def s013(doc, ctx: LintCtx):
    """Every connector of a net is a Visio DYNAMIC connector (re-routes itself when a glued component moves); a plain line or a fixed
    polyline would not follow."""
    out = []
    for p in doc.pages:
        for cid, sh in sorted(p.shapes.items()):
            if sh.one_d and _g(sh, "Net") and sh.dynamic is False:
                out.append(_v(f"connector {cid} ({_g(sh, 'Net')}) is not a dynamic connector: it will not re-route when a component moves", [cid], p.index))
    return out


@_scoped
def s014(doc, ctx: LintCtx):
    """Route data missing: net connectors whose route (verts) or dynamic flag was not read back, so S012 / S013 could not check them
    (an older reader, a hand-built model). Info only: it never fails the audit but makes the silent skip visible."""
    out = []
    for p in doc.pages:
        miss = [c for c, sh in sorted(p.shapes.items()) if sh.one_d and _g(sh, "Net") and (not sh.verts or sh.dynamic is None)]
        if miss:
            out.append(_v(f"{len(miss)} net connector(s) have no route / dynamic data: the route and dynamic-connector rules could not be checked for them",
                          miss, p.index))
    return out


def _leave_dir(p, dot, cid):
    """Direction a net wire leaves the junction `dot`, from its route (the segment next to the dot); None when no route was read back."""
    sh = p.shapes.get(cid)
    if sh is None or not sh.verts or len(sh.verts) < 2:
        return None
    e = _ends(p).get(cid, {})
    a, b = (sh.verts[0], sh.verts[1]) if e.get("begin") is not None and e["begin"].to_id == dot.id else (sh.verts[-1], sh.verts[-2])
    dx, dy = b[0] - a[0], b[1] - a[1]
    if abs(dx) < 1e-4 and abs(dy) < 1e-4:
        return None
    return ("right" if dx >= 0 else "left") if abs(dx) >= abs(dy) else ("up" if dy >= 0 else "down")


def _overlap(a, b, c, d, tol=0.02):
    """Length of the collinear overlap of the axis-parallel segments a-b and c-d (0 when they are not collinear or only touch)."""
    if abs(a[1] - b[1]) <= tol and abs(c[1] - d[1]) <= tol and abs(a[1] - c[1]) <= tol:
        return min(max(a[0], b[0]), max(c[0], d[0])) - max(min(a[0], b[0]), min(c[0], d[0]))
    if abs(a[0] - b[0]) <= tol and abs(c[0] - d[0]) <= tol and abs(a[0] - c[0]) <= tol:
        return min(max(a[1], b[1]), max(c[1], d[1])) - max(min(a[1], b[1]), min(c[1], d[1]))
    return 0.0


@_scoped
def s015(doc, ctx: LintCtx):
    """A dead-end looking stub: (1) a junction whose wires all leave in the same direction (they run on top of each other and the dot looks
    like the end of a stub) or (2) two wires of one net that run on top of each other (collinear, overlapping by more than OVERLAP_MIN).
    A real branch point has wires that diverge; a wire that must start where another one starts belongs to another net."""
    out = []
    for p in doc.pages:
        for d in _dots(p):
            dirs = [_leave_dir(p, d, cid) for cid, _ in _legs(p, d)]
            if len(dirs) >= 2 and None not in dirs and len(set(dirs)) == 1:
                out.append(_v(f"dot {d.id}: all {len(dirs)} wires leave it {dirs[0]}: they overlap and the dot looks like the end of a stub; "
                              "put the junction on a row / column where the wires diverge", [d.id], p.index))
        by_net: dict = {}
        for cid, sh in sorted(p.shapes.items()):
            if sh.one_d and sh.verts and _g(sh, "Net"):
                by_net.setdefault(_g(sh, "Net"), []).append(cid)
        for net, ids in sorted(by_net.items()):
            hit = None
            for i, c1 in enumerate(ids):
                for c2 in ids[i + 1:]:
                    v1, v2 = p.shapes[c1].verts, p.shapes[c2].verts
                    for a, b in zip(v1, v1[1:]):
                        for c, e in zip(v2, v2[1:]):
                            if _overlap(a, b, c, e) > OVERLAP_MIN:
                                hit = hit or (c1, c2)
            if hit:
                out.append(_v(f"net {net!r}: wires {hit[0]} and {hit[1]} run on top of each other", list(hit), p.index))
    return out


# ---------------- sub-IP instances not drawn (S016) ----------------
@_scoped
def s016(doc, ctx: LintCtx):
    """A sub-module instance that exists in the RTL inside a drawn module but is neither drawn as a black box, nor as its own module box,
    nor as a component carrying its Inst (a sync cell / chain head), nor listed in the module's Expand (drawn flattened): silently
    missing. Warn only: the drawn hierarchy is the user's choice."""
    if ctx.rtl is None:
        return []
    from visiowork.rtl.tree import children, module_name
    out = []
    for p in doc.pages:
        # module containers drawn for an instance (black boxes are containers too, but count only under their own Parent below)
        drawn_boxes = {_g(p.shapes[i], "Inst") for i in p.containers if i in p.shapes and not _is_box(p.shapes[i])}
        for c, mod in _modules(p):
            path, info = _find(ctx.rtl, _g(mod, "Inst"))
            if info is None:
                continue
            covered = drawn_boxes | {_g(p.shapes[m], "Inst") for m in c.members if m in p.shapes} | _omit_list(mod, "Expand")
            covered |= {_g(b, "Inst") for b in _boxes(p) if _g(b, "Parent") == _g(mod, "Inst")}
            for k in children(ctx.rtl, path):
                if k not in covered:
                    out.append(_v(f"module {_g(mod, 'Inst')}: RTL instance {k} ({module_name(ctx.rtl.modules[f'{path}.{k}'].module)}) is "
                                  f"neither drawn as a black box nor expanded: add it to `submodules:` (black box) or list it in the "
                                  f"module's `expand:` when its contents are drawn in this module", [mod.id], p.index))
    return out


def _omit_list(s, key: str) -> set:
    return {x.strip() for x in _g(s, key).split(",") if x.strip()}


# ---------------- black-box ports on the box edge (S017) ----------------
EDGE_TOL = 0.02         # inch


def _on_edge(box, port) -> bool:
    """The port lies against the edge of the box its Dir belongs to (in: left, out: right, inout: either), inside its height."""
    bx0, by0, bx1, by1 = box.bbox()
    px0, py0, px1, py1 = port.bbox()
    if py0 < by0 - EDGE_TOL or py1 > by1 + EDGE_TOL:
        return False
    left = abs(px0 - bx0) <= EDGE_TOL and px1 <= bx1 + EDGE_TOL
    right = abs(px1 - bx1) <= EDGE_TOL and px0 >= bx0 - EDGE_TOL
    d = _g(port, "Dir").lower()
    return left if d == "in" else right if d == "out" else (left or right)


@_scoped
def s017(doc, ctx: LintCtx):
    """Every port of a black box lies on its box's edge. A box moved without its ports (or a port pulled off) leaves wires that end
    inside the box or in the air: the drawing no longer shows the connection, so this is an error."""
    out = []
    for p in doc.pages:
        for box in _boxes(p):
            for ps in sorted(_box_ports(p, box), key=lambda s: s.id):
                if not ps.hidden and not _on_edge(box, ps):
                    out.append(_v(f"black box {_box_label(p, box)}: port {_g(ps, 'Port')!r} ({_g(ps, 'Dir')}) is not on the box's "
                                  f"{ {'in': 'left', 'out': 'right'}.get(_g(ps, 'Dir').lower(), 'left / right')} edge: move the box "
                                  f"together with its ports", [ps.id, box.id], p.index))
    return out


# ---------------- junctions and fixed wire segments clear of part bodies (S019) ----------------
BODY_EPS = 0.02          # inch: a body's interior is its box shrunk by this (a wire ending on the body edge / a pin lead is fine)
ROW_TOL = 1e-3           # inch: two points on one row / column


def _bodies(p) -> list:
    """Part bodies a wire must not run through: instances (gates, flip-flops, sync cells) and black boxes."""
    out = []
    for s in p.shapes.values():
        if s.one_d or _is_junction(s) or _is(s, "port") or s.id in p.containers and not _is_box(s):
            continue
        if _is_box(s) or (s.master and s.master.lower() not in ("text", "module") and _g(s, "Inst")):
            out.append(s)
    return out


def _interior(s, x, y) -> bool:
    x0, y0, x1, y1 = s.bbox()
    return x0 + BODY_EPS < x < x1 - BODY_EPS and y0 + BODY_EPS < y < y1 - BODY_EPS


def _crosses(s, a, b) -> bool:
    """The horizontal / vertical segment a-b runs through the interior of body s."""
    x0, y0, x1, y1 = s.bbox()
    x0, y0, x1, y1 = x0 + BODY_EPS, y0 + BODY_EPS, x1 - BODY_EPS, y1 - BODY_EPS
    if abs(a[1] - b[1]) <= ROW_TOL:                      # horizontal
        lo, hi = sorted((a[0], b[0]))
        return y0 < a[1] < y1 and lo < x1 and hi > x0
    lo, hi = sorted((a[1], b[1]))
    return x0 < a[0] < x1 and lo < y1 and hi > y0


def _pin_at(shape, cp, toward_x):
    """Page position of a pin from the shape itself (no glued-end position needed, so --dry-run and a generated file work): a junction's
    centre; a port's end nearest `toward_x` on its row; an instance pin from the master's fixed pin geometry. None when unknown."""
    if _passes(shape):
        return shape.pin
    x0, y0, x1, y1 = shape.bbox()
    if _is(shape, "port"):
        return (x0 if abs(toward_x - x0) <= abs(toward_x - x1) else x1), shape.pin[1]
    if _vertical_entry(shape, cp):
        return shape.pin[0], (y1 if (cp or "").lower() == "set" else y0)
    from visiowork.schem.build import inst_pin_xy
    from visiowork.schem.spec import Instance, SpecError
    try:
        return inst_pin_xy(Instance(_g(shape, "Inst"), shape.master, tuple(shape.pin), dict(shape.data)), cp or "")
    except (SpecError, ValueError, KeyError):
        return None


def _on_box(s, q) -> tuple:
    """The point of shape s's box nearest q (a label tag's edge point facing the pin its stub comes from)."""
    x0, y0, x1, y1 = s.bbox()
    return min(max(q[0], x0), x1), min(max(q[1], y0), y1)


def _overlaps(body, s) -> bool:
    bx0, by0, bx1, by1 = body.bbox()
    x0, y0, x1, y1 = s.bbox()
    return x0 < bx1 - BODY_EPS and x1 > bx0 + BODY_EPS and y0 < by1 - BODY_EPS and y1 > by0 + BODY_EPS


@_scoped
def s019(doc, ctx: LintCtx):
    """The geometry the builder fixes stays clear of part bodies (instances and black boxes):
    (a) a junction never sits inside a body;
    (b) a fixed straight wire segment (a connector with a junction or a bend at one end whose two ends share a row or a column: the trunk between
        junctions, a straight run to / from a pin on the trunk row, the drop into a top / bottom pin) never crosses a body interior;
    (c) a top pin (ff set) is fed from above and a bottom pin (async clr, sync-cell rst) from below;
    and a net label (`style: label`): its stub is a fixed segment like the above, and its tag never sits on a body.
    A wire through a body reads as a connection that is not there (Visio draws the wire over the part). Positions come from the shapes
    (pins, boxes, the masters' pin geometry), so the rule also runs in --dry-run and on a generated file."""
    out, seen = [], set()
    for p in doc.pages:
        bodies = _bodies(p)

        def name(s):
            return _box_label(p, s) if _is_box(s) else _g(s, "Inst")

        def report(key, msg, ids):
            if key not in seen:
                seen.add(key)
                out.append(_v(msg, ids, p.index))

        for t in (s for s in p.shapes.values() if _is_label(s)):
            for b in bodies:
                if _overlaps(b, t):
                    report(("t", p.index, t.id, b.id), f"net {_g(t, 'Net')!r}: its label tag at ({t.pin[0]:g}, {t.pin[1]:g}) sits on "
                           f"{name(b)}: move the part, or the pin's tag has no room on that side", [t.id, b.id])
        for j in (s for s in p.shapes.values() if _is_junction(s)):
            for b in bodies:
                if _interior(b, *j.pin):
                    report(("a", p.index, j.id, b.id), f"net {_g(j, 'Net')!r}: junction at ({j.pin[0]:g}, {j.pin[1]:g}) is inside "
                           f"{name(b)} (its wires run over the part): move the trunk off the part (`lane`) or the part off the trunk",
                           [j.id, b.id])
        for cid, e in sorted(_ends(p).items()):
            s = p.shapes.get(cid)
            bc, ec = e.get("begin"), e.get("end")
            if s is None or bc is None or ec is None:
                continue
            bs, es = p.shapes.get(bc.to_id), p.shapes.get(ec.to_id)
            if bs is None or es is None or not (_passes(bs) or _passes(es) or _is_label(bs) or _is_label(es)):
                continue
            a = None if _is_label(bs) else _pin_at(bs, bc.to_cp, es.pin[0])
            z = None if _is_label(es) else _pin_at(es, ec.to_cp, bs.pin[0])
            if a is None and z is not None:
                a = _on_box(bs, z)                       # a label stub: the tag's edge point facing the pin
            if z is None and a is not None:
                z = _on_box(es, a)
            if a is None or z is None or (abs(a[0] - z[0]) > ROW_TOL and abs(a[1] - z[1]) > ROW_TOL):
                continue                                  # not a straight segment: its route is Visio's, not fixed by the builder
            net = _g(s, "Net")
            skip = set()
            for pin_s, c, other in ((bs, bc, z), (es, ec, a)):
                if not _vertical_entry(pin_s, c.to_cp) or abs(other[0] - (a if pin_s is es else z)[0]) > ROW_TOL:
                    continue
                py = (z if pin_s is es else a)[1]
                top = (c.to_cp or "").lower() == "set"
                if (top and other[1] < py - ROW_TOL) or (not top and other[1] > py + ROW_TOL):
                    skip.add(pin_s.id)
                    report(("c", p.index, cid), f"net {net!r}: {'top' if top else 'bottom'} pin {name(pin_s)}.{c.to_cp} is fed from "
                           f"{'below' if top else 'above'} (the drop runs through {name(pin_s)}): put the trunk "
                           f"{'above' if top else 'below'} the part (`lane`)", [cid, pin_s.id])
            for b in bodies:
                if b.id not in skip and _crosses(b, a, z):
                    report(("b", p.index, cid, b.id), f"net {net!r}: the wire from ({a[0]:g}, {a[1]:g}) to ({z[0]:g}, {z[1]:g}) crosses "
                           f"{name(b)} (drawn over the part): move the trunk (`lane` / `taps`) or the part", [cid, b.id])
    return out


# ---------------- net-label tags clear of text (S020) ----------------
CH_W = 0.075             # inch per character of 8-10 pt text (an estimate: the text block's real width is Visio's)


def _text_boxes(p) -> list:
    """(what, box) of the text a label tag must not cover: instance names (below a flip-flop, ending left of a clr label stub when
    User.InstLeft = 1, above a sync cell), region / container / black-box titles (top-left, top-centre), and port bodies. Extents are estimated from the masters' text
    blocks and the string length."""
    out = []
    for s in p.shapes.values():
        if s.one_d or _is_junction(s) or _is_label(s) or _is_bend(s):
            continue
        x0, y0, x1, y1 = s.bbox()
        cx = (x0 + x1) / 2
        if _is_box(s):
            t = (s.text or "").split("\n")[0]
            w = len(t) * CH_W
            out.append((f"the title of black box {_g(s, 'Inst')}", (cx - w / 2, y1 - 0.22, cx + w / 2, y1 - 0.03)))
        elif _g(s, "Role").lower() == "region":
            out.append((f"region title {s.text!r}", (x0 + 0.08, y1 - 0.22, x0 + 0.08 + len(s.text) * CH_W, y1 - 0.03)))
        elif s.id in p.containers and _g(s, "Inst"):
            t = _g(s, "Title") or _g(s, "Inst")
            out.append((f"the title of module {_g(s, 'Inst')}", (x0 + 0.08, y1 - 0.25, x0 + 0.08 + len(t) * 0.085, y1 - 0.03)))
        elif _is(s, "port"):
            out.append((f"port {_g(s, 'Port')}", (x0, y0, x1, y1)))
        elif _g(s, "Inst") and (_is(s, "dff") or _is(s, "ff") or _is_sync(s)):
            out.append((f"the name of {_g(s, 'Label') or _g(s, 'Inst')}", inst_name_box(s)))
    return out


def inst_name_box(s) -> tuple:
    """The estimated box of a part's instance name: above a sync cell; under a flip-flop centred (User.InstSide below), ending left
    of its clr wire / stub (InstLeft = 1: 0.06 in left of the centre line as the builder puts it, InstSide left: 0.12 in), or
    starting 0.12 in right of it (InstSide right); moved User.InstDX right and InstDY down from there (a rebuild sliding it clear of
    the wires)."""
    x0, y0, x1, y1 = s.bbox()
    inst = _g(s, "Label") or _g(s, "Inst")
    w = len(inst) * CH_W + 0.05
    side = str(s.user.get("InstSide") or "").strip('"')
    if _is_sync(s):
        cx = (x0 + x1) / 2
        return (cx - w / 2, y1 + 0.02, cx + w / 2, y1 + 0.18)
    try:
        dx, dy = float(str(s.user.get("InstDX") or 0).strip('"')), float(str(s.user.get("InstDY") or 0).strip('"'))
    except ValueError:
        dx = dy = 0.0
    cx, y0 = (x0 + x1) / 2 + dx, y0 - dy
    if side == "right":
        return (cx + 0.12, y0 - 0.18, cx + 0.12 + w, y0 - 0.02)
    if side == "left":
        return (cx - 0.12 - w, y0 - 0.18, cx - 0.12, y0 - 0.02)
    if side != "below" and str(s.user.get("InstLeft")) in ("1", "1.0"):   # right-aligned, ending just left of the clr stub
        return (cx - 0.06 - w, y0 - 0.18, cx - 0.06, y0 - 0.02)
    return (cx - w / 2, y0 - 0.18, cx + w / 2, y0 - 0.02)


INST_WIRE_NEAR = 0.08     # S023: inches between an instance name and a wire under which the name reads as the wire's label (the old
                          # fixed spot left of a clr drop was 0.06 in off it; the builder keeps 0.1 in)


def _box_seg_dist(box, a, b) -> float:
    from visiowork.wave.build import _box_seg_dist as f
    return f(box, a, b)


@_scoped
def s023(doc, ctx: LintCtx):
    """A flip-flop / sync cell's instance name within INST_WIRE_NEAR of a wire (warn): it reads as a label on that wire (a name beside
    the red reset drop into a clr pin). Judged on the stored routes and the name's estimated box."""
    out = []
    for p in doc.pages:
        wires = [w for w in p.shapes.values() if w.one_d and w.verts and len(w.verts) >= 2 and _g(w, "Net")]
        for s in sorted(p.shapes.values(), key=lambda s: s.id):
            if s.one_d or not _g(s, "Inst") or not (_is(s, "dff") or _is(s, "ff") or _is_sync(s)):
                continue
            if not (_g(s, "Label") or _g(s, "Inst")).strip():
                continue
            box = inst_name_box(s)
            hit = [(_box_seg_dist(box, a, b), w) for w in wires for a, b in zip(w.verts, w.verts[1:])]
            d, w = min(hit, key=lambda t: t[0], default=(9.9, None))
            if w is not None and d < INST_WIRE_NEAR - 1e-6:
                v = _v(f"the instance name of {_g(s, 'Inst')!r} is {d:.2f} in from net {_g(w, 'Net')!r}'s wire: it reads as a label on "
                       "the wire; rebuild (the name moves clear) or move the part", [s.id, w.id], p.index)
                v.severity = "warn"
                out.append(v)
    return out


@_scoped
def s020(doc, ctx: LintCtx):
    """A net-label tag (`style: label`) does not sit on text: an instance name, a region / container / black-box title or a port body.
    A covered name is unreadable in Visio. Warn: the text extents are estimates."""
    out = []
    for p in doc.pages:
        boxes = _text_boxes(p)
        for t in sorted((s for s in p.shapes.values() if _is_label(s)), key=lambda s: s.id):
            a0, b0, a1, b1 = t.bbox()
            for what, (x0, y0, x1, y1) in boxes:
                if a0 < x1 - 0.01 and a1 > x0 + 0.01 and b0 < y1 - 0.01 and b1 > y0 + 0.01:
                    out.append(_v(f"net {_g(t, 'Net')!r}: its label tag at ({t.pin[0]:g}, {t.pin[1]:g}) covers {what}: move the part / "
                                  f"port, or give the pin more room", [t.id], p.index))
    return out


def _open_pins(s) -> dict:
    import json
    try:
        v = json.loads(_g(s, "Open") or "{}")
    except ValueError:
        return {}
    return {str(k).lower(): str(r) for k, r in v.items()} if isinstance(v, dict) else {}


def _pin_use(doc, ctx, want_inputs: bool):
    """(page, part, pin) of every drawn input (want_inputs) / output pin of a gate / flip-flop / sync cell that no connector is glued
    to, skipping the pins the spec marks `open` (Shape Data Open)."""
    from visiowork.schem.build import part_pins
    for p in doc.pages:
        glued: dict = {}
        for c in p.connects:
            if c.to_cp:
                glued.setdefault(c.to_id, set()).add(c.to_cp.lower())
        for s in sorted(p.shapes.values(), key=lambda s: s.id):
            if s.one_d or not s.master:
                continue
            pins = part_pins(s.master, {k: v for k, v in s.data.items() if k in ("Type", "Reset", "Outputs", "Inputs")})
            if pins is None:
                continue
            opened = _open_pins(s)
            for pin in pins[0] if want_inputs else pins[1]:
                if pin not in glued.get(s.id, set()) and pin not in opened:
                    yield p, s, pin


@_scoped
def s021(doc, ctx: LintCtx):
    """Every input pin a part draws (d / clk / en / set / clr of a flip-flop, d / clk / rst of a sync cell, every gate input) is on a net.
    An empty pin reads as a design error ("the FF's D is floating"). A pin left out on purpose is listed in the instance's
    `open: {pin: reason}`: it is then drawn as a stub ending in "… reason" and passes."""
    return [_v(f"{_g(s, 'Inst') or s.id}.{pin}: input pin is not connected (wire it, or mark it `open: {{{pin}: \"<reason>\"}}` on the "
               "instance)", [s.id], p.index) for p, s, pin in _pin_use(doc, ctx, True)]


@_scoped
def s022(doc, ctx: LintCtx):
    """Every output pin a part draws drives something (a part whose output goes nowhere is usually a missing net); `open` excuses it."""
    return [_v(f"{_g(s, 'Inst') or s.id}.{pin}: output drives nothing (add its net, or mark it `open: {{{pin}: \"<reason>\"}}`)",
               [s.id], p.index) for p, s, pin in _pin_use(doc, ctx, False)]


def _is_free_text(s) -> bool:
    """A free text label (schem spec `labels:`, a module note): a Text-master shape carrying no Role / Inst / Net / Port."""
    return (not s.one_d and _is(s, "text") and not _g(s, "Role") and not _g(s, "Inst") and not _g(s, "Net")
            and not _g(s, "Port") and bool((s.text or "").strip()))


def _shown_names(p) -> dict:
    """name -> what shows it: the names a schematic page displays for its instances (a part's name, a module / black-box title) and
    nets (a net-label tag, a port)."""
    out: dict = {}
    for s in p.shapes.values():
        if s.one_d or _is_free_text(s) or _is_junction(s) or _is_bend(s):
            continue
        if _is_label(s):
            n, what = (s.text or "").strip() or _g(s, "Net"), f"net label of {_g(s, 'Net')!r}"
        elif _is(s, "port"):
            n, what = (s.text or "").strip() or _g(s, "Port"), "port"
        elif _is_box(s):
            n, what = (s.text or "").split("\n")[0].strip(), "black box title"
        elif s.id in p.containers and _g(s, "Inst"):
            n, what = _g(s, "Title") or _g(s, "Inst"), "module title"
        elif _g(s, "Inst") and not _is(s, "text") and (s.text or "").strip():
            n, what = (s.text or "").strip(), f"instance name of {_g(s, 'Inst')!r}"
        else:
            continue
        if n:
            out.setdefault(n, what)
    return out


@_scoped
def s024(doc, ctx: LintCtx):
    """A free text label whose text equals a name the page already shows for an instance or a net (exact text, same page / scope): the
    name appears twice and reads as two things."""
    out = []
    for p in doc.pages:
        names = _shown_names(p)
        for t in sorted((s for s in p.shapes.values() if _is_free_text(s)), key=lambda s: s.id):
            txt = t.text.strip()
            if txt in names:
                v = _v(f"free label {txt!r} repeats the {names[txt]} on the same page: drop the label (or say something else)",
                       [t.id], p.index)
                v.severity = "warn"
                out.append(v)
    return out
