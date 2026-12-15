"""Module tint of a multi-domain module (neutral `none`, or forced with `domain: none`) and domain regions (`regions:` in schem.yaml):
a dashed, tinted, titled box drawn inside a module for a clock-domain half that is NOT an RTL instance (one RTL module whose logic
spans two clocks). A region is a plain Text shape, never a container and never carrying an Inst, so the RTL cross-check and module
membership cannot see it."""
import json
import pathlib

import jsonschema
import pytest
import yaml

from visiowork import __main__ as cli
from visiowork import audit as audit_mod
from visiowork import com
from visiowork.rtl.yosys import ModInfo, RtlInfo
from visiowork.schem import build
from visiowork.schem.spec import SchemSpec, SpecError, off_page, translate

ROOT = pathlib.Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "drawing-logic-schematic"
EXAMPLE = SKILL / "example-blackbox.yaml"
INSIDE = SKILL / "example-blackbox-pulse_sync.yaml"
RTL = ROOT / "tests" / "fixtures" / "rtl" / "data_sync.sv"
SCHEMA = json.loads((ROOT / "schemas" / "ops.schema.json").read_text())


def two_domain():
    """A top module whose ports span clk_s and clk_d, holding a clk_s sub-module u_master (the prs-like case)."""
    return {
        "modules": [{"inst": "top", "rect": [0.5, 0.5, 10, 6],
                     "ports": [{"port": "a", "dir": "in", "side": "left", "pos": 4, "domain": "clk_s"},
                               {"port": "y", "dir": "out", "side": "right", "pos": 4, "domain": "clk_d"}]},
                    {"inst": "u_master", "rect": [1.5, 1, 3, 4],
                     "ports": [{"port": "d", "dir": "in", "side": "left", "pos": 3, "domain": "clk_s"}]}],
        "instances": [{"inst": "ff", "master": "DFF", "at": [7, 3], "domain": "clk_d", "module": "top"}],
        "nets": [{"net": "a", "driver": "top.a", "sinks": ["u_master.d"]}],
    }


def ops_of(d, **kw):
    o = build.schem_ops(SchemSpec.from_dict(d), **kw)
    jsonschema.validate(json.loads(o.to_json()), SCHEMA)
    return o.ops


def module_drop(ops, inst):
    return next(o for o in ops if o["kind"] == "drop" and o["master"].endswith("!Module") and o["data"]["Inst"] == inst)


