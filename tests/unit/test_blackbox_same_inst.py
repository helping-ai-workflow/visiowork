"""Two black boxes with the same `inst` under different parents (RTL instance names are unique only within their parent): the spec
identifies a box by (parent, inst), nets spell an ambiguous box port `<parent>/<inst>.<port>`, box ports carry BoxParent, and the lint
(S007 / S009 / S016 / S017) judges each box against its own RTL instance. RTL: tests/fixtures/rtl/twin_parents.sv."""
import copy
import pathlib

import pytest
import yaml

from tests.unit.test_schem_blackbox import _dry
from visiowork import __main__ as cli
from visiowork.lint import schem_rules as S
from visiowork.lint.runner import LintCtx
from visiowork.rtl.yosys import ModInfo, RtlInfo
from visiowork.schem import build
from visiowork.schem.spec import SchemSpec, SpecError

ROOT = pathlib.Path(__file__).resolve().parents[2]
RTL = ROOT / "tests" / "fixtures" / "rtl" / "twin_parents.sv"
BOX_RULES = {"S007", "S009", "S016", "S017"}


def twin():
    """side_a (u_a) and side_b (u_b) on one page, each with a black box `u_event` (ev_master / ev_slave)."""
    return {
        "modules": [
            {"inst": "u_a", "rect": [0.5, 0.5, 5.0, 3.0], "ports": [
                {"port": "clk_a", "dir": "in", "side": "left", "pos": 1.4},
                {"port": "req", "dir": "in", "side": "left", "pos": 2.0},
                {"port": "ack", "dir": "out", "side": "right", "pos": 2.0}]},
            {"inst": "u_b", "rect": [6.5, 0.5, 5.0, 3.0], "ports": [
                {"port": "clk_b", "dir": "in", "side": "left", "pos": 1.4},
                {"port": "ack_in", "dir": "in", "side": "left", "pos": 2.0},
                {"port": "done", "dir": "out", "side": "right", "pos": 2.0}]},
        ],
        "submodules": [
            {"inst": "u_event", "module": "ev_master", "parent": "u_a", "rect": [2.0, 1.0, 2.0, 1.6], "ports": [
                {"port": "clk", "dir": "in", "side": "left", "pos": 1.4},
                {"port": "req", "dir": "in", "side": "left", "pos": 2.0},
                {"port": "ack", "dir": "out", "side": "right", "pos": 2.0}]},
            {"inst": "u_event", "module": "ev_slave", "parent": "u_b", "rect": [8.0, 1.0, 2.0, 1.6], "ports": [
                {"port": "clk", "dir": "in", "side": "left", "pos": 1.4},
                {"port": "ack", "dir": "in", "side": "left", "pos": 2.0},
                {"port": "done", "dir": "out", "side": "right", "pos": 2.0}]},
        ],
        "instances": [],
        "nets": [
            {"net": "clk_a", "driver": "u_a.clk_a", "sinks": ["u_a/u_event.clk"]},
            {"net": "req", "driver": "u_a.req", "sinks": ["u_a/u_event.req"]},
            {"net": "ack", "driver": "u_a/u_event.ack", "sinks": ["u_a.ack"]},
            {"net": "clk_b", "driver": "u_b.clk_b", "sinks": ["u_b/u_event.clk"]},
            {"net": "ack_in", "driver": "u_b.ack_in", "sinks": ["u_b/u_event.ack"]},
            {"net": "done", "driver": "u_b/u_event.done", "sinks": ["u_b.done"]},
        ],
    }


