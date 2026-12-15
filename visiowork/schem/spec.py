"""Schematic spec (a first-draft description the agent writes; not a golden file).

title?:    page heading (centred above the modules; plain text, not linted)
modules:   [{inst, title?, rect:[x, y, w, h] (lower-left + size, inch), domain_hint?, domain? (tint of the container; default: the
             domain of its own ports and components when they all carry the same one; when they carry more than one distinct domain
             (e.g. a top whose ports span clk_s and clk_d) the container is neutral (DomainColor `none`), so a single-domain
             sub-module drawn inside it keeps a visible tint of its own; `domain: none` forces the neutral fill), notes?: [str] (small text at the container bottom, in the domain colour),
             ports:[{port, dir: in|out|inout, side: left|right, pos (absolute y of the port centre), nc?, hidden?, domain?}],
             expand?: [RTL sub-module instances of this module whose contents are drawn flattened in it]}]
instances: [{inst, master (stencil master or preset, e.g. AND2 / DFF / SYNC2), preset?, props{}, at:[x, y] (centre),
             domain?, module?}]
submodules: [{inst, module (RTL module name), parent (the enclosing module's inst), rect:[x, y, w, h], ports (module port syntax),
             link? (page name in this document, or "<file>.vsdx#<page>"), params? (text under the title)}]: a BLACK BOX, an instance
             of an RTL sub-module drawn as one box "inst : module" inside its parent (nothing inside it). A box is identified by
             (parent, inst): RTL instance names are unique only within their parent, so two boxes may share an inst under different
             parents. Nets reach its ports as "<parent>/<inst>.<port>" (always valid) or "<inst>.<port>" (only when no other box has
             that inst), always from outside (an input port is only a sink, an output port only a driver).
regions:   [{title, rect:[x, y, w, h], domain, parent? (the enclosing module's inst; default: the innermost module whose rect holds
             the region)}]: a DOMAIN REGION, a dashed box tinted in its domain colour with its title top-left (the look of a module
             container of that domain), drawn inside its parent behind the parent's ports and components. Use it when ONE RTL module
             holds logic of two clocks (e.g. "source side (clk_s)" / "destination side (clk_d)") and the halves are not RTL
             instances. A region is only a picture: it is not a container, carries no Inst, takes no part in the RTL cross-check or in
             module membership; the components and ports drawn on it stay members of the real module (give them `module:` as usual).
nets:      [{net, driver: "<inst>.<pin>" or "<module>.<port>", sinks:[...], role?: reset|clock|enable|cdc|data (line colour; default:
             a net named *rst* is reset, *clk* is clock, anything else data),
             primary? (the sink the trunk runs on to; default the farthest sink), lane? (absolute y of the trunk the
             junctions sit on; default the driver pin's y), allow_jog? (true = the main sink is meant to sit on another row than
             the driver: no straight-line warning), qualified? (true = a qualified-data CDC crossing: the source register is held
             stable until a synchronized event tells the destination to load it, and the destination reads it directly; the
             crossing is not required to enter a sync cell, a qualified net that does not cross domains is warned about; the line
             colour stays the role's), taps? {<sink>: x} (where the junction of a branch sits on the trunk; default
             0.25 in before a side pin / exactly at the X of a top / bottom pin), jog_x? (the run from the driver to the first junction
             -- or a one-sink wire -- climbs at this x: bends at (jog_x, driver row) and (jog_x, trunk / sink row)), via? [[x, y], ...]
             (the same run through explicit bends; every piece horizontal or vertical; not together with jog_x)}]
branch_via: {<sink>: [[x, y], ...]} (a multi-sink net on a horizontal trunk): the connector from that sink's junction to the sink goes
through these bends (the same invisible waypoints as `via`), every piece horizontal or vertical and the first bend aligned with the
junction; e.g. a branch that must go back around a black box to a gate left of it. Not for the main sink.
spine_x: X (a net feeding a COLUMN of side pins, e.g. the clk pins of stacked flip-flops): the trunk runs vertically at X instead of
along a row; one junction per sink row at (X, pin row) with a straight stub into the pin. The run from the driver arrives at the spine on
its own row, or on `lane` when given (reached through `jog_x` / `via` bends). A spine end that only turns into its stub is a bend, not
a dot. Every sink must be a side pin (top / bottom pins stay on a horizontal lane), one sink per row, and the arrival row must not be
a middle sink row (that would be a four-way junction).
style: label (dense pages: clocks / resets as NET LABELS, not wires): no wire joins the endpoints; every endpoint (driver and each sink)
gets a straight 0.3 in stub out of its pin in the pin's direction (left / right for side pins, up for a top pin, down for a bottom pin,
into the module for a module port, out of a black box for a box port) ending in a small tag with the net name in the role colour
(Text shape, Shape Data Role = NetLabel, Net). The lint still treats the net as connected. One name is one net: two label nets whose
tags would read the same in one top module (the outermost module holding the pins) are refused, and a label net may not span two top
modules (comparison pages stack two IPs: each has its own `clk @A` / `clk @B`); a label net takes no lane / taps / via / jog_x / spine_x.
A bend (jog_x / via) is an invisible waypoint shape (Text master, Shape Data Role = Bend, connection point `c`) the net's connectors
are glued through, so each piece is a straight connector between two aligned points and Visio cannot move the climb; it is not a
junction (no dot, not counted as a branch).
A net with one sink is one dynamic connector. A net with several sinks is driver -> junction -> ... -> main sink along a trunk, with one
junction (our junction master, placed on aligned coordinates) per other sink and a dynamic connector from it into that sink; every wire
is a Visio dynamic connector glued pin <-> junction, so Visio re-routes it when a component moves.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Optional

import yaml


class SpecError(ValueError):
    pass


@dataclass
class Port:
    port: str
    dir: str
    side: str
    pos: float
    nc: bool = False
    hidden: bool = False
    domain: Optional[str] = None


@dataclass
class Module:
    inst: str
    rect: tuple            # x, y, w, h
    ports: list = field(default_factory=list)
    title: Optional[str] = None
    domain_hint: Optional[str] = None
    domain: Optional[str] = None
    notes: list = field(default_factory=list)
    expand: list = field(default_factory=list)


@dataclass
class Submodule:
    """A black box: an instance of an RTL sub-module drawn as one box inside its parent module (ports only, no content)."""
    inst: str
    module: str
    parent: str
    rect: tuple            # x, y, w, h
    ports: list = field(default_factory=list)
    link: Optional[str] = None
    params: Optional[str] = None

    @property
    def key(self) -> str:
        """"<parent>/<inst>": what identifies a box (inst alone is unique only within the parent)."""
        return f"{self.parent}/{self.inst}"


_LINK_FILE = re.compile(r"^([^#]*\.vsdx)#([^#]+)$", re.IGNORECASE)


def split_link(link: str) -> tuple:
    """(file, page) of a black-box link: ("", page) for a page of this document, ("x.vsdx", page) for `x.vsdx#page`."""
    m = _LINK_FILE.match(link)
    return (m.group(1), m.group(2)) if m else ("", link)


def _check_link(owner: str, link: str) -> None:
    ok = bool(link.strip()) and ("#" not in link or bool(_LINK_FILE.match(link)))
    if ok and "#" in link:
        f, pg = split_link(link)
        ok = bool(f[:-5].strip()) and bool(pg.strip())
    if not ok:
        raise SpecError(f"submodule {owner}: link must be a page name or <file>.vsdx#<page>, got {link!r}")


@dataclass
class Region:
    """A tinted, titled box inside a module for one clock-domain part of it that is not an RTL instance (a picture only)."""
    title: str
    rect: tuple            # x, y, w, h
    domain: str
    parent: Optional[str] = None


@dataclass
class Instance:
    inst: str
    master: str
    at: tuple
    props: dict = field(default_factory=dict)
    domain: Optional[str] = None
    module: Optional[str] = None
    preset: Optional[str] = None
    open: dict = field(default_factory=dict)    # pin -> reason: a pin left unconnected ON PURPOSE (drawn as a stub ending in "…")


@dataclass
class Label:
    text: str
    at: tuple
    role: Optional[str] = None
    size: float = 8.0
    w: float = 1.2
    align: str = "center"


@dataclass
class Net:
    net: str
    driver: str
    sinks: list
    primary: Optional[str] = None
    role: Optional[str] = None      # filled by SchemSpec.from_dict (explicit, else inferred)
    lane: Optional[float] = None
    taps: dict = field(default_factory=dict)
    allow_jog: bool = False
    qualified: bool = False
    via: list = field(default_factory=list)   # [(x, y)] bends of the driver -> first junction run (or of a one-sink wire)
    jog_x: Optional[float] = None             # shorthand: climb at this x from the driver row to the trunk / sink row
    spine_x: Optional[float] = None           # vertical trunk at this x: one junction per sink row, a stub into each side pin
    style: Optional[str] = None               # None / "wire" = drawn as wires; "label" = a net-name tag on a stub at every endpoint
    branch_via: dict = field(default_factory=dict)   # {sink: [(x, y)]} bends of the connector from that sink's junction to the sink


ROLES = ("reset", "clock", "enable", "cdc", "data")


def infer_role(net: str) -> str:
    """Default role: a net named *rst* is reset, *clk* is clock, everything else data."""
    n = net.lower()
    if "rst" in n:
        return "reset"
    if "clk" in n:
        return "clock"
    return "data"


@dataclass
class SchemSpec:
    modules: list
    instances: list
    nets: list
    grid: float = 0.2
    title: Optional[str] = None
    labels: list = field(default_factory=list)
    submodules: list = field(default_factory=list)
    regions: list = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "SchemSpec":
        try:
            mods = []
            for m in d.get("modules") or []:
                mods.append(Module(str(m["inst"]), _rect("module", m), _ports(m), m.get("title"), m.get("domain_hint"), m.get("domain"),
                                   [str(x) for x in m.get("notes") or []], [str(x) for x in m.get("expand") or []]))
            subs = []
            for b in d.get("submodules") or []:
                link = b.get("link")
                subs.append(Submodule(str(b["inst"]), str(b["module"]), str(b["parent"]), _rect("submodule", b), _ports(b),
                                      None if link is None else str(link), None if b.get("params") is None else str(b["params"])))
            insts = [Instance(str(i["inst"]), str(i["master"]), tuple(float(v) for v in i["at"]),
                              {str(k): str(v) for k, v in (i.get("props") or {}).items()},
                              i.get("domain"), i.get("module"), i.get("preset"), _open(i)) for i in d.get("instances") or []]
            nets = [Net(str(n["net"]), str(n["driver"]), [str(s) for s in n.get("sinks") or []], n.get("primary"), n.get("role"),
                        None if n.get("lane") is None else float(n["lane"]), {str(k): float(v) for k, v in (n.get("taps") or {}).items()}, bool(n.get("allow_jog", False)),
                        bool(n.get("qualified", False)), _via(n), None if n.get("jog_x") is None else float(n["jog_x"]),
                        None if n.get("spine_x") is None else float(n["spine_x"]),
                        None if n.get("style") is None else str(n["style"]),
                        {str(k): _via({"net": n.get("net"), "via": v}) for k, v in (n.get("branch_via") or {}).items()})
                    for n in d.get("nets") or []]
            regs = [Region(str(r["title"]), _rect("region", {**r, "inst": r["title"]}), str(r["domain"]),
                           None if r.get("parent") is None else str(r["parent"])) for r in d.get("regions") or []]
        except KeyError as e:
            raise SpecError(f"missing field {e}") from None
        labels = [Label(str(x["text"]), tuple(float(v) for v in x["at"]), x.get("role"), float(x.get("size", 8)),
                        float(x.get("w", 1.2)), str(x.get("align", "center"))) for x in d.get("labels") or []]
        s = cls(mods, insts, nets, float(d.get("grid", 0.2)), None if d.get("title") is None else str(d["title"]), labels, subs, regs)
        s.validate()
        return s

    # ---- lookups
    def module(self, name):
        return next((m for m in self.modules if m.inst == name), None)

    def submodule(self, name):
        """A black box by "<parent>/<inst>", or by "<inst>" when no other box has that inst (None if unknown; SpecError if ambiguous)."""
        if "/" in name:
            return next((b for b in self.submodules if b.key == name), None)
        hits = [b for b in self.submodules if b.inst == name]
        if len(hits) > 1:
            raise SpecError(f"black box {name!r} is ambiguous ({', '.join(b.key for b in hits)}): write <parent>/<inst>.<port>")
        return hits[0] if hits else None

    def instance(self, name):
        return next((i for i in self.instances if i.inst == name), None)

    def top_of(self, pin: str):
        """The top-level module (the outermost `modules:` entry whose rect holds it) of the module a pin belongs to."""
        r = self.resolve(pin)
        if r[0] == "port":
            mod = self.module(r[2].parent) if isinstance(r[2], Submodule) else r[2]
        else:
            mod = self.module(r[1].module) if r[1].module else None
        if mod is None:
            return None
        outer = [m for m in self.modules if _inside(mod.rect, m.rect)]
        return max(outer, key=lambda m: m.rect[2] * m.rect[3]).inst

    def resolve(self, pin: str):
        """('inst', Instance, pin) or ('port', Port, Module | Submodule) for "<owner>.<pin>" (owner may contain dots)."""
        if "." not in pin:
            raise SpecError(f"pin {pin!r} must be <inst>.<pin>")
        owner, p = pin.rsplit(".", 1)
        i = self.instance(owner)
        if i is not None:
            return "inst", i, p
        m = self.module(owner) or self.submodule(owner)
        if m is not None:
            for port in m.ports:
                if port.port == p:
                    return "port", port, m
            raise SpecError(f"module {owner} has no port {p!r}")
        raise SpecError(f"unknown instance or module {owner!r} in {pin!r}")

    def validate(self) -> None:
        # a box is identified by (parent, inst): the same inst may appear under different parents, never twice under one
        keys = [b.key for b in self.submodules]
        if len(keys) != len(set(keys)):
            raise SpecError(f"duplicate submodules: {sorted({k for k in keys if keys.count(k) > 1})}")
        names = [m.inst for m in self.modules] + [i.inst for i in self.instances] + sorted({b.inst for b in self.submodules})
        if len(names) != len(set(names)):
            raise SpecError(f"duplicate inst names: {sorted({n for n in names if names.count(n) > 1})}")
        for m in self.modules + self.submodules:
            if len({p.port for p in m.ports}) != len(m.ports):
                raise SpecError(f"{'submodule' if m in self.submodules else 'module'} {m.inst}: duplicate port")
            for p in m.ports:
                if p.dir not in ("in", "out", "inout"):
                    raise SpecError(f"{m.inst}.{p.port}: dir must be in|out|inout")
                if p.side not in ("left", "right"):
                    raise SpecError(f"{m.inst}.{p.port}: side must be left|right")
                if (p.dir == "in" and p.side != "left") or (p.dir == "out" and p.side != "right"):
                    raise SpecError(f"{m.inst}.{p.port}: an {p.dir} port sits on the "
                                    f"{'left' if p.dir == 'in' else 'right'} edge")
        for b in self.submodules:
            par = self.module(b.parent)
            if par is None:
                raise SpecError(f"submodule {b.inst}: unknown parent module {b.parent!r}")
            if not _inside(b.rect, par.rect):
                raise SpecError(f"submodule {b.inst}: rect must lie inside its parent {b.parent}")
            if b.link is not None:
                _check_link(b.inst, b.link)
            if b.inst in par.expand:
                raise SpecError(f"submodule {b.inst}: also listed in {b.parent}'s expand (a sub-IP is a black box or expanded, not both)")
        for r in self.regions:
            if r.parent is None:
                r.parent = _innermost(self.modules, r.rect)
                if r.parent is None:
                    raise SpecError(f"region {r.title!r}: rect must lie inside a module (or name its `parent`)")
            par = self.module(r.parent)
            if par is None:
                raise SpecError(f"region {r.title!r}: unknown parent module {r.parent!r}")
            if not _inside(r.rect, par.rect):
                raise SpecError(f"region {r.title!r}: rect must lie inside its parent {r.parent}")
        on_net = {p.lower() for n in self.nets for p in [n.driver] + n.sinks}
        for i in self.instances:
            if i.open:
                from .build import part_pins            # the pins a part draws depend on its master / props
                pins = part_pins(i.preset or i.master, i.props)
                if pins is None:
                    raise SpecError(f"{i.inst}: open is for a gate / flip-flop / sync cell pin")
                for pin in i.open:
                    if pin not in pins[0] + pins[1]:
                        raise SpecError(f"{i.inst}: open pin {pin!r} is not a pin it draws ({', '.join(pins[0] + pins[1])})")
                    if f"{i.inst}.{pin}".lower() in on_net:
                        raise SpecError(f"{i.inst}.{pin}: listed in open but also on a net (open is for a pin left unconnected)")
            if i.module is not None and any(i.module in (b.inst, b.key) for b in self.submodules):
                raise SpecError(f"{i.inst}: {i.module!r} is a black box (submodule): nothing is drawn inside it")
            if i.module is not None and self.module(i.module) is None:
                raise SpecError(f"{i.inst}: unknown module {i.module!r}")
        for lb in self.labels:
            if lb.role is not None and lb.role not in ROLES:
                raise SpecError(f"label {lb.text!r}: role must be one of {'|'.join(ROLES)}")
            if lb.align not in ("left", "center", "right"):
                raise SpecError(f"label {lb.text!r}: align must be left|center|right")
        seen = set()
        for n in self.nets:
            if n.net in seen:
                raise SpecError(f"duplicate net {n.net}")
            seen.add(n.net)
            if n.role is not None and n.role not in ROLES:
                raise SpecError(f"net {n.net}: role must be one of {'|'.join(ROLES)}")
            if n.role is None:
                n.role = infer_role(n.net)
            if not n.sinks:
                raise SpecError(f"net {n.net}: no sinks")
            for pin in [n.driver] + n.sinks:
                r = self.resolve(pin)
                if r[0] == "port" and (r[1].hidden or r[1].nc):
                    raise SpecError(f"net {n.net}: port {pin} is hidden/NC and cannot be wired")
                if r[0] == "port" and isinstance(r[2], Submodule):     # a box is wired from outside only
                    if pin == n.driver and r[1].dir == "in":
                        raise SpecError(f"net {n.net}: {pin} is an input of black box {r[2].inst}: it cannot drive a net")
                    if pin != n.driver and r[1].dir == "out":
                        raise SpecError(f"net {n.net}: {pin} is an output of black box {r[2].inst}: it can only drive a net")
            if n.primary is not None and n.primary not in n.sinks:
                raise SpecError(f"net {n.net}: primary {n.primary!r} is not one of its sinks")
            if n.style not in (None, "wire", "label"):
                raise SpecError(f"net {n.net}: style must be wire | label, got {n.style!r}")
            for k in n.branch_via:
                if k not in n.sinks:
                    raise SpecError(f"net {n.net}: branch_via names {k!r}, which is not one of its sinks")
            if n.branch_via and (n.style == "label" or n.spine_x is not None):
                raise SpecError(f"net {n.net}: branch_via applies to a net drawn with a horizontal trunk (not with "
                                f"{'style: label' if n.style == 'label' else 'spine_x'})")
            if n.style == "label":
                given = [k for k, v in (("lane", n.lane), ("taps", n.taps), ("via", n.via), ("jog_x", n.jog_x), ("spine_x", n.spine_x))
                         if v not in (None, {}, [])]
                if given:
                    raise SpecError(f"net {n.net}: a label net has no trunk, so {', '.join(given)} does not apply")
            if n.via and n.jog_x is not None:
                raise SpecError(f"net {n.net}: give `jog_x` or `via`, not both")
            for t in n.taps:
                if t not in n.sinks:
                    raise SpecError(f"net {n.net}: taps names {t!r}, which is not one of its sinks")
        shown: dict = {}
        for n in self.nets:                     # a label is read by its text: within one top module one name is one net
            if n.style == "label":
                tops = {self.top_of(p) for p in [n.driver] + n.sinks}
                if len(tops) > 1:
                    raise SpecError(f"net {n.net}: a label net connects pins of one top module only, but its pins are in "
                                    f"{', '.join(sorted(str(t) for t in tops))}: give each top module its own net")
                key = (label_text(n.net), tops.pop())
                if key in shown:
                    raise SpecError(f"nets {shown[key]!r} and {n.net!r} would both be labelled {key[0]!r} in top module {key[1]}: "
                                    f"one name is one net (put every pin of it in one net's sinks, or rename one)")
                shown[key] = n.net


EPS = 1e-6


def _inside(r: tuple, outer: tuple) -> bool:
    x, y, w, h = r
    px, py, pw, ph = outer
    return x >= px - EPS and y >= py - EPS and x + w <= px + pw + EPS and y + h <= py + ph + EPS


def _innermost(modules: list, rect: tuple):
    """Inst of the smallest module whose rect holds `rect` (None if none does)."""
    hits = [m for m in modules if _inside(rect, m.rect)]
    return min(hits, key=lambda m: m.rect[2] * m.rect[3]).inst if hits else None


def _rect(what: str, d: dict) -> tuple:
    r = tuple(float(v) for v in d["rect"])
    if len(r) != 4 or r[2] <= 0 or r[3] <= 0:
        raise SpecError(f"{what} {d['inst']}: rect must be [x, y, w, h] with w,h > 0")
    return r


def label_text(net: str) -> str:
    """The text of a net label: the net name without a trailing " [...]" qualifier or " @scope" suffix."""
    t = re.sub(r"\s*@\S+$", "", net)
    return re.sub(r"\s*\[.*\]$", "", t).strip()


def _open(i: dict) -> dict:
    """`open: {pin: reason}` of an instance: each pin left unconnected on purpose needs a reason (it is drawn next to the pin)."""
    o = i.get("open")
    if o is None:
        return {}
    if not isinstance(o, dict):
        raise SpecError(f"{i.get('inst')}: open must map each unconnected pin to its reason, e.g. open: {{d: \"next-state logic not drawn\"}}")
    out = {}
    for k, v in o.items():
        if not isinstance(v, str) or not v.strip():
            raise SpecError(f"{i.get('inst')}.{k}: open needs a reason (why the pin is not drawn), e.g. \"next-state logic not drawn\"")
        out[str(k).lower()] = v.strip()
    return out


def _via(n: dict) -> list:
    out = []
    for v in n.get("via") or []:
        if not isinstance(v, (list, tuple)) or len(v) != 2:
            raise SpecError(f"net {n.get('net')}: via must be a list of [x, y] points, got {v!r}")
        out.append((float(v[0]), float(v[1])))
    return out


def _ports(d: dict) -> list:
    return [Port(str(p["port"]), str(p["dir"]), str(p["side"]), float(p["pos"]), bool(p.get("nc", False)), bool(p.get("hidden", False)),
                 p.get("domain")) for p in d.get("ports") or []]


def translate(sp: SchemSpec, dx: float, dy: float) -> SchemSpec:
    """A new spec with every absolute coordinate shifted by (dx, dy) inches: module rect x/y (w/h are sizes), port `pos` (absolute y),
    instance `at`, label `at`, region rect x/y, net `lane` / `via` / `jog_x` / `spine_x` / `branch_via` (absolute y) and net `taps` x values; black boxes like modules. Names, sizes and grid are
    unchanged."""
    mods = [replace(m, rect=(m.rect[0] + dx, m.rect[1] + dy, m.rect[2], m.rect[3]),
                    ports=[replace(p, pos=p.pos + dy) for p in m.ports]) for m in sp.modules]
    subs = [replace(b, rect=(b.rect[0] + dx, b.rect[1] + dy, b.rect[2], b.rect[3]),
                    ports=[replace(p, pos=p.pos + dy) for p in b.ports]) for b in sp.submodules]
    insts = [replace(i, at=(i.at[0] + dx, i.at[1] + dy)) for i in sp.instances]
    labels = [replace(lb, at=(lb.at[0] + dx, lb.at[1] + dy)) for lb in sp.labels]
    regs = [replace(r, rect=(r.rect[0] + dx, r.rect[1] + dy, r.rect[2], r.rect[3])) for r in sp.regions]
    nets = [replace(n, lane=None if n.lane is None else n.lane + dy, taps={k: v + dx for k, v in n.taps.items()},
                    via=[(x + dx, y + dy) for x, y in n.via], jog_x=None if n.jog_x is None else n.jog_x + dx,
                    spine_x=None if n.spine_x is None else n.spine_x + dx,
                    branch_via={k: [(x + dx, y + dy) for x, y in v] for k, v in n.branch_via.items()}) for n in sp.nets]
    out = replace(sp, modules=mods, instances=insts, nets=nets, labels=labels, submodules=subs, regions=regs)
    bad = off_page(out)
    if bad:
        raise SpecError(f"offset {dx:g},{dy:g} puts {', '.join(bad)} off page (x or y < 0)")
    return out


def off_page(sp: SchemSpec) -> list:
    """Descriptions of every module rect / instance / label whose lower-left (or centre) has x<0 or y<0."""
    bad = [f"module {m.inst}" for m in sp.modules if m.rect[0] < 0 or m.rect[1] < 0]
    bad += [f"submodule {b.inst}" for b in sp.submodules if b.rect[0] < 0 or b.rect[1] < 0]
    bad += [f"region {r.title!r}" for r in sp.regions if r.rect[0] < 0 or r.rect[1] < 0]
    bad += [f"instance {i.inst}" for i in sp.instances if i.at[0] < 0 or i.at[1] < 0]
    bad += [f"label {lb.text!r}" for lb in sp.labels if lb.at[0] < 0 or lb.at[1] < 0]
    return bad


def load_spec(path: str) -> SchemSpec:
    with open(path, encoding="utf-8") as f:
        return SchemSpec.from_dict(yaml.safe_load(f))
