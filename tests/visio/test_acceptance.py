"""End-to-end acceptance (8-step gate, step 7): the whole pulse synchronizer example proof figure, drawn with visiowork, reference look.

One document `<Temp>\\visiowork\\acceptance\\pulse_sync_example_proof.vsdx` is created in the TEST's own headless Visio
instance (InvisibleApp, reaped at the end) and held open, never saved; the build itself is tests/fixtures/acceptance/proof.py
(the same code `deliver.py` runs for the delivered file): CLI `schem build` (page 1, with RTL cross-check) and `wave import`
for W1-W7 (WaveDrom from the ideal model) and P1-P2 (VCD of the RTL run under Verilator).
"""
import os
import pathlib
import re
import shutil
import time
import uuid

import pytest

from tests.fixtures.acceptance import gen_vcd, gen_wavedrom
from tests.fixtures.acceptance import proof as pf
from tests.fixtures.acceptance.proof import P_PAGES, PLAIN_PAGES, W_PAGES, ps, visio_pids  # noqa: F401
from visiowork import audit as audit_mod
from visiowork import com
from visiowork.lint import runner, schem_rules
from visiowork.model import Document
from visiowork.rtl.yosys import elaborate
from visiowork.wave import codec, readback, vcd
from visiowork.wave import struct as st

pytestmark = pytest.mark.visio
OUT_DIR = pathlib.Path(com.to_wsl(com.win_tmp())) / "acceptance"


def _log(msg):
    print(f"[acceptance] {msg}", flush=True)


@pytest.fixture(scope="module")
def proof(tmp_path_factory):
    work = tmp_path_factory.mktemp("acc")
    mat = pf.make_material(work)
    before = visio_pids()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    scratch = OUT_DIR / f"run-{uuid.uuid4().hex[:8]}"        # per-run scratch (plain-page / WaveDrom inputs): removed at the end
    scratch.mkdir()
    path = str(OUT_DIR / "pulse_sync_example_proof.vsdx")
    for x in (path, path + ".pid"):
        if os.path.exists(x):
            os.remove(x)
    pid = int(re.search(r"PID (\d+)", ps("-Cmd", "launch", "-Path", com.to_win(path))).group(1))
    saved_log, pngs = [], []

    def step(label):
        s = pf.saved(path)
        saved_log.append((label, s))
        _log(f"{label}: {s}")
        assert "Saved False" in s, f"{label}: document must stay unsaved ({s})"

    try:
        st = pf.build_pages(path, mat, scratch, step)
        st.saved, st.pngs = saved_log, pngs
        yield st
    finally:
        ps("-Cmd", "quit", "-Path", com.to_win(path), "-ProcId", str(pid))
        shutil.rmtree(scratch, ignore_errors=True)
        for x in (path, path + ".pid"):
            for _ in range(10):                         # Visio may hold the file for a moment after the quit
                try:
                    if os.path.exists(x):
                        os.remove(x)
                    break
                except OSError:
                    time.sleep(1)
        assert visio_pids() <= before, "acceptance run left a Visio instance behind"


def _drawn_pages(doc):
    return [p for p in doc.pages if p.index not in PLAIN_PAGES]


def _rtl():
    return elaborate([str(f) for f in gen_vcd.RTL_FILES], gen_vcd.TOP, gen_vcd.RTL_PARAMS,
                     defines=gen_vcd.RTL_DEFINES)


def test_pages_present(proof):
    assert len(proof.doc.pages) == 12
    assert [p.name for p in proof.doc.pages][3:] == gen_wavedrom.NAMES + list(gen_vcd.SCENARIOS)
    for n, rc in proof.rc.items():
        assert rc in (0, 1), (n, proof.out[n])       # 2 = a CLI error (stop-and-ask)


def test_every_page_audit_has_no_error(proof):
    """audit over ALL 12 pages (pages 2-3 are "free" pages: plain shapes, only glue / overlap / off-page rules): zero errors."""
    assert [p.index for p in proof.doc.pages if runner.is_free(p)] == list(PLAIN_PAGES)
    rep = runner.run(proof.doc, audit_mod.default_rules(None), runner.LintCtx(rtl=_rtl()))
    errs = [v for v in rep.violations if v.severity == "error"]
    assert not errs, [(v.rule, v.page, v.message) for v in errs]
    for n, out in proof.out.items():
        assert "status: PASS" in out, (n, out)
    assert not [v for v in rep.violations if v.rule == "C007"], "a port / lane label is clipped"


