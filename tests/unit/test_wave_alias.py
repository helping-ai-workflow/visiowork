"""A lane whose name differs from its Src on purpose (`alias: true`, Shape Data `Alias` = 1) is not reported by W006 (renamed
signal?); an alias whose name equals the Src last segment anyway is reported by W013 (info: unneeded)."""
import json

from tests.unit.fake_apply import FakeVisio
from tests.unit.test_lint_wave import RULES, lane_doc
from visiowork import __main__ as cli
from visiowork.lint import runner, wave_rules as W
from visiowork.lint.runner import LintCtx
from visiowork.vsdx import read as vread
from visiowork.wave import build, readback
from visiowork.wave.codec import emit_wavedrom, parse_wavedrom
from visiowork.wave.model import Cell, Lane, WaveDoc

SIG = {"signal": [{"name": "clk", "wave": "p...", "src": "tb.clk"},
                  {"name": "data (valid)", "wave": "x=.x", "data": ["A"], "src": "tb.pipe_core.data", "alias": True},
                  {"name": "pulse_b", "wave": "01.0", "src": "tb.pipe_core.pulse_a"},
                  {"name": "clk_a", "runs": [[0, "0"], [1, "1"], [3, "0"]], "end": 4, "src": "tb.clk_x", "alias": True}]}


def test_w006_skips_alias_lane():
    assert W.w006(lane_doc([], {"Lane": "data (valid)", "Src": "tb.pipe_core.data", "Alias": "1"}), LintCtx()) == []


def test_w006_still_fires_without_alias():
    vs = W.w006(lane_doc([], {"Lane": "data (valid)", "Src": "tb.pipe_core.data", "Alias": "0"}), LintCtx())
    assert [v.shape_ids for v in vs] == [[100]]


def test_w013_unneeded_alias_is_info():
    assert W.w013(lane_doc([], {"Lane": "pulse_b", "Src": "tb.pulse_a", "Alias": "1"}), LintCtx()) == []
    assert W.w013(lane_doc([], {"Lane": "pulse_a", "Src": "tb.pulse_a"}), LintCtx()) == []
    d = lane_doc([("0", None)], {"Lane": "pulse_a", "Src": "tb.pulse_a", "Alias": "1"})
    rep = runner.run(d, [RULES], LintCtx(), fix=False)
    w13 = [v for v in rep.violations if v.rule == "W013"]
    assert [(v.severity, v.shape_ids) for v in w13] == [("info", [100])] and rep.status == "PASS"
    assert not [v for v in rep.violations if v.rule == "W006"]


def test_codec_round_trip_keeps_alias():
    doc = parse_wavedrom(json.dumps(SIG))
    assert [ln.alias for ln in doc.lanes] == [False, True, False, True]
    out = json.loads(emit_wavedrom(doc))["signal"]
    assert [ln.get("alias") for ln in out] == [None, True, None, True]
    assert parse_wavedrom(emit_wavedrom(doc)) == doc
    py = WaveDoc(lanes=[Lane("a", cells=[Cell("0")], src="tb.b")])
    py.lanes[0].alias = True                                     # Python API
    assert json.loads(emit_wavedrom(py))["signal"][0]["alias"] is True


def test_fake_visio_readback_keeps_alias():
    doc = parse_wavedrom(json.dumps(SIG))
    f = FakeVisio()
    f.apply(build.page_ops(doc, 1, (1.0, 7.0), 0.5))
    back = readback.to_wavedoc(f.doc.pages[0])
    assert [ln.alias for ln in back.lanes] == [False, True, False, True]
    assert emit_wavedrom(back) == emit_wavedrom(doc)


def test_vsdx_import_readback_and_lint(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    j = tmp_path / "a.json"
    j.write_text(json.dumps(SIG), "utf-8")
    doc = str(tmp_path / "a.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "A", "--width", "12", "--height", "5"]) == 0
    rc = cli.main(["wave", "import", "--doc", doc, "--page", "1", "--wavedrom", str(j)])
    assert rc == 0, capsys.readouterr().out
    d = vread.read(doc)
    assert [ln.alias for ln in readback.to_wavedoc(d.pages[0]).lanes] == [False, True, False, True]
    w6 = W.w006(d, LintCtx())
    assert len(w6) == 1 and "pulse_b" in w6[0].message                  # only the lane without alias
