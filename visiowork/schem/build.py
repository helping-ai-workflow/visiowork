"""SchemSpec -> Ops (module containers, ports, components, nets as dynamic connectors through junction dots).

Geometry (inches, y up): a module is a `Module` container dropped at its rect centre with an explicit size; ports sit fully
inside it against the left (inputs) / right (outputs) edge; components are dropped by their centre. Pin positions used to
place the junctions come from the masters' fixed geometry (tables below; the stencil YAML is the source of truth).

Nets: every wire is a Visio DYNAMIC connector (so Visio re-routes it when a human moves a component). A one-sink net is one
connector. A multi-sink net runs along a trunk (y = the driver pin's row, or `lane`): driver -> junction -> junction -> ... -> main sink,
with one junction master per other sink dropped on ALIGNED coordinates - X = the pin's X for a top / bottom pin (set / async clr /
sync rst: a straight vertical drop), X = STUB before a side pin - and a connector from it into that sink. A junction therefore always
joins >= 3 connectors; no rails, no stitching.
"""
from __future__ import annotations

import functools
import json

import re

from visiowork.ops import Ops
from visiowork.stencil.build import load_theme

from .spec import SchemSpec, SpecError, Submodule, split_link

STENCIL = "visiowork.vssx"
PORT_W, PORT_H = 0.7, 0.2      # PORT_W = minimum width; the master widens with the label (port_w)
PORT_CH, PORT_PAD = 0.09, 0.3   # per character / margin of the port master width formula
PORT_T = 0.1                    # notch depth of an output port (cp x of PortOut)
DOMAIN_KEYS = ["blue", "green", "orange", "purple", "red", "teal"]
NEUTRAL = "none"                # DomainColor of a neutral (untinted) module: the grey fill of the `none` theme domain
# black box (an RTL sub-module instance drawn as one box): solid outline, light grey fill, title "inst : module" at the top. Unlike a
# module container (dashed, tinted, holds components) it is a plain Text-master box with nothing inside but its own ports.
BOX_CELLS = {"LinePattern": "1", "LineWeight": "1 pt", "LineColor": "RGB(64,64,64)", "FillPattern": "1", "FillForegnd": "RGB(242,242,242)",
             "Char.Size": "9 pt", "Char.Color": "RGB(0,0,0)", "Para.HorzAlign": "1", "VerticalAlign": "0",
             "LeftMargin": "0.05 in", "RightMargin": "0.05 in", "TopMargin": "0.05 in", "BottomMargin": "0.05 in"}
PITCH = 0.2
STUB = 0.25                     # junction -> side pin: horizontal run after the junction column
JUNCTION = 0.06                 # junction master size
EPS = 1e-6


_THEME: dict = {}


def theme() -> dict:
    """stencil/src/_theme.yaml (the single source of the reference colours / weights / sizes), loaded once."""
    if not _THEME:
        _THEME.update(load_theme())
    return _THEME


def net_cells(role: str) -> dict:
    """Connector look of a net role (reference: 1 pt, solid, colour per role)."""
    n = theme()["net"]
    return {"LineColor": n["roles"][role], "LineWeight": n["weight"]}


def domain_rgb(key: str) -> str:
    return next(d["rgb"] for d in theme()["domains"] if d["key"] == key)


def _m(name: str, stencil: str) -> str:
    return f"{stencil}!{name}"


# ---------------- pin geometry ----------------
def _gate_n(master: str, props: dict) -> int:
    if "Inputs" in props:
        return int(props["Inputs"])
    if props.get("Type", "").upper() == "BUF" or master in ("INV", "BUF"):
        return 1
    m = re.search(r"(\d+)$", master)
    return int(m.group(1)) if m else 2


GATES = ("gate", "AND2", "NAND2", "OR2", "NOR2", "XOR2", "XNOR2", "INV", "BUF")


@functools.lru_cache(maxsize=None)
def _preset_props(name: str) -> tuple:
    """Shape Data defaults of a master / preset (DFF-CLR: Reset=ACLR, ...), from the stencil sources."""
    from visiowork.stencil.build import expand, load_sources
    for m in expand(load_sources()):
        if m.name == name:
            return tuple((k, str(p.default)) for k, p in m.props.items())
    return ()


