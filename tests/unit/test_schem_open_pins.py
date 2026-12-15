"""Unconnected part pins: lint S021 (an input pin a part draws is on no net: error) / S022 (an output drives nothing: warning), and
the instance key `open: {pin: reason}` for a pin left out on purpose (drawn as a grey stub ending in "… reason")."""
import pytest
import yaml

from visiowork import __main__ as cli
from visiowork import com
from visiowork import preview as pv
from visiowork.schem import build
from visiowork.schem.spec import SchemSpec, SpecError


def spec(**open_):
    """m.clk / m.rst_n / m.din -> one DFF-CLR whose q goes out on m.dout; `open_` = the instance's open map."""
    ff = {"inst": "u_q", "master": "DFF-CLR", "at": [5.0, 3.0], "module": "m"}
    if open_:
        ff["open"] = open_
    return {"modules": [{"inst": "m", "rect": [0.5, 0.5, 9.0, 5.0],
                         "ports": [{"port": "din", "dir": "in", "side": "left", "pos": 3.3},
                                   {"port": "clk", "dir": "in", "side": "left", "pos": 2.7},
                                   {"port": "rst_n", "dir": "in", "side": "left", "pos": 1.2},
                                   {"port": "dout", "dir": "out", "side": "right", "pos": 3.3}]}],
            "instances": [ff],
            "nets": [{"net": "din", "driver": "m.din", "sinks": ["u_q.d"]},
                     {"net": "clk", "driver": "m.clk", "sinks": ["u_q.clk"]},
                     {"net": "rst_n", "driver": "m.rst_n", "sinks": ["u_q.clr"]},
                     {"net": "dout", "driver": "u_q.q", "sinks": ["m.dout"]}]}


def without(d, net):
    d["nets"] = [n for n in d["nets"] if n["net"] != net]
    return d


def dry(d, monkeypatch, tmp_path, capsys):
    for n in ("read", "apply", "export_png", "attach"):
        monkeypatch.setattr(com, n, lambda *a, **k: pytest.fail("COM touched"))
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(d, allow_unicode=True))
    cli.main(["schem", "build", "--spec", str(p), "--dry-run"])
    out = capsys.readouterr().out
    return yaml.safe_load(out[out.index("status:"):])


def rules(rep, rid):
    return [v for v in rep["violations"] if v["rule"] == rid]


def test_complete_flip_flop_passes(monkeypatch, tmp_path, capsys):
    rep = dry(spec(), monkeypatch, tmp_path, capsys)
    assert rep["errors"] == 0 and not rules(rep, "S021") and not rules(rep, "S022"), rep


def test_flip_flop_without_d_net_is_an_error(monkeypatch, tmp_path, capsys):
    rep = dry(without(spec(), "din"), monkeypatch, tmp_path, capsys)
    s21 = rules(rep, "S021")
    assert rep["status"] == "FAIL" and len(s21) == 1 and s21[0]["severity"] == "error" and "u_q.d" in s21[0]["message"], rep


