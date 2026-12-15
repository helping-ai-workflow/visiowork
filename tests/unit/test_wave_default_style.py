"""House-style defaults for waveforms (issue #26, items 3-5) when the source leaves the look open:
lane colours by role, lanes grouped by clock domain, and a reset span covering its whole domain group."""
import json
import pathlib

import pytest

from visiowork import __main__ as cli
from visiowork import com
from visiowork.wave import codec, style, vcd
from visiowork.wave.color import theme
from visiowork.wave.model import Lane, Span, WaveDoc, span_lane_index

FIX = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "vcd" / "example_p1.vcd"
HI = theme()["weight_hi"]
C = theme()["colors"]

# the reference toggle pulse synchronizer page (tests/fixtures/acceptance/style.py is its hand-made look)
NAMES = ["clk_a", "rst_a_n", "pulse_a", "toggle_a", "clk_b", "rst_b_n", "toggle_b", "toggle_b_q", "pulse_b"]
REFERENCE = {"pulse_a": (C["orange"], HI), "toggle_a": (C["blue"], HI), "toggle_b": (C["blue"], None),
             "toggle_b_q": (C["blue"], None), "pulse_b": (C["red"], HI)}


def lane(name, **kw):
    wave = "p" * 8 if name.startswith("clk") else "01" * 4
    return {"name": name, "wave": wave, **kw}


def doc_of(lanes, ext=None):
    src = {"signal": lanes}
    if ext:
        src["visiowork"] = ext
    return codec.parse_wavedrom(json.dumps(src))


def looks(doc):
    return {ln.name: (ln.color, ln.weight) for ln in doc.lanes}


# ---------------- item 3: lane colours by role
def test_unstyled_two_domain_doc_gets_the_reference_colours():
    d = doc_of([lane(n) for n in NAMES])
    style.apply_defaults(d)
    want = {n: REFERENCE.get(n, (None, None)) for n in NAMES}
    assert looks(d) == want


def test_roles_are_inferred_from_names_and_domains():
    d = doc_of([lane(n) for n in NAMES])
    roles = style.infer_roles(d)
    assert roles == {"clk_a": "clock", "rst_a_n": "reset", "pulse_a": "input", "toggle_a": "cdc", "clk_b": "clock",
                     "rst_b_n": "reset", "toggle_b": "sync", "toggle_b_q": "sync", "pulse_b": "output"}


def test_explicit_colour_anywhere_keeps_the_author_look():
    lanes = [lane(n) for n in NAMES]
    lanes[2]["color"] = "green"
    d = doc_of(lanes)
    style.apply_defaults(d)
    assert looks(d) == {n: ((C["green"], None) if n == "pulse_a" else (None, None)) for n in NAMES}


def test_explicit_role_on_a_lane_wins():
    lanes = [lane(n) for n in NAMES]
    lanes[3]["role"] = "data"                     # toggle_a: the author says it is plain data
    lanes[7]["role"] = "output"                   # toggle_b_q
    d = doc_of(lanes)
    style.apply_defaults(d)
    lk = looks(d)
    assert lk["toggle_a"] == (None, None) and lk["toggle_b_q"] == (C["red"], HI)


def test_explicit_role_still_applies_when_other_lanes_are_coloured():
    lanes = [lane(n) for n in NAMES]
    lanes[2]["color"] = "green"
    lanes[8]["role"] = "output"
    d = doc_of(lanes)
    style.apply_defaults(d)
    assert looks(d)["pulse_b"] == (C["red"], HI) and looks(d)["toggle_a"] == (None, None)


def test_role_key_roundtrips_through_the_codec():
    d = doc_of([lane("x", role="output")])
    assert d.lanes[0].role == "output"
    assert json.loads(codec.emit_wavedrom(d))["signal"][0]["role"] == "output"
    with pytest.raises(ValueError, match="role"):
        doc_of([lane("x", role="bogus")])


def test_single_domain_doc_marks_no_crossing():
    d = doc_of([lane(n) for n in ("clk", "rst_n", "a", "b")])
    style.apply_defaults(d)
    assert looks(d) == {n: (None, None) for n in ("clk", "rst_n", "a", "b")}
    assert all(ln.group == [] for ln in d.lanes)


