"""S019: the geometry schem/build.py fixes must stay clear of part bodies. A junction is never inside an instance / black-box body (a);
a fixed straight segment (the trunk between junctions on the lane, a straight run from a pin on the trunk row, the drop from a junction
into a top / bottom pin) never crosses a body interior (b); a top pin (ff set) is fed from above and a bottom pin (async clr, sync rst)
from below (c). Positions come from shape pins and boxes, so `--dry-run` sees it too (the real case: rst_d_n of pulse_b
ran its trunk through pong_q and pend and fed pong_q.set from a junction inside pong_q)."""
import pathlib

import pytest
import yaml

from visiowork import __main__ as cli
from visiowork import com
from visiowork.lint import schem_rules as S
from visiowork.lint.runner import LintCtx

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXAMPLES = sorted((ROOT / "skills" / "drawing-logic-schematic").glob("example-*.yaml"))


def spec(set_ff_at=(5.0, 2.0), lane=None, clr_ff_at=(9.0, 3.0), box=None):
    """rst_n (port, y 1.6) -> ff1.set (top pin) and ff2.clr (bottom pin, main sink). ff1 body 1.3 .. 2.7 for the default centre."""
    d = {
        "modules": [{"inst": "m", "rect": [0.5, 0.5, 11, 6],
                     "ports": [{"port": "rst_n", "dir": "in", "side": "left", "pos": 1.6}]}],
        "instances": [{"inst": "ff1", "master": "DFF-SET", "at": list(set_ff_at), "module": "m"},
                      {"inst": "ff2", "master": "DFF-CLR", "at": list(clr_ff_at), "module": "m"}],
        "nets": [{"net": "rst_n", "driver": "m.rst_n", "sinks": ["ff1.set", "ff2.clr"], "primary": "ff2.clr"}],
    }
    if lane is not None:
        d["nets"][0]["lane"] = lane
    if box is not None:
        d["submodules"] = [box]
    return d


def dry(d, monkeypatch, tmp_path, capsys, extra=()):
    for n in ("read", "apply", "export_png", "attach"):
        monkeypatch.setattr(com, n, lambda *a, **k: pytest.fail("COM touched"))
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(d))
    rc = cli.main(["schem", "build", "--spec", str(p), "--dry-run", *extra])
    out = capsys.readouterr().out
    rep = yaml.safe_load(out[out.index("status:"):])
    return rc, [v for v in rep["violations"] if v["rule"] == "S019"]


def test_the_real_case_is_caught_in_dry_run(monkeypatch, tmp_path, capsys):
    """Trunk on row 1.6 through ff1 (body 1.3 .. 2.7): the junction for ff1.set sits inside ff1, the trunk crosses ff1, and the set pin on
    top is fed from below."""
    rc, s19 = dry(spec(), monkeypatch, tmp_path, capsys)
    msgs = " | ".join(v["message"] for v in s19)
    assert rc == 1 and all(v["severity"] == "error" for v in s19), msgs
    assert "inside" in msgs and "ff1" in msgs                       # (a)
    assert "crosses" in msgs                                         # (b)
    assert "from below" in msgs                                      # (c)


def test_a_lane_above_the_set_pin_is_clean(monkeypatch, tmp_path, capsys):
    """The fix the skill teaches: put the trunk above a set pin (lane), then drop down into it."""
    d = spec(set_ff_at=(5.0, 2.0), clr_ff_at=(9.0, 4.5))
    d["nets"][0]["lane"] = 3.2               # above ff1 (top 2.7), below ff2 (bottom 3.8)
    rc, s19 = dry(d, monkeypatch, tmp_path, capsys)
    assert s19 == [], s19


def test_bottom_pin_fed_from_above(monkeypatch, tmp_path, capsys):
    """ff2.clr (bottom) as a branch from a trunk above ff2: the drop runs down through ff2."""
    d = spec(set_ff_at=(9.0, 4.0), clr_ff_at=(7.0, 2.0))      # ff2 body 1.3 .. 2.7, its clr at the bottom; ff1.set (top 4.7) the main sink
    d["modules"][0]["ports"][0]["pos"] = 3.0
    d["nets"][0].update(sinks=["ff2.clr", "ff1.set"], primary="ff1.set", lane=5.2)
    d["modules"][0]["ports"].append({"port": "x", "dir": "in", "side": "left", "pos": 5.2})
    rc, s19 = dry(d, monkeypatch, tmp_path, capsys)
    msgs = " | ".join(v["message"] for v in s19)
    assert "from above" in msgs and "ff2" in msgs, msgs


def test_trunk_through_a_black_box(monkeypatch, tmp_path, capsys):
    box = {"inst": "u_bb", "module": "leaf", "parent": "m", "rect": [2.0, 1.0, 1.5, 1.5],
           "ports": [{"port": "a", "dir": "in", "side": "left", "pos": 2.2}]}
    d = spec(set_ff_at=(5.0, 3.2), clr_ff_at=(9.0, 3.0), box=box)
    d["nets"][0]["lane"] = 1.6               # trunk at y 1.6 from the port runs through u_bb (1.0 .. 2.5)
    d["nets"][0]["sinks"] = ["ff1.set", "ff2.clr"]
    rc, s19 = dry(d, monkeypatch, tmp_path, capsys)
    assert any("u_bb" in v["message"] and "crosses" in v["message"] for v in s19), s19


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_examples_are_clean(path, monkeypatch, tmp_path, capsys):
    d = yaml.safe_load(path.read_text(encoding="utf-8"))
    _rc, s19 = dry(d, monkeypatch, tmp_path, capsys)
    assert s19 == [], s19


def test_generated_vsdx_is_checked_too(monkeypatch, tmp_path):
    """The rule reads shape pins / boxes, which a --via vsdx file has exactly (its glued-end positions are not computed yet)."""
    from visiowork.vsdx.read import read
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(spec()))
    doc = str(tmp_path / "d.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", "12", "--height", "7"]) == 0
    cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"])
    out = S.s019(read(doc), LintCtx())
    assert any("inside" in v.message for v in out) and any("from below" in v.message for v in out)


def test_preview_draws_the_wire_over_the_body(monkeypatch, tmp_path):
    """Visio draws the connector over the flip-flop; the preview does too, so a wire on a body is visible."""
    from visiowork import preview as pv
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(spec()))
    doc = str(tmp_path / "d.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", "12", "--height", "7"]) == 0
    cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"])
    sc = pv.scene(doc, 1)
    idx = {id(x): i for i, x in enumerate(sc.items)}
    ff1 = next(x for x in sc.items if x.get("tag") == "part" and x.get("label") == "ff1")
    through = [w for w in sc.items if w.get("tag") == "wire" and any(ff1["x0"] < a < ff1["x1"] and ff1["y0"] < b < ff1["y1"]
                                                                       for a, b in _sample(w["pts"]))]
    assert through and all(idx[id(w)] > idx[id(ff1)] for w in through)


def _sample(pts, n=20):
    for (a, b), (c, d) in zip(pts, pts[1:]):
        for i in range(n + 1):
            yield a + (c - a) * i / n, b + (d - b) * i / n
