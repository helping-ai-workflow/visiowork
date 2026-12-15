"""Lint / RTL cross-check of black-box sub-module instances (issue #14): S007 checks a box's ports against the RTL sub-module,
S009 resolves a net on a box port against the parent's connection to that instance, S008 has nothing to look at inside a box,
S016 warns about a sub-IP instance of a drawn module that is neither drawn as a box nor expanded."""
import pathlib

import pytest

from visiowork.lint import runner, schem_rules as S
from visiowork.lint.runner import LintCtx
from visiowork.model import Connect, Container, Document, Page, Shape
from visiowork.rtl.yosys import ModInfo, RtlInfo

ROOT = pathlib.Path(__file__).parents[2]
RULES = str(ROOT / "skills" / "drawing-logic-schematic" / "rules.yaml")


def sh(i, x, y, master, data=None, w=0.7, h=0.2, one_d=False):
    return Shape(i, f"S{i}", master, "", dict(data or {}), {}, (x, y), (w, h), one_d, 1)


def bb_doc(box=True, box_ports=(("d", "in"), ("q", "out")), nets=("a", "y"), module="leaf", parent_data=None, extra=()):
    """Module `top` (100) with ports a (in) / y (out); black box u_sub (200) with ports d (201) / q (202); net a: top.a -> u_sub.d,
    net y: u_sub.q -> top.y."""
    shapes = [sh(100, 5, 5, "Module", {"Inst": "top", **(parent_data or {})}, w=10, h=8),
              sh(101, 0.4, 5, "PortIn", {"Port": "a", "Dir": "in", "NC": "0"}),
              sh(102, 9.6, 5, "PortOut", {"Port": "y", "Dir": "out", "NC": "0"})]
    members = [101, 102]
    connects = []
    if box:
        shapes.append(sh(200, 5, 5, "Text", {"Role": "BlackBox", "Inst": "u_sub", "Module": module, "Parent": "top"}, w=3, h=3))
        members.append(200)
        for k, (n, dr) in enumerate(box_ports):
            shapes.append(sh(201 + k, 4 if dr == "in" else 6, 5, "PortIn" if dr == "in" else "PortOut",
                             {"Port": n, "Dir": dr, "NC": "0", "Box": "u_sub"}))
            members.append(201 + k)
        shapes.append(sh(50, 0, 0, None, {"Net": nets[0], "Primary": f"u_sub.{box_ports[0][0]}"}, one_d=True))
        shapes.append(sh(51, 0, 0, None, {"Net": nets[1], "Primary": "top.y"}, one_d=True))
        connects = [Connect(50, "begin", 101, "x"), Connect(50, "end", 201, "x"),
                    Connect(51, "begin", 202, "x"), Connect(51, "end", 102, "p")]
    shapes += list(extra)
    members += [s.id for s in extra]
    return Document("t.vsdx", [Page(1, "P", 20.0, 20.0, {s.id: s for s in shapes}, connects,
                                    {100: Container(100, "plain", members)})])


def rtl(cells=True, sub_ports=None, sub_module="$paramod\\leaf\\W=s32'00000000000000000000000000000100", sub_params=None):
    top = ModInfo("top", {"a": "input", "y": "output"}, {}, {"a", "y", "w"},
                  {"u_sub": {"d": {"a"}, "q": {"y"}}} if cells else {})
    sub = ModInfo(sub_module, dict(sub_ports or {"d": "input", "q": "output"}), dict(sub_params or {}), {"d", "q", "stage"})
    return RtlInfo({"top": top, "top.u_sub": sub})


def msgs(vs):
    return " | ".join(v.message for v in vs)


# ---- S007: the box's ports against the RTL sub-module; the parent's ports leave the box's alone
def test_s007_clean_box():
    assert S.s007(bb_doc(), LintCtx(rtl=rtl())) == []


def test_s007_box_ports_are_not_the_parents():
    """Without the box rule the box's ports d / q would read as extra ports of `top`."""
    vs = S.s007(bb_doc(), LintCtx(rtl=rtl()))
    assert "top" not in msgs(vs)


def test_s007_wrong_box_port_name():
    vs = S.s007(bb_doc(box_ports=(("dd", "in"), ("q", "out"))), LintCtx(rtl=rtl()))
    m = msgs(vs)
    assert len(vs) == 2 and "u_sub" in m and "'dd'" in m and "'d'" in m       # dd is not an RTL port; RTL port d is not drawn
    assert 201 in [i for v in vs for i in v.shape_ids]


