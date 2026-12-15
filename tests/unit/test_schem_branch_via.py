"""Per-branch bends: `branch_via: {<sink>: [[x, y], ...]}` routes the connector from that sink's junction through invisible bends (the
`via` waypoints), every piece horizontal or vertical, the first bend aligned with the junction. Case: u_fifo.push_full (black-box output,
right edge) feeds u_tready.in1 straight to the right and u_push_req.in2, which sits LEFT of the box: the branch must go back around the
box instead of a free connector Visio routes through it."""
import pytest
import yaml

from visiowork import __main__ as cli
from visiowork import com
from visiowork import preview as pv
from visiowork.schem import build
from visiowork.schem.spec import SchemSpec, SpecError, translate
from tests.unit.schem_open import open_unwired

LOOP = [[14.0, 0.6], [5.8, 0.6], [5.8, 3.3]]


def spec(branch=True, **net):
    n = {"net": "push_full", "driver": "u_fifo.push_full", "sinks": ["u_tready.in1", "u_push_req.in2"], "primary": "u_tready.in1",
         "taps": {"u_push_req.in2": 14.0}, **net}
    if branch:
        n["branch_via"] = {"u_push_req.in2": LOOP}
    return {"modules": [{"inst": "m", "rect": [0.5, 0.2, 19, 6]}],
            "submodules": [{"inst": "u_fifo", "module": "fifo", "parent": "m", "rect": [7.5, 2.0, 5.5, 3.0],
                            "ports": [{"port": "push_full", "dir": "out", "side": "right", "pos": 3.4}]}],
            "instances": [{"inst": "u_push_req", "master": "NAND2", "at": [6.8, 3.4], "module": "m"},      # in2 at (6.3, 3.3)
                          {"inst": "u_tready", "master": "AND2", "at": [17.5, 3.3], "module": "m"}],       # in1 at (17.0, 3.4)
            "nets": [n]}


def bends(o):
    return [(x["x"], x["y"]) for x in o if x["kind"] == "drop" and (x.get("data") or {}).get("Role") == "Bend"]


def test_branch_goes_through_its_bends():
    o = build.schem_ops(SchemSpec.from_dict(spec())).ops
    assert bends(o) == [tuple(p) for p in LOOP]
    j = next(x for x in o if x["kind"] == "drop" and x["master"].endswith("!junction"))
    assert (j["x"], j["y"]) == (14.0, 3.4)
    first = next(x for x in o if x["kind"] == "connect" and x["from_shape"] == j["ref"]
                 and any(b["ref"] == x["to_shape"] for b in o if b["kind"] == "drop" and (b.get("data") or {}).get("Role") == "Bend"))
    assert first is not None


def test_spec_and_translate():
    sp = SchemSpec.from_dict(spec())
    assert sp.nets[0].branch_via == {"u_push_req.in2": [tuple(p) for p in LOOP]}
    assert translate(sp, 1.0, 0.5).nets[0].branch_via["u_push_req.in2"][0] == (15.0, 1.1)


@pytest.mark.parametrize("mut, what", [
    (lambda n: n["branch_via"].update({"nope.in1": [[1, 1]]}), "not one of its sinks"),
    (lambda n: n.update(branch_via={"u_tready.in1": [[16.0, 3.4]]}), "main sink"),
    (lambda n: n.update(branch_via={"u_push_req.in2": [[14.0, 0.6], [5.8, 0.9], [5.8, 3.3]]}), "horizontal or vertical"),
    (lambda n: n.update(branch_via={"u_push_req.in2": [[13.0, 0.6], [5.8, 0.6], [5.8, 3.3]]}), "horizontal or vertical"),
])
def test_bad_branch_via_raises(mut, what):
    d = spec()
    mut(d["nets"][0])
    with pytest.raises(SpecError, match=what):
        build.schem_ops(SchemSpec.from_dict(d))


def test_not_with_label_or_spine():
    for k, v in (("style", "label"), ("spine_x", 15.0)):
        d = spec(**{k: v})
        d["nets"][0].pop("taps")
        with pytest.raises(SpecError, match="branch_via"):
            build.schem_ops(SchemSpec.from_dict(d))


def dry(d, monkeypatch, tmp_path, capsys):
    for n in ("read", "apply", "export_png", "attach"):
        monkeypatch.setattr(com, n, lambda *a, **k: pytest.fail("COM touched"))
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(d))
    rc = cli.main(["schem", "build", "--spec", str(p), "--dry-run"])
    out = capsys.readouterr().out
    return rc, yaml.safe_load(out[out.index("status:"):])


def test_lint_passes_and_judges_the_first_bend(monkeypatch, tmp_path, capsys):
    rc, rep = dry(open_unwired(spec()), monkeypatch, tmp_path, capsys)
    assert rc == 0 and rep["errors"] == 0, rep
    assert not {v["rule"] for v in rep["violations"]} & {"S001", "S002", "S003", "S019"}, rep


def test_a_bend_run_through_the_box_is_caught(monkeypatch, tmp_path, capsys):
    d = spec()
    d["nets"][0]["branch_via"] = {"u_push_req.in2": [[14.0, 4.0], [5.8, 4.0], [5.8, 3.3]]}    # row 4.0 crosses u_fifo (2.0 .. 5.0)
    rc, rep = dry(d, monkeypatch, tmp_path, capsys)
    assert any(v["rule"] == "S019" and "u_fifo" in v["message"] for v in rep["violations"]), rep


def test_preview_draws_the_loop(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(spec()))
    doc = str(tmp_path / "d.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", "20", "--height", "6.5"]) == 0
    cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"])
    sc = pv.scene(doc, 1)
    pts = set()
    for w in (x for x in sc.items if x.get("tag") == "wire"):
        pts |= {(round(a, 3), round(b, 3)) for a, b in w["pts"]}
    assert {(14.0, 3.4), (14.0, 0.6), (5.8, 0.6), (5.8, 3.3), (6.3, 3.3)} <= pts