def part_pins(master: str, props: dict):
    """(input pins, output pins) a part DRAWS, from its master / preset and props (as the stencil shows them: en only on a DEN flip-flop
    or a latch, clk not on a latch, set / clr by Reset, qn by Outputs); None for anything that is not a gate / flip-flop / sync cell."""
    pr = {**dict(_preset_props(master)), **{k: str(v) for k, v in (props or {}).items()}}
    up = {k: v.upper() for k, v in pr.items()}
    if master in GATES:
        # a BUF-type gate (INV, BUF) has exactly one input, whatever Inputs the master's Shape Data still carries (default 2)
        n = 1 if up.get("Type") == "BUF" or master in ("INV", "BUF") else _gate_n(master, props or {})
        return [f"in{k}" for k in range(1, n + 1)], ["out"]
    if master.startswith("DFF") or master == "ff":
        typ, reset, outs = up.get("Type", "D"), up.get("Reset", "NONE"), up.get("Outputs", "Q")
        latch = typ == "LATCH"
        ins = ["d"] + ([] if latch else ["clk"]) + (["en"] if typ == "DEN" or latch else []) + \
              (["set"] if reset == "ASET" else []) + (["clr"] if reset in ("ACLR", "SYNC") else [])
        return ins, ["q"] + (["qn"] if outs == "QQN" else [])
    if master.startswith("SYNC") or master == "sync_cell":
        return ["d", "clk", "rst"], ["q"]
    return None


def size_of(inst) -> tuple:
    mst = inst.preset or inst.master
    if not mst:
        raise SpecError(f"{inst.inst}: a part without a master (no pin geometry)")
    if mst == "junction":
        return JUNCTION, JUNCTION
    if mst in ("gate", "AND2", "NAND2", "OR2", "NOR2", "XOR2", "XNOR2", "INV", "BUF"):
        return 1.0, PITCH * max(_gate_n(mst, inst.props), 2)
    if mst.startswith("DFF") or mst == "ff":
        return 1.1, 1.4
    if mst.startswith("SYNC") or mst == "sync_cell":
        return 1.4, 0.8
    raise SpecError(f"{inst.inst}: unknown master {mst!r} (no pin geometry)")


def inst_pin_xy(inst, pin: str) -> tuple:
    """Absolute position of connection point `pin` of a component (centre = inst.at)."""
    mst = inst.preset or inst.master
    cx, cy = inst.at
    w, h = size_of(inst)
    left, bot = cx - w / 2, cy - h / 2
    pin = pin.lower()
    if mst == "junction":
        if pin != "c":
            raise SpecError(f"{inst.inst}: a junction has only pin 'c'")
        return cx, cy
    if (mst in ("gate", "AND2", "NAND2", "OR2", "NOR2", "XOR2", "XNOR2", "INV", "BUF")):
        n = _gate_n(mst, inst.props)
        if pin == "out":
            return cx + w / 2, cy
        m = re.fullmatch(r"in(\d)", pin)
        if not m or not 1 <= int(m.group(1)) <= n:
            raise SpecError(f"{inst.inst}: gate has no pin {pin!r} (inputs 1..{n}, out)")
        return left, bot + h * (1 - (int(m.group(1)) - 0.5) / n)
    if mst.startswith("DFF") or mst == "ff":
        yd, yen, ysr, yclk = bot + h - 0.4, bot + h - 0.6, bot + h - 0.8, bot + 0.4
        sync = inst.props.get("Reset", "").upper() == "SYNC"
        table = {"d": (left, yd), "clk": (left, yclk), "en": (left, yen), "q": (left + w, yd), "qn": (left + w, yclk),
                 "set": (cx, bot + h), "clr": (left, ysr) if sync else (cx, bot)}
        if pin not in table:
            raise SpecError(f"{inst.inst}: flip-flop has no pin {pin!r}")
        return table[pin]
    table = {"d": (left, bot + h - 0.2), "clk": (left, bot + 0.23 + 0.17), "rst": (cx, bot), "q": (left + w, bot + h - 0.2)}
    if pin not in table:
        raise SpecError(f"{inst.inst}: sync cell has no pin {pin!r}")
    return table[pin]


def port_w(port) -> float:
    """Width of a port shape: the master's formula MAX(0.7, LEN(label)*0.09 + 0.3), label = name (+ " NC")."""
    return max(PORT_W, (len(port.port) + (3 if port.nc else 0)) * PORT_CH + PORT_PAD)


def port_xy(mod, port) -> tuple:
    """(centre x, y, cp x) of a port shape; the port sits fully inside its module against its edge."""
    x0, _, w, _ = mod.rect
    pw = port_w(port)
    cx = x0 + pw / 2 if port.side == "left" else x0 + w - pw / 2
    cpx = cx - pw / 2 + PORT_T if port.dir == "out" else cx + pw / 2
    return cx, port.pos, cpx


def _port_master(port) -> str:
    return {"in": "PortIn", "out": "PortOut", "inout": "PortInOut"}[port.dir]


def pin_xy(spec: SchemSpec, pin: str) -> tuple:
    r = spec.resolve(pin)
    if r[0] == "port":
        cx, y, cpx = port_xy(r[2], r[1])
        if isinstance(r[2], Submodule):       # a box port is wired at its outer end (cp x), on the box edge
            cpx = cx + port_w(r[1]) / 2 if r[1].dir == "out" else cx - port_w(r[1]) / 2
        return round(cpx, 4), round(y, 4)
    x, y = inst_pin_xy(r[1], r[2])
    return round(x, 4), round(y, 4)


