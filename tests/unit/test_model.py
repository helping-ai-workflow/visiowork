import json
from visiowork.model import Document, Page, Shape, Connect, Container, load_model

def sample():
    shapes = {
        1: Shape(1, "Lane", "LaneM", "", {"Prop.Name": "clk"}, {"visDir": "1"}, (1.0, 2.0), (3.0, 1.0), False, 1),
        2: Shape(2, "A", None, "a", {}, {}, (0.0, 0.0), (1.0, 1.0), False, 1),
        3: Shape(3, "B", None, "b", {}, {}, (0.0, 0.0), (1.0, 1.0), False, 1),
        4: Shape(4, "Wire", None, "", {}, {}, (0.0, 0.0), (1.0, 0.0), True, 1),
    }
    page = Page(1, "P1", 11.0, 8.5, shapes,
                [Connect(4, "begin", 2, "Connections.X1"), Connect(4, "end", 3, None)],
                {1: Container(1, "list", [3, 4, 2], direction=2),
                 9: Container(9, "plain", [2])})
    return Document("a.vsdx", [page])

def test_model_roundtrip(tmp_path):
    doc = sample()
    s = doc.to_json()
    p = tmp_path / "m.json"
    p.write_text(s)
    doc2 = load_model(str(p))
    assert doc2 == doc
    assert doc2.to_json() == s
    assert doc2.pages[0].shapes[1].pin == (1.0, 2.0)
    assert doc2.pages[0].containers[9].direction is None

def test_list_members_keep_order():
    page = sample().pages[0]
    assert page.containers[1].members == [3, 4, 2]
    assert page.list_blocks(1) == [3, 2]

def test_model_validates_against_schema():
    import pathlib, pytest
    import jsonschema
    schema = json.loads((pathlib.Path(__file__).parents[2] / "schemas/model.schema.json").read_text())
    jsonschema.validate(json.loads(sample().to_json()), schema)
    bad = json.loads(sample().to_json())
    bad["pages"][0]["connects"][0]["end"] = "middle"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)

def test_shape_from_dict_requires_fields():
    import pytest
    d = sample().pages[0].shapes[1].to_dict()
    for k in (k for k in d if k != "hidden"):   # hidden is optional (default False)
        bad = {x: v for x, v in d.items() if x != k}
        with pytest.raises(KeyError):
            Shape.from_dict(bad)


def test_connect_noshow_flag_round_trips():
    c = Connect(4, "begin", 2, "in5", True)
    assert Connect.from_dict(c.to_dict()) == c
    assert Connect.from_dict({"connector_id": 1, "end": "end", "to_id": 2, "to_cp": None}).to_cp_noshow is False
