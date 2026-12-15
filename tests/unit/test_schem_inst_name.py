"""A flip-flop's instance name never reads as a label on a wire: the name was always put 0.06 in left of its clr / set wire (InstLeft), and
the last piece into a net's trunk-end pin is one straight vertical, so on a clr pin that ends its net's trunk the name sat right beside the
red reset drop. It is now placed where no wire runs within 0.1 in (its usual spot, else left, right, below-centre); lint S023 warns about
an instance name within 0.08 in of a wire (the old spot was 0.06 in off it)."""
import yaml
import pytest

from visiowork import __main__ as cli
from visiowork import preview as pv
from visiowork.lint import runner, schem_rules as S
from visiowork.vsdx import read as vread


def spec(n=1):
    return {"modules": [{"inst": "m", "rect": [0.5, 0.5, 9, 5], "ports": [
                {"port": "rst_n", "dir": "in", "side": "left", "pos": 1.0}, {"port": "clk", "dir": "in", "side": "left", "pos": 2.7},
                {"port": "d", "dir": "in", "side": "left", "pos": 3.3}, {"port": "q", "dir": "out", "side": "right", "pos": 3.3}]}],
            "instances": [{"inst": "data_s_reg", "master": "DFF-CLR", "at": [5, 3], "module": "m"}],
            "nets": [{"net": "rst_n", "driver": "m.rst_n", "sinks": ["data_s_reg.clr"]},
                     {"net": "clk", "driver": "m.clk", "sinks": ["data_s_reg.clk"]},
                     {"net": "d", "driver": "m.d", "sinks": ["data_s_reg.d"]}, {"net": "q", "driver": "data_s_reg.q", "sinks": ["m.q"]}]}


@pytest.fixture
def built(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))

    def make(d, name="s"):
        p = tmp_path / f"{name}.yaml"
        p.write_text(yaml.safe_dump(d))
        doc = str(tmp_path / f"{name}.vsdx")
        assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", "10", "--height", "6"]) == 0
        cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"])
        return doc
    return make


def _wires(doc):
    return [(a, b) for w in pv.scene(doc, 1).items if w.get("tag") == "wire" for a, b in zip(w["pts"], w["pts"][1:])]


def _name_box(doc, inst):
    p = vread.read(doc).pages[0]
    s = next(s for s in p.shapes.values() if s.data.get("Inst") == inst and not s.one_d)
    return S.inst_name_box(s)


def test_the_name_keeps_clear_of_the_clr_drop(built):
    doc = built(spec())
    box = _name_box(doc, "data_s_reg")
    d = min(S._box_seg_dist(box, a, b) for a, b in _wires(doc))
    assert d >= 0.1 - 1e-6, (box, d)
    assert S.s023(vread.read(doc), runner.LintCtx()) == []


def test_the_preview_draws_the_name_in_its_box(built):
    doc = built(spec())
    box = _name_box(doc, "data_s_reg")
    t = next(i for i in pv.scene(doc, 1).items if i.get("tag") == "txt_inst" and i.get("s") == "data_s_reg")
    assert box[0] - 0.02 <= t["x"] <= box[2] + 0.02 and box[1] - 0.02 <= t["y"] <= box[3] + 0.02, (t, box)


def test_s023_warns_a_name_beside_a_wire(built, monkeypatch):
    from visiowork.vsdx import recalc
    monkeypatch.setattr(recalc, "_place_inst_names", lambda *a, **k: None)     # the old fixed spot: 0.06 in left of the clr wire
    doc = built(spec(), "old")
    v = S.s023(vread.read(doc), runner.LintCtx())
    assert v and all(x.severity == "warn" and "data_s_reg" in x.message and "wire" in x.message for x in v), [x.message for x in v]


# a register whose name is wider than the room under it: its EN / clk wires come up just left of the box (vertical, 0.25 in off it),
# its clr drop runs down the middle and its Q wire turns down just right of it, so the name's left, right and below-centre spots all
# touch a wire (seen on a real page: S023 kept warning after a rebuild). The name now slides / drops to the nearest spot clear of
# every wire, off every part body, inside its module.
def spec_tight():
    reg = "capture_hold_data_reg"
    return {"modules": [{"inst": "m", "rect": [0.5, 0.5, 8, 5], "ports": [
                {"port": "d", "dir": "in", "side": "left", "pos": 4.3}, {"port": "go", "dir": "in", "side": "left", "pos": 2.2},
                {"port": "clk", "dir": "in", "side": "left", "pos": 1.8}, {"port": "rst_n", "dir": "in", "side": "left", "pos": 1.4},
                {"port": "q", "dir": "out", "side": "right", "pos": 1.4}]}],
            "instances": [{"inst": reg, "master": "DFFE", "props": {"Reset": "ACLR"}, "at": [4.0, 4.0], "module": "m"},
                          {"inst": "next_reg", "master": "DFF", "at": [6.4, 2.0], "module": "m"}],
            "nets": [{"net": "rst_n", "driver": "m.rst_n", "sinks": [f"{reg}.clr"]},
                     {"net": "clk", "driver": "m.clk", "sinks": [f"{reg}.clk", "next_reg.clk"]},
                     {"net": "go", "driver": "m.go", "sinks": [f"{reg}.en"]},
                     {"net": "d", "driver": "m.d", "sinks": [f"{reg}.d"]},
                     {"net": "q", "driver": f"{reg}.q", "sinks": ["next_reg.d"]},
                     {"net": "q2", "driver": "next_reg.q", "sinks": ["m.q"]}]}


def test_the_name_slides_clear_when_every_usual_spot_touches_a_wire(built):
    doc = built(spec_tight(), "tight")
    box = _name_box(doc, "capture_hold_data_reg")
    d = min(S._box_seg_dist(box, a, b) for a, b in _wires(doc))
    assert d >= 0.08 - 1e-6, (box, d)
    assert S.s023(vread.read(doc), runner.LintCtx()) == []
    p = vread.read(doc).pages[0]
    for s in p.shapes.values():                    # off every part body, inside its module
        if s.one_d or not s.master.startswith(("DFF", "Port", "Module")):
            continue
        b = s.bbox()
        if s.master == "Module":
            assert b[0] < box[0] and box[2] < b[2] and b[1] < box[1] and box[3] < b[3], (box, b)
        else:
            assert not (box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3]), (box, s.master, b)
    t = next(i for i in pv.scene(doc, 1).items if i.get("tag") == "txt_inst" and i.get("s") == "capture_hold_data_reg")
    assert box[0] - 0.02 <= t["x"] <= box[2] + 0.02 and box[1] - 0.02 <= t["y"] <= box[3] + 0.02, (t, box)
