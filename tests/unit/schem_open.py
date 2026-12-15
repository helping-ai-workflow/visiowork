"""Test fixtures that draw only part of a schematic (one net under test): mark every pin they leave unwired `open`, as a user would,
so the unconnected-pin rules (S021 / S022) judge the fixture like a complete drawing."""
import copy

from visiowork.schem.build import part_pins


def open_unwired(d: dict) -> dict:
    d = copy.deepcopy(d)
    wired = {p.lower() for n in d.get("nets") or [] for p in [n["driver"]] + list(n.get("sinks") or [])}
    for i in d.get("instances") or []:
        pins = part_pins(i.get("preset") or i["master"], {str(k): str(v) for k, v in (i.get("props") or {}).items()})
        if pins is None:
            continue
        free = {p: "not part of this test" for p in pins[0] + pins[1] if f"{i['inst']}.{p}".lower() not in wired}
        if free:
            i["open"] = {**free, **(i.get("open") or {})}
    return d