def test_s007_box_port_direction():
    vs = S.s007(bb_doc(box_ports=(("d", "in"), ("q", "in"))), LintCtx(rtl=rtl()))
    assert len(vs) == 1 and "'q'" in vs[0].message and "output" in vs[0].message and vs[0].shape_ids == [202]


def test_s007_box_omit_counts():
    d = bb_doc(box_ports=(("d", "in"), ("q", "out")))
    r = rtl(sub_ports={"d": "input", "q": "output", "dbg": "output"})
    assert "dbg" in msgs(S.s007(d, LintCtx(rtl=r)))
    d.pages[0].shapes[200].data["Omit"] = "dbg"
    assert S.s007(d, LintCtx(rtl=r)) == []


def test_s007_box_module_name():
    vs = S.s007(bb_doc(module="other"), LintCtx(rtl=rtl()))
    assert len(vs) == 1 and "other" in vs[0].message and "leaf" in vs[0].message and vs[0].shape_ids == [200]
    assert S.s007(bb_doc(module="leaf"), LintCtx(rtl=rtl(sub_module="leaf"))) == []
    assert S.s007(bb_doc(module="leaf"), LintCtx(rtl=rtl(sub_module="$paramod$4f2a\\leaf"))) == []


def test_s007_box_not_in_rtl():
    vs = S.s007(bb_doc(), LintCtx(rtl=RtlInfo({"top": rtl().modules["top"]})))
    assert len(vs) == 1 and "u_sub" in vs[0].message and vs[0].shape_ids == [200]


def test_s007_without_rtl_skips():
    assert S.s007(bb_doc(box_ports=(("zz", "in"), ("q", "out"))), LintCtx()) == []


# ---- S009: a net on a box port is the parent's connection to that instance port
def test_s009_box_nets_resolve_against_the_parent_connection():
    assert S.s009(bb_doc(), LintCtx(rtl=rtl())) == []


def test_s009_sub_module_internal_net_on_a_box_port_warns():
    """`stage` lives one RTL level below (inside leaf): never descend into the sub-module."""
    vs = S.s009(bb_doc(nets=("stage", "y")), LintCtx(rtl=rtl()))
    assert len(vs) == 1 and "stage" in vs[0].message and 50 in vs[0].shape_ids


def test_s009_parent_net_wired_to_the_wrong_box_port_warns():
    """`w` is a net of top, but top connects u_sub.d to `a`, not to `w`."""
    vs = S.s009(bb_doc(nets=("w", "y")), LintCtx(rtl=rtl()))
    assert len(vs) == 1 and "'w'" in vs[0].message and "u_sub.d" in vs[0].message and "'a'" in vs[0].message


def test_s009_without_connection_data_falls_back_to_the_parent_nets():
    assert S.s009(bb_doc(nets=("w", "y")), LintCtx(rtl=rtl(cells=False))) == []
    assert len(S.s009(bb_doc(nets=("stage", "y")), LintCtx(rtl=rtl(cells=False)))) == 1


def test_s009_bus_slice_on_a_box_port():
    r = rtl()
    r.modules["top"].cells["u_sub"]["d"] = {"bus"}
    r.modules["top"].nets.add("bus")
    assert S.s009(bb_doc(nets=("bus[3]", "y")), LintCtx(rtl=r)) == []


# ---- S008: nothing inside a box
def test_s008_skips_a_box():
    r = rtl(sub_params={"STAGES": 3, "RESET_VALUE": 1})
    assert S.s008(bb_doc(), LintCtx(rtl=r)) == []


# ---- S016: a sub-IP instance of a drawn module that is neither a box nor expanded
def test_s016_missing_sub_ip_warns():
    vs = S.s016(bb_doc(box=False), LintCtx(rtl=rtl()))
    assert len(vs) == 1 and "u_sub" in vs[0].message and "top" in vs[0].message and vs[0].shape_ids == [100]


def test_s016_box_or_expand_or_component_covers_it():
    assert S.s016(bb_doc(), LintCtx(rtl=rtl())) == []
    assert S.s016(bb_doc(box=False, parent_data={"Expand": "u_sub"}), LintCtx(rtl=rtl())) == []
    ff = sh(300, 5, 5, "DFF", {"Inst": "u_sub", "SyncStage": "1"}, w=1.1, h=1.4)     # drawn as a component (sync cell / chain head)
    assert S.s016(bb_doc(box=False, extra=[ff]), LintCtx(rtl=rtl())) == []


def test_s016_child_drawn_as_its_own_module_box():
    d = bb_doc(box=False)
    pg = d.pages[0]
    pg.shapes[400] = sh(400, 15, 5, "Module", {"Inst": "u_sub"}, w=4, h=4)
    pg.containers[400] = Container(400, "plain", [])
    assert S.s016(d, LintCtx(rtl=rtl())) == []


