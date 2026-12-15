"""Two IP blocks on one waveform page (two top-level groups, each with nested groups): one diagram per block, a bold header per
block, a clear gap between blocks; spans / reset shading / arrows never bridge the gap; readback reads the page as one waveform."""
import json

import pytest

from tests.unit.fake_apply import FakeVisio
from visiowork import __main__ as cli
from visiowork import preview as pv
from visiowork.wave import build, readback
from visiowork.wave import struct as st
from visiowork.wave.codec import emit_wavedrom, parse_wavedrom

SRC = {"signal": [
    ["xfer_a",
     ["master", {"name": "clk_m", "wave": "p......."}, {"name": "rst_n", "wave": "0.1....."}, {"name": "data", "wave": "x.=.=...", "data": ["A", "B"]}],
     ["slave", {"name": "clk_s", "wave": "p......."}, {"name": "q", "wave": "x...=.=.", "data": ["A", "B"], "node": "....a..."}]],
    ["xfer_b",
     ["master", {"name": "clk_m", "wave": "p......."}, {"name": "rst_n", "wave": "0..1...."}],
     ["slave", {"name": "clk_s", "wave": "p......."}, {"name": "q", "wave": "x....=..", "data": ["C"], "node": ".....b.."}]]],
    "edge": ["a~>b cross"],
    "visiowork": {"spans": [{"lanes": ["xfer_a/master/rst_n", "xfer_b/master/rst_n"], "start": 0, "end": 2,
                             "label": "reset", "color": "#fcc"}]}}


def doc():
    d = parse_wavedrom(json.dumps(SRC))
    d.group_colors = {"xfer_a": "#1450be", "master": "#14823c"}
    return d


def test_blocks_split_on_top_level_groups_with_nested_groups():
    d = doc()
    assert [(t, len(i)) for t, i in build.blocks(d)] == [("xfer_a", 5), ("xfer_b", 4)]
    flat = parse_wavedrom(json.dumps({"signal": [["source", {"name": "a", "wave": "01"}], ["destination", {"name": "b", "wave": "10"}]]}))
    assert build.blocks(flat) == [(None, [0, 1])]           # flat groups (the default domain groups) stay one diagram


def _built():
    notes = []
    f = FakeVisio()
    f.apply(build.page_ops(doc(), 1, (1.0, 12.0), 0.5, notes=notes))
    return f, f.doc.pages[0], notes


def test_two_diagrams_a_gap_and_a_bold_header_each():
    f, pg, notes = _built()
    ds = st.diagrams(pg)
    assert len(ds) == 2 and {d.data.get("Block") for d in ds} == {"xfer_a", "xfer_b"}
    heads = sorted((s for s in pg.shapes.values() if s.data.get("Role") == "WaveBlockTitle"), key=lambda s: -s.pin[1])
    assert [h.text for h in heads] == ["xfer_a", "xfer_b"]
    up, down = sorted(ds, key=lambda d: -d.pin[1])
    lanes_up = st.live_lanes(pg, up)
    lanes_down = st.live_lanes(pg, down)
    bottom_up = min(ln.bbox()[1] for ln in lanes_up)
    top_down = max(ln.bbox()[3] for ln in lanes_down)
    # at least one lane height plus the header between the last lane of block 1 and the first lane of block 2
    assert bottom_up - top_down >= build.LANE_PITCH + build.BLOCK_TITLE_H - 1e-6
    h2 = heads[1]
    assert top_down < h2.pin[1] < bottom_up                 # the second header sits in the gap


def test_spans_and_arrows_do_not_bridge_the_gap():
    f, pg, notes = _built()
    spans = [s for s in pg.shapes.values() if s.master == "WaveSpan"]
    assert len(spans) == 2                                    # the reset span is split: one per block
    assert not [s for s in pg.shapes.values() if s.master == "WaveEdge"]
    assert notes and "joins two blocks" in notes[0]


def test_readback_reads_the_page_as_one_waveform():
    f, pg, _ = _built()
    back = readback.to_wavedoc(pg)
    d = doc()
    assert [(ln.group, ln.name, [c.value for c in ln.cells]) for ln in back.lanes] == \
           [(ln.group, ln.name, [c.value for c in ln.cells]) for ln in d.lanes]
    assert back.group_colors == {"xfer_a": "#1450be", "master": "#14823c"}
    side = [s for s in pg.shapes.values() if s.master == "WaveHeader"]
    assert sorted(s.data["Title"] for s in side) == ["master", "master", "slave", "slave"]     # the bold header names the block
    assert sorted(tuple(s.lanes) for s in back.spans) == [("xfer_a/master/rst_n",), ("xfer_b/master/rst_n",)]
    # the page rebuilds to the same drawing (round trip)
    f2 = FakeVisio()
    f2.apply(build.page_ops(back, 1, (1.0, 12.0), 0.5))
    assert emit_wavedrom(readback.to_wavedoc(f2.doc.pages[0])) == emit_wavedrom(back)


def test_cli_vsdx_and_preview_show_the_blocks(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    src = tmp_path / "w.json"
    src.write_text(json.dumps(SRC))
    out = str(tmp_path / "w.vsdx")
    assert cli.main(["page", "add", "--doc", out, "--name", "W", "--width", "14", "--height", "10"]) == 0
    assert cli.main(["wave", "import", "--doc", out, "--page", "1", "--wavedrom", str(src)]) == 0
    assert "joins two blocks" in capsys.readouterr().out
    sc = pv.scene(out, 1)
    cells = [c for c in sc.items if c.get("tag") == "cell"]
    by = {}
    for c in cells:
        by.setdefault(round(c["y0"], 3), c)
    rows = sorted(by, reverse=True)
    steps = [round(a - b, 3) for a, b in zip(rows, rows[1:])]
    assert max(steps) >= build.LANE_PITCH * 2 + build.BLOCK_TITLE_H - 1e-3     # one wide step: the gap between the two blocks
    assert steps.count(max(steps)) == 1
    heads = sorted((t for t in sc.items if t.get("s") in ("xfer_a", "xfer_b")), key=lambda t: -t["y"])
    assert [t["s"] for t in heads] == ["xfer_a", "xfer_b"]
    assert rows[4] > heads[1]["y"] > rows[5]                          # the second header is drawn in the gap (block 1 has 5 lanes)
