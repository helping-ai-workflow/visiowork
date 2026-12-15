"""Deterministic bends on schematic nets: `jog_x: X` (climb at X from the driver row to the trunk / sink row) or `via: [[x, y], ...]`
(explicit waypoints) for the run from the driver to the first junction of a multi-sink net, or for a one-sink wire. Each bend is an
invisible waypoint shape (Text master, Role = Bend, one connection point `c`) with the net's connectors glued through it, so every
piece is a straight dynamic connector between two aligned points: Visio cannot move the climb onto another net. The lint judges a
junction's leg by the direction to its neighbouring bend (the last segment), so a jog that arrives horizontally counts as left / right.

The case: pulse_b u_slave.rst_d_n (port row 1.6) feeds set pins from a lane at 6.1; the Visio-routed Z climbed at x 13.25,
on a clock branch."""
import pathlib

import pytest

from tests.unit.schem_open import open_unwired
import yaml

from visiowork import __main__ as cli
from visiowork import com
from visiowork import preview as pv
from visiowork.schem import build
from visiowork.schem.spec import SchemSpec, SpecError, translate


def spec(jog=None, via=None):
    """rst (port, y 1.6) -> ffA.set, ffB.set from a lane at 6.1; clk (port, y 2.6) -> both clk pins, its trunk on the port row and a
    branch climbing at x 13.25 (the column the Visio router picked for the reset climb)."""
    d = {
        "modules": [{"inst": "m", "rect": [10.0, 0.5, 10, 6.4],
                     "ports": [{"port": "rst", "dir": "in", "side": "left", "pos": 1.6},
                               {"port": "clk", "dir": "in", "side": "left", "pos": 2.6}]}],
        "instances": [{"inst": "ffA", "master": "DFF-SET", "at": [14.0, 4.0], "module": "m"},
                      {"inst": "ffB", "master": "DFF-SET", "at": [17.0, 4.0], "module": "m"}],
        "nets": [{"net": "rst", "driver": "m.rst", "sinks": ["ffA.set", "ffB.set"], "lane": 6.1, "primary": "ffB.set"},
                 {"net": "clk", "driver": "m.clk", "sinks": ["ffA.clk", "ffB.clk"], "lane": 2.6, "primary": "ffB.clk",
                  "taps": {"ffA.clk": 13.25}}],
    }
    if jog is not None:
        d["nets"][0]["jog_x"] = jog
    if via is not None:
        d["nets"][0]["via"] = via
    return d


def ops_of(d, **kw):
    return build.schem_ops(SchemSpec.from_dict(d), **kw).ops


def bends(o):
    return [x for x in o if x["kind"] == "drop" and (x.get("data") or {}).get("Role") == "Bend"]


# ---------------- spec
def test_spec_reads_jog_x_and_via():
    n = SchemSpec.from_dict(spec(jog=11.6)).nets[0]
    assert n.jog_x == 11.6 and n.via == []
    n = SchemSpec.from_dict(spec(via=[[11.6, 1.6], [11.6, 6.1]])).nets[0]
    assert n.via == [(11.6, 1.6), (11.6, 6.1)] and n.jog_x is None


@pytest.mark.parametrize("mut, what", [
    (lambda n: n.update(jog_x=11.6, via=[[11.6, 1.6]]), "both"),
    (lambda n: n.update(via=[[11.6, 2.0], [11.6, 6.1]]), "horizontal or vertical"),
    (lambda n: n.update(via=[[11.6]]), "via"),
])
def test_bad_bends_raise(mut, what):
    d = spec()
    mut(d["nets"][0])
    with pytest.raises(SpecError, match=what):
        build.schem_ops(SchemSpec.from_dict(d))


def test_translate_moves_the_bends():
    sp = translate(SchemSpec.from_dict(spec(jog=11.6)), 1.0, 0.5)
    assert sp.nets[0].jog_x == 12.6
    sp = translate(SchemSpec.from_dict(spec(via=[[11.6, 1.6], [11.6, 6.1]])), 1.0, 0.5)
    assert sp.nets[0].via == [(12.6, 2.1), (12.6, 6.6)]


# ---------------- ops
def test_jog_x_drops_two_bends_and_chains_the_wires():
    o = ops_of(spec(jog=11.6), scope="S")
    b = bends(o)
    assert [(x["x"], x["y"]) for x in b] == [(11.6, 1.6), (11.6, 6.1)]
    for x in b:
        assert x["master"].endswith("!Text") and x["data"]["Net"] == "rst" and x["data"]["Scope"] == "S"
        assert x["cells"]["LinePattern"] == "0" and x["cells"]["FillPattern"] == "0"
        assert any(c["kind"] == "cp_add" and c["shape"] == x["ref"] and c["name"] == "c" for c in o)
        assert any(c["kind"] == "set_text" and c["shape"] == x["ref"] and c["text"] == "" for c in o)   # no "Text 文字" placeholder
    refs = [x["ref"] for x in b]
    wires = [c for c in o if c["kind"] == "connect" and c["data"]["Net"] == "rst"]
    port = next(x["ref"] for x in o if x["kind"] == "drop" and (x.get("data") or {}).get("Port") == "rst")
    chain = [(w["from_shape"], w["to_shape"]) for w in wires[:3]]
    assert chain[0] == (port, refs[0]) and chain[1] == (refs[0], refs[1]) and chain[2][0] == refs[1]
    assert all(c["kind"] != "drop" or (c.get("data") or {}).get("Role") != "Bend" for c in ops_of(spec()))   # no key: no bends