def test_open_d_with_a_reason_passes_and_the_stub_shows(monkeypatch, tmp_path, capsys):
    d = without(spec(d="next-state logic not drawn"), "din")
    rep = dry(d, monkeypatch, tmp_path, capsys)
    assert rep["errors"] == 0 and not rules(rep, "S021"), rep
    ops = build.schem_ops(SchemSpec.from_dict(d)).ops
    stub = [o for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Role") == "OpenStub"]
    note = [o for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Role") == "OpenPin"]
    assert len(stub) == 1 and len(note) == 1 and note[0]["data"]["Reason"] == "next-state logic not drawn"
    texts = [o["text"] for o in ops if o["kind"] == "set_text"]
    assert "… next-state logic not drawn" in texts
    dx, dy = build.inst_pin_xy(SchemSpec.from_dict(d).instances[0], "d")
    assert stub[0]["x"] < dx and abs(stub[0]["y"] - dy) < 1e-6 and note[0]["x"] < stub[0]["x"]    # out of the d pin, to the left
    assert not [o for o in ops if o["kind"] == "connect" and "u_q" in str(o) and o.get("to_cp") == "d"]


def test_open_stub_in_preview(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(without(spec(d="next-state logic not drawn"), "din"), allow_unicode=True))
    doc = str(tmp_path / "s.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "S", "--width", "10", "--height", "6"]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"]) == 0
    sc = pv.scene(doc, 1)
    assert [t for t in sc.items if t.get("s") == "… next-state logic not drawn"]


def test_output_that_drives_nothing_warns(monkeypatch, tmp_path, capsys):
    rep = dry(without(spec(), "dout"), monkeypatch, tmp_path, capsys)
    s22 = rules(rep, "S022")
    assert len(s22) == 1 and s22[0]["severity"] == "warn" and "u_q.q" in s22[0]["message"], rep
    rep = dry(without(spec(q="observed on another page"), "dout"), monkeypatch, tmp_path, capsys)
    assert not rules(rep, "S022"), rep


def test_gate_with_an_unconnected_input(monkeypatch, tmp_path, capsys):
    d = spec()
    d["instances"].append({"inst": "u_and", "master": "AND2", "at": [3.0, 4.5], "module": "m"})
    d["nets"][0]["sinks"].append("u_and.in1")            # in2 and out are left unwired
    rep = dry(d, monkeypatch, tmp_path, capsys)
    assert [v["message"].split(":")[0] for v in rules(rep, "S021")] == ["u_and.in2"], rep
    assert [v["message"].split(":")[0] for v in rules(rep, "S022")] == ["u_and.out"], rep


def test_pins_follow_the_props():
    assert build.part_pins("DFF", {}) == (["d", "clk"], ["q"])
    assert build.part_pins("DFFE", {"Reset": "ACLR"}) == (["d", "clk", "en", "clr"], ["q"])
    assert build.part_pins("ff", {"Type": "LATCH", "Outputs": "QQN"}) == (["d", "en"], ["q", "qn"])
    assert build.part_pins("SYNC2", {}) == (["d", "clk", "rst"], ["q"])
    assert build.part_pins("gate", {"Inputs": "3"}) == (["in1", "in2", "in3"], ["out"])
    assert build.part_pins("INV", {}) == (["in1"], ["out"])
    assert build.part_pins("Module", {}) is None


@pytest.mark.parametrize("open_,msg", [({"d": ""}, "needs a reason"), ({"en": "x"}, "not a pin it draws"),
                                        ({"clk": "x"}, "also on a net")])
def test_open_is_checked(open_, msg):
    with pytest.raises(SpecError, match=msg):
        SchemSpec.from_dict(spec(**open_))


def test_inv_and_buf_have_one_input_whatever_inputs_says():
    """The INV preset carries the gate master's Inputs=2 in its Shape Data: it still draws (and needs) only in1."""
    assert build.part_pins("INV", {"Inputs": "2", "Type": "BUF", "InvertOut": "1"}) == (["in1"], ["out"])
    assert build.part_pins("gate", {"Inputs": "2", "Type": "BUF"}) == (["in1"], ["out"])
    from visiowork.lint import schem_rules as S
    from visiowork.lint.runner import LintCtx
    from visiowork.model import Connect, Document, Page, Shape
    inv = Shape(1, "S1", "INV", "", {"Inst": "u_tready", "Inputs": "2", "Type": "BUF"}, {}, (2, 2), (1, 0.4), False, 1)
    w1 = Shape(2, "S2", "Dynamic connector", "", {"Net": "a"}, {}, (1, 2), (0, 0), True, 1)
    w2 = Shape(3, "S3", "Dynamic connector", "", {"Net": "b"}, {}, (3, 2), (0, 0), True, 1)
    doc = Document("x", [Page(1, "P", 10, 10, {1: inv, 2: w1, 3: w2}, [Connect(2, "end", 1, "in1"), Connect(3, "begin", 1, "out")], {})])
    assert S.s021(doc, LintCtx()) == [] and S.s022(doc, LintCtx()) == []