def is_vertical_entry(spec: SchemSpec, pin: str) -> bool:
    """True for a pin entered from above / below: ff set, async ff clr, sync-cell rst (same set as lint S011)."""
    r = spec.resolve(pin)
    if r[0] == "port":
        return False
    mst = (r[1].preset or r[1].master)
    cp = r[2].lower()
    if mst.startswith("SYNC") or mst == "sync_cell":
        return cp == "rst"
    if mst.startswith("DFF") or mst == "ff":
        return cp == "set" or (cp == "clr" and r[1].props.get("Reset", "").upper() != "SYNC")
    return False


def _cp(spec: SchemSpec, pin: str, driver: bool = False) -> str:
    """Connection point of a pin. A port has two: `p` = its inner end (the module's own wiring), `x` = its outer end: the wire a module
    OUTPUT port drives to the outside (driver) / that arrives at a module INPUT port (sink) must not run back through the port body."""
    r = spec.resolve(pin)
    if r[0] != "port":
        return r[2].lower()
    if isinstance(r[2], Submodule):           # a black box is always wired from outside
        return "x"
    return "x" if r[1].dir == ("out" if driver else "in") else "p"


def box_text(b: Submodule) -> str:
    """Title of a black box: "inst : module", the params text on the next line."""
    return f"{b.inst} : {b.module}" + (f"\n{b.params}" if b.params else "")


def missing_links(spec: SchemSpec, link_pages) -> list:
    """Black-box links to a page of this document that is not in `link_pages` (their hyperlink is not drawn; None = all exist)."""
    if link_pages is None:
        return []
    return [b for b in spec.submodules if b.link and not split_link(b.link)[0] and b.link not in link_pages]


