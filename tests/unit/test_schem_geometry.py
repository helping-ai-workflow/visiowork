"""The schem builder's pin / size tables must equal what the stencil YAML masters really define (straight-drop alignment depends on them)."""
import re

import pytest

from visiowork.schem import build as sb
from visiowork.schem.spec import Instance
from visiowork.stencil import build as stb


@pytest.fixture(scope="module")
def masters():
    ms = {m.name: m for m in stb.expand(stb.load_sources())}
    return ms


def num(expr, m, env, depth=0):
    """Evaluate a master formula (Width/Height/User.x/IF/MAX/GUARD/SQRT...) with env supplying switch values."""
    e = str(expr)
    e = re.sub(r'STRSAME\(Prop\.Dir,"(\w+)"\)', lambda r: str(env["Dir"] == r.group(1)), e)
    e = re.sub(r"User\.(\w+)", lambda r: f"U('{r.group(1)}')", e)
    e = e.replace("GUARD", "").replace("MAX", "max").replace("IF(", "IF_(")
    ns = {"Width": env["Width"], "Height": env["Height"], "max": max, "IF_": lambda c, a, b: a if c else b,
          "U": lambda k: _user(k, m, env), "True": True, "False": False}
    return float(eval(e, {"__builtins__": {}}, ns))


def _user(k, m, env):
    if k in env:
        return env[k]
    return num(m.user[k], m, env)


GATES = {"AND2", "NOR2", "OR2", "XOR2", "INV", "BUF"}


def check(masters, name, inst, extra=None, **env):
    m = masters[name]
    w = num(m.size["w"], m, {"Width": 0, "Height": 0, **env})
    h = num(m.size["h"], m, {"Width": w, "Height": 0, **env})
    assert sb.size_of(inst) == pytest.approx((w, h)), (name, "size")
    e = {"Width": w, "Height": h, **env}
    left, bot = inst.at[0] - w / 2, inst.at[1] - h / 2
    for c in m.cps:
        if c.name in (extra or {}).get("skip", ()):
            continue
        if name in GATES and c.noshow and num(c.noshow, m, e):
            continue                                   # pin above Inputs: parked, not a real pin
        x, y = num(c.x, m, e), num(c.y, m, e)
        got = sb.inst_pin_xy(inst, c.name)
        assert got == pytest.approx((left + x, bot + y)), (name, c.name, got, (left + x, bot + y))


def I(master, props=None):
    return Instance("u", master, (3.0, 2.0), props or {})


@pytest.mark.parametrize("name,n", [("AND2", 2), ("NOR2", 2), ("OR2", 2), ("XOR2", 2), ("INV", 1), ("BUF", 1)])
def test_gate_geometry(masters, name, n):
    check(masters, name, I(name), N=n, Pitch=sb.PITCH, extra=None)


@pytest.mark.parametrize("n", [3, 4, 8])
def test_gate_inputs_geometry(masters, n):
    inst = I("AND2", {"Inputs": str(n)})
    m = masters["AND2"]
    # cps beyond n are parked (noshow) in the YAML: only compare the real ones
    w, h = sb.size_of(inst)
    e = {"Width": w, "Height": h, "N": n}
    for i in range(1, n + 1):
        c = next(c for c in m.cps if c.name == f"in{i}")
        assert sb.inst_pin_xy(inst, c.name) == pytest.approx((3.0 - w / 2 + num(c.x, m, e), 2.0 - h / 2 + num(c.y, m, e)))
    assert h == pytest.approx(num(m.size["h"], m, {"Width": w, "Height": 0, "N": n}))


@pytest.mark.parametrize("name,reset", [("DFF", "NONE"), ("DFFE", "NONE"), ("DFF-CLR", "ACLR"), ("DFF-SET", "ASET")])
def test_ff_geometry(masters, name, reset):
    sync = False
    check(masters, name, I(name, {"Reset": reset}), HasSync=sync, IsLatch=False)
    m = masters["DFF"]
    sync_inst = I("DFF", {"Reset": "SYNC"})
    w, h = sb.size_of(sync_inst)
    c = next(c for c in m.cps if c.name == "clr")
    x, y = num(c.x, m, {"Width": w, "Height": h, "HasSync": True}), num(c.y, m, {"Width": w, "Height": h, "HasSync": True})
    assert sb.inst_pin_xy(sync_inst, "clr") == pytest.approx((3.0 - w / 2 + x, 2.0 - h / 2 + y))


@pytest.mark.parametrize("name", ["SYNC2", "SYNC3"])
def test_sync_geometry(masters, name):
    check(masters, name, I(name))


def test_port_geometry(masters):
    from visiowork.schem.spec import Module, Port
    m = masters["PortIn"]
    f = str(m.size["w"])
    assert f == f'GUARD(MAX({sb.PORT_W},LEN(Prop.Port&IF(User.IsNC," NC",""))*{sb.PORT_CH}+{sb.PORT_PAD}))'   # Python mirror = master formula
    assert num(m.size["h"], m, {"Width": 0, "Height": 0}) == pytest.approx(sb.PORT_H)
    for name, nc in (("a", False), ("clk", False), ("long_signal_x_s", False), ("tst", True)):
        pw = sb.port_w(Port(name, "in", "left", 1.0, nc=nc))
        label = len(name) + (3 if nc else 0)
        assert pw == pytest.approx(max(0.7, label * 0.09 + 0.3))
        assert pw >= 0.7
    assert sb.port_w(Port("long_signal_x_s", "in", "left", 1.0)) > 1.3          # the long name is not clipped any more
    h = sb.PORT_H
    for d, port_dir in (("in", "in"), ("out", "out")):
        port = Port("master_pong_s", port_dir, "left" if d == "in" else "right", 2.0)
        w = sb.port_w(port)
        c = next(c for c in masters["PortIn"].cps if c.name == "p")
        x = num(c.x, masters["PortIn"], {"Width": w, "Height": h, "Dir": d, "T": h * 0.5})
        mod = Module("m", (0, 0, 5, 5), [port])
        cx, y, cpx = sb.port_xy(mod, port)
        assert cpx == pytest.approx(cx - w / 2 + x)
    assert sb.PORT_T == pytest.approx(h * 0.5)