def test_schematic_lint_clean_and_s007_s008_pass(proof):
    rtl = _rtl()
    pg = proof.doc.pages[0]
    sub = Document(proof.doc.path, [pg])
    rep = runner.run(sub, audit_mod.default_rules("schematic"), runner.LintCtx(rtl=rtl, kind="schematic"))
    assert rep.violations == [], [(v.rule, v.severity, v.message) for v in rep.violations]
    ctx = runner.LintCtx(rtl=rtl, kind="schematic")
    assert schem_rules.s007(sub, ctx) == [] and schem_rules.s008(sub, ctx) == []
    # not vacuous: both module containers and the sync chain resolved against the elaborated RTL
    mods = [pg.shapes[c.id] for c in pg.containers.values() if pg.shapes[c.id].data.get("Inst")]
    assert {m.data["Inst"] for m in mods} == {"u_tx", "u_rx"}
    assert all(schem_rules._find(rtl, m.data["Inst"])[1] is not None for m in mods)
    chains = [s for s in pg.shapes.values() if schem_rules._stage(s) == 1]
    assert len(chains) == 1
    for s in chains:
        chain = schem_rules.sync_chain(pg, s)
        assert len(chain) == 2 and [schem_rules._stage(f) for f in chain] == [1, 2]
        assert all(f.data["Reset"] == "ASET" for f in chain)
        own = schem_rules._owner(pg, s.id)
        parent, _ = schem_rules._find(rtl, own.data["Inst"])
        key, info = schem_rules._find(rtl, s.data["Inst"], parent)
        assert info is not None and info.params["SYNC_STAGES"] == 2 and info.params["RESET_VALUE"] == 1, s.data["Inst"]
    r = _rtl()
    assert r.modules[f"{gen_vcd.TOP}.u_rx"].params["SYNC_STAGES"] == 2


def test_s007_s008_catch_a_mutation(proof):
    """The same check fails when the drawing disagrees with the RTL (guards against a vacuous PASS)."""
    import copy
    rtl = _rtl()
    doc = copy.deepcopy(Document(proof.doc.path, [proof.doc.pages[0]]))
    pg = doc.pages[0]
    mod = next(pg.shapes[c.id] for c in pg.containers.values() if pg.shapes[c.id].data.get("Inst") == "u_rx")
    mod.data["Omit"] = "bogus_port"
    head = next(s for s in pg.shapes.values() if schem_rules._stage(s) == 1)
    head.data["Reset"] = "ACLR"                       # the RTL resets the chain to 1 (ASET)
    ctx = runner.LintCtx(rtl=rtl, kind="schematic")
    assert schem_rules.s007(doc, ctx) and schem_rules.s008(doc, ctx)


def test_block_counts_per_lane(proof):
    n_lanes = 0
    for pg in _drawn_pages(proof.doc):
        for d in st.diagrams(pg):
            for s in st.live_lanes(pg, d):
                blocks = st.lane_cells(pg, s)
                assert 0 < len(blocks) <= 400, (pg.name, s.data.get("Lane"), len(blocks))
                n_lanes += 1
    assert n_lanes == len(gen_wavedrom.NAMES) * len(gen_wavedrom.SIGS) + len(gen_vcd.SCENARIOS) * len(gen_vcd.SIGNALS)


def _expected(trace, g_ticks, t_start, t_end, clock):
    """VCD -> [(ticks from t_start, value)]: level at t_start, then every change in (t_start, t_end]; clocks: rising edges only."""
    init, prev, out = "x", None, []
    for t, v in trace:
        v = str(v)
        if t <= t_start:
            init, prev = v, v
        elif v != prev:
            prev = v
            if t <= t_end:
                out.append((t - t_start, v))
    if clock:
        return [(t, "1") for t, v in out if v == "1"]
    return [(0, init)] + out


def _actual(lane, g_ticks, clock):
    out, prev = [], None
    if clock:
        pass
    elif lane.lead is not None and lane.phase > 0:
        out.append((0, lane.lead))
        prev = lane.lead
    else:
        out.append((0, lane.cells[0].value))
        prev = lane.cells[0].value
    for k, c in enumerate(lane.cells):
        t = (lane.phase + k * lane.period) * g_ticks
        if clock:
            if c.value == "p":
                out.append((t, "1"))
        elif c.value != prev:
            out.append((t, c.value))
        prev = c.value
    return out


