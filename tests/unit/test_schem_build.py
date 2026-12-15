import json
import pathlib

import jsonschema
import pytest

from tests.unit.test_schem_spec import base
from visiowork.schem import build
from visiowork.schem.spec import SpecError
from visiowork.schem.spec import SchemSpec

SCHEMA = json.loads((pathlib.Path(__file__).parents[2] / "schemas/ops.schema.json").read_text())


def ops_of(d):
    o = build.schem_ops(SchemSpec.from_dict(d))
    jsonschema.validate(json.loads(o.to_json()), SCHEMA)
    return o.ops


def kinds(ops, kind):
    return [o for o in ops if o["kind"] == kind]


def fanout():
    d = base()
    d["instances"] += [
        {"inst": "u_m.g2", "master": "AND2", "at": [6, 3], "module": "u_m"},
        {"inst": "u_m.g3", "master": "AND2", "at": [6, 1.8], "module": "u_m"},
    ]
    d["nets"] = [{"net": "x", "driver": "u_m.g1.out", "sinks": ["u_m.g2.in1", "u_m.g3.in1"]}]
    return d


def clknet():
    """A clock net: port + 3 flip-flop clk pins (a trunk with 2 junctions)."""
    d = base()
    d["instances"] += [{"inst": "u_m.f1", "master": "DFF", "at": [3, 3], "module": "u_m"},
                       {"inst": "u_m.f2", "master": "DFF", "at": [5.5, 3], "module": "u_m"},
                       {"inst": "u_m.f3", "master": "DFF", "at": [7, 3], "module": "u_m"}]
    d["modules"][0]["ports"].append({"port": "clk", "dir": "in", "side": "left", "pos": 2.7})
    d["nets"] = [{"net": "clk", "driver": "u_m.clk", "sinks": ["u_m.f1.clk", "u_m.f2.clk", "u_m.f3.clk"], "lane": 1.9}]
    return d


def junctions(ops):
    return [o for o in kinds(ops, "drop") if o["master"].endswith("!junction")]


def test_single_sink_is_one_dynamic_connector_no_dot():
    ops = ops_of(base())
    assert not junctions(ops)
    cons = kinds(ops, "connect")
    assert len(cons) == 1 and cons[0]["data"] == {"Net": "n1", "Primary": "u_m.g1.in1", "Role": "data"}


def test_fanout_trunk_with_one_junction_joining_three_connectors():
    ops = ops_of(fanout())
    (j,) = junctions(ops)
    cons = kinds(ops, "connect")
    assert len(cons) == 3
    touching = [c for c in cons if j["ref"] in (c["from_shape"], c["to_shape"])]
    assert len(touching) == 3                                    # driver -> J, J -> branch sink, J -> main sink (never a 2-line junction)
    assert cons[0]["to_shape"] == j["ref"] and cons[0]["to_cp"] == "c"
    assert all(c["data"]["Net"] == "x" for c in cons)
    assert j["y"] == pytest.approx(3.0, abs=0.3)                 # on the driver's row


def test_junction_x_is_stub_before_a_side_pin_and_the_pin_x_for_a_vertical_entry():
    d = base()
    d["instances"] += [{"inst": "u_m.g2", "master": "AND2", "at": [8, 3], "module": "u_m"},
                       {"inst": "u_m.g3", "master": "AND2", "at": [7, 1.5], "module": "u_m"},
                       {"inst": "u_m.f1", "master": "DFF-SET", "at": [6.13, 1.2], "module": "u_m"}]
    d["nets"] = [{"net": "x", "driver": "u_m.g1.out", "sinks": ["u_m.g2.in1", "u_m.g3.in1", "u_m.f1.set"]}]
    s = SchemSpec.from_dict(d)
    xs = sorted(round(o["x"], 4) for o in junctions(ops_of(d)))
    assert xs == sorted([round(build.pin_xy(s, "u_m.g3.in1")[0] - build.STUB, 4), round(build.pin_xy(s, "u_m.f1.set")[0], 4)])


def test_main_is_the_farthest_sink_and_primary_overrides():
    d = fanout()
    s = SchemSpec.from_dict(d)
    far = max(["u_m.g2.in1", "u_m.g3.in1"], key=lambda p: build.pin_xy(s, p)[0])
    assert kinds(ops_of(d), "connect")[0]["data"]["Primary"] == far
    other = "u_m.g3.in1" if far == "u_m.g2.in1" else "u_m.g2.in1"
    d["nets"][0]["primary"] = other
    assert {c["data"]["Primary"] for c in kinds(ops_of(d), "connect")} == {other}


