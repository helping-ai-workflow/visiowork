"""Round-3 review, waveform items: an arrow is never dropped silently (3), span / arrow labels get their own clearance and a readable
size (6)."""
import json

import pytest

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork import preview as pv
from visiowork.vsdx import read as vread
from visiowork.wave import build
from visiowork.wave.codec import parse_wavedrom


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def imported(env, obj, name="w", check="warn"):
    src = env / f"{name}.json"
    src.write_text(json.dumps(obj))
    doc = str(env / f"{name}.vsdx")
    rc = cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(src), "--plain", "--check", check])
    return doc, rc


# ---- 3: two marks on one instant (float noise) share one node; an edge whose node is on no cell is reported
NOISE = {"signal": [{"name": "a", "runs": [[0, "0"], [230.2, "1"], [230.20000000000002, "1"], [400, "0"]], "node": ".xy.", "end": 500},
                    {"name": "b", "runs": [[0, "0"], [300, "1"]], "node": ".z", "end": 500}],
         "edge": ["x->z first", "y->z second"]}


def test_float_noise_runs_merge_and_both_arrows_are_drawn(env):
    d = parse_wavedrom(json.dumps(NOISE))
    a = d.lanes[0]
    assert [(c.value, c.dur, c.node) for c in a.cells] == [("0", 230.2, None), ("1", 169.8, "x"), ("0", 100, None)]
    assert [(e.src_node, e.dst_node) for e in d.edges] == [("x", "z"), ("x", "z")]       # y is the same instant as x: one node
    doc, rc = imported(env, NOISE)
    p = vread.read(doc).pages[0]
    assert rc == 0 and sum(s.master == "WaveEdge" for s in p.shapes.values()) == 2
    assert C.d018(vread.read(doc)) == []


def test_an_edge_on_no_cell_fails_loudly(env, capsys):
    obj = {"signal": [{"name": "a", "wave": "01..", "node": ".a.."}, {"name": "b", "wave": "0.1.", "node": "..b."}],
           "edge": ["a->b ok", "a->q ghost"]}
    doc, rc = imported(env, obj, "ghost", check="fail")
    out = capsys.readouterr().out
    assert "edge 'a->q ghost': node 'q' is on no cell - not drawn" in out
    msgs = [v.message for v in C.d018(vread.read(doc))]
    assert msgs == ["edge 'a->q ghost': node 'q' is on no cell: not drawn (fix the node string, or give the two marks one node)"]
    assert rc == 1                                                      # the check fails the import


# ---- 6: labels inside a lane, on the free side of a flat trace, at 9 pt, clear of every line
RESET = {"signal": [{"name": "clk", "wave": "p........."}, {"name": "rst_n", "wave": "0...1.....", "node": "....r....."},
                    {"name": "q", "wave": "0.....1...", "node": "......s..."}],
         "edge": ["r->s release"],
         "visiowork": {"spans": [{"lanes": ["rst_n", "q"], "start": 0, "end": 4, "label": "rst_n low", "color": "#fcc"}]}}


def test_span_and_arrow_labels_get_clearance_and_a_readable_size(env):
    doc, rc = imported(env, RESET)
    d = vread.read(doc)
    assert rc == 0 and C.d014(d, doc) == []
    sc = pv.scene(doc, 1)
    lanes = {it["label"]: it for it in sc.items if it.get("tag") == "lanename"}
    span = next(t for t in sc.items if t.get("tag") == "txt_span")
    edge = next(t for t in sc.items if t.get("tag") == "txt_edge")
    for t in (span, edge):
        assert t["size"] == pytest.approx(9.0)
    # the reset label sits in one of its span's rows (rst_n, q: round 6, never on another lane), above that lane's low line
    assert any(lanes[n]["y0"] + 0.2 * 0.4 < span["box"][1] and span["box"][3] <= lanes[n]["y0"] + 0.4 + 0.01 for n in ("rst_n", "q"))


def test_d014_flags_a_label_in_the_thin_band_and_a_tiny_one(env, monkeypatch):
    free = build._free_spot
    monkeypatch.setattr(build, "_free_spot", lambda *a, **k: None)     # the band between two lanes (the round-2 placement)
    doc, _ = imported(env, RESET, "band")
    msgs = [v.message for v in C.d014(vread.read(doc), doc)]
    assert any("span label 'rst_n low'" in m and "within 0.03 in" in m for m in msgs), msgs
    monkeypatch.setattr(build, "_free_spot", free)                      # the free spot again, at a 6 pt font
    monkeypatch.setattr(build, "LABEL_FONT", 6.0)
    doc, _ = imported(env, RESET, "tiny")
    assert any("6 pt: too small to read" in v.message for v in C.d014(vread.read(doc), doc))