def twin_rtl():
    """What yosys reports for tests/fixtures/rtl/twin_parents.sv, top twin_top (see test_yosys_cross_check_of_twin_parents)."""
    top = ModInfo("twin_top", {"clk_a": "input", "clk_b": "input", "req": "input", "done": "output"}, {},
                  {"clk_a", "clk_b", "req", "done", "ack"},
                  {"u_a": {"clk_a": {"clk_a"}, "req": {"req"}, "ack": {"ack"}},
                   "u_b": {"clk_b": {"clk_b"}, "ack_in": {"ack"}, "done": {"done"}}})
    a = ModInfo("side_a", {"clk_a": "input", "req": "input", "ack": "output"}, {}, {"clk_a", "req", "ack"},
                {"u_event": {"clk": {"clk_a"}, "req": {"req"}, "ack": {"ack"}}})
    b = ModInfo("side_b", {"clk_b": "input", "ack_in": "input", "done": "output"}, {}, {"clk_b", "ack_in", "done"},
                {"u_event": {"clk": {"clk_b"}, "ack": {"ack_in"}, "done": {"done"}}})
    m = ModInfo("ev_master", {"clk": "input", "req": "input", "ack": "output"}, {}, {"clk", "req", "ack"})
    s = ModInfo("ev_slave", {"clk": "input", "ack": "input", "done": "output"}, {}, {"clk", "ack", "done"})
    return RtlInfo({"twin_top": top, "twin_top.u_a": a, "twin_top.u_b": b, "twin_top.u_a.u_event": m, "twin_top.u_b.u_event": s})


def write(tmp_path, d, name="twin.yaml"):
    p = tmp_path / name
    p.write_text(yaml.safe_dump(d))
    return p


# ---- spec / build ----
def test_two_same_named_boxes_under_different_parents_build():
    sp = SchemSpec.from_dict(twin())
    assert sp.submodule("u_a/u_event").module == "ev_master" and sp.submodule("u_b/u_event").module == "ev_slave"
    ops = build.schem_ops(sp).ops
    drops = {o["ref"]: o for o in ops if o["kind"] == "drop"}
    ports = [o for o in drops.values() if o.get("data", {}).get("Box") == "u_event"]
    assert sorted((o["data"]["BoxParent"], o["data"]["Port"]) for o in ports) == [
        ("u_a", "ack"), ("u_a", "clk"), ("u_a", "req"), ("u_b", "ack"), ("u_b", "clk"), ("u_b", "done")]
    # every wire lands on the port of its own box
    for o in ops:
        if o["kind"] != "connect":
            continue
        for ref in (o["from_shape"], o["to_shape"]):
            d = drops[ref]["data"]
            if d.get("Box"):
                want = "u_a" if o["data"]["Net"] in ("clk_a", "req", "ack") else "u_b"
                assert d["BoxParent"] == want, (o["data"]["Net"], d)


def test_ambiguous_plain_box_pin_is_an_error():
    d = twin()
    d["nets"][1]["sinks"] = ["u_event.req"]
    with pytest.raises(SpecError, match=r"u_a/u_event.*u_b/u_event|<parent>/<inst>"):
        SchemSpec.from_dict(d)


def test_plain_box_pin_still_valid_when_unique():
    d = twin()
    del d["submodules"][1]
    d["nets"] = [n for n in d["nets"] if n["net"] in ("clk_a", "req", "ack")]
    d["nets"][1]["sinks"] = ["u_event.req"]
    sp = SchemSpec.from_dict(d)
    assert sp.resolve("u_event.req")[2].parent == "u_a" and sp.resolve("u_a/u_event.req")[2].parent == "u_a"


def test_same_inst_under_the_same_parent_is_a_duplicate():
    d = twin()
    d["submodules"].append(copy.deepcopy(d["submodules"][0]))
    with pytest.raises(SpecError, match="duplicate"):
        SchemSpec.from_dict(d)


def test_unknown_parent_slash_inst():
    d = twin()
    d["nets"][1]["sinks"] = ["u_x/u_event.req"]
    with pytest.raises(SpecError, match="u_x/u_event"):
        SchemSpec.from_dict(d)


def test_spec_docstring_documents_the_parent_slash_spelling():
    import visiowork.schem.spec as spec
    assert "<parent>/<inst>.<port>" in spec.__doc__


# ---- lint: each box judged against its own RTL instance ----
def test_dry_run_judges_each_box_against_its_own_rtl_instance(monkeypatch, tmp_path, capsys):
    rc, rep = _dry(write(tmp_path, twin()), monkeypatch, tmp_path, capsys, twin_rtl())
    assert rc == 0 and rep["errors"] == 0, rep
    assert not {v["rule"] for v in rep["violations"]} & BOX_RULES, rep


