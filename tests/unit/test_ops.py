import json, pathlib
import pytest
from visiowork.ops import Ops

def test_ops_refs_resolve_in_order():
    o = Ops()
    r1 = o.add("drop", master="M", page=1, x=1, y=2, data={"Prop.A": "1"})
    assert r1 == "r1"
    r2 = o.add("set_text", shape=r1, text="hi")
    assert r2 == "r2"
    o.add("glue", connector=5, end="begin", shape=r1, cp="X")
    with pytest.raises(ValueError):
        o.add("set_text", shape="r9", text="x")
    with pytest.raises(ValueError):
        Ops().add("delete", shape="r1")

def test_ops_unknown_kind_and_fields():
    with pytest.raises(ValueError):
        Ops().add("bogus")
    with pytest.raises(ValueError):
        Ops().add("delete", nope=1)

def test_ops_ref_on_ops_without_ref_field():
    o = Ops()
    o.add("delete", shape=3)
    assert json.loads(o.to_json())["ops"][0]["shape"] == 3

def test_new_kinds():
    o = Ops()
    r = o.add("drop", master="M", page=1, x=0, y=0)
    o.add("set_user", shape=r, user={"k": "v"})
    o.add("list_insert", list=7, index=0, shape=r)
    o.add("relayout", list=7)
    o.add("connect", from_shape=r, from_cp="a", to_shape=2, to_cp=None)
    o.add("container_add", container=7, shape=r)
    o.add("add_page", name="P", width=1, height=1)

def test_ops_validate_against_schema():
    import jsonschema
    schema = json.loads((pathlib.Path(__file__).parents[2] / "schemas/ops.schema.json").read_text())
    o = Ops()
    r = o.add("drop", master="M", page=1, x=1, y=2, data={})
    o.add("set_data", shape=r, data={"a": "b"})
    o.add("list_insert", list=3, index=0, shape=r)
    o.add("relayout", list=3)
    o.add("add_page", name="P", width=1.0, height=2.0)
    o.add("set_page_size", page=1, width=3.0, height=4.0)
    doc = json.loads(o.to_json())
    jsonschema.validate(doc, schema)
    doc["ops"][0]["kind"] = "bogus"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc, schema)

def test_ops_reject_bool_and_negative_index():
    with pytest.raises(ValueError):
        Ops().add("delete", shape=True)
    with pytest.raises(ValueError):
        Ops().add("list_insert", list=1, index=-1, shape=2)


def test_layer_link_line_ops_validate():
    o = Ops()
    a = o.add("drop", master="M", page=1, x=0, y=0)
    b = o.add("drop", master="M", page=1, x=3, y=0)
    o.add("layer_add", page=1, name="control", visible=False)
    o.add("layer_add", page=1, name="data", visible=True, printable=False)
    o.add("layer_assign", shape=a, layer="control")
    o.add("hyperlink", shape=a, page_name="Detail")
    o.add("connect", from_shape=a, from_cp=None, to_shape=b, to_cp=None,
          line_weight_pt=1.5, line_pattern=2, line_color="#808080", end_arrow=13)
    import jsonschema
    schema = json.loads((pathlib.Path(__file__).parents[2] / "schemas/ops.schema.json").read_text())
    jsonschema.validate(json.loads(o.to_json()), schema)


@pytest.mark.parametrize("kind,kw", [
    ("layer_add", dict(page=1, name="", visible=True)),
    ("layer_add", dict(page=0, name="x", visible=True)),
    ("layer_add", dict(page=1, name="x", visible="yes")),
    ("layer_add", dict(page=1, name="x", visible=True, printable=1)),
    ("layer_add", dict(page=1, name="x")),
    ("layer_assign", dict(shape=1, layer="")),
    ("layer_assign", dict(shape="r9", layer="x")),
    ("hyperlink", dict(shape=1, page_name="")),
    ("hyperlink", dict(shape=True, page_name="P")),
    ("connect", dict(from_shape=1, from_cp=None, to_shape=2, to_cp=None, line_pattern=3)),
    ("connect", dict(from_shape=1, from_cp=None, to_shape=2, to_cp=None, line_weight_pt=0)),
    ("connect", dict(from_shape=1, from_cp=None, to_shape=2, to_cp=None, line_weight_pt=True)),
    ("connect", dict(from_shape=1, from_cp=None, to_shape=2, to_cp=None, line_color="grey")),
    ("connect", dict(from_shape=1, from_cp=None, to_shape=2, to_cp=None, end_arrow=-1)),
])
def test_layer_link_line_ops_reject_bad_values(kind, kw):
    with pytest.raises(ValueError):
        Ops().add(kind, **kw)


def test_cp_add_validation():
    o = Ops()
    r = o.add("drop", master="B", page=1, x=1, y=1)
    o.add("cp_add", shape=r, name="left_1", fx=0.0, fy=0.5)
    for kw in (dict(name="", fx=0, fy=0), dict(name="a", fx=1.5, fy=0), dict(name="a", fx=0, fy="x")):
        with pytest.raises(ValueError):
            o.add("cp_add", shape=r, **kw)


def test_cp_add_direction_validation():
    o = Ops()
    r = o.add("drop", master="B", page=1, x=1, y=1)
    o.add("cp_add", shape=r, name="a", fx=1.0, fy=0.5, dx=1, dy=0)
    for kw in (dict(dx=2), dict(dy=0.5), dict(dx=True)):
        with pytest.raises(ValueError):
            o.add("cp_add", shape=r, name="b", fx=0, fy=0, **kw)


def test_wave_lane_fill_accepts_unnamed_lane_and_spacer():
    o = Ops()
    d = o.add("wave_diagram", master="M", page=1, x=0, y=0)
    lane = o.add("wave_lane", diagram=d, row=1)
    o.add("wave_lane_fill", lane=lane, name="", data={}, cells=[["0", "", ""]])
    o.add("wave_lane_fill", lane=lane, cells=[["0", "", ""]])
