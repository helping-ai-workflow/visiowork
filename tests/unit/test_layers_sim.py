import json
import pytest
from visiowork.model import Document, Page, Shape
from visiowork.ops import Ops
from visiowork.sim import FakeVisio


def _setup():
    v = FakeVisio(pages=1)
    o = Ops()
    a = o.add("drop", master="Box", page=1, x=1, y=1)
    b = o.add("drop", master="Box", page=1, x=5, y=1)
    o.add("add_page", name="Detail", width=11, height=8.5)
    o.add("layer_add", page=1, name="data", visible=True)
    o.add("layer_add", page=1, name="control", visible=False, printable=False)
    o.add("layer_assign", shape=a, layer="data")
    o.add("layer_assign", shape=a, layer="control")
    o.add("layer_assign", shape=a, layer="control")   # idempotent
    o.add("hyperlink", shape=a, page_name="Detail")
    k = o.add("connect", from_shape=a, from_cp=None, to_shape=b, to_cp=None,
              line_weight_pt=1.5, line_pattern=2, line_color="#808080", end_arrow=13)
    o.add("layer_assign", shape=k, layer="control")
    return v, v.apply(o), a, b, k


def test_sim_applies_layers_link_and_line():
    v, out, a, b, k = _setup()
    pg = v.doc.pages[0]
    assert pg.layers == {"data": {"visible": True, "printable": True},
                         "control": {"visible": False, "printable": False}}
    sa, sk = pg.shapes[out[a]], pg.shapes[out[k]]
    assert sa.layers == ["data", "control"] and sa.link == "Detail" and sa.line == {}
    assert pg.shapes[out[b]].layers == [] and pg.shapes[out[b]].link is None
    assert sk.layers == ["control"]
    assert sk.line == {"weight_pt": 1.5, "pattern": 2, "color": "#808080", "end_arrow": 13}


def test_sim_model_roundtrip_keeps_new_fields():
    v, *_ = _setup()
    d = Document.from_dict(json.loads(v.doc.to_json()))
    assert d == v.doc


def test_sim_rejects_unknown_layer_page_and_duplicates():
    v = FakeVisio(pages=1)
    o = Ops()
    a = o.add("drop", master="Box", page=1, x=1, y=1)
    o.add("layer_assign", shape=a, layer="nope")
    with pytest.raises(ValueError, match="nope"):
        v.apply(o)
    v = FakeVisio(pages=1)
    o = Ops()
    a = o.add("drop", master="Box", page=1, x=1, y=1)
    o.add("hyperlink", shape=a, page_name="Nowhere")
    with pytest.raises(ValueError, match="Nowhere"):
        v.apply(o)
    v = FakeVisio(pages=1)
    o = Ops()
    o.add("layer_add", page=1, name="x", visible=True)
    o.add("layer_add", page=1, name="x", visible=True)
    with pytest.raises(ValueError, match="already"):
        v.apply(o)


def test_old_model_json_without_new_fields_loads():
    d = {"path": "p", "pages": [{"index": 1, "name": "P", "width": 1, "height": 1, "shapes": [
        {"id": 1, "name": "s", "master": None, "text": "", "data": {}, "user": {}, "pin": [0, 0], "size": [1, 1],
         "one_d": False, "page": 1}], "connects": [], "containers": []}]}
    doc = Document.from_dict(d)
    s = doc.pages[0].shapes[1]
    assert s.layers == [] and s.link is None and s.line == {} and doc.pages[0].layers == {}
    assert "layers" not in s.to_dict() and "layers" not in doc.pages[0].to_dict()
