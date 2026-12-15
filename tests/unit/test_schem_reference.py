"""reference appearance: theme single source, net roles, tap dots, module tint, title / notes."""
import json
import pathlib
import re

import jsonschema
import pytest

from tests.unit.test_schem_build import clknet as rail, kinds, ops_of
from tests.unit.test_schem_spec import base
from visiowork.model import Shape
from visiowork.ops import Ops
from visiowork.schem import build
from visiowork.schem.spec import SchemSpec, SpecError
from visiowork.sim import FakeVisio
from visiowork.stencil import build as sbuild

ROOT = pathlib.Path(__file__).parents[2]
THEME = sbuild.load_theme()


def rgb(s):
    return re.sub(r"\s", "", s)


# ---- theme (the single source of the measured reference values) ----
def test_theme_has_measured_net_style():
    n = THEME["net"]
    assert set(n["roles"]) == {"reset", "clock", "enable", "cdc", "data"}
    assert n["weight"] == "1 pt"                         # measured: every reference connector is 1.0 pt
    assert rgb(n["roles"]["reset"]) == "RGB(200,30,30)" and rgb(n["roles"]["clock"]) == "RGB(120,120,120)"
    assert rgb(n["roles"]["enable"]) == "RGB(210,110,0)" and rgb(n["roles"]["cdc"]) == "RGB(20,80,190)"
    assert rgb(n["roles"]["data"]) == "RGB(0,0,0)"
    assert THEME["vars"]["net_weight"] == n["weight"]
    assert THEME["module"]["line_pattern"] == 2 and THEME["module"]["title_size"] == "10 pt"
    dom = {d["key"]: d for d in THEME["domains"]}
    assert rgb(dom["blue"]["rgb"]) == "RGB(20,80,190)" and rgb(dom["blue"]["fill"]) == "RGB(235,243,255)"
    assert rgb(dom["green"]["rgb"]) == "RGB(20,130,60)" and rgb(dom["green"]["fill"]) == "RGB(236,250,238)"
    assert all("fill" in d for d in THEME["domains"])
    assert THEME["text"]["title_size"] == "16 pt" and THEME["text"]["note_size"] == "8 pt"


def test_stencil_masters_follow_theme():
    ms = {m.name: m for m in sbuild.expand(sbuild.load_sources())}
    assert "rail" not in ms and "junction" in ms                          # no rails; the junction master stays (BeginArrow 42 did not align)
    assert "DomainColor" in ms["Module"].props and "Text" in ms


# ---- spec: role inference / title / notes ----
def rspec(**net):
    d = rail()
    d["nets"][0].update(net)
    return SchemSpec.from_dict(d)


@pytest.mark.parametrize("name,role", [("rst_d_n", "reset"), ("clk_d", "clock"), ("sel", "data"), ("rst_clk", "reset")])
def test_net_role_inferred_from_name(name, role):
    assert rspec(net=name).nets[0].role == role


def test_explicit_role_wins_and_data_net_defaults_to_data():
    assert rspec(net="clk", role="enable").nets[0].role == "enable"
    assert SchemSpec.from_dict(base()).nets[0].role == "data"


def test_bad_role_rejected():
    with pytest.raises(SpecError):
        rspec(role="power")


def test_title_and_notes_fields():
    d = base()
    d["title"] = "T"
    d["modules"][0]["notes"] = ["a", "b"]
    s = SchemSpec.from_dict(d)
    assert s.title == "T" and s.modules[0].notes == ["a", "b"]
    s0 = SchemSpec.from_dict(base())
    assert s0.title is None and s0.modules[0].notes == []


