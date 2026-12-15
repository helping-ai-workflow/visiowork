"""Net labels (`style: label` on a schem net): no wire joins the endpoints. Each endpoint (driver and every sink) gets a short straight stub
out of its pin, in the pin's direction (left / right for side pins, up for a top pin, down for a bottom pin; into the module for a module
port), ending in a small tag with the net name in the role colour. The net still exists for the lint: the CDC check follows it from the
driver's tag to every sink tag, S019 checks the stubs and tags against part bodies, and there is no trunk for S001-S003 to judge."""
import pytest

from tests.unit.schem_open import open_unwired
import yaml

from visiowork import __main__ as cli
from visiowork import com
from visiowork import preview as pv
from visiowork.schem import build
from visiowork.schem.spec import SchemSpec, SpecError

ROWS = [1.6, 3.6, 5.6, 7.6]                  # DFF-CLR centres: clk pins (8.05, y - 0.3), clr pins (8.6, y - 0.7)


def spec(**over):
    d = {"modules": [{"inst": "m", "rect": [0.5, 0.5, 11, 8.5],
                      "ports": [{"port": "clk_push", "dir": "in", "side": "left", "pos": 6.6},
                                {"port": "rst_push_n", "dir": "in", "side": "left", "pos": 6.2}]}],
         "instances": [{"inst": f"ff{i}", "master": "DFF-CLR", "at": [8.6, y], "module": "m"} for i, y in enumerate(ROWS)],
         "nets": [{"net": "clk_push", "driver": "m.clk_push", "sinks": [f"ff{i}.clk" for i in range(4)], "style": "label"},
                  {"net": "rst_push_n", "driver": "m.rst_push_n", "sinks": [f"ff{i}.clr" for i in range(4)], "style": "label"}]}
    for k, v in over.items():
        d["nets"][0][k] = v
    return d


def ops_of(d):
    return build.schem_ops(SchemSpec.from_dict(d)).ops


def tags(o, net=None):
    return [x for x in o if x["kind"] == "drop" and (x.get("data") or {}).get("Role") == "NetLabel"
            and (net is None or x["data"]["Net"] == net)]


def test_one_tag_per_endpoint_and_no_trunk():
    o = ops_of(spec())
    assert len(tags(o, "clk_push")) == 5 and len(tags(o, "rst_push_n")) == 5       # driver + 4 sinks each
    assert not [x for x in o if x["kind"] == "drop" and x["master"].endswith("!junction")]
    wires = [x for x in o if x["kind"] == "connect"]
    assert len(wires) == 10                                                         # one stub per endpoint
    texts = {x["text"] for x in o if x["kind"] == "set_text" and x["shape"] in {t["ref"] for t in tags(o)}}
    assert texts == {"clk_push", "rst_push_n"}


def test_stub_direction_and_tag_colour():
    o = ops_of(spec())
    clk_tags = sorted(tags(o, "clk_push"), key=lambda t: t["x"])
    port_tag, ff_tag = clk_tags[0], clk_tags[-1]
    assert port_tag["x"] < 3.0                       # the port's tag sits just inside the module, right of the port
    assert ff_tag["x"] < 8.05 - 0.3 + 1e-6          # a left pin: stub to the left, tag left of it
    rst = tags(o, "rst_push_n")
    clr_tags = [t for t in rst if t["x"] > 8]        # bottom pins: stub down, tag below the pin
    assert len(clr_tags) == 4 and all(t["y"] < y - 0.7 - 0.3 + 1e-6 for t, y in zip(sorted(clr_tags, key=lambda t: t["y"]), ROWS))
    red = build.net_cells("reset")["LineColor"]
    assert all(t["cells"]["Char.Color"] == red and t["cells"]["LineColor"] == red for t in rst)


def test_same_tag_text_on_two_label_nets_is_refused():
    d = spec()
    d["nets"][1]["net"] = "clk_push [b]"              # its tag would also read "clk_push"
    d["nets"][1]["role"] = "reset"
    with pytest.raises(SpecError, match="clk_push"):
        SchemSpec.from_dict(d)


@pytest.mark.parametrize("key, val", [("lane", 3.0), ("spine_x", 7.0), ("jog_x", 2.0)])
def test_label_nets_have_no_trunk_keys(key, val):
    with pytest.raises(SpecError, match="label"):
        SchemSpec.from_dict(spec(**{key: val}))