# ---------------- builder ----------------
def schem_ops(spec: SchemSpec, page: int = 1, stencil: str = STENCIL, scope: str = "", link_pages=None) -> Ops:
    """`scope` (non-empty) is written as Shape Data `Scope` on every dropped shape and connector, so several schematics can share a page.
    `link_pages`: names of the pages of the document a black-box `link` may point to (the hyperlink op fails on a missing page, so such a
    link is only drawn when its page is in this set; Shape Data `Link` is always written); None = draw every link. A link into another
    file (`<file>.vsdx#<page>`) is always drawn."""
    o = Ops()
    sc = {"Scope": scope} if scope else {}
    shape_of: dict = {}              # "<owner>" or port key -> ref
    members: dict = {}               # module inst -> [refs]
    colors: dict = {}

    def color(domain):
        if domain == NEUTRAL:                   # `none` is the neutral fill, not a clock domain: it takes no colour slot
            return NEUTRAL
        if domain not in colors:
            colors[domain] = DOMAIN_KEYS[len(colors) % len(DOMAIN_KEYS)]
        return colors[domain]

    cont: dict = {}
    mcolor: dict = {}
    for m in spec.modules:
        x0, y0, w, h = m.rect
        title = m.title or m.inst
        if m.domain_hint:
            title = f"{title}（{m.domain_hint}）"
        dom = module_domain(spec, m)
        mdata = {"Inst": m.inst, "Title": title, **sc}
        if dom:
            mdata["DomainColor"] = color(dom)
        mcolor[m.inst] = mdata.get("DomainColor", NEUTRAL)
        cont[m.inst] = o.add("drop", master=_m("Module", stencil), page=page, x=x0 + w / 2, y=y0 + h / 2, w=w, h=h,
                             data=mdata)
        members[m.inst] = []
        for r in spec.regions:                   # dropped right after the container: above its fill, behind everything it holds
            if r.parent == m.inst:
                members[m.inst].append(_region(o, r, page, stencil, sc, color))
        omit = [p.port for p in m.ports if p.hidden]
        if omit:
            o.add("set_data", shape=cont[m.inst], data={"Omit": ",".join(omit)})
        if m.expand:                             # sub-IPs drawn flattened in this module (the missing-sub-IP check skips them)
            o.add("set_data", shape=cont[m.inst], data={"Expand": ",".join(m.expand)})
        for p in m.ports:
            if p.hidden:
                continue
            cx, y, _ = port_xy(m, p)
            data = {"Port": p.port, "Dir": p.dir, "NC": "1" if p.nc else "0", **sc}
            if p.domain:
                data["Domain"] = p.domain
                data["DomainColor"] = color(p.domain)
            ref = o.add("drop", master=_m(_port_master(p), stencil), page=page, x=cx, y=y, data=data)
            shape_of[("port", m.inst, p.port)] = ref
            members[m.inst].append(ref)
    for b in spec.submodules:                    # black boxes: one box + its ports, members of the parent module
        _box(spec, o, b, page, stencil, sc, color, shape_of, members[b.parent], link_pages)
    for m in spec.modules:                       # module notes: small text at the container bottom, in the domain colour
        if m.notes:
            x0, y0, w, h = m.rect
            nh = 0.17 * len(m.notes) + 0.08
            ref = o.add("drop", master=_m("Text", stencil), page=page, x=x0 + w / 2, y=y0 + 0.2 + nh / 2, w=max(w - 0.8, 0.5), h=nh,
                        cells={"Char.Color": domain_rgb(mcolor[m.inst]), "Char.Size": theme()["text"]["note_size"]}, **_d(sc))
            o.add("set_text", shape=ref, text="\n".join(m.notes))
            members[m.inst].append(ref)
    if spec.title and spec.modules:               # page heading: centred above the modules
        t = theme()["text"]
        x0 = min(m.rect[0] for m in spec.modules)
        x1 = max(m.rect[0] + m.rect[2] for m in spec.modules)
        top = max(m.rect[1] + m.rect[3] for m in spec.modules)
        ref = o.add("drop", master=_m("Text", stencil), page=page, x=(x0 + x1) / 2, y=top + 0.4, w=max((x1 - x0) * 0.6, 3.0), h=0.45,
                    cells={"Char.Size": t["title_size"], "Char.Color": t["title_color"], "Para.HorzAlign": "1"},
                    data={"Role": "PageTitle", **sc})
        o.add("set_text", shape=ref, text=spec.title)
    for lb in spec.labels:                       # free labels (e.g. "toggle" over a line crossing the gap between modules)
        t = theme()["text"]
        col = theme()["net"]["roles"][lb.role] if lb.role else "RGB(0,0,0)"
        ref = o.add("drop", master=_m("Text", stencil), page=page, x=lb.at[0], y=lb.at[1], w=lb.w, h=0.07 * lb.size / 8 + 0.15,
                    cells={"Char.Size": f"{lb.size:g} pt", "Char.Color": col,
                           "Para.HorzAlign": {"left": "0", "center": "1", "right": "2"}[lb.align]}, **_d(sc))
        o.add("set_text", shape=ref, text=lb.text)
    lbl_pins = _label_pin_sides(spec)
    wired = {p.lower() for n in spec.nets for p in [n.driver] + n.sinks}
    for i in spec.instances:
        data = {**i.props, "Inst": i.inst, **sc}
        if i.domain:
            data["Domain"] = i.domain
            data["DomainColor"] = color(i.domain)
        kw = {}
        mst = i.preset or i.master
        # a flip-flop's bottom pin (async clr) with a label stub OR a drawn wire runs down the middle under the box, where Visio centres
        # the instance name: the name then ends just left of it
        ff = mst.startswith("DFF") or mst == "ff"
        clr_below = ff and f"{i.inst}.clr".lower() in wired and is_vertical_entry(spec, f"{i.inst}.clr")
        left = ff and ("bottom" in lbl_pins.get(i.inst, ()) or clr_below)
        if left:        # a label stub runs down the middle under the box: the name (centred there) ends just left of it instead,
            kw["cells"] = {"TxtWidth": "2 in", "TxtPinX": "Width*0.5-1.06 in", "Para.HorzAlign": "2"}   # growing leftwards
        ref = o.add("drop", master=_m(mst, stencil), page=page, x=i.at[0], y=i.at[1], data=data, **kw)
        if left:
            o.add("set_user", shape=ref, user={"InstLeft": "1"})
        shape_of[i.inst] = ref
        if i.module:
            members[i.module].append(ref)
        if i.open:
            o.add("set_data", shape=ref, data={"Open": json.dumps(i.open, ensure_ascii=False)})
            for pin, why in i.open.items():
                refs = _open_stub(spec, o, i, pin, why, page, stencil, sc)
                if i.module:
                    members[i.module] += refs

    def module_of(pin):
        r = spec.resolve(pin)
        if r[0] == "port":
            return r[2].parent if isinstance(r[2], Submodule) else r[2].inst
        return r[1].module

    def ref_of(pin):
        r = spec.resolve(pin)
        return shape_of[("port", _owner_key(r[2]), r[1].port)] if r[0] == "port" else shape_of[r[1].inst]

    junctions: list = []
    for n in spec.nets:
        _net(spec, o, n, ref_of, junctions, stencil, page, sc)
    for j, n, *pin in junctions:                 # a junction lives in the module that holds its whole net; a label in its pin's
        if pin:
            if module_of(pin[0]) is not None:
                members[module_of(pin[0])].append(j)
            continue
        mods = {module_of(p) for p in [n.driver] + n.sinks}
        if len(mods) == 1 and None not in mods:
            members[next(iter(mods))].append(j)
    for mod, refs in members.items():
        for r in refs:
            o.add("container_add", container=cont[mod], shape=r)
    return o