# ---- build: connectors, rail, module ----
def test_connectors_carry_role_and_theme_colour():
    cons = kinds(ops_of(rail()), "connect")
    assert all(c["data"]["Role"] == "clock" for c in cons)
    want = THEME["net"]["roles"]["clock"]
    assert all(rgb(c["cells"]["LineColor"]) == rgb(want) and c["cells"]["LineWeight"] == THEME["net"]["weight"] for c in cons)
    d = rail()
    d["nets"][0]["net"] = "rst_n"
    assert all(c["data"]["Role"] == "reset" and rgb(c["cells"]["LineColor"]) == "RGB(200,30,30)"
               for c in kinds(ops_of(d), "connect"))
    plain = kinds(ops_of(base()), "connect")[0]
    assert plain["data"]["Role"] == "data" and rgb(plain["cells"]["LineColor"]) == "RGB(0,0,0)"


def test_module_tinted_by_domain_and_notes_text():
    d = base()
    d["modules"][0]["notes"] = ["n1", "n2"]
    d["title"] = "Page T"
    ops = ops_of(d)
    mod = [o for o in kinds(ops, "drop") if o["master"].endswith("!Module")][0]
    assert mod["data"]["DomainColor"] == "blue"               # from its instances' domain
    texts = [o for o in kinds(ops, "drop") if o["master"].endswith("!Text")]
    assert len(texts) == 2
    note = next(t for t in texts if t["w"] < 20)
    assert note["cells"]["Char.Color"] == THEME["domains"][0]["rgb"] and rgb(note["cells"]["Char.Size"]) == "8pt"
    title = next(t for t in texts if t is not note)
    assert rgb(title["cells"]["Char.Size"]) == "16pt" and title["cells"]["Para.HorzAlign"] == "1"
    st = {o["shape"]: o["text"] for o in kinds(ops, "set_text")}
    assert st[note["ref"]] == "n1\nn2" and st[title["ref"]] == "Page T"
    added = {o["shape"] for o in kinds(ops, "container_add")}
    assert note["ref"] in added and title["ref"] not in added
    # bottom of the module: inside its rect
    x0, y0, w, h = d["modules"][0]["rect"]
    assert y0 < note["y"] < y0 + h / 2 and title["y"] > y0 + h


def test_module_domain_explicit_wins():
    d = base()
    d["modules"][0]["domain"] = "clk_z"
    d["instances"][0]["domain"] = "clk_d"
    ops = ops_of(d)
    mod = [o for o in kinds(ops, "drop") if o["master"].endswith("!Module")][0]
    inst = [o for o in kinds(ops, "drop") if o.get("data", {}).get("Inst") == "u_m.g1"][0]
    assert mod["data"]["DomainColor"] != inst["data"]["DomainColor"]


# ---- ops / sim ----
def test_ops_cells_field_and_schema():
    schema = json.loads((ROOT / "schemas/ops.schema.json").read_text())
    o = Ops()
    r = o.add("drop", master="M", page=1, x=0, y=0, cells={"Char.Size": "8 pt"})
    o.add("connect", from_shape=r, from_cp="a", to_shape=r, to_cp="b", cells={"LineColor": "RGB(1,2,3)"})
    jsonschema.validate(json.loads(o.to_json()), schema)
    bad = json.loads(o.to_json())
    bad["ops"][0]["cells"] = {"x": 1}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)


def test_sim_records_cells_as_style_and_model_roundtrip():
    v = FakeVisio()
    o = Ops()
    t = o.add("drop", master="s.vssx!Text", page=1, x=1, y=1, cells={"Char.Size": "8 pt"})
    a = o.add("drop", master="s.vssx!AND2", page=1, x=2, y=2)
    c = o.add("connect", from_shape=a, from_cp="out", to_shape=t, to_cp="in1", cells={"LineColor": "RGB(200,30,30)", },
              )
    out = v.apply(o)
    pg = v.doc.pages[0]
    assert pg.shapes[out[c]].style["LineColor"] == "RGB(200,30,30)"
    s = pg.shapes[out[c]]
    assert s.dynamic is True
    assert Shape.from_dict(s.to_dict()) == s
    schema = json.loads((ROOT / "schemas/model.schema.json").read_text())
    jsonschema.validate(json.loads(v.doc.to_json()), schema)