# ---------------- item 5: default grouping by clock domain
def test_two_domains_are_grouped_source_destination():
    d = doc_of([lane(n) for n in NAMES])
    style.apply_defaults(d)
    assert [ln.group for ln in d.lanes] == [["source"]] * 4 + [["destination"]] * 5
    assert d.group_colors == {"source": C["blue"], "destination": C["green"]}


def test_interleaved_lanes_are_made_contiguous_per_domain():
    order = ["clk_a", "clk_b", "pulse_a", "toggle_b", "rst_a_n", "pulse_b"]
    d = doc_of([lane(n) for n in order])
    style.apply_defaults(d)
    assert [ln.name for ln in d.lanes] == ["clk_a", "rst_a_n", "pulse_a", "clk_b", "toggle_b", "pulse_b"]   # clock, reset, the rest
    assert [ln.group for ln in d.lanes] == [["source"]] * 3 + [["destination"]] * 3


def test_lanes_without_a_domain_stay_ungrouped_at_the_end():
    d = doc_of([lane(n) for n in ("clk_a", "pulse_a", "irq", "clk_b", "pulse_b")])
    style.apply_defaults(d)
    assert [(ln.name, ln.group) for ln in d.lanes] == [("clk_a", ["source"]), ("pulse_a", ["source"]), ("clk_b", ["destination"]),
                                                      ("pulse_b", ["destination"]), ("irq", [])]


def test_three_domains_are_grouped_by_clock_name():
    d = doc_of([lane(n) for n in ("clk_a", "x_a", "clk_b", "x_b", "clk_c", "x_c")])
    style.apply_defaults(d)
    assert [ln.group[0] for ln in d.lanes] == ["clk_a", "clk_a", "clk_b", "clk_b", "clk_c", "clk_c"]


def test_vcd_scopes_name_the_groups():
    """Lanes of each domain all under one RTL scope (u_master / u_slave): the groups are named after it."""
    d = WaveDoc(lanes=[Lane("clk_s", src="tb.dut.u_master.clk_s", cells=[]), Lane("req_s", src="tb.dut.u_master.req_s", cells=[]),
                       Lane("clk_d", src="tb.dut.u_slave.clk_d", cells=[]), Lane("ack_d", src="tb.dut.u_slave.ack_d", cells=[])])
    for ln in d.lanes:
        ln.cells = codec.parse_wavedrom(json.dumps({"signal": [lane(ln.name)]})).lanes[0].cells
    style.apply_defaults(d)
    assert [ln.group for ln in d.lanes] == [["master"], ["master"], ["slave"], ["slave"]]


def test_explicit_groups_are_kept():
    d = doc_of([["mine", lane("clk_a"), lane("pulse_a")], lane("clk_b"), lane("pulse_b")])
    style.apply_defaults(d)
    assert [ln.group for ln in d.lanes] == [["mine"], ["mine"], [], []]


def test_domain_by_period_when_the_name_says_nothing():
    d = doc_of([{"name": "fast", "wave": "p" * 8}, {"name": "slow", "wave": "p" * 4, "period": 2},
                {"name": "a", "wave": "01" * 4}, {"name": "b", "wave": "0101", "period": 2}])
    assert style.lane_domains(d) == {"fast": "fast", "slow": "slow", "a": "fast", "b": "slow"}


# ---------------- item 4: a reset span covers its domain group
def test_reset_span_covers_the_whole_domain_group():
    d = doc_of([lane(n) for n in NAMES], {"spans": [{"lanes": ["rst_a_n"], "start": 0, "end": 4, "label": "reset", "color": "red"}]})
    style.apply_defaults(d)
    assert [d.lanes[i].name for i in span_lane_index(d, d.spans[0])] == NAMES[:4]


def test_span_naming_more_than_resets_is_kept_and_exact_is_honoured():
    ext = {"spans": [{"lanes": ["rst_a_n", "pulse_a"], "start": 0, "end": 4, "label": "r", "color": "red"},
                     {"lanes": ["rst_b_n"], "start": 0, "end": 4, "label": "r", "color": "red", "exact": True}]}
    d = doc_of([lane(n) for n in NAMES], ext)
    style.apply_defaults(d)
    assert [d.lanes[i].name for i in span_lane_index(d, d.spans[0])] == ["rst_a_n", "pulse_a"]
    assert [d.lanes[i].name for i in span_lane_index(d, d.spans[1])] == ["rst_b_n"]