def test_unknown_style_is_refused():
    with pytest.raises(SpecError, match="style"):
        SchemSpec.from_dict(spec(style="flag"))


def dry(d, monkeypatch, tmp_path, capsys):
    for n in ("read", "apply", "export_png", "attach"):
        monkeypatch.setattr(com, n, lambda *a, **k: pytest.fail("COM touched"))
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(d))
    rc = cli.main(["schem", "build", "--spec", str(p), "--dry-run"])
    out = capsys.readouterr().out
    return rc, yaml.safe_load(out[out.index("status:"):])


def test_label_nets_pass_lint(monkeypatch, tmp_path, capsys):
    rc, rep = dry(open_unwired(spec()), monkeypatch, tmp_path, capsys)
    assert rc == 0 and rep["errors"] == 0, rep


def test_cdc_is_followed_through_labels(monkeypatch, tmp_path, capsys):
    """A label net from a clk_a flip-flop into a clk_b flip-flop is still a crossing that needs a synchronizer."""
    d = {"modules": [{"inst": "m", "rect": [0.5, 0.5, 10, 5]}],
         "instances": [{"inst": "fa", "master": "DFF", "at": [2.5, 2.5], "domain": "clk_a", "module": "m"},
                       {"inst": "fb", "master": "DFF", "at": [7.5, 2.5], "domain": "clk_b", "module": "m"}],
         "nets": [{"net": "x", "driver": "fa.q", "sinks": ["fb.d"], "style": "label"}]}
    rc, rep = dry(d, monkeypatch, tmp_path, capsys)
    assert any(v["rule"] == "S006" for v in rep["violations"]), rep


def test_a_tag_over_a_part_is_caught(monkeypatch, tmp_path, capsys):
    d = spec()
    d["instances"].append({"inst": "fz", "master": "DFF", "at": [7.3, 3.2], "module": "m"})   # sits where ff1's clk tag goes
    rc, rep = dry(d, monkeypatch, tmp_path, capsys)
    assert any(v["rule"] == "S019" and "fz" in v["message"] for v in rep["violations"]), rep


def test_preview_draws_a_stub_and_tag_at_every_pin(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(open_unwired(spec())))
    doc = str(tmp_path / "d.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", "12", "--height", "9.5"]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"]) == 0
    sc = pv.scene(doc, 1)
    boxes = [x for x in sc.items if x.get("tag") == "netlabel"]
    assert sorted(b["label"] for b in boxes) == ["clk_push"] * 5 + ["rst_push_n"] * 5
    stubs = [w for w in sc.items if w.get("tag") == "wire"]
    assert len(stubs) == 10 and all(len(w["pts"]) == 2 for w in stubs)
    for w in stubs:
        (ax, ay), (bx, by) = w["pts"]
        assert abs(ax - bx) < 1e-6 or abs(ay - by) < 1e-6
        assert abs(abs(ax - bx) + abs(ay - by) - 0.3) < 1e-6                     # 0.3 in out of the pin


# ---------------- uniqueness is per top-level module (two IPs stacked on one comparison page)
def two_tops(same_module=False):
    a = {"inst": "A", "rect": [0.5, 0.5, 6, 4], "ports": [{"port": "clk_a", "dir": "in", "side": "left", "pos": 2.0}]}
    b = {"inst": "B", "rect": [7.5, 0.5, 6, 4], "ports": [{"port": "clk_a", "dir": "in", "side": "left", "pos": 2.0}]}
    insts = [{"inst": "fa", "master": "DFF", "at": [4.5, 2.5], "module": "A"},
             {"inst": "fb", "master": "DFF", "at": [11.5, 2.5], "module": "A" if same_module else "B"}]
    if same_module:
        a["rect"] = [0.5, 0.5, 13, 4]
        a["ports"].append({"port": "clk_b", "dir": "in", "side": "left", "pos": 1.4})
        nets = [{"net": "clk_a @A", "driver": "A.clk_a", "sinks": ["fa.clk"], "style": "label"},
                {"net": "clk_a @B", "driver": "A.clk_b", "sinks": ["fb.clk"], "style": "label"}]
        return {"modules": [a], "instances": insts, "nets": nets}
    nets = [{"net": "clk_a @A", "driver": "A.clk_a", "sinks": ["fa.clk"], "style": "label"},
            {"net": "clk_a @B", "driver": "B.clk_a", "sinks": ["fb.clk"], "style": "label"}]
    return {"modules": [a, b], "instances": insts, "nets": nets}


