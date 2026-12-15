"""Round-3 review, schematic items: T-junctions D012 missed (4) and two different nets drawn side by side (5)."""
import pathlib

import pytest
import yaml

from tests.unit.test_p6_p9 import sh
from visiowork import __main__ as cli
from visiowork import check as C
from visiowork.model import Connect, Document, Page
from visiowork.vsdx import read as vread
from visiowork.vsdx.route import NET_GAP, near_parallel, route

FIX = pathlib.Path(__file__).parent.parent / "fixtures" / "model" / "schem_two_nets_close.yaml"


def page(shapes, connects=()):
    return Document("x", [Page(1, "P", 20, 10, {s.id: s for s in shapes}, list(connects), {})])


def wire(i, net, *pts):
    return sh(i, "Dynamic connector", 0, 0, 0, 0, {"Net": net}, True, list(pts))


# ---- 4: a T at a pin (two wires of a net on one pin) and a wire of one net ending on another net's wire
def test_d012_two_wires_on_one_pin_is_a_t():
    port = sh(5, "PortIn", 3, 1, 0.6, 0.2)                    # a module / black-box port: its pin at (3.3, 1)
    a = wire(1, "clk_d", (3.3, 1), (5, 1))
    b = wire(2, "clk_d", (3.3, 1), (3.3, 3))
    cs = [Connect(1, "begin", 5, "p", False, 3.3, 1.0), Connect(2, "begin", 5, "p", False, 3.3, 1.0)]
    msgs = [v.message for v in C.d012(page([port, a, b], cs))]
    assert any("net 'clk_d': 3 wire branches meet at (3.30, 1.00) without a junction dot" in m for m in msgs)
    one = [v.message for v in C.d012(page([port, a], cs[:1]))]
    assert one == []                                          # one wire on a pin: a plain connection


def test_d012_a_wire_ending_on_another_nets_wire():
    a = wire(1, "clk_d", (1, 2), (6, 2))
    b = wire(2, "rst_d_n", (4, 5), (4, 2))                    # ends ON clk_d: reads as a T between the two nets
    assert any("net 'rst_d_n' ends or turns on a wire of net 'clk_d'" in v.message for v in C.d012(page([a, b])))
    cross = wire(3, "rst_d_n", (4, 5), (4, 0))                # a plain crossing is fine
    assert C.d012(page([a, cross])) == []
    fb = wire(4, "clk_d [fb]", (4, 5), (4, 2))                 # a piece of the same signal is not another net
    assert not any("another" in v.message or "of net" in v.message for v in C.d012(page([a, fb])))


# ---- 5: different nets keep a gap
def test_d019_flags_nets_side_by_side():
    a = wire(1, "clk_d", (2, 1), (2, 4))
    near = wire(2, "rst_d_n", (2.02, 0.5), (2.02, 3.5))
    close = wire(3, "rst_d_n", (2.08, 0.5), (2.08, 3.5))
    far = wire(4, "rst_d_n", (2.2, 0.5), (2.2, 3.5))
    assert [v.severity for v in C.d019(page([a, near]))] == ["error"]
    assert [v.severity for v in C.d019(page([a, close]))] == ["warn"]
    assert C.d019(page([a, far])) == []


def test_router_keeps_a_gap_to_another_nets_riser():
    other = [((2.0, 0.0), (2.0, 4.0))]                        # another net's riser at x = 2
    pts = route((0, 3), (4, 1), (1, 0), (-1, 0), [], (), other)   # a Z whose straight column would be the midpoint x = 2
    assert not any(near_parallel(p, q, r, s) > 0.05 for p, q in zip(pts, pts[1:]) for r, s in other)
    xs = [p[0] for p, q in zip(pts, pts[1:]) if abs(p[0] - q[0]) < 1e-9]
    assert xs and all(abs(x - 2.0) >= NET_GAP - 1e-9 for x in xs)


def test_black_box_and_expanded_module_page_keeps_nets_apart(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    doc = str(tmp_path / "s.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "top", "--width", "15.5", "--height", "8"]) == 0
    cli.main(["schem", "build", "--doc", doc, "--spec", str(FIX), "--page", "1", "--check", "warn"])
    d = vread.read(doc)
    assert [v for v in C.d019(d) if v.severity == "error"] == [] and C.d012(d) == []