def test_vcd_reset_windows_become_spans_over_their_group():
    sigs = ["tb.clk_a", "tb.rst_a_n", "tb.pulse_a", "tb.u_dut.toggle_a", "tb.clk_b", "tb.rst_b_n", "tb.u_dut.u_rx.toggle_b",
            "tb.pulse_b"]
    tr = vcd.read_vcd(str(FIX), sigs)
    d = vcd.quantize(tr, 60000, ["tb.clk_a", "tb.clk_b"], timescale_ns=vcd.vcd_timescale_ns(str(FIX)))
    style.apply_defaults(d, reset_spans=True)
    assert [ln.group[0] for ln in d.lanes] == ["source"] * 4 + ["destination"] * 4
    assert len(d.spans) == 2
    for sp, grp in zip(d.spans, ("source", "destination")):
        assert sp.color == "red" and sp.label == "reset"
        assert {d.lanes[i].group[0] for i in span_lane_index(d, sp)} == {grp}
        assert len(span_lane_index(d, sp)) == 4
        # 500 ps .. 22000 ps in base units
        unit = d.unit_ns * 1000
        assert (sp.start * unit, sp.end * unit) == (500, 22000)


# ---------------- CLI
@pytest.fixture
def dry(monkeypatch, tmp_path):
    for n in ("read", "apply", "export_png", "attach"):
        monkeypatch.setattr(com, n, lambda *a, **k: pytest.fail("COM touched"))
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    return tmp_path


def _ops(out):
    p = [l.split(": ", 1)[1] for l in out.splitlines() if l.startswith("ops:")][0]
    return json.loads(pathlib.Path(p).read_text())["ops"]


def _lane_fills(ops):
    return {o["name"]: o["data"] for o in ops if o["kind"] == "wave_lane_fill"}


def test_cli_vcd_import_applies_the_defaults(dry, capsys):
    rc = cli.main(["wave", "import", "--via", "com", "--page", "1", "--vcd", str(FIX), "--signals", "tb.pulse_a", "tb.u_dut.toggle_a",
                   "tb.u_dut.u_rx.toggle_b", "tb.pulse_b", "tb.rst_a_n", "--clocks", "tb.clk_a", "tb.clk_b", "--t-end", "60000",
                   "--dry-run"])
    out = capsys.readouterr().out
    assert rc in (0, 1), out
    fills = _lane_fills(_ops(out))
    assert fills["pulse_a"]["Color"] == C["orange"] and fills["pulse_b"]["Color"] == C["red"]
    assert json.loads(fills["toggle_b"]["Group"]) == ["destination"]
    assert any(o["kind"] == "drop" and o["master"].endswith("!WaveSpan") for o in _ops(out))
    assert "default style" in out                 # the inferred roles are reported so the agent can override them


def test_cli_roles_and_plain(dry, capsys):
    base = ["wave", "import", "--via", "com", "--page", "1", "--vcd", str(FIX), "--signals", "tb.pulse_a", "tb.pulse_b",
            "--clocks", "tb.clk_a", "tb.clk_b", "--t-end", "60000", "--dry-run"]
    assert cli.main(base + ["--roles", "pulse_b=cdc"]) in (0, 1)
    assert _lane_fills(_ops(capsys.readouterr().out))["pulse_b"]["Color"] == C["blue"]
    assert cli.main(base + ["--plain"]) in (0, 1)
    ops = _ops(capsys.readouterr().out)
    assert all(f["Color"] == "" and f["Group"] == "" for f in _lane_fills(ops).values())
    assert not any(o["kind"] == "drop" and o["master"].endswith("!WaveSpan") for o in ops)
    assert cli.main(base + ["--roles", "pulse_b=nope"]) == 2


def test_cli_wavedrom_import_applies_the_defaults(dry, tmp_path, capsys):
    p = tmp_path / "w.json"
    p.write_text(json.dumps({"signal": [lane(n) for n in NAMES]}))
    assert cli.main(["wave", "import", "--via", "com", "--page", "1", "--wavedrom", str(p), "--dry-run"]) in (0, 1)
    fills = _lane_fills(_ops(capsys.readouterr().out))
    assert fills["toggle_a"]["Color"] == C["blue"] and json.loads(fills["clk_a"]["Group"]) == ["source"]
