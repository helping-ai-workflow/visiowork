"""Vertical trunk ("spine") for a multi-sink net feeding a column of side pins: `spine_x: X`. The trunk runs vertically at X with one
junction per sink row at (X, pin row) and a straight horizontal stub into each side pin; the run from the driver arrives on its own row
(or `lane`), through `jog_x` / `via` bends when given. A spine end that only turns into its stub is a bend (no dot), so every junction
joins >= 3 wires. Case: four DFFs in a column at x 8.6 (clk pins at x 8.05) and a SYNC2, all clocked from one port: on a horizontal
trunk their junctions would coincide."""
import pytest

from tests.unit.schem_open import open_unwired
import yaml

from visiowork import __main__ as cli
from visiowork import com
from visiowork import preview as pv
from visiowork.schem import build
from visiowork.schem.spec import SchemSpec, SpecError, translate

ROWS = [1.6, 3.6, 5.6, 7.6]                  # DFF centres; clk pins at y - 0.3 = 1.3, 3.3, 5.3, 7.3 (x 8.05)
SPINE = 7.0


def spec(**net):
    d = {"modules": [{"inst": "m", "rect": [0.5, 0.5, 11, 10],
                      "ports": [{"port": "clk", "dir": "in", "side": "left", "pos": 5.0}]}],
         "instances": [{"inst": f"ff{i}", "master": "DFF", "at": [8.6, y], "module": "m"} for i, y in enumerate(ROWS)]
         + [{"inst": "u_sync", "master": "SYNC2", "at": [8.75, 9.0], "module": "m"}],
         "nets": [{"net": "clk", "driver": "m.clk", "sinks": [f"ff{i}.clk" for i in range(4)] + ["u_sync.clk"],
                   "spine_x": SPINE, **net}]}
    return d


def ops_of(d, **kw):
    return build.schem_ops(SchemSpec.from_dict(d), **kw).ops


def drops(o, pred):
    return [x for x in o if x["kind"] == "drop" and pred(x)]


def test_spec_reads_and_translates_spine_x():
    sp = SchemSpec.from_dict(spec())
    assert sp.nets[0].spine_x == SPINE
    assert translate(sp, 1.0, 0.0).nets[0].spine_x == SPINE + 1.0


def test_one_junction_per_row_on_the_spine_and_bends_at_the_ends():
    o = ops_of(spec())
    js = sorted((x["x"], x["y"]) for x in drops(o, lambda x: x["master"].endswith("!junction")))
    bs = sorted((x["x"], x["y"]) for x in drops(o, lambda x: (x.get("data") or {}).get("Role") == "Bend"))
    assert js == [(SPINE, 3.3), (SPINE, 5.0), (SPINE, 5.3), (SPINE, 7.3)]     # arrival row 5.0 + the middle sink rows
    assert bs == [(SPINE, 1.3), (SPINE, 9.0)]                                   # the two ends turn into their stubs
    wires = [x for x in o if x["kind"] == "connect"]
    assert all(w["data"]["Spine"] == "7" for w in wires)


def test_arrival_through_jog_x_on_lane():
    o = ops_of(spec(lane=4.2, jog_x=3.0))
    bs = sorted((x["x"], x["y"]) for x in drops(o, lambda x: (x.get("data") or {}).get("Role") == "Bend"))
    js = sorted((x["x"], x["y"]) for x in drops(o, lambda x: x["master"].endswith("!junction")))
    assert (3.0, 5.0) in bs and (3.0, 4.2) in bs and (SPINE, 4.2) in js


@pytest.mark.parametrize("mut, what", [
    (lambda d: d["nets"][0].update(lane=5.3), "four"),                         # arrival on a middle sink row: a 4-way junction
    (lambda d: d["instances"][1].update(at=[9.6, 1.6]), "same row"),          # two sinks on one row
    (lambda d: d["nets"][0].update(sinks=["ff0.clk"]), "two sinks"),
])
def test_bad_spines_raise(mut, what):
    d = spec()
    mut(d)
    with pytest.raises(SpecError, match=what):
        build.schem_ops(SchemSpec.from_dict(d))


def test_top_bottom_pin_sinks_are_refused():
    d = spec()
    d["instances"][0]["master"] = "DFF-CLR"
    d["nets"][0]["sinks"][0] = "ff0.clr"
    with pytest.raises(SpecError, match="top / bottom"):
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


def test_spine_net_passes_lint(monkeypatch, tmp_path, capsys):
    rc, rep = dry(open_unwired(spec()), monkeypatch, tmp_path, capsys)
    assert rc == 0 and rep["errors"] == 0, rep
    assert not {v["rule"] for v in rep["violations"]} & {"S001", "S002", "S003", "S004", "S015", "S019"}, rep


def test_spine_through_a_part_is_caught(monkeypatch, tmp_path, capsys):
    d = spec()
    d["nets"][0]["spine_x"] = 8.6                     # the spine runs down through the column of flip-flops
    rc, rep = dry(d, monkeypatch, tmp_path, capsys)
    assert any(v["rule"] == "S019" for v in rep["violations"]), rep


def test_preview_shows_one_vertical_line_with_dots(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(spec()))
    doc = str(tmp_path / "d.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", "12", "--height", "11"]) == 0
    cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"])
    sc = pv.scene(doc, 1)
    vert = []
    for w in (x for x in sc.items if x.get("tag") == "wire"):
        for a, b in zip(w["pts"], w["pts"][1:]):
            if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) > 1e-6:
                vert.append((a[0], *sorted((a[1], b[1]))))
    assert {round(x, 6) for x, _, _ in vert} == {SPINE}                          # every vertical piece on the spine
    ivs = sorted((lo, hi) for _, lo, hi in vert)
    reach = ivs[0][1]
    for lo, hi in ivs[1:]:
        assert lo <= reach + 1e-6                                               # contiguous: one line
        reach = max(reach, hi)
    assert (ivs[0][0], reach) == pytest.approx((1.3, 9.0))
    dots = sorted(round(x["cy"], 6) for x in sc.items if x.get("tag") == "junction")
    assert dots == [3.3, 5.0, 5.3, 7.3]


def test_primary_on_a_middle_row_is_not_a_straight_line_warning(monkeypatch, tmp_path, capsys):
    """On a spine the main line IS the spine: S002 (dot off the straight driver -> Primary row) and S010 do not apply."""
    d = spec(primary="ff1.clk", role="data")
    _rc, rep = dry(d, monkeypatch, tmp_path, capsys)
    assert not {v["rule"] for v in rep["violations"]} & {"S002", "S010"}, rep