def test_lane_and_allow_jog_are_recorded_in_connector_data():
    d = clknet()
    d["nets"][0]["allow_jog"] = True
    cons = kinds(ops_of(d), "connect")
    assert {c["data"]["Lane"] for c in cons} == {"1.9"} and {c["data"]["AllowJog"] for c in cons} == {"1"}
    assert all(abs(j["y"] - 1.9) < 1e-9 for j in junctions(ops_of(d)))


def test_clock_net_is_a_trunk_of_junctions_each_joining_three_connectors():
    ops = ops_of(clknet())
    js = junctions(ops)
    cons = kinds(ops, "connect")
    assert len(js) == 2 and len(cons) == 1 + 2 * 2             # port -> J1 -> J2 -> main sink, + 1 drop per junction
    for j in js:
        assert sum(j["ref"] in (c["from_shape"], c["to_shape"]) for c in cons) == 3
    assert not [o for o in kinds(ops, "drop") if o["master"].endswith("!rail")]


def test_trunk_errors_ask_for_a_lane_or_taps():
    d = fanout()
    d["nets"][0]["taps"] = {"u_m.g3.in1": 99.0}
    with pytest.raises(SpecError, match="beyond the end of the trunk"):
        ops_of(d)
    d = fanout()
    d["nets"][0]["taps"] = {"u_m.g3.in1": 4.5}               # on the driver pin
    with pytest.raises(SpecError, match="downstream"):
        ops_of(d)
    d = fanout()
    d["instances"][1]["at"] = [6, 2.9]                         # in1 pins on the driver row: the first sink sits ON the trunk before the farthest one
    d["instances"][2]["at"] = [7.5, 2.9]
    d["nets"][0]["sinks"] = ["u_m.g2.in1", "u_m.g3.in1"]
    with pytest.raises(SpecError, match="trunk row"):
        ops_of(d)


def test_port_outer_end_is_used_for_wires_that_leave_or_arrive_from_outside():
    d = base()
    d["modules"][0]["ports"] = [{"port": "o", "dir": "out", "side": "right", "pos": 3}, {"port": "i", "dir": "in", "side": "left", "pos": 3}]
    d["modules"].append({"inst": "u_n", "rect": [11, 1, 8, 5], "ports": [{"port": "i", "dir": "in", "side": "left", "pos": 3}]})
    d["nets"] = [{"net": "a", "driver": "u_m.i", "sinks": ["u_m.g1.in1"]}, {"net": "b", "driver": "u_m.g1.out", "sinks": ["u_m.o"]},
                 {"net": "c", "driver": "u_m.o", "sinks": ["u_n.i"]}]
    cons = {c["data"]["Net"]: c for c in kinds(ops_of(d), "connect")}
    assert cons["a"]["from_cp"] == "p" and cons["b"]["to_cp"] == "p"             # the module's own wiring: the inner end
    assert cons["c"]["from_cp"] == "x" and cons["c"]["to_cp"] == "x"             # between modules: the outer ends


def test_hidden_port_goes_to_omit():
    ops = ops_of(base())
    mod = [o for o in kinds(ops, "drop") if o["master"].endswith("!Module")][0]
    assert mod["data"]["Title"].startswith("u_m") and mod["data"]["Inst"] == "u_m"
    om = [o for o in kinds(ops, "set_data") if o["shape"] == mod["ref"]]
    assert om and om[0]["data"] == {"Omit": "dbg"}
    ports = [o["data"]["Port"] for o in kinds(ops, "drop") if o["master"].split("!")[-1].startswith("Port")]
    assert sorted(ports) == ["a", "tst", "y"]                 # hidden port not drawn
    nc = [o for o in kinds(ops, "drop") if o.get("data", {}).get("Port") == "tst"][0]
    assert nc["data"]["NC"] == "1"


def test_members_added_to_module_container():
    ops = ops_of(base())
    mod = [o for o in kinds(ops, "drop") if o["master"].endswith("!Module")][0]
    added = {o["shape"] for o in kinds(ops, "container_add") if o["container"] == mod["ref"]}
    drops = {o["ref"] for o in kinds(ops, "drop") if not o["master"].endswith("!Module")}
    assert added == drops
    assert (mod["w"], mod["h"]) == (8, 5) and (mod["x"], mod["y"]) == (5.0, 3.5)


