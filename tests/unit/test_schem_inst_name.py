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
