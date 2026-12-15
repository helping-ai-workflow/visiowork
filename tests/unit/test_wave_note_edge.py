"""A single-node WaveDrom edge ("a phantom": a note on node a, Edge.dst_node == "") is drawn as a WaveEdge whose BOTH ends are glued to
the node's cell (begin and end at its lt point: a zero-length connector carrying the label), so the import's own audit has no
unglued end (C001). Readback reads an Arrow-less connector whose ends sit on the same cell as a note."""
import json

import yaml

from tests.unit.test_wave_build import built
from visiowork import __main__ as cli
from visiowork.wave import readback
from visiowork.wave.codec import emit_wavedrom, parse_wavedrom

NOTE = {"signal": [{"name": "clk", "wave": "p..."}, {"name": "d", "wave": "0.1.", "node": "..a"}], "edge": ["a phantom"]}


def test_note_edge_glues_both_ends_to_the_node_cell():
    pg = built(parse_wavedrom(json.dumps(NOTE))).doc.pages[0]
    (e,) = [s for s in pg.shapes.values() if s.master == "WaveEdge"]
    g = {c.end: c for c in pg.connects if c.connector_id == e.id}
    assert set(g) == {"begin", "end"}
    assert g["begin"].to_id == g["end"].to_id and pg.shapes[g["begin"].to_id].data["Node"] == "a"
    assert g["begin"].to_cp == g["end"].to_cp == "nd"
    assert e.data["Label"] == "phantom" and e.data["Arrow"] == ""


def test_note_edge_reads_back_as_a_note():
    doc = parse_wavedrom(json.dumps(NOTE))
    back = readback.to_wavedoc(built(doc).doc.pages[0])
    assert [(x.src_node, x.dst_node, x.label, x.style) for x in back.edges] == [("a", "", "phantom", "")]
    assert emit_wavedrom(back) == emit_wavedrom(doc)


def test_self_edge_with_an_arrow_stays_an_edge():
    src = dict(NOTE, edge=["a~>a loop"])
    back = readback.to_wavedoc(built(parse_wavedrom(json.dumps(src))).doc.pages[0])
    assert [(x.src_node, x.dst_node, x.label, x.style) for x in back.edges] == [("a", "a", "loop", "~>")]


def test_wave_import_dry_run_with_a_note_passes_the_audit(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps(NOTE))
    rc = cli.main(["wave", "import", "--wavedrom", str(wd), "--page", "1", "--dry-run"])
    out = capsys.readouterr().out
    rep = yaml.safe_load(out[out.index("status:"):])
    assert rc == 0 and rep["errors"] == 0, rep
    assert not [v for v in rep["violations"] if v["rule"] in ("C001", "W003")], rep