def test_s016_needs_rtl():
    assert S.s016(bb_doc(box=False), LintCtx()) == []


def test_s016_registered_as_warn():
    rules = {r["id"]: r for r in runner.load_rules([RULES])}
    assert rules["S016"]["severity"] == "warn" and rules["S016"]["check"] == "visiowork.lint.schem_rules:s016"
    rep = runner.run(bb_doc(box=False), [RULES], LintCtx(rtl=rtl()))
    assert [v.rule for v in rep.violations if v.rule == "S016"] == ["S016"] and rep.status == "PASS"


# ---- other rules see a box port like any pin
def test_s002_matches_a_box_port_as_primary():
    p = bb_doc().pages[0]
    assert S._match_pin(p, p.shapes[201], "u_sub.d")
    assert not S._match_pin(p, p.shapes[201], "u_sub.q")
    assert not S._match_pin(p, p.shapes[201], "top.d")


# ---- the box is a container holding its ports (one drag moves them); the rules see through it
def nested_doc(**kw):
    """bb_doc with the binding the builder now makes: the box (200) is a container nested in `top` and holds its ports."""
    d = bb_doc(**kw)
    pg = d.pages[0]
    ports = [i for i, s in pg.shapes.items() if s.data.get("Box")]
    pg.containers[100].members = [m for m in pg.containers[100].members if m not in ports]
    pg.shapes[200].user["msvStructureType"] = "Container"
    pg.containers[200] = Container(200, "plain", ports)
    return d


def test_nested_box_is_not_linted_as_a_module():
    assert S.s007(nested_doc(), LintCtx(rtl=rtl())) == []
    assert S.s016(nested_doc(), LintCtx(rtl=rtl())) == []
    assert S.s016(nested_doc(box=True), LintCtx(rtl=rtl())) == []
    assert len(S.s007(nested_doc(box_ports=(("dd", "in"), ("q", "out"))), LintCtx(rtl=rtl()))) == 2


def test_nested_box_nets_still_resolve_in_the_parent():
    assert S.s009(nested_doc(), LintCtx(rtl=rtl())) == []
    assert S.s009(nested_doc(nets=("w", "y")), LintCtx(rtl=rtl(cells=False))) == []         # fallback pool = the parent's nets
    assert len(S.s009(nested_doc(nets=("stage", "y")), LintCtx(rtl=rtl(cells=False)))) == 1
    assert S._owner(nested_doc().pages[0], 201).id == 100


def test_nested_box_ports_count_as_container_members():
    from visiowork.lint import common
    assert common.c003(nested_doc(), LintCtx()) == []


# ---- S017: every black-box port lies on its box's edge (a box dragged without its ports is caught)
def edge_doc(dx=0.0, port_dx=0.0):
    """box 200 = [3.5, 6.5] x [3.5, 6.5]; port d (in, 0.7 wide) against the left edge, q (out) against the right edge."""
    d = nested_doc()
    pg = d.pages[0]
    pg.shapes[200].pin = (5.0 + dx, 5.0)
    pg.shapes[201].pin = (3.85 + port_dx, 5.0)
    pg.shapes[202].pin = (6.15, 5.0)
    return d


def test_s017_ports_on_the_edges_are_clean():
    assert S.s017(edge_doc(), LintCtx()) == []


def test_s017_box_dragged_without_its_ports():
    vs = S.s017(edge_doc(dx=1.0), LintCtx())
    assert sorted(v.shape_ids for v in vs) == [[201, 200], [202, 200]]
    assert all("u_sub" in v.message for v in vs)


def test_s017_port_off_its_edge_or_on_the_wrong_side():
    vs = S.s017(edge_doc(port_dx=0.3), LintCtx())                  # pulled into the box
    assert [v.shape_ids for v in vs] == [[201, 200]] and "'d'" in vs[0].message
    d = edge_doc()
    d.pages[0].shapes[201].pin = (6.15, 5.0)                       # an input against the right edge
    assert [v.shape_ids for v in S.s017(d, LintCtx())] == [[201, 200]]
    d = edge_doc()
    d.pages[0].shapes[201].pin = (3.85, 6.8)                       # past the top of the box
    assert [v.shape_ids for v in S.s017(d, LintCtx())] == [[201, 200]]


def test_s017_registered_as_error():
    rules = {r["id"]: r for r in runner.load_rules([RULES])}
    assert rules["S017"]["severity"] == "error" and rules["S017"]["check"] == "visiowork.lint.schem_rules:s017"
    assert runner.run(edge_doc(dx=1.0), [RULES], LintCtx()).status == "FAIL"