def test_one_sink_wire_with_via():
    d = spec()
    d["nets"] = [{"net": "rst", "driver": "m.rst", "sinks": ["ffA.set"], "via": [[11.6, 1.6], [11.6, 6.1], [14.0, 6.1]]}]
    assert [(x["x"], x["y"]) for x in bends(ops_of(d))] == [(11.6, 1.6), (11.6, 6.1), (14.0, 6.1)]


# ---------------- lint (dry run) and preview
def dry(d, monkeypatch, tmp_path, capsys):
    for n in ("read", "apply", "export_png", "attach"):
        monkeypatch.setattr(com, n, lambda *a, **k: pytest.fail("COM touched"))
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(d))
    rc = cli.main(["schem", "build", "--spec", str(p), "--dry-run"])
    out = capsys.readouterr().out
    return rc, yaml.safe_load(out[out.index("status:"):])


def test_without_jog_the_first_dot_is_a_corner(monkeypatch, tmp_path, capsys):
    """Today: the driver leg points at the port centre (down-left, mostly down), so the first lane dot is judged a corner."""
    _rc, rep = dry(spec(), monkeypatch, tmp_path, capsys)
    assert any(v["rule"] == "S003" for v in rep["violations"]), rep


def test_with_jog_x_the_net_passes_lint(monkeypatch, tmp_path, capsys):
    rc, rep = dry(open_unwired(spec(jog=11.6)), monkeypatch, tmp_path, capsys)
    assert rc == 0 and rep["errors"] == 0, rep
    assert not {v["rule"] for v in rep["violations"]} & {"S001", "S002", "S003", "S015", "S019"}, rep


def test_preview_climbs_at_jog_x_clear_of_the_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(spec(jog=11.6)))
    doc = str(tmp_path / "d.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", "21", "--height", "7.5"]) == 0
    cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"])
    sc = pv.scene(doc, 1)
    segs = {}
    for w in (x for x in sc.items if x.get("tag") == "wire"):
        for a, b in zip(w["pts"], w["pts"][1:]):
            segs.setdefault(w["label"], []).append((a, b))
    climb = [(a, b) for a, b in segs["rst"] if abs(a[0] - b[0]) < 1e-6 and sorted((a[1], b[1])) == pytest.approx([1.6, 6.1])]
    assert climb and all(abs(a[0] - 11.6) < 1e-6 for a, _ in climb)
    for a, b in segs["clk"]:                     # no clock segment runs on the climb's column
        assert not (abs(a[0] - b[0]) < 1e-6 and abs(a[0] - 11.6) < 1e-6)
    assert not [x for x in sc.items if x.get("tag") == "junction" and abs(x["cx"] - 11.6) < 1e-6]   # the bends are not dots
    assert not [x for x in sc.items if x["k"] == "text" and "Text" in str(x["s"])]                   # nor placeholder texts


def test_lint_sees_through_bends(monkeypatch, tmp_path, capsys):
    """A clk_a -> clk_b crossing routed through bends still needs a synchronizer (S006 follows the net through them), and a bend run
    over a part is a fixed segment (S019)."""
    d = {"modules": [{"inst": "m", "rect": [0.5, 0.5, 12, 6]}],
         "instances": [{"inst": "fa", "master": "DFF", "at": [2.5, 2.0], "domain": "clk_a", "module": "m"},
                       {"inst": "fb", "master": "DFF", "at": [9.0, 4.3], "domain": "clk_b", "module": "m"},
                       {"inst": "fx", "master": "DFF", "at": [6.0, 2.4], "domain": "clk_b", "module": "m"}],
         "nets": [{"net": "x", "role": "data", "driver": "fa.q", "sinks": ["fb.d"], "via": [[4.0, 2.3], [4.0, 4.6]]}]}
    rc, rep = dry(d, monkeypatch, tmp_path, capsys)
    rules = {v["rule"] for v in rep["violations"]}
    assert "S006" in rules, rep
    d["nets"][0]["via"] = [[7.5, 2.3], [7.5, 4.6]]            # the run on row 2.3 now crosses fx (body 1.7 .. 3.1)
    rc, rep = dry(d, monkeypatch, tmp_path, capsys)
    assert any(v["rule"] == "S019" and "fx" in v["message"] for v in rep["violations"]), rep