def module_domain(spec: SchemSpec, m):
    """The domain a module container is tinted with: its explicit `domain` (`none` = neutral); else the one domain its own ports and
    components carry; NEUTRAL when they carry more than one (a top spanning two clocks stays neutral, so a single-domain sub-module
    drawn inside it keeps a visible tint); None when they carry none."""
    if m.domain:
        return m.domain
    doms = [p.domain for p in m.ports if p.domain] + [i.domain for i in spec.instances if i.module == m.inst and i.domain]
    if not doms:
        return None
    return doms[0] if len(set(doms)) == 1 else NEUTRAL


def region_cells(key: str) -> dict:
    """Look of a domain region: the Module container's look for DomainColor `key` (dashed outline + heading in the domain colour,
    tinted fill), heading top-left."""
    t = theme()
    d = next(x for x in t["domains"] if x["key"] == key)
    return {"LinePattern": str(t["module"]["line_pattern"]), "LineWeight": t["module"]["weight"], "LineColor": d["rgb"],
            "FillPattern": "1", "FillForegnd": d["fill"], "Char.Size": t["module"]["title_size"], "Char.Color": d["rgb"],
            "Para.HorzAlign": "0", "VerticalAlign": "0",
            "LeftMargin": "0.08 in", "RightMargin": "0.08 in", "TopMargin": "0.05 in", "BottomMargin": "0.05 in"}


def _region(o: Ops, r, page: int, stencil: str, sc: dict, color) -> str:
    """A domain region: a plain Text-master box (NOT a container, no Inst: the RTL cross-check and module membership never see it),
    Shape Data Role = Region, Title, Domain, DomainColor, Parent. It is a member of its parent module, so it moves with it."""
    x0, y0, w, h = r.rect
    key = color(r.domain)
    data = {"Role": "Region", "Title": r.title, "Domain": r.domain, "DomainColor": key, "Parent": r.parent, **sc}
    ref = o.add("drop", master=_m("Text", stencil), page=page, x=x0 + w / 2, y=y0 + h / 2, w=w, h=h, data=data,
                cells=region_cells(key))
    o.add("set_text", shape=ref, text=r.title)
    return ref


def _owner_key(m) -> str:
    """Key of a port owner in shape_of: a module by its inst, a black box by "<parent>/<inst>" (its inst is unique only in its parent)."""
    return m.key if isinstance(m, Submodule) else m.inst


def _box(spec: SchemSpec, o: Ops, b: Submodule, page: int, stencil: str, sc: dict, color, shape_of: dict, members: list,
         link_pages) -> None:
    """A black box: a Text-master box titled "inst : module" (Shape Data Role = BlackBox, Inst, Module, Parent, Link, Params), its ports
    (Shape Data Box = inst, BoxParent = parent) against its edges, a page hyperlink for `link`. The box is made a Visio container (User.msvStructureType)
    holding its ports, and is itself a member of the parent module: dragging the box alone moves its ports and so their wires."""
    x0, y0, w, h = b.rect
    data = {"Role": "BlackBox", "Inst": b.inst, "Module": b.module, "Parent": b.parent, **sc}
    if b.link:
        data["Link"] = b.link
    if b.params:
        data["Params"] = b.params
    box = o.add("drop", master=_m("Text", stencil), page=page, x=x0 + w / 2, y=y0 + h / 2, w=w, h=h, data=data, cells=dict(BOX_CELLS))
    o.add("set_text", shape=box, text=box_text(b))
    o.add("set_user", shape=box, user={"msvStructureType": "Container"})
    members.append(box)
    own: list = []
    omit = [p.port for p in b.ports if p.hidden]
    if omit:
        o.add("set_data", shape=box, data={"Omit": ",".join(omit)})
    for p in b.ports:
        if p.hidden:
            continue
        cx, y, _ = port_xy(b, p)
        pdata = {"Port": p.port, "Dir": p.dir, "NC": "1" if p.nc else "0", "Box": b.inst, "BoxParent": b.parent, **sc}
        if p.domain:
            pdata["Domain"] = p.domain
            pdata["DomainColor"] = color(p.domain)
        ref = o.add("drop", master=_m(_port_master(p), stencil), page=page, x=cx, y=y, data=pdata)
        shape_of[("port", b.key, p.port)] = ref
        own.append(ref)
    for ref in own:
        o.add("container_add", container=box, shape=ref)
    if b.link:
        f, pg = split_link(b.link)
        if f:
            o.add("hyperlink", shape=box, page_name=pg, address=f)
        elif link_pages is None or b.link in link_pages:
            o.add("hyperlink", shape=box, page_name=b.link)


