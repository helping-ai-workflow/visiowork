import pytest

from visiowork.schem.spec import SchemSpec, SpecError, load_spec


def base():
    return {
        "modules": [{"inst": "u_m", "title": "u_m", "rect": [1, 1, 8, 5], "domain_hint": "clk_d",
                     "ports": [{"port": "a", "dir": "in", "side": "left", "pos": 3},
                               {"port": "y", "dir": "out", "side": "right", "pos": 3},
                               {"port": "tst", "dir": "in", "side": "left", "pos": 2, "nc": True},
                               {"port": "dbg", "dir": "out", "side": "right", "pos": 2, "hidden": True}]}],
        "instances": [{"inst": "u_m.g1", "master": "AND2", "at": [4, 3], "domain": "clk_d", "module": "u_m"}],
        "nets": [{"net": "n1", "driver": "u_m.a", "sinks": ["u_m.g1.in1"]}],
    }


def test_roundtrip_and_defaults():
    s = SchemSpec.from_dict(base())
    assert s.modules[0].ports[2].nc and s.modules[0].ports[3].hidden and not s.modules[0].ports[0].nc
    assert s.nets[0].primary is None
    assert s.instances[0].props == {} and s.instances[0].at == (4.0, 3.0)


def test_yaml_load(tmp_path):
    import yaml
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(base()), encoding="utf-8")
    assert load_spec(str(p)).modules[0].inst == "u_m"


@pytest.mark.parametrize("mut", [
    lambda d: d["nets"].append({"net": "n1", "driver": "u_m.a", "sinks": ["u_m.g1.in2"]}),   # duplicate net
    lambda d: d["nets"][0].update(role="bogus"),
    lambda d: d["nets"][0].update(taps={"u_m.g1.in2": 1.0}),          # tap for a pin that is not a sink
    lambda d: d["nets"][0].update(driver="nobody.q"),
    lambda d: d["nets"][0].update(sinks=[]),
    lambda d: d["instances"][0].update(module="zzz"),
    lambda d: d["modules"][0]["ports"][0].update(side="right"),    # input on the right edge
    lambda d: d["modules"][0]["ports"][0].update(dir="sideways"),
    lambda d: d["nets"][0].update(sinks=["u_m.dbg"]),              # hidden port cannot be wired
    lambda d: d["nets"][0].update(primary="u_m.g1.in2"),           # primary not among the sinks
])
def test_invalid_specs_raise(mut):
    d = base()
    mut(d)
    with pytest.raises(SpecError):
        SchemSpec.from_dict(d)
