"""Equal consecutive data cells read as ONE bus segment: WaveDrom `"=.....=..."` with data ["a1", "a2"] is two segments, labelled once
each, with no crossing between the equal cells. Visio's WaveBlock already draws it that way (no crossing when the previous block's
signal equals its own; the label shows on the first block only), provided the lane slots hold each cell's signal, which the generator
writes. The preview used to draw a hexagon and a label per cell."""
import json

import pytest

from visiowork import __main__ as cli
from visiowork import preview as pv


@pytest.fixture
def page(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "w.json"
    p.write_text(json.dumps({"signal": [{"name": "clk", "wave": "p.........", "period": 1},
                                        {"name": "data_s", "wave": "=.....=...", "data": ["a1", "a2"]},
                                        {"name": "x_s", "wave": "x..=x.", "data": ["b"], "period": 1}]}))
    doc = str(tmp_path / "w.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "W", "--width", "8", "--height", "4"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(p), "--origin", "1,3", "--plain"]) == 0
    return doc


def test_equal_data_cells_are_one_segment_labelled_once(page):
    sc = pv.scene(page, 1)
    cells = sorted((c for c in sc.items if c.get("tag") == "cell" and c["lane"] == "data_s"), key=lambda c: c["x0"])
    buses = sorted((b for b in sc.items if b.get("tag") == "bus" and b["lane"] == "data_s"), key=lambda b: b["x0"])
    assert [(b["text"], b["x0"], b["x1"]) for b in buses] == [("a1", cells[0]["x0"], cells[5]["x1"]), ("a2", cells[6]["x0"], cells[9]["x1"])]
    labels = [t["s"] for t in sc.items if t.get("tag") == "txt_cell"]
    assert labels.count("a1") == 1 and labels.count("a2") == 1
    assert len(cells) == 10                                   # the blocks stay per cell (they are what a user edits)


def test_x_runs_are_one_hatched_segment(page):
    sc = pv.scene(page, 1)
    buses = sorted((b for b in sc.items if b.get("tag") == "bus" and b["lane"] == "x_s"), key=lambda b: b["x0"])
    assert [b["v"] for b in buses] == ["x", "=", "x"]


def test_generated_slots_hold_each_cells_signal(page):
    """What Visio compares to decide the crossing: slot Sl<i> of the lane = the signal of cell i ("=a1" for every cell of the run)."""
    from visiowork.vsdx.effective import Package
    from visiowork.vsdx.read import _values
    from visiowork.vsdx.xml import V
    pkg = Package(page)
    _p, root = pkg.pages[0]
    lane = next(s for s in root.find(V + "Shapes").findall(V + "Shape")
                if (_values(pkg, s, s.get("Master")).get("Property/Lane/Value") or "") == "data_s")
    v = _values(pkg, lane, lane.get("Master"))
    assert [v.get(f"User/Sl{i}/Value") for i in range(1, 11)] == ["=a1"] * 6 + ["=a2"] * 4