def _spine(spec, o, n, ref_of, junctions, stencil, page, sc, data, cells, dxy, sxy, vert, run) -> None:
    """A vertical trunk at n.spine_x (see the spec docstring): nodes on the spine at every sink row and at the arrival row; a node with
    >= 3 wires is a junction, a spine end with only its stub a bend; driver -> arrival node, then along the spine both ways, a stub from
    each sink row's node into its pin."""
    X = n.spine_x
    if len(n.sinks) < 2:
        raise SpecError(f"net {n.net}: a spine needs at least two sinks")
    bad = [s for s in n.sinks if vert[s]]
    if bad:
        raise SpecError(f"net {n.net}: {', '.join(bad)} is a top / bottom pin: a spine feeds side pins (use a horizontal lane for those)")
    rows: dict = {}
    for s in n.sinks:
        y = round(sxy[s][1], 6)
        if y in rows:
            raise SpecError(f"net {n.net}: {rows[y]} and {s} sit on the same row y={y:g}: a spine has one sink per row")
        rows[y] = s
    ya = round(n.lane if n.lane is not None else dxy[1], 6)
    ys = sorted(set(rows) | {ya})
    if ya in rows and ya not in (ys[0], ys[-1]):
        raise SpecError(f"net {n.net}: the driver run arrives on the middle sink row y={ya:g} (a four-way junction): "
                        f"set `lane` between two sink rows")

    def node(y):
        legs = (y != ys[0]) + (y != ys[-1]) + (y in rows) + (y == ya)
        if legs >= 3:
            ref = o.add("drop", master=_m("junction", stencil), page=page, x=X, y=y, data={"Net": n.net, **sc})
        else:
            ref = _bend(o, n, stencil, page, sc, X, y)
        junctions.append((ref, n))
        return ref

    refs = {y: node(y) for y in ys}

    def wire(a, acp, b, bcp):
        return o.add("connect", from_shape=a, from_cp=acp, to_shape=b, to_cp=bcp, data=dict(data), cells=dict(cells))

    run(ref_of(n.driver), _cp(spec, n.driver, True), refs[ya], "c", (X, ya))
    i = ys.index(ya)
    for path in (ys[i:], ys[i::-1]):                # from the arrival node up the spine, then down
        for a, b in zip(path, path[1:]):
            wire(refs[a], "c", refs[b], "c")
    for y, s in sorted(rows.items()):
        wire(refs[y], "c", ref_of(s), _cp(spec, s))


LABEL_STUB = 0.3                # a net label's stub out of the pin
LABEL_H = 0.2


def _label_pin_sides(spec: SchemSpec) -> dict:
    """{instance: {"top", "bottom"}} of the vertical-entry pins that carry a label net (their tag hangs above / below the part)."""
    out: dict = {}
    for n in spec.nets:
        if n.style != "label":
            continue
        for pin in [n.driver] + n.sinks:
            r = spec.resolve(pin)
            if r[0] == "inst" and is_vertical_entry(spec, pin):
                out.setdefault(r[1].inst, set()).add("top" if r[2].lower() == "set" else "bottom")
    return out


def label_dir(spec: SchemSpec, pin: str, driver: bool) -> tuple:
    """Unit direction a net label's stub leaves `pin` in: left / right for a side pin, up for a top pin (ff set), down for a bottom pin
    (async clr, sync-cell rst); into the module for a module port (its inner end), out of a black box for a box port (its outer end)."""
    r = spec.resolve(pin)
    if r[0] == "port":
        port, owner = r[1], r[2]
        if isinstance(owner, Submodule):
            return (-1.0, 0.0) if port.side == "left" else (1.0, 0.0)
        return (1.0, 0.0) if port.side == "left" else (-1.0, 0.0)
    inst, cp = r[1], r[2].lower()
    if is_vertical_entry(spec, pin):
        return (0.0, 1.0) if cp == "set" else (0.0, -1.0)
    x, _ = inst_pin_xy(inst, cp)
    return (-1.0, 0.0) if x < inst.at[0] else (1.0, 0.0)


def _label_net(spec, o, n, ref_of, junctions, stencil, page, sc, data, cells) -> None:
    """A label net (style: label): a stub + net-name tag at every endpoint, no wire between them. The driver's stub runs pin -> tag, a
    sink's stub tag -> pin, so the lint can follow the net from the driver's tag to every sink's tag."""
    from .spec import label_text
    text = label_text(n.net)
    col = cells["LineColor"]
    tw = max(0.5, len(text) * 0.075 + 0.2)
    for pin in [n.driver] + n.sinks:
        drv = pin == n.driver
        px, py = pin_xy(spec, pin)
        dx, dy = label_dir(spec, pin, drv)
        ex, ey = px + dx * LABEL_STUB, py + dy * LABEL_STUB
        cx, cy = ex + dx * tw / 2, ey + dy * LABEL_H / 2
        fx, fy = (0.5 - dx * 0.5, 0.5 - dy * 0.5)      # the tag's connection point faces the stub
        tag = o.add("drop", master=_m("Text", stencil), page=page, x=round(cx, 4), y=round(cy, 4), w=round(tw, 4), h=LABEL_H,
                    data={"Role": "NetLabel", "Net": n.net, "NetRole": n.role, **sc},
                    cells={"LinePattern": "1", "LineWeight": "0.5 pt", "LineColor": col, "FillPattern": "1",
                           "FillForegnd": "RGB(255,255,255)", "Char.Color": col, "Char.Size": "8 pt", "Para.HorzAlign": "1",
                           "VerticalAlign": "1", "LeftMargin": "0 in", "RightMargin": "0 in", "TopMargin": "0 in", "BottomMargin": "0 in"})
        o.add("set_text", shape=tag, text=text)
        o.add("cp_add", shape=tag, name="c", fx=fx, fy=fy)
        junctions.append((tag, n, pin))
        if drv:
            o.add("connect", from_shape=ref_of(pin), from_cp=_cp(spec, pin, True), to_shape=tag, to_cp="c", data=dict(data),
                  cells=dict(cells))
        else:
            o.add("connect", from_shape=tag, from_cp="c", to_shape=ref_of(pin), to_cp=_cp(spec, pin), data=dict(data), cells=dict(cells))


