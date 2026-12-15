"""The RTL instance tree (`schem tree`): what the user picks the drawn hierarchy from (which levels become module boxes, which sub-IPs
black boxes) before a schematic spec is written. Only hierarchy that exists in the RTL may be drawn as a box."""
from __future__ import annotations


def module_name(yosys_name: str) -> str:
    """The RTL module name of a yosys module: `$paramod\\mid\\W=...` / `$paramod$<hash>\\mid` -> mid, `\\esc` -> esc."""
    if yosys_name.startswith("$paramod"):
        parts = yosys_name.split("\\")
        return parts[1] if len(parts) > 1 else yosys_name
    return yosys_name.lstrip("\\")


def children(rtl, path: str) -> list:
    """Instance names of the sub-modules of `path`, sorted (from the connection data; else from the instance paths)."""
    info = rtl.modules[path]
    names = list(info.cells) if info.cells else [k[len(path) + 1:] for k in rtl.modules if k.startswith(path + ".")
                                                 and "." not in k[len(path) + 1:]]
    return sorted(n for n in names if f"{path}.{n}" in rtl.modules)


def _params(info) -> str:
    return "  (" + ", ".join(f"{k}={v}" for k, v in sorted(info.params.items())) + ")" if info.params else ""


def lines(rtl, top: str) -> list:
    """One line per instance, indented two spaces per level: `inst : module  (P=V, ...)`; the top line is `top : module`."""
    out: list = []

    def walk(path: str, name: str, depth: int) -> None:
        info = rtl.modules[path]
        out.append(f"{'  ' * depth}{name} : {module_name(info.module)}{_params(info)}")
        for c in children(rtl, path):
            walk(f"{path}.{c}", c, depth + 1)

    walk(top, top, 0)
    return out
