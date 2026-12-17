"""House-style defaults for a waveform whose source leaves the look open (issue #26): the reference pulse-sync page, applied by
`wave import` unless `--plain`.

* Clock domains: a clock lane (any p / n / P / N cell) is its own domain. Another lane belongs to the
  clock whose name token it carries (clk_a -> pulse_a, rst_a_n, toggle_a; clk_s -> nrz_s), else to the only clock with its period.
* Groups (only when no lane is grouped and there are >= 2 domains): one group per domain, in order of first appearance, lanes made
  contiguous, each group in the reference order clock, reset, the rest as given (lanes of no domain go ungrouped at the end). Two domains are "source" / "destination", unless each domain's lanes
  all sit under one RTL scope of their own (VCD paths ...u_master.x / ...u_slave.y: "master" / "slave"); more domains are named
  after their clock. Label colours blue, green, ... (theme `wave.group_palette`) for groups without one.
* Roles: clock, reset (name rst* / reset*), and with >= 2 domains: the first data lane of the first (source) domain is the trigger
  `input`, its other data lanes are `cdc` (the register that crosses), data lanes of the other domains are `sync` (synchronized
  copies) except the last data lane of the last domain, the `output`; one domain only: plain `data`. An explicit lane `role`
  (WaveDrom key, or `--roles NAME=ROLE`) always wins.
* Colours (theme `wave.roles`): input orange bold, cdc blue bold, sync blue, output red bold, the rest black. Inferred roles colour
  lanes only when the source colours no lane at all (an author who coloured anything keeps their look); an explicit role colours
  its lane unless that lane has its own colour.
* Reset spans: a span that names only reset lanes covers the whole clock-domain (innermost) group of each (unless `exact: true`; a
  reset that holds one value for the whole window is not widened). With
  `reset_spans=True` (VCD import), every window in which a reset lane is asserted (active low when its name ends in n) becomes such a
  span, colour `wave.reset_span`, label "reset".
"""
from __future__ import annotations

import re
from typing import Optional

from .color import norm_color, theme
from .model import Lane, Span, WaveDoc, lane_path, span_lane_index, cell_spans

ROLES = ("clock", "reset", "input", "output", "cdc", "sync", "data", "request")   # request: the cause a page explains (W014; no colour)
_CLOCK_CELLS = set("pnPN")


def is_clock(ln: Lane) -> bool:
    """A lane drawn as a clock (p / n / P / N cells; a VCD `--clocks` lane is drawn that way). The name alone does not make a clock
    (clk_en is an enable)."""
    return any(c.value in _CLOCK_CELLS for c in ln.cells)


def is_reset(ln: Lane) -> bool:
    return bool(re.match(r"(a?rst|reset)", ln.name.lower())) and not is_clock(ln)


def _clock_token(name: str) -> Optional[str]:
    """"a" for clk_a / clka / a_clk / aclk; None for anything that is not named like a clock (plain "clk" has no token: "")."""
    n = name.lower()
    m = re.fullmatch(r"clk_?([a-z0-9]*)", n) or re.fullmatch(r"([a-z0-9]*?)_?clk", n)
    return m.group(1) if m else None


def _tokens(name: str) -> list:
    return [t for t in re.split(r"[_\W]+", name.lower()) if t]


def lane_domains(doc: WaveDoc) -> dict:
    """{lane name: domain (its clock lane's name)} for every lane whose domain can be told."""
    clocks = [ln for ln in doc.lanes if is_clock(ln)]
    out = {ln.name: ln.name for ln in clocks}
    by_tok: dict = {}
    for ln in clocks:
        t = _clock_token(ln.name)
        if t:
            by_tok.setdefault(t, []).append(ln.name)
    for ln in doc.lanes:
        if ln.name in out:
            continue
        hits = {c for t in _tokens(ln.name) for c in by_tok.get(t, [])}
        if len(hits) == 1:
            out[ln.name] = hits.pop()
            continue
        if ln.async_:
            continue
        same = [c.name for c in clocks if c.period == ln.period]
        if len(same) == 1 and len({c.period for c in clocks}) == len(clocks):
            out[ln.name] = same[0]
    return out


def _domain_order(doc: WaveDoc, dom: dict) -> list:
    seen: list = []
    for ln in doc.lanes:
        d = dom.get(ln.name)
        if d is not None and d not in seen:
            seen.append(d)
    return seen


def infer_roles(doc: WaveDoc) -> dict:
    """{lane name: role}: explicit `role` first, else clock / reset / input / cdc / sync / output / data (module docstring)."""
    dom = lane_domains(doc)
    order = _domain_order(doc, dom)
    roles: dict = {}
    for ln in doc.lanes:
        roles[ln.name] = "clock" if is_clock(ln) else "reset" if is_reset(ln) else "data"
    if len(order) >= 2:
        data = {d: [ln.name for ln in doc.lanes if dom.get(ln.name) == d and roles[ln.name] == "data"] for d in order}
        src, last = order[0], order[-1]
        for i, n in enumerate(data[src]):
            roles[n] = "input" if i == 0 else "cdc"
        for d in order[1:]:
            for n in data[d]:
                roles[n] = "sync"
        if data[last]:
            roles[data[last][-1]] = "output"
    for ln in doc.lanes:
        if ln.role:
            roles[ln.name] = ln.role
    return roles


def _group_titles(doc: WaveDoc, dom: dict, order: list) -> dict:
    scopes = {}
    for d in order:
        parents = {(ln.src or "").split(".")[-2] if (ln.src or "").count(".") >= 1 else "" for ln in doc.lanes if dom.get(ln.name) == d}
        scopes[d] = parents.pop() if len(parents) == 1 else ""
    if all(scopes.values()) and len(set(scopes.values())) == len(order):
        return {d: re.sub(r"^u_", "", scopes[d]) or scopes[d] for d in order}
    if len(order) == 2:
        return {order[0]: "source", order[1]: "destination"}
    return {d: d for d in order}


