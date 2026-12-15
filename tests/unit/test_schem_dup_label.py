"""S024 (warn): a free text label (spec `labels:`) whose text equals a name the page already shows for an instance or a net -- the
name then appears twice. Exact text, same page / scope only."""
import yaml
import pytest

from visiowork import __main__ as cli
from visiowork.lint import runner, schem_rules as S
from visiowork.lint.runner import LintCtx
from visiowork.vsdx import read as vread

RULES = "skills/drawing-logic-schematic/rules.yaml"


def spec(labels, net_style=None):
    q = {"net": "pulse_a", "driver": "reg_a.q", "sinks": ["m.q"]}
    if net_style:
        q["style"] = net_style
    return {"modules": [{"inst": "m", "rect": [0.5, 0.5, 9, 5], "ports": [
                {"port": "clk", "dir": "in", "side": "left", "pos": 2.7}, {"port": "d", "dir": "in", "side": "left", "pos": 3.3},
                {"port": "q", "dir": "out", "side": "right", "pos": 3.3}]}],
            "instances": [{"inst": "reg_a", "master": "DFF", "at": [5, 3], "module": "m"}],
            "nets": [{"net": "clk", "driver": "m.clk", "sinks": ["reg_a.clk"]}, {"net": "data", "driver": "m.d", "sinks": ["reg_a.d"]}, q],
            "labels": [{"text": t, "at": [2.0, 1.5 + 0.5 * k]} for k, t in enumerate(labels)]}


@pytest.fixture
def built(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))

    def make(d):
        p = tmp_path / "s.yaml"
        p.write_text(yaml.safe_dump(d))
        doc = str(tmp_path / "s.vsdx")
        assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", "10", "--height", "6"]) == 0
        cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"])
        return vread.read(doc)
    return make


def test_label_repeating_an_instance_name_warns(built):
    d = built(spec(["reg_a", "toggle"]))
    vs = S.s024(d, LintCtx())
    assert len(vs) == 1 and "'reg_a'" in vs[0].message
    rep = runner.run(d, [RULES], LintCtx(), fix=False)
    assert [v.severity for v in rep.violations if v.rule == "S024"] == ["warn"]


def test_label_repeating_a_net_label_warns(built):
    vs = S.s024(built(spec(["pulse_a"], net_style="label")), LintCtx())
    assert len(vs) == 1 and "'pulse_a'" in vs[0].message


def test_distinct_or_near_miss_labels_pass(built):
    assert S.s024(built(spec(["toggle", "reg_a q", "Reg_a"])), LintCtx()) == []
    assert S.s024(built(spec(["pulse_a"])), LintCtx()) == []          # net drawn as a wire: its name is not shown