def test_same_label_in_two_top_modules_is_two_nets(monkeypatch, tmp_path, capsys):
    SchemSpec.from_dict(two_tops())
    rc, rep = dry(open_unwired(two_tops()), monkeypatch, tmp_path, capsys)
    assert rc == 0 and rep["errors"] == 0, rep


def test_same_label_twice_in_one_top_module_is_refused():
    with pytest.raises(SpecError, match="clk_a"):
        SchemSpec.from_dict(two_tops(same_module=True))


def test_a_label_net_spanning_two_top_modules_is_refused():
    d = two_tops()
    d["nets"] = [{"net": "clk_a", "driver": "A.clk_a", "sinks": ["fa.clk", "fb.clk"], "style": "label"}]
    with pytest.raises(SpecError, match="top module"):
        SchemSpec.from_dict(d)


def test_nested_modules_share_their_top():
    """A sub-module drawn inside a top module (u_master in top_x) belongs to that top: the same text there is still one name."""
    d = two_tops(same_module=True)
    d["modules"].append({"inst": "u_in", "rect": [8.0, 1.0, 5.0, 3.0]})
    d["instances"][1]["module"] = "u_in"
    with pytest.raises(SpecError, match="clk_a"):
        SchemSpec.from_dict(d)


# ---------------- the instance name moves clear of a bottom-pin label; S020 warns about a tag on text
def test_bottom_label_moves_the_inst_name_left_of_the_stub():
    """The name stays under the box but ends just left of the clr stub (right-aligned in a wide text block, so a long name grows to
    the left instead of wrapping); the tag hangs lower, so name and tag never meet, even in a tight column."""
    o = ops_of(spec())
    ffs = [x for x in o if x["kind"] == "drop" and (x.get("data") or {}).get("Inst", "").startswith("ff")]
    assert len(ffs) == 4
    for f in ffs:
        assert f["cells"] == {"TxtWidth": "2 in", "TxtPinX": "Width*0.5-1.06 in", "Para.HorzAlign": "2"}
        assert any(x["kind"] == "set_user" and x["shape"] == f["ref"] and x["user"] == {"InstLeft": "1"} for x in o)


def test_no_label_keeps_the_inst_name_below():
    d = spec()
    d["nets"][1]["style"] = "wire"
    d["nets"][1]["lane"] = 0.8
    o = ops_of(d)
    ff = next(x for x in o if x["kind"] == "drop" and (x.get("data") or {}).get("Inst") == "ff0")
    assert "TxtPinY" not in (ff.get("cells") or {})


def test_preview_puts_the_moved_name_left_of_the_stub(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(open_unwired(spec())))
    doc = str(tmp_path / "d.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "P", "--width", "12", "--height", "9.5"]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(p), "--page", "1"]) == 0
    sc = pv.scene(doc, 1)
    parts = {x["label"]: x for x in sc.items if x.get("tag") == "part"}
    for t in (x for x in sc.items if x.get("tag") == "txt_inst"):
        b = parts[t["s"]]
        assert t["anchor"] == "end" and t["x"] < (b["x0"] + b["x1"]) / 2 and t["y"] < b["y0"]


def test_s020_warns_on_a_tag_over_a_title(monkeypatch, tmp_path, capsys):
    d = spec()
    d["modules"][0]["title"] = "u_fifoctl_push_side_controller"     # a long container title, top-left
    d["modules"][0]["ports"][0]["pos"] = 8.75                       # clk_push near the top: its tag sits under the title
    rc, rep = dry(d, monkeypatch, tmp_path, capsys)
    s20 = [v for v in rep["violations"] if v["rule"] == "S020"]
    assert s20 and all(v["severity"] == "warn" for v in s20) and "clk_push" in s20[0]["message"], rep


def test_s020_quiet_on_the_acceptance_page(monkeypatch, tmp_path, capsys):
    rc, rep = dry(spec(), monkeypatch, tmp_path, capsys)
    assert not [v for v in rep["violations"] if v["rule"] == "S020"], rep