def test_s007_wrong_port_on_one_box_names_only_that_box(monkeypatch, tmp_path, capsys):
    d = twin()
    d["submodules"][1]["ports"][2]["port"] = "fin"                 # u_b/u_event: done -> fin
    d["nets"][5]["driver"] = "u_b/u_event.fin"
    rc, rep = _dry(write(tmp_path, d), monkeypatch, tmp_path, capsys, twin_rtl())
    s7 = [v["message"] for v in rep["violations"] if v["rule"] == "S007"]
    assert rc == 1 and len(s7) == 2 and all("u_b/u_event" in m for m in s7), s7
    assert any("'fin'" in m for m in s7) and any("'done'" in m for m in s7)


def test_s009_net_on_a_box_port_is_judged_by_its_own_parent(monkeypatch, tmp_path, capsys):
    d = twin()
    d["nets"][4]["net"] = "ack_x"                                  # side_b connects ack_in to u_event.ack
    rc, rep = _dry(write(tmp_path, d), monkeypatch, tmp_path, capsys, twin_rtl())
    s9 = [v["message"] for v in rep["violations"] if v["rule"] == "S009"]
    assert len(s9) == 1 and "ack_x" in s9[0] and "'ack_in'" in s9[0] and "twin_top.u_b" in s9[0], s9


def test_s016_one_box_does_not_cover_the_other_parents_child(monkeypatch, tmp_path, capsys):
    d = twin()
    del d["submodules"][1]                                         # u_b's u_event is not drawn
    d["nets"] = [n for n in d["nets"] if n["net"] in ("clk_a", "req", "ack")]
    for n in d["nets"]:
        n["driver"] = n["driver"].replace("u_a/", "")
        n["sinks"] = [s.replace("u_a/", "") for s in n["sinks"]]
    rc, rep = _dry(write(tmp_path, d), monkeypatch, tmp_path, capsys, twin_rtl())
    s16 = [v["message"] for v in rep["violations"] if v["rule"] == "S016"]
    assert len(s16) == 1 and "u_b" in s16[0] and "u_event" in s16[0], s16


def test_s017_box_ports_belong_to_their_own_box(monkeypatch, tmp_path, capsys):
    rc, rep = _dry(write(tmp_path, twin()), monkeypatch, tmp_path, capsys)
    assert not [v for v in rep["violations"] if v["rule"] == "S017"], rep
    d = twin()                                                     # u_b's box moved off its ports (spec-level: ports stay put)
    from visiowork.model import Connect, Container, Document, Page, Shape
    sh = lambda i, x, y, m, data, w=0.7, h=0.2: Shape(i, f"S{i}", m, "", data, {}, (x, y), (w, h), False, 1)
    shapes = [sh(10, 3, 1.8, "Text", {"Role": "BlackBox", "Inst": "u_event", "Parent": "u_a"}, 2, 1.6),
              sh(11, 2.35, 2.0, "PortIn", {"Port": "req", "Dir": "in", "Box": "u_event", "BoxParent": "u_a"}),
              sh(20, 10, 1.8, "Text", {"Role": "BlackBox", "Inst": "u_event", "Parent": "u_b"}, 2, 1.6),
              sh(21, 9.35, 2.0, "PortIn", {"Port": "ack", "Dir": "in", "Box": "u_event", "BoxParent": "u_b"})]
    doc = Document("t.vsdx", [Page(1, "P", 20.0, 20.0, {s.id: s for s in shapes}, [],
                                   {10: Container(10, "plain", [11]), 20: Container(20, "plain", [21])})])
    assert S.s017(doc, LintCtx()) == []
    shapes[2] = sh(20, 11, 1.8, "Text", {"Role": "BlackBox", "Inst": "u_event", "Parent": "u_b"}, 2, 1.6)
    doc.pages[0].shapes[20] = shapes[2]
    vs = S.s017(doc, LintCtx())
    assert [v.shape_ids for v in vs] == [[21, 20]] and "u_b/u_event" in vs[0].message


# ---- yosys cross-check of the fixture (needs yosys)
@pytest.mark.yosys
def test_yosys_cross_check_of_twin_parents(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    rc = cli.main(["schem", "build", "--spec", str(write(tmp_path, twin())), "--dry-run", "--rtl-files", str(RTL), "--top", "twin_top"])
    out = capsys.readouterr().out
    rep = yaml.safe_load(out[out.index("status:"):])
    assert rc == 0 and rep["errors"] == 0 and not {v["rule"] for v in rep["violations"]} & BOX_RULES, rep