def group_by_domain(doc: WaveDoc) -> bool:
    """Default clock-domain groups (module docstring); False (nothing done) when a lane is grouped or there are < 2 domains."""
    if any(ln.group for ln in doc.lanes):
        return False
    dom = lane_domains(doc)
    order = _domain_order(doc, dom)
    if len(order) < 2:
        return False
    title = _group_titles(doc, dom, order)
    rank = lambda ln: 0 if is_clock(ln) else 1 if is_reset(ln) else 2     # reference order in a group: clock, reset, the rest
    lanes = [ln for d in order for ln in sorted((x for x in doc.lanes if dom.get(x.name) == d), key=rank)]
    lanes += [ln for ln in doc.lanes if ln.name not in dom]
    for ln in lanes:
        if ln.name in dom:
            ln.group = [title[dom[ln.name]]]
    doc.lanes = lanes
    pal = theme()["group_palette"]
    for i, d in enumerate(order):
        doc.group_colors.setdefault(title[d], norm_color(pal[i % len(pal)]))
    return True


def colour_by_role(doc: WaveDoc, roles: dict) -> list:
    """Colour / weight lanes by role (module docstring); returns [(lane, role)] of the lanes it styled."""
    table = theme()["roles"]
    authored = any(ln.color or ln.weight for ln in doc.lanes)
    done = []
    for ln in doc.lanes:
        r = roles.get(ln.name)
        if r not in table or ln.color or ln.weight or (authored and not ln.role):
            continue
        ln.color = norm_color(table[r]["color"])
        w = table[r].get("weight")
        ln.weight = None if w in (None, 1) else float(w)
        done.append((ln.name, r))
    return done


def _assert_level(name: str) -> str:
    return "0" if name.lower().endswith("n") else "1"


def _int(x):
    return int(x) if float(x).is_integer() else x


def reset_windows(doc: WaveDoc, roles: dict) -> list:
    """A span (lanes = [the reset lane]) per window in which a reset lane is asserted, in base units."""
    out = []
    for ln in doc.lanes:
        if roles.get(ln.name) != "reset" or not ln.cells:
            continue
        on = _assert_level(ln.name)
        start = 0 if (ln.lead if ln.phase > 0 and ln.lead else ln.cells[0].value) == on else None
        spans = cell_spans(ln)
        for k, c in enumerate(ln.cells):
            t = spans[k][0]
            if c.value == on and start is None:
                start = t
            elif c.value != on and start is not None:
                if t > start:
                    out.append(Span([lane_path(ln)], _int(start), _int(t), "reset", theme()["reset_span"]))
                start = None
        if start is not None:
            out.append(Span([lane_path(ln)], start, _int(spans[-1][1]), "reset", theme()["reset_span"]))
    return out


def _moves(ln: Lane) -> bool:
    """The lane changes value inside the window (a reset that never moves holds one value: one run cell, or one level throughout)."""
    vals = {c.value for c in ln.cells if c.value != "."}
    return len(vals) > 1 or bool(ln.lead and vals and ln.lead not in vals)


def widen_reset_spans(doc: WaveDoc, roles: dict) -> None:
    """A span that names only reset lanes covers the whole clock-domain group of those lanes (the INNERMOST group: in a page of IP
    blocks split into domain groups, the reset's domain, never the whole block), unless `exact`. A reset lane that holds one value for
    the whole window has no assertion to mark across its domain: a span on it is a note on that lane and covers its row only."""
    for s in doc.spans:
        if s.exact:
            continue
        idx = span_lane_index(doc, s)
        if not idx or any(roles.get(doc.lanes[i].name) != "reset" for i in idx):
            continue
        if not any(_moves(doc.lanes[i]) for i in idx):
            continue
        groups = [doc.lanes[i].group for i in idx if doc.lanes[i].group]
        if not groups:
            continue
        lanes = [lane_path(ln) for i, ln in enumerate(doc.lanes) if ln.group in groups or i in idx]
        if lanes != [lane_path(doc.lanes[i]) for i in idx]:
            s.lanes, s.widened = lanes, True


def apply_roles(doc: WaveDoc, specs: list) -> None:
    """`name=role` per lane (lane name or full VCD path). Raises ValueError."""
    for spec in specs:
        name, sep, role = spec.partition("=")
        if not name or not sep or role not in ROLES:
            raise ValueError(f"--roles entry {spec!r}: expected name=role, role one of {' '.join(ROLES)}")
        hit = [ln for ln in doc.lanes if name in (ln.name, ln.src)]
        if not hit:
            raise ValueError(f"--roles: no lane named {name!r}")
        for ln in hit:
            ln.role = role


def apply_defaults(doc: WaveDoc, reset_spans: bool = False) -> list:
    """Every default above, in place; returns report lines (the inferred roles and groups) for the agent to check or override."""
    grouped = group_by_domain(doc)
    roles = infer_roles(doc)
    styled = colour_by_role(doc, roles)
    if reset_spans:
        doc.spans.extend(reset_windows(doc, roles))
    widen_reset_spans(doc, roles)
    rep = []
    if grouped:
        rep.append("default style: groups " + ", ".join(f"{g} = {', '.join(ln.name for ln in doc.lanes if ln.group[:1] == [g])}"
                                                       for g in dict.fromkeys(ln.group[0] for ln in doc.lanes if ln.group)))
    if styled:
        rep.append("default style: roles " + ", ".join(f"{n} {r}" for n, r in styled)
                   + " (override with a lane `role` / --roles NAME=ROLE, or draw plain with --plain)")
    return rep