def test_port_domain_written_to_shape_data():
    d = base()
    d["modules"][0]["ports"][0]["domain"] = "clk_s"
    d["instances"][0]["domain"] = "clk_d"
    ops = ops_of(d)
    ports = {o["data"]["Port"]: o["data"] for o in kinds(ops, "drop") if "Port" in o.get("data", {})}
    assert ports["a"]["Domain"] == "clk_s" and "Domain" not in ports["y"]
    gate = [o for o in kinds(ops, "drop") if o.get("data", {}).get("Inst") == "u_m.g1"][0]
    assert gate["data"]["DomainColor"] != ports["a"]["DomainColor"]


def test_trunk_leaves_a_junction_through_its_right_pointing_cp():
    """The trunk continuing out of a junction (to the next junction / the main sink) uses cp `r` (wires leave rightwards), the drops and the
    incoming wire use `c`: the main wire and a drop never leave the dot in the same direction on top of each other."""
    ops = ops_of(clknet())
    cons = kinds(ops, "connect")
    js = {j["ref"] for j in junctions(ops)}
    trunk_out = [c for c in cons if c["from_shape"] in js and c["from_cp"] == "r"]
    assert len(trunk_out) == 2                          # J1 -> J2 and J2 -> main sink
    assert all(c["to_cp"] in ("c", "clk") for c in trunk_out)
    drops = [c for c in cons if c["from_shape"] in js and c["from_cp"] == "c"]
    assert len(drops) == 2 and all(c["to_cp"] == "clk" for c in drops)


# ---- v0.1.1: translate / scope
def _sync2():
    import yaml
    from visiowork.schem.spec import load_spec
    return load_spec(str(pathlib.Path(__file__).parents[2] / "skills/drawing-logic-schematic/example-sync2.yaml"))


def test_translate_shifts_every_coordinate():
    from visiowork.schem.spec import translate
    sp = _sync2()
    t = translate(sp, 1.5, 9.0)
    assert t is not sp
    for a, b in zip(sp.modules, t.modules):
        assert b.rect == (a.rect[0] + 1.5, a.rect[1] + 9.0, a.rect[2], a.rect[3]) and b.inst == a.inst
        for pa, pb in zip(a.ports, b.ports):
            assert pb.pos == pa.pos + 9.0 and pb.port == pa.port
    for a, b in zip(sp.instances, t.instances):
        assert b.at == (a.at[0] + 1.5, a.at[1] + 9.0) and b.inst == a.inst
    for a, b in zip(sp.labels, t.labels):
        assert b.at == (a.at[0] + 1.5, a.at[1] + 9.0)
    assert [n.net for n in t.nets] == [n.net for n in sp.nets]
    for a, b in zip(sp.nets, t.nets):
        assert b.lane == (None if a.lane is None else a.lane + 9.0)
        assert b.taps == {k: v + 1.5 for k, v in a.taps.items()}
    assert sp.modules[0].rect[0] != t.modules[0].rect[0]      # original untouched


def test_translate_keeps_net_geometry_relative():
    from visiowork.schem.spec import translate
    d = fanout()
    d["nets"][0]["lane"] = 3.5
    d["nets"][0]["taps"] = {d["nets"][0]["sinks"][0]: 5.0}
    sp = SchemSpec.from_dict(d)
    a = [o for o in build.schem_ops(sp).ops if o["kind"] == "drop"]
    b = [o for o in build.schem_ops(translate(sp, 2.0, 3.0)).ops if o["kind"] == "drop"]
    assert [(round(y["x"] - x["x"], 6), round(y["y"] - x["y"], 6)) for x, y in zip(a, b)] == [(2.0, 3.0)] * len(a)


def test_scope_written_on_every_shape_and_connector():
    d = base()
    d["title"] = "T"
    d["modules"][0]["notes"] = ["n"]
    d["labels"] = [{"text": "x", "at": [5, 5]}]
    sp = SchemSpec.from_dict(d)
    ops = build.schem_ops(sp, scope="a").ops
    pick = [o for o in ops if o["kind"] in ("drop", "connect")]
    assert pick and all(o.get("data", {}).get("Scope") == "a" for o in pick)
    assert not any("Scope" in (o.get("data") or {}) for o in build.schem_ops(sp, scope="").ops)
    f = SchemSpec.from_dict(fanout())
    assert all(o["data"]["Scope"] == "a" for o in build.schem_ops(f, scope="a").ops if o["kind"] in ("drop", "connect"))


def test_offset_off_page_refused():
    from visiowork.schem.spec import translate
    with pytest.raises(ValueError, match="off page"):
        translate(_sync2(), -1.0, 0.0)
    with pytest.raises(ValueError, match="off page"):
        translate(_sync2(), 0.0, -1.0)