def regions(ops):
    return [o for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Role") == "Region"]


# ---------------- neutral tint
def test_two_domain_module_is_neutral():
    ops = ops_of(two_domain())
    assert module_drop(ops, "top")["data"]["DomainColor"] == "none"
    assert module_drop(ops, "u_master")["data"]["DomainColor"] == "blue"     # single-domain: as before


def test_instances_count_towards_the_domains_of_a_module():
    d = two_domain()
    d["modules"][0]["ports"][1]["domain"] = "clk_s"     # ports all clk_s, the instance clk_d -> still two domains
    assert module_drop(ops_of(d), "top")["data"]["DomainColor"] == "none"


def test_single_domain_module_keeps_its_tint():
    d = two_domain()
    d["modules"][0]["ports"][1]["domain"] = "clk_s"
    d["instances"][0]["domain"] = "clk_s"
    assert module_drop(ops_of(d), "top")["data"]["DomainColor"] == "blue"


def test_explicit_domain_wins_over_the_mix():
    d = two_domain()
    d["modules"][0]["domain"] = "clk_d"
    ops = ops_of(d)
    assert module_drop(ops, "top")["data"]["DomainColor"] == build.DOMAIN_KEYS[0]
    assert module_drop(ops, "u_master")["data"]["DomainColor"] == build.DOMAIN_KEYS[1]


def test_domain_none_forces_neutral():
    d = two_domain()
    d["modules"][1]["domain"] = "none"                  # u_master is single-domain clk_s, forced neutral
    ops = ops_of(d)
    assert module_drop(ops, "u_master")["data"]["DomainColor"] == "none"
    # `none` is not a clock domain: it takes no colour slot, so clk_s is still the first domain key
    port = next(o for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Port") == "a")
    assert port["data"]["DomainColor"] == "blue"


def test_neutral_notes_use_the_neutral_colour():
    d = two_domain()
    d["modules"][0]["notes"] = ["two clocks"]
    ops = ops_of(d)
    note = next(o for o in ops if o["kind"] == "drop" and o["master"].endswith("!Text"))
    assert note["cells"]["Char.Color"] == build.domain_rgb("none")


# ---------------- regions
def with_regions():
    d = two_domain()
    d["regions"] = [{"title": "source side (clk_s)", "rect": [5.5, 1, 2, 4], "domain": "clk_s", "parent": "top"},
                    {"title": "destination side (clk_d)", "rect": [7.6, 1, 2.6, 4], "domain": "clk_d"}]
    return d


def test_spec_reads_regions_and_infers_the_parent():
    sp = SchemSpec.from_dict(with_regions())
    r1, r2 = sp.regions
    assert (r1.title, r1.rect, r1.domain, r1.parent) == ("source side (clk_s)", (5.5, 1.0, 2.0, 4.0), "clk_s", "top")
    assert r2.parent == "top"                           # the innermost module whose rect holds the region


def test_spec_without_regions_is_unchanged():
    assert SchemSpec.from_dict(two_domain()).regions == []


@pytest.mark.parametrize("mut, what", [
    (lambda r: r.update(parent="nope"), "unknown parent"),
    (lambda r: r.update(rect=[9, 1, 5, 2]), "inside"),
    (lambda r: r.pop("domain"), "domain"),
    (lambda r: r.pop("title"), "title"),
    (lambda r: r.update(rect=[1, 1, 0, 2]), "rect"),
])
def test_invalid_regions_raise(mut, what):
    d = with_regions()
    mut(d["regions"][0])
    with pytest.raises(SpecError, match=what):
        SchemSpec.from_dict(d)


def test_region_without_parent_outside_every_module_raises():
    d = with_regions()
    d["regions"][1]["rect"] = [20, 20, 1, 1]
    with pytest.raises(SpecError, match="inside"):
        SchemSpec.from_dict(d)


def test_region_ops_tint_title_and_membership():
    ops = ops_of(with_regions())
    src, dst = regions(ops)
    top = module_drop(ops, "top")
    for r, key in ((src, "blue"), (dst, "green")):
        assert r["master"].endswith("!Text")             # not the Module master: not a container
        assert "Inst" not in r["data"]                   # nothing that maps shapes to RTL can see it
        assert r["data"]["DomainColor"] == key and r["data"]["Parent"] == "top"
        c = r["cells"]
        rgb = build.domain_rgb(key)
        assert c["LineColor"] == rgb and c["Char.Color"] == rgb and c["LinePattern"] == str(build.theme()["module"]["line_pattern"])
        assert c["FillPattern"] == "1" and c["FillForegnd"] == next(x["fill"] for x in build.theme()["domains"] if x["key"] == key)
        assert not any(o["kind"] == "set_user" and o["shape"] == r["ref"] for o in ops)
        # member of its parent module (moves with it), never a container of anything
        assert any(o["kind"] == "container_add" and o["container"] == top["ref"] and o["shape"] == r["ref"] for o in ops)
        assert not any(o["kind"] == "container_add" and o["container"] == r["ref"] for o in ops)
    assert (src["x"], src["y"], src["w"], src["h"]) == (6.5, 3.0, 2.0, 4.0)
    assert any(o["kind"] == "set_text" and o["shape"] == src["ref"] and o["text"] == "source side (clk_s)" for o in ops)
    assert top["data"]["DomainColor"] == "none"
    # z-order: dropped right after its parent container (above its fill), before the parent's ports / components
    idx = {o.get("ref"): i for i, o in enumerate(ops) if o.get("ref")}
    ff = next(o for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Inst") == "ff")
    pa = next(o for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Port") == "a")
    assert idx[top["ref"]] < idx[src["ref"]] < idx[dst["ref"]] < min(idx[ff["ref"]], idx[pa["ref"]])


def test_region_in_the_same_domain_shares_the_colour():
    d = with_regions()
    d["regions"][1]["domain"] = "clk_s"
    src, dst = regions(ops_of(d))
    assert src["data"]["DomainColor"] == dst["data"]["DomainColor"] == "blue"


def test_scope_and_offset_reach_the_region():
    sp = translate(SchemSpec.from_dict(with_regions()), 1.0, 2.0)
    assert sp.regions[0].rect == (6.5, 3.0, 2.0, 4.0) and sp.regions[0].parent == "top"
    src = regions(build.schem_ops(sp, scope="S1").ops)[0]
    assert (src["x"], src["y"]) == (7.5, 5.0) and src["data"]["Scope"] == "S1"
    with pytest.raises(SpecError, match="off page"):
        translate(SchemSpec.from_dict(with_regions()), -5.8, 0)
    d = with_regions()
    d["modules"][0]["rect"] = [-1, 0.5, 12, 6]
    d["regions"][0]["rect"] = [-0.5, 1, 2, 4]
    assert "region 'source side (clk_s)'" in off_page(SchemSpec.from_dict(d))


# ---------------- dry run (simulator, COM ops) and the cross-check
def _dry(spec_path, monkeypatch, tmp_path, capsys, rtl=None, extra=()):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    if rtl is not None:
        monkeypatch.setattr(audit_mod, "rtl_from_args", lambda ap, a: rtl)
    rc = cli.main(["schem", "build", "--spec", str(spec_path), "--dry-run", *extra])
    out = capsys.readouterr().out
    return rc, yaml.safe_load(out[out.index("status:"):])


def _pulse_sync_rtl():
    """What yosys reports for tests/fixtures/rtl/data_sync.sv, top pulse_sync."""
    return RtlInfo({"pulse_sync": ModInfo(
        "pulse_sync", {"clk_s": "input", "rst_s_n": "input", "pulse_s": "input", "clk_d": "input", "rst_d_n": "input",
                       "pulse_d": "output"},
        {"STAGES": 2}, {"clk_s", "rst_s_n", "pulse_s", "clk_d", "rst_d_n", "pulse_d", "toggle_s", "sync_d", "toggle_d"})})


def _data_sync_with_region(tmp_path):
    d = yaml.safe_load(EXAMPLE.read_text())
    d["regions"] = [{"title": "destination side (clk_d)", "rect": [6.8, 1.0, 3.5, 2.8], "domain": "clk_d"}]
    p = tmp_path / "data_sync_region.yaml"
    p.write_text(yaml.safe_dump(d, allow_unicode=True))
    return p


def test_example_with_regions_passes_the_cross_check(monkeypatch, tmp_path, capsys):
    assert SchemSpec.from_dict(yaml.safe_load(INSIDE.read_text())).regions     # the example draws the two halves
    rc, rep = _dry(INSIDE, monkeypatch, tmp_path, capsys, _pulse_sync_rtl(), ["--offset", "0.2,0.2", "--scope", "ps"])
    assert rc == 0 and rep["errors"] == 0, rep
    assert not {v["rule"] for v in rep["violations"]} & {"S007", "S008", "S009", "S016"}, rep


def test_data_sync_with_a_region_passes_the_cross_check(monkeypatch, tmp_path, capsys):
    from test_schem_blackbox import _example_rtl
    rc, rep = _dry(_data_sync_with_region(tmp_path), monkeypatch, tmp_path, capsys, _example_rtl())
    assert rc == 0 and rep["errors"] == 0, rep
    assert not {v["rule"] for v in rep["violations"]} & {"S007", "S008", "S009", "S016"}, rep


# ---------------- generated .vsdx page (no Visio)
@pytest.fixture
def vsdx_env(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    for n in ("apply", "read", "export_png", "page_names", "attach"):
        monkeypatch.setattr(com, n, lambda *a, _n=n, **k: pytest.fail(f"com.{_n} called on the vsdx path"))
    return tmp_path


def test_generated_page_draws_the_regions_inside_the_neutral_module(vsdx_env):
    from visiowork.vsdx.read import read
    doc = str(vsdx_env / "ps.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "pulse_sync", "--width", "18", "--height", "8"]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(INSIDE), "--page", "1", "--offset", "0.2,0.3",
                     "--scope", "ps"]) == 0
    pg = read(doc).pages[0]
    regs = {s.text: s for s in pg.shapes.values() if s.data.get("Role") == "Region"}
    assert set(regs) == {"source side (clk_s)", "destination side (clk_d)"}
    (mod,) = [s for s in pg.shapes.values() if s.master == "Module"]
    assert mod.data["DomainColor"] == "none"
    assert regs["source side (clk_s)"].data["DomainColor"] == "blue"
    assert regs["destination side (clk_d)"].data["DomainColor"] == "green"
    order = list(pg.shapes)
    insts = [s for s in pg.shapes.values() if s.data.get("Inst") and s.master not in ("Module", "Text")]
    for r in regs.values():
        assert r.master == "Text" and "Inst" not in r.data and r.data["Scope"] == "ps"
        assert r.id not in pg.containers                         # not a container
        assert r.id in pg.containers[mod.id].members             # moves with its module
        assert order.index(mod.id) < order.index(r.id) < min(order.index(s.id) for s in insts)   # behind the contents
    # the components stay members of the real module
    assert all(s.id in pg.containers[mod.id].members for s in insts)


# ---------------- yosys
@pytest.mark.yosys
def test_yosys_cross_check_with_regions(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    rtl = ["--rtl-files", str(RTL)]
    rc = cli.main(["schem", "build", "--spec", str(_data_sync_with_region(tmp_path)), "--dry-run", *rtl, "--top", "data_sync"])
    out = capsys.readouterr().out
    rep = yaml.safe_load(out[out.index("status:"):])
    assert rc == 0 and rep["errors"] == 0, rep
    assert not {v["rule"] for v in rep["violations"]} & {"S007", "S008", "S009", "S016"}, rep
    rc = cli.main(["schem", "build", "--spec", str(INSIDE), "--dry-run", *rtl, "--top", "pulse_sync"])
    out = capsys.readouterr().out
    rep = yaml.safe_load(out[out.index("status:"):])
    assert rc == 0 and rep["errors"] == 0 and not {v["rule"] for v in rep["violations"]} & {"S007", "S008", "S009", "S016"}, rep