BEND = 0.04                     # size of an (invisible) bend waypoint


OPEN_COLOR = "RGB(120,120,120)"


def _open_stub(spec, o, inst, pin, why, page, stencil, sc) -> list:
    """A pin left unconnected on purpose (`open: {pin: reason}`): a short grey stub out of the pin (as a net label's stub) ending in a
    small grey "… <reason>" note, so the reader sees the pin is not forgotten. Plain shapes, not a connector: no net is drawn.
    Shape Data Role = OpenStub / OpenPin, Inst, Pin (the note also Reason)."""
    px, py = inst_pin_xy(inst, pin)
    dx, dy = label_dir(spec, f"{inst.inst}.{pin}", False)
    ex, ey = px + dx * LABEL_STUB, py + dy * LABEL_STUB
    base = {"Inst": inst.inst, "Pin": pin, **sc}
    stub = o.add("drop", master=_m("Text", stencil), page=page, x=round((px + ex) / 2, 4), y=round((py + ey) / 2, 4),
                 w=round(abs(ex - px), 4) or 0.001, h=round(abs(ey - py), 4) or 0.001, data={"Role": "OpenStub", **base},
                 cells={"LinePattern": "1", "LineWeight": "0.75 pt", "LineColor": OPEN_COLOR, "FillPattern": "0"})
    o.add("set_text", shape=stub, text="")
    text = f"… {why}"
    tw = round(max(0.3, len(text) * 0.055 + 0.1), 4)
    if dy:          # a top / bottom pin: the note above / below the stub end, centred
        cx, cy, align = ex, ey + dy * 0.09, "1"
    else:           # a side pin: the note grows away from the part, starting at the stub end
        cx, cy, align = ex + dx * tw / 2, ey, "0" if dx > 0 else "2"
    note = o.add("drop", master=_m("Text", stencil), page=page, x=round(cx, 4), y=round(cy, 4), w=tw, h=0.18,
                 data={"Role": "OpenPin", "Reason": why, **base},
                 cells={"Char.Size": "7 pt", "Char.Color": OPEN_COLOR, "Para.HorzAlign": align, "VerticalAlign": "1",
                        "LeftMargin": "0.02 in", "RightMargin": "0.02 in", "TopMargin": "0 in", "BottomMargin": "0 in"})
    o.add("set_text", shape=note, text=text)
    return [stub, note]


def _bend(o, n, stencil, page, sc, x, y) -> str:
    """An invisible bend waypoint of net n at (x, y) (Text master, Role = Bend, connection point c; its placeholder text cleared)."""
    b = o.add("drop", master=_m("Text", stencil), page=page, x=x, y=y, w=BEND, h=BEND,
              data={"Role": "Bend", "Net": n.net, **sc}, cells={"LinePattern": "0", "FillPattern": "0"})
    o.add("set_text", shape=b, text="")
    o.add("cp_add", shape=b, name="c", fx=0.5, fy=0.5)
    return b


def _chain(net, a, pts, z) -> list:
    """`pts` (bends of a -> z), checked: every piece of a -> pts -> z horizontal or vertical."""
    if not pts:
        return []
    chain = [tuple(a)] + [tuple(p) for p in pts] + [tuple(z)]
    for p, q in zip(chain, chain[1:]):
        if abs(p[0] - q[0]) > EPS and abs(p[1] - q[1]) > EPS:
            raise SpecError(f"net {net}: the run through its bends must be horizontal or vertical piece by piece; "
                            f"({p[0]:g}, {p[1]:g}) -> ({q[0]:g}, {q[1]:g}) is neither")
    return [tuple(p) for p in pts]


