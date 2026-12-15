"""A wave span is drawn from its start to its end time exactly (base units), not snapped to the cells of its first / last lane. An end
inside a cell glues to an instance-level connection point at the exact fraction of that cell's width (`cp_add`), so the span still
covers its rows and moves / re-flows with the cells; Shape Data Start / End keep the times for readback and the preview. A span on
cell boundaries is built exactly as before (lt / rb, no extra data)."""
import json

import pytest

from visiowork import __main__ as cli
from visiowork import preview as pv
from visiowork.lint import wave_rules
from visiowork.lint.runner import LintCtx
from visiowork.sim import FakeVisio
from visiowork.wave import build, readback
from visiowork.wave.codec import emit_wavedrom, parse_wavedrom


def src(start, end, lanes=("rst_s_n", "nrz_s")):
    """rst_s_n (period 1) low over [5, 9); nrz_s (period 4, coarse) below it; one span over `lanes`."""
    return json.dumps({"signal": [{"name": "rst_s_n", "wave": "1....0...1......"},
                                  {"name": "nrz_s", "wave": "0.1.", "period": 4}],
                       "visiowork": {"spans": [{"lanes": list(lanes), "start": start, "end": end, "label": "reset", "color": "red"}]}})


def ops(start, end, lanes=("rst_s_n", "nrz_s")):
    return build.wave_ops(parse_wavedrom(src(start, end, lanes)), 1, (1.0, 5.0), 0.3).ops


def span_ops(o):
    sp = next(x for x in o if x["kind"] == "drop" and x["master"].endswith("!WaveSpan"))
    glue = {x["end"]: x for x in o if x["kind"] == "glue" and x["connector"] == sp["ref"]}
    cps = {x["name"]: x for x in o if x["kind"] == "cp_add"}
    return sp, glue, cps


def test_end_inside_a_coarse_cell_glues_to_an_exact_point():
    sp, glue, cps = span_ops(ops(5, 9))
    assert glue["begin"]["cp"] == "lt"                       # 5 is a cell boundary of rst_s_n (period 1)
    assert glue["end"]["cp"] == "e9"                          # 9 is inside nrz_s cell 2 = [8, 12)
    assert (cps["e9"]["fx"], cps["e9"]["fy"]) == (0.25, 0) and cps["e9"]["shape"] == glue["end"]["shape"]
    assert sp["data"]["Start"] == "5" and sp["data"]["End"] == "9"


def test_start_inside_a_cell():
    _sp, glue, cps = span_ops(ops(6, 8, lanes=("nrz_s",)))  # nrz_s cell 1 = [4, 8): start at 0.5 of it, end on its right edge
    assert glue["begin"]["cp"] == "s6" and (cps["s6"]["fx"], cps["s6"]["fy"]) == (0.5, 1)
    assert glue["end"]["cp"] == "rb"


def test_span_on_cell_boundaries_is_built_as_before():
    sp, glue, cps = span_ops(ops(4, 12))
    assert (glue["begin"]["cp"], glue["end"]["cp"]) == ("lt", "rb") and not cps
    assert "Start" not in sp["data"] and "End" not in sp["data"]


@pytest.mark.parametrize("start, end", [(5, 9), (6, 7), (4, 12)])
def test_readback_returns_the_exact_times(start, end):
    doc = parse_wavedrom(src(start, end))
    f = FakeVisio()
    f.apply(build.wave_ops(doc, 1, (1.0, 5.0), 0.3))
    back = readback.to_wavedoc(f.doc.pages[0])
    assert [(s.start, s.end) for s in back.spans] == [(start, end)]
    assert emit_wavedrom(back) == emit_wavedrom(doc)


def test_w004_does_not_flag_a_span_inside_one_cell():
    f = FakeVisio()
    f.apply(build.wave_ops(parse_wavedrom(src(5, 6, lanes=("nrz_s",))), 1, (1.0, 5.0), 0.3))
    assert wave_rules.w004(f.doc, LintCtx()) == []


@pytest.fixture
def generated(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    p = tmp_path / "w.json"
    p.write_text(src(5, 9))
    doc = str(tmp_path / "w.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "W", "--width", "8", "--height", "4"]) == 0
    assert cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(p), "--origin", "1,3", "--plain"]) == 0
    return doc


def test_generated_file_reads_back_exact(generated):
    from visiowork.vsdx.read import read
    back = readback.to_wavedoc(read(generated).pages[0])
    assert [(s.start, s.end) for s in back.spans] == [(5, 9)]


def test_preview_span_edges_coincide_with_the_reset_edges(generated):
    """Acceptance (b_rst_s-like): the span's left / right edges sit on rst_s_n's falling / rising edges, not on nrz_s's coarse cells."""
    sc = pv.scene(generated, 1)
    (span,) = [x for x in sc.items if x.get("tag") == "span"]
    rst = sorted((c for c in sc.items if c.get("tag") == "cell" and c["lane"] == "rst_s_n"), key=lambda c: c["x0"])
    fall = next(c for c in rst if c["v"] == "0")["x0"]
    rise = next(c for c in rst if c["v"] == "1" and c["x0"] > fall)["x0"]
    assert span["x0"] == pytest.approx(fall, abs=1e-6) and span["x1"] == pytest.approx(rise, abs=1e-6)
