"""A lane can carry its role in the explanation, `"role": "request"` (the cause) or `"role": "output"` (the effect) (0.6.11). The role
round-trips through the WaveDrom codec, is stored on the drawn lane as Shape Data `Role` (only when set) and is read back. W014 warns on
a page that shows spans (the effect being explained) while every request lane stays idle in the drawn window: the page lost its cause."""
import json

from tests.unit.fake_apply import FakeVisio
from tests.unit.test_lint_wave import RULES, lane_doc, sh
from visiowork.lint import runner, wave_rules as W
from visiowork.lint.runner import LintCtx
from visiowork.wave import build, readback
from visiowork.wave.codec import emit_wavedrom, parse_wavedrom


def _src(req_wave, role="request", spans=True):
    req = {"name": "req_a", "wave": req_wave}
    if role:
        req["role"] = role
    out = {"name": "pulse_b", "wave": "0..1..0.", "role": "output"}
    doc = {"signal": [{"name": "clk", "wave": "p......."}, req, out]}
    if spans:
        doc["visiowork"] = {"spans": [{"lanes": ["pulse_b"], "start": 3, "end": 6, "label": "busy", "color": "yellow"}]}
    return doc


def _drawn(src):
    doc = parse_wavedrom(json.dumps(src))
    f = FakeVisio()
    f.apply(build.page_ops(doc, 1, (1.0, 7.0), 0.5))
    return f.doc


def _w014(d):
    return [v for v in runner.run(d, [RULES], LintCtx(), fix=False).violations if v.rule == "W014"]


def test_codec_round_trip_keeps_role():
    doc = parse_wavedrom(json.dumps(_src("01..0...")))
    assert [ln.role for ln in doc.lanes] == [None, "request", "output"]
    out = json.loads(emit_wavedrom(doc))["signal"]
    assert [ln.get("role") for ln in out] == [None, "request", "output"]
    assert parse_wavedrom(emit_wavedrom(doc)) == doc


def test_role_is_stored_on_the_lane_only_when_set_and_read_back():
    d = _drawn(_src("01..0..."))
    pg = d.pages[0]
    lanes = {s.data.get("Lane"): s for s in pg.shapes.values() if "Lane" in s.data and "Period" in s.data}
    assert lanes["req_a"].data.get("Role") == "request" and lanes["pulse_b"].data.get("Role") == "output"
    assert "Role" not in lanes["clk"].data
    back = readback.to_wavedoc(pg)
    assert [ln.role for ln in back.lanes] == [None, "request", "output"]


def test_w014_fires_on_an_idle_request_lane_with_spans():
    vs = _w014(_drawn(_src("0.......")))
    assert len(vs) == 1 and vs[0].severity == "warn"
    assert "req_a" in vs[0].message and "no request" in vs[0].message


def test_w014_quiet_when_the_request_lane_toggles():
    assert _w014(_drawn(_src("0.1.0..."))) == []
    assert _w014(_drawn(_src("01......"))) == []


def test_w014_quiet_without_role_or_without_spans():
    assert _w014(_drawn(_src("0.......", role=None))) == []
    assert _w014(_drawn(_src("0.......", spans=False))) == []


def test_w014_unit_lane_doc():
    span = sh(200, "WaveSpan", {"Label": "busy"}, one_d=True)
    idle = lane_doc([("0", None), ("0", None), ("0", None)], {"Lane": "req_a", "Role": "request"}, extra=[span])
    assert len(W.w014(idle, LintCtx())) == 1
    busy = lane_doc([("0", None), ("1", None), ("0", None)], {"Lane": "req_a", "Role": "request"}, extra=[span])
    assert W.w014(busy, LintCtx()) == []
    lead = lane_doc([("1", None), ("1", None)], {"Lane": "req_a", "Role": "request", "Phase": "1", "Lead": "0"}, extra=[span])
    assert W.w014(lead, LintCtx()) == []                       # the rise at the end of the lead is an edge in the window
