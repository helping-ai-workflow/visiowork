"""D012 must not count a BEND waypoint (`jog_x` / `via` / `branch_via`: an invisible Text shape, Role = Bend, the net's connectors are
glued through) as a part / port pin: wire-end + wire-begin there is a plain corner, not a T. A real T without a dot is still an error."""
import pytest
import yaml

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork.vsdx import read as vread
from tests.unit import test_schem_branch_via as BV


def spec(**net):
    return {"modules": [{"inst": "m", "rect": [0.5, 0.5, 11, 10],
                         "ports": [{"port": "a", "dir": "in", "side": "left", "pos": 5.0}]}],
            "instances": [{"inst": "ff0", "master": "DFF", "at": [8.6, 3.6], "module": "m"}],
            "nets": [{"net": "a", "driver": "m.a", "sinks": ["ff0.d"], **net}]}


def built(d, monkeypatch, tmp_path, w=12, h=11):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(d))
    doc = str(tmp_path / "d.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", str(w), "--height", str(h)]) == 0
    cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"])
    return vread.read(doc)


def n_bends(doc):
    return sum(1 for p in doc.pages for s in p.shapes.values() if (s.data.get("Role") or "").lower() == "bend")


def branch_msgs(doc):
    return [v.message for v in C.d012(doc) if "branches meet" in v.message]


def test_jog_x_bends_are_not_t(monkeypatch, tmp_path):
    doc = built(spec(jog_x=4.0), monkeypatch, tmp_path)
    assert n_bends(doc) == 2
    assert branch_msgs(doc) == []


def test_via_bends_are_not_t(monkeypatch, tmp_path):
    doc = built(spec(via=[[3.0, 5.0], [3.0, 2.0], [6.0, 2.0], [6.0, 3.9]]), monkeypatch, tmp_path)
    assert n_bends(doc) >= 3
    assert branch_msgs(doc) == []


def test_branch_via_bends_are_not_t(monkeypatch, tmp_path):
    doc = built(BV.spec(), monkeypatch, tmp_path, 20, 6.5)
    assert n_bends(doc) == 3
    assert branch_msgs(doc) == []


# ---- a genuine T without a dot is still an error (model-level pages, a bend on the same net)
from tests.unit.test_p6_p9 import sh                                       # noqa: E402
from tests.unit.test_schem_r3 import page, wire                           # noqa: E402
from visiowork.model import Connect                                        # noqa: E402


def bend(i, x, y):
    return sh(i, "Text", x, y, 0, 0, {"Role": "Bend"})


def test_a_corner_glued_through_a_bend_is_not_a_t():
    b = bend(10, 4, 5)
    a = wire(1, "a", (1, 5), (4, 5))
    c = wire(2, "a", (4, 5), (4, 2))
    cs = [Connect(1, "end", 10, "c", False, 4.0, 5.0), Connect(2, "begin", 10, "c", False, 4.0, 5.0)]
    assert C.d012(page([b, a, c], cs)) == []


def test_two_wires_on_a_real_pin_next_to_a_bend_is_still_a_t():
    port = sh(5, "PortIn", 3, 1, 0.6, 0.2)                                # its pin at (3.3, 1)
    b = bend(10, 5, 1)
    a = wire(1, "clk_d", (3.3, 1), (5, 1))
    a2 = wire(3, "clk_d", (5, 1), (5, 4))
    t = wire(2, "clk_d", (3.3, 1), (3.3, 3))
    cs = [Connect(1, "begin", 5, "p", False, 3.3, 1.0), Connect(2, "begin", 5, "p", False, 3.3, 1.0),
          Connect(1, "end", 10, "c", False, 5.0, 1.0), Connect(3, "begin", 10, "c", False, 5.0, 1.0)]
    msgs = [v.message for v in C.d012(page([port, b, a, a2, t], cs))]
    assert msgs == ["net 'clk_d': 3 wire branches meet at (3.30, 1.00) without a junction dot (a T needs a dot)"]


def test_a_wire_ending_mid_wire_of_its_net_is_still_a_t():
    b = bend(10, 4, 5)
    a = wire(1, "a", (1, 5), (4, 5))
    c = wire(2, "a", (4, 5), (4, 1))
    tee = wire(3, "a", (7, 3), (4, 3))                                     # ends in the middle of wire 2, no dot
    cs = [Connect(1, "end", 10, "c", False, 4.0, 5.0), Connect(2, "begin", 10, "c", False, 4.0, 5.0)]
    msgs = [v.message for v in C.d012(page([b, a, c, tee], cs))]
    assert msgs == ["net 'a': 3 wire branches meet at (4.00, 3.00) without a junction dot (a T needs a dot)"]