def _squash(seq):
    out = []
    for t, v in seq:
        if out and out[-1][1] == v:
            continue
        if out and out[-1][0] == t:
            out[-1] = (t, v)
            continue
        out.append((t, v))
    return out


@pytest.mark.parametrize("name", list(gen_vcd.SCENARIOS))
def test_p_pages_readback_equals_vcd_point_by_point(proof, name):
    pg = proof.doc.pages[P_PAGES[name] - 1]
    assert pg.name == name
    wd = readback.to_wavedoc(pg)
    ts_ns = vcd.vcd_timescale_ns(str(proof.vcds[name]))
    g_ns = proof.pdocs[name].unit_ns                    # base unit the importer chose (ns)
    g_ticks = round(g_ns / ts_ns)
    assert g_ticks >= 1 and g_ticks * ts_ns == pytest.approx(g_ns)
    traces = vcd.read_vcd(str(proof.vcds[name]), gen_vcd.SIGNALS)
    t_end = gen_vcd.SCENARIOS[name][2] * 1000
    assert [l.src for l in wd.lanes] == gen_vcd.SIGNALS
    n_transitions = 0
    for lane in wd.lanes:
        clock = lane.src in gen_vcd.CLOCKS
        want = _squash(_expected(traces[lane.src], g_ticks, gen_vcd.T_START_PS, t_end, clock))
        got = _squash(_actual(lane, g_ticks, clock))
        assert got == want, (name, lane.src, got[:6], want[:6])
        assert lane.name == lane.src.split(".")[-1]
        n_transitions += len(want)
    assert n_transitions > 40         # real data, not an empty comparison


@pytest.mark.parametrize("name", gen_wavedrom.NAMES)
def test_w_pages_readback_equals_wavedrom(proof, name):
    pg = proof.doc.pages[W_PAGES[name] - 1]
    assert pg.name == name
    got = readback.to_wavedoc(pg)
    want = proof.wdocs[name]
    assert [(l.name, l.period, l.phase, l.lead, l.async_, [c.value for c in l.cells]) for l in got.lanes] == \
           [(l.name, l.period, l.phase, l.lead, l.async_, [c.value for c in l.cells]) for l in want.lanes]
    assert len(got.spans) == len(want.spans)


@pytest.mark.parametrize("name", list(W_PAGES) + list(P_PAGES))
def test_waveform_pages_have_the_reference_look(proof, name):
    """read back from Visio: title, note box, master / slave groups, lane colours and the heavier highlighted lanes."""
    pg = proof.doc.pages[{**W_PAGES, **P_PAGES}[name] - 1]
    wd = readback.to_wavedoc(pg)
    assert wd.title.startswith(name) and len(wd.note) > 40
    by = {l.name: l for l in wd.lanes}
    assert {l.group[0] for l in wd.lanes} == {"source", "destination"}
    assert by["clk_a"].group == ["source"] and by["pulse_b"].group == ["destination"]
    assert by["pulse_a"].color == "#d26e00" and by["pulse_b"].color == "#c81e1e" and by["pulse_b"].weight == 1.75
    assert by["toggle_a"].color == by["toggle_b"].color == "#1450be"
    assert by["clk_a"].color in (None, "#000000") and by["clk_a"].weight is None
    assert wd.group_colors == {"source": "#1450be", "destination": "#14823c"}


def test_rtl_runs_have_no_fake_and_no_loss(proof):
    for n, line in proof.results.items():
        m = re.match(r"RESULT trig=(\d+) pulse_b=(\d+)", line)
        assert m and m[1] == m[2], (n, line)


def test_document_never_saved_and_exports(proof):
    assert proof.saved and all("Saved False" in s for _, s in proof.saved)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for pg in proof.doc.pages:
        png = OUT_DIR / f"page{pg.index:02d}-{pg.name.replace(' ', '_')}.png"
        com.export_png(proof.path, pg.index, str(png))
        assert png.exists() and png.stat().st_size > 1000, png
        proof.pngs.append(str(png))
    _log("PNGs: " + ", ".join(proof.pngs))
    assert "Saved False" in pf.saved(proof.path)
