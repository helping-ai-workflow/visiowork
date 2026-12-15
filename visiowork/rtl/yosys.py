"""yosys elaboration helper: RTL ports / params / nets keyed by instance path.

Feeds lint rules S007-S009 (RTL <-> diagram name/port consistency).
Not flattened: every instance of a (parametrised) module gets its own entry,
keyed "top.u_a.u_b" (instance names joined by '.').
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass, field

YOSYS_BIN = os.environ.get("VISIOWORK_YOSYS", "yosys")
TIMEOUT_S = 120


class YosysError(RuntimeError):
    pass


@dataclass
class ModInfo:
    module: str                      # yosys module name (may be "$paramod\\mid\\W=...")
    ports: dict[str, str] = field(default_factory=dict)    # name -> input/output/inout
    params: dict = field(default_factory=dict)             # name -> int | str
    nets: set[str] = field(default_factory=set)            # ports + user-named nets
    # sub-module instances (cells of a non-primitive type) -> their port -> the user-named nets of THIS module on its bits (the
    # instance's port connections as the parent sees them; constants / unnamed bits give no name)
    cells: dict[str, dict[str, set[str]]] = field(default_factory=dict)


@dataclass
class RtlInfo:
    modules: dict[str, ModInfo] = field(default_factory=dict)  # inst_path -> ModInfo


def _q(s: str) -> str:
    return '"' + str(s).replace('"', '\\"') + '"'


def _param_value(v):
    """write_json encodes parameter values as bit strings (ints) or text."""
    if isinstance(v, int):
        return v
    if v and set(v) <= {"0", "1"}:
        return int(v, 2)
    return v.rstrip(" ") if isinstance(v, str) else v


def _nets(mod: dict) -> set[str]:
    # User-visible names only: yosys-generated names start with '$' (and carry
    # hide_name=1); either criterion excludes the net.
    return {n for n, v in mod.get("netnames", {}).items()
            if not n.startswith("$") and not v.get("hide_name")}


def elaborate(files: list[str], top: str, params: dict | None = None,
              incdirs: list[str] | None = None, defines: dict | None = None) -> RtlInfo:
    params = params or {}
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "o.json")
        rd = "read_verilog -sv"
        for k, v in (defines or {}).items():
            rd += f" -D{k}" + (f"={v}" if v not in (None, "") else "")
        for d in incdirs or []:
            rd += f" -I{_q(d)}"
        cmds = [f"{rd} {_q(f)}" for f in files]
        hier = f"hierarchy -check -top {top}"
        for k, v in params.items():
            hier += f" -chparam {k} {_q(v) if isinstance(v, str) else v}"
        cmds += [hier, "proc", f"write_json {_q(out)}"]
        try:
            r = subprocess.run([YOSYS_BIN, "-q", "-p", "; ".join(cmds)],
                               capture_output=True, text=True, timeout=TIMEOUT_S)
        except FileNotFoundError as e:
            raise YosysError(f"yosys binary not found: {YOSYS_BIN}") from e
        except subprocess.TimeoutExpired as e:
            raise YosysError(f"yosys timed out after {TIMEOUT_S}s") from e
        if r.returncode != 0:
            raise YosysError(f"yosys failed (rc={r.returncode}):\n{r.stderr or r.stdout}")
        with open(out, encoding="utf-8") as f:
            mods = json.load(f)["modules"]
    return from_json(mods, top)


def _bit_names(mod: dict) -> dict:
    """bit id -> user-visible net names carrying it."""
    out: dict = {}
    for n, v in mod.get("netnames", {}).items():
        if n.startswith("$") or v.get("hide_name"):
            continue
        for b in v.get("bits", []):
            if isinstance(b, int):
                out.setdefault(b, set()).add(n)
    return out


def from_json(mods: dict, top: str) -> RtlInfo:
    """RtlInfo from the `modules` of yosys' write_json (after hierarchy + proc), walked from `top`."""
    # chparam on top may rename it ($paramod...); locate it by the 'top' attribute
    top_name = next((n for n, m in mods.items()
                     if int(str(m.get("attributes", {}).get("top", "0")), 2)), top)
    info = RtlInfo()

    def walk(path: str, mname: str) -> None:
        m = mods[mname]
        bits = _bit_names(m)
        subs = {cname.lstrip(chr(92)): c for cname, c in m.get("cells", {}).items() if c["type"] in mods}
        info.modules[path] = ModInfo(
            module=mname,
            ports={p: d["direction"] for p, d in m.get("ports", {}).items()},
            params={k: _param_value(v)
                    for k, v in m.get("parameter_default_values", {}).items()},
            nets=_nets(m),
            cells={cn: {p: set().union(*(bits.get(b, set()) for b in bs)) if bs else set()
                        for p, bs in c.get("connections", {}).items()} for cn, c in subs.items()})
        for cn, c in subs.items():
            walk(f"{path}.{cn}", c["type"])

    walk(top, top_name)
    return info
