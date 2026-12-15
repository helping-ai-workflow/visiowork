"""`python -m visiowork masters`: the schematic masters/presets a spec may use, generated from stencil/src/*.yaml
and schem/build.py's pin geometry (so it never drifts). Pin offsets are (dx, dy) in inches from the instance centre."""
from __future__ import annotations

import re

from visiowork.schem import build
from visiowork.schem.spec import Instance, SpecError
from visiowork.stencil.build import expand, load_sources

_SCHEM = ("gate", "ff", "sync_cell", "port", "junction", "Module")


def _pins(m) -> str:
    names = [c.name for c in m.cps]
    out = []
    for fam, pat in (("in", r"in\d+"), ("t", r"t\d+")):
        grp = [n for n in names if re.fullmatch(pat, n)]
        if grp:
            out.append(f"{grp[0]}..{grp[-1]}" if len(grp) > 1 else grp[0])
            names = [n for n in names if n not in grp]
    return " ".join(out + names)


def _geometry(m) -> list:
    props = {k: str(p.default) for k, p in m.props.items() if k in ("Inputs", "Reset", "Type")}
    if props.get("Type") == "BUF":
        props.pop("Inputs", None)
    inst = Instance("x", m.name, (0.0, 0.0), props)
    try:
        w, h = build.size_of(inst)
    except SpecError:
        return []
    lines = [f"    size {w:g} x {h:g} in"]
    offs = []
    for c in m.cps:
        try:
            x, y = build.inst_pin_xy(inst, c.name)
        except SpecError:
            continue
        offs.append(f"{c.name}({x:+.2f},{y:+.2f})")
    if offs:
        lines.append("    pin offsets: " + " ".join(offs))
    return lines


def listing() -> str:
    srcs = [m for m in load_sources() if m.family in _SCHEM]
    out = ["# Schematic masters (spec `master:` = a preset name below; `props:` keys = Shape Data)",
           f"# modules: ports sit at rect edges (port min {build.PORT_W} in wide, wider for long names: {build.PORT_CH} in/char + {build.PORT_PAD}, x {build.PORT_H} in tall: keep port centres >= {2 * build.PORT_H:g} in apart); grid default 0.2 in, gate pin pitch {build.PITCH} in",
           ""]
    for fam in srcs:
        out.append(f"{fam.family}: pins {_pins(fam)}")
        for k, p in fam.props.items():
            if k in ("Inst", "Domain", "DomainColor"):
                continue
            fmt = f" [{p.format}]" if getattr(p, "format", None) else ""
            out.append(f"    prop {k}{fmt} default={p.default!r}")
        last = None
        for pr in ([fam] if not fam.presets else []) + [m for m in expand([fam]) if m.name != fam.name]:
            tag = f"  preset {pr.name}" if pr is not fam else f"  master {pr.name}"
            diff = {k: p.default for k, p in pr.props.items() if k in fam.props and p.default != fam.props[k].default}
            out.append(tag + (f" ({', '.join(f'{k}={v}' for k, v in diff.items())})" if diff else ""))
            if pr is not fam or fam.family in ("gate", "ff", "sync_cell"):
                g = _geometry(pr)
                out.extend(g if g != last else ["    (same size and pins as above)"] if g else [])
                last = g
        out.append("")
    out.append("# ff with Reset=SYNC moves clr to the left side (offset (-0.55,-0.10)); every other clr/set/rst pin is entered "
               "from above/below.")
    out.append("# Discrete-FF synchronizer (reference style): DFF props SyncStage=1..n on chained flip-flops (q -> d); CDC lint treats "
               "a >= 2-stage chain as a sync cell. SYNC2/SYNC3 stay available.")
    out.append("# Pin spelling in nets: <inst>.<pin> (instance) or <module>.<port> (module port).")
    return "\n".join(out)


def main() -> int:
    print(listing())
    return 0