def _bends(n, a, z) -> list:
    """The bend points of the driver -> first-stop run a -> z: `via` as given, or `jog_x` = (jog_x, a.y), (jog_x, z.y); every piece of
    a -> bends -> z must be horizontal or vertical."""
    pts = list(n.via) if n.via else ([(n.jog_x, a[1]), (n.jog_x, z[1])] if n.jog_x is not None else [])
    return _chain(n.net, a, pts, z)


def _d(sc: dict) -> dict:
    """Optional `data=` kwarg for a drop: only when a scope is set."""
    return {"data": dict(sc)} if sc else {}


def _net(spec: SchemSpec, o: Ops, n, ref_of, junctions: list, stencil: str, page: int, sc: dict = {}) -> None:
    dxy = pin_xy(spec, n.driver)
    sxy = {s: pin_xy(spec, s) for s in n.sinks}
    vert = {s: is_vertical_entry(spec, s) for s in n.sinks}
    main = n.primary or max(n.sinks, key=lambda s: (abs(sxy[s][0] - dxy[0]), -n.sinks.index(s)))
    data = {"Net": n.net, "Role": n.role, "Primary": main, **sc}
    if n.lane is not None:
        data["Lane"] = f"{n.lane:g}"
    if n.allow_jog:
        data["AllowJog"] = "1"
    if n.spine_x is not None:
        data["Spine"] = f"{n.spine_x:g}"
    if n.qualified:
        data["Qualified"] = "1"
    cells = net_cells(n.role)

    def wire(a, acp, b, bcp):
        return o.add("connect", from_shape=a, from_cp=acp, to_shape=b, to_cp=bcp, data=dict(data), cells=dict(cells))

    dcp = _cp(spec, n.driver, True)
    if n.style == "label":
        data["Label"] = "1"
        _label_net(spec, o, n, ref_of, junctions, stencil, page, sc, data, cells)
        return

    def run(a, acp, z_ref, zcp, z_xy):
        """The driver -> first stop run, through the net's bends (jog_x / via) when it has any."""
        prev, pcp = a, acp
        for bx, by in _bends(n, dxy, z_xy):
            b = _bend(o, n, stencil, page, sc, bx, by)
            junctions.append((b, n))
            wire(prev, pcp, b, "c")
            prev, pcp = b, "c"
        wire(prev, pcp, z_ref, zcp)

    if n.spine_x is not None:
        _spine(spec, o, n, ref_of, junctions, stencil, page, sc, data, cells, dxy, sxy, vert, run)
        return
    if len(n.sinks) == 1:
        run(ref_of(n.driver), dcp, ref_of(main), _cp(spec, main), sxy[main])
        return
    ty = dxy[1] if n.lane is None else n.lane
    sign = 1.0 if sxy[main][0] >= dxy[0] else -1.0
    if sign < 0 and n.lane is None:
        raise SpecError(f"net {n.net}: the main sink {main} is left of the driver; give a lane")
    branches = []
    for s in n.sinks:
        if s == main:
            continue
        jx = round(n.taps.get(s, sxy[s][0] if vert[s] else sxy[s][0] - STUB), 4)
        if (jx - dxy[0]) * sign < 0.1 - EPS:
            raise SpecError(f"net {n.net}: the junction of {s} (x={jx:g}) is not downstream of the driver (x={dxy[0]:g}); set `taps` / `lane`")
        end_x = sxy[main][0] if vert[main] else sxy[main][0] - STUB
        if (end_x - jx) * sign < -EPS:
            raise SpecError(f"net {n.net}: the junction of {s} (x={jx:g}) is beyond the end of the trunk (x={end_x:g}); set `taps` / `primary`")
        if not vert[s] and abs(sxy[s][1] - ty) < EPS and (sxy[s][0] - sxy[main][0]) * sign < 0:
            raise SpecError(f"net {n.net}: {s} sits on the trunk row before the main sink: give a lane")
        branches.append((jx, s))
    branches.sort(key=lambda t: t[0] * sign)
    prev, prev_cp = ref_of(n.driver), dcp
    if main in n.branch_via:
        raise SpecError(f"net {n.net}: branch_via names the main sink {main} (it is on the trunk); give it for a branch")
    for k, (jx, s) in enumerate(branches):
        j = o.add("drop", master=_m("junction", stencil), page=page, x=jx, y=ty, data={"Net": n.net, **sc})
        junctions.append((j, n))
        if k == 0:
            run(prev, prev_cp, j, "c", (jx, ty))
        else:
            wire(prev, prev_cp, j, "c")
        bp, bcp = j, "c"
        for bx, by in _chain(n.net, (jx, ty), n.branch_via.get(s, []), sxy[s]):
            b = _bend(o, n, stencil, page, sc, bx, by)
            junctions.append((b, n))
            wire(bp, bcp, b, "c")
            bp, bcp = b, "c"
        wire(bp, bcp, ref_of(s), _cp(spec, s))
        prev, prev_cp = j, ("r" if sign > 0 else "c")
    wire(prev, prev_cp, ref_of(main), _cp(spec, main))
