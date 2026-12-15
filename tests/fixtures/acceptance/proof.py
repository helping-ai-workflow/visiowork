"""Builds the whole pulse synchronizer example proof (8 pages) into a document that is OPEN in an instance we own.

Shared by tests/visio/test_acceptance.py (document stays unsaved, held open, reaped at the end) and deliver.py (the same build,
then one SaveAs to the delivered file).  The product is driven the way an agent drives it: CLI `schem build` (page 1, RTL
cross-check) and `wave import --wavedrom` (W1-W7 from the ideal model, P1-P2 from the VCD of the RTL run, both decorated with the
reference look); pages 2-3 are plain shapes (test helper `fixture.ps1 -Cmd plain`, there is no CLI for them).
"""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import subprocess
import types

from visiowork import __main__ as cli
from visiowork import com
from visiowork.wave import build as wbuild
from visiowork.wave import codec, vcd
from visiowork.wave.model import Span

from . import gen_vcd, gen_wavedrom, plain_pages, style

ACC = pathlib.Path(__file__).resolve().parent
FIX = ACC.parents[1] / "visio" / "fixture.ps1"
SCHEM_PAGE, PLAIN_PAGES = 1, (2, 3)
W_PAGES = {n: 4 + i for i, n in enumerate(gen_wavedrom.NAMES)}
P_PAGES = {n: 4 + len(gen_wavedrom.NAMES) + i for i, n in enumerate(gen_vcd.SCENARIOS)}
SCHEM_W, SCHEM_H = 20.6, 7.9
RTL_ARGS = ["--rtl-files", *map(str, gen_vcd.RTL_FILES), "--top", gen_vcd.TOP,
            *[x for k, v in gen_vcd.RTL_PARAMS.items() for x in ("--param", f"{k}={v}")],
            *[x for k in gen_vcd.RTL_DEFINES for x in ("--define", k)]]
NOTE_ROOM = 1.6          # below the last lane: the note box (up to 3 lines) and a margin


def ps(*args) -> str:
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", com.to_win(str(FIX)), *args],
                           capture_output=True)
    finally:
        com.scrub_recovery()
    out = r.stdout.decode("utf-8", "replace")
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace") + out
    return out.strip()


def visio_pids() -> set:
    return {int(x) for x in ps("-Cmd", "pids").split(",") if x}


def run_cli(argv) -> tuple:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.main(argv)
    return rc, buf.getvalue()


def saved(path) -> str:
    return ps("-Cmd", "info", "-Path", com.to_win(path))


def units(doc) -> int:
    return max(l.phase + len(l.cells) * l.period for l in doc.lanes)


def unit_in(doc) -> float:
    return round(12.0 / units(doc), 4)


def origin_y(doc) -> float:
    return round(wbuild.LANE_PITCH * len(doc.lanes) + NOTE_ROOM, 2)


def page_size(doc) -> tuple:
    return round(1.0 + wbuild.NAME_COL + units(doc) * unit_in(doc) + 2.0, 2), round(origin_y(doc) + 0.9, 2)


def p_doc(name, vcd_path):
    """Quantized VCD of scenario `name` in the reference look (colours, groups, title, note)."""
    tr = vcd.read_vcd(str(vcd_path), gen_vcd.SIGNALS)
    t_end = gen_vcd.SCENARIOS[name][2] * 1000
    doc = vcd.quantize(tr, t_end, gen_vcd.CLOCKS, timescale_ns=vcd.vcd_timescale_ns(str(vcd_path)), t_start=gen_vcd.T_START_PS)
    g_ticks = round(doc.unit_ns / vcd.vcd_timescale_ns(str(vcd_path)))
    end, rem = divmod(gen_vcd.RST_END_PS - gen_vcd.T_START_PS, g_ticks)
    assert rem == 0 and end > 0, (name, g_ticks)
    doc.spans.append(Span([l.name for l in doc.lanes if l.name in style.SOURCE], 0, end, "source reset", "red"))
    doc.spans.append(Span([l.name for l in doc.lanes if l.name not in style.SOURCE], 0, end, "destination reset", "red"))
    hb, trig = gen_vcd.SCENARIOS[name][:2]
    style.decorate(doc, style.P_TITLES[name], style.p_note(hb, len(trig), name))
    return doc


def make_material(work: pathlib.Path) -> types.SimpleNamespace:
    """Verilator build + runs (VCDs) and the WaveDrom text of W1-W7."""
    assert gen_vcd.available(), "verilator is required for the P1-P2 material"
    exe = gen_vcd.build(work)
    vcds = {n: gen_vcd.run(exe, n, work) for n in gen_vcd.SCENARIOS}
    return types.SimpleNamespace(vcds={n: v[0] for n, v in vcds.items()}, results={n: v[1] for n, v in vcds.items()},
                                 wd_text={n: gen_wavedrom.wavedrom(n) for n in gen_wavedrom.NAMES})


def build_pages(path: str, mat, scratch: pathlib.Path, step, read: bool = True) -> types.SimpleNamespace:
    """`path` is open in our own instance (one blank page). Draws pages 1-8, calling step(label) after each stage."""
    st = types.SimpleNamespace(path=path, rc={}, out={}, vcds=mat.vcds, results=mat.results)
    ps("-Cmd", "blankpage", "-Path", com.to_win(path), "-ShapeId", "1", "-Row", f"{SCHEM_W},{SCHEM_H},電路圖")
    step("blank page 1")
    st.rc["schem"], st.out["schem"] = run_cli(["schem", "build", "--via", "com", "--doc", path, "--spec", str(ACC / "schem.yaml"), "--page", "1", *RTL_ARGS])
    step("schem build")
    from visiowork.ops import Ops
    o = Ops()
    o.add("add_page", name="線上狀態圖", width=plain_pages.PAGE_W, height=plain_pages.PAGE_H)
    o.add("add_page", name="reset 窮舉表", width=plain_pages.PAGE_W, height=plain_pages.PAGE_H)
    wdocs, pdocs, pwd = {}, {}, {}
    for n in gen_wavedrom.NAMES:
        wdocs[n] = codec.parse_wavedrom(mat.wd_text[n])
        w, h = page_size(wdocs[n])
        o.add("add_page", name=n, width=w, height=h)
    for n in gen_vcd.SCENARIOS:
        pdocs[n] = p_doc(n, mat.vcds[n])
        pwd[n] = codec.emit_wavedrom(pdocs[n])
        w, h = page_size(pdocs[n])
        o.add("add_page", name=n, width=w, height=h)
    com.apply(path, o, 1)
    step("add pages")
    for pg, items in ((2, plain_pages.state_page()), (3, plain_pages.table_page())):
        f = scratch / f"plain-{pg}.json"
        f.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        ps("-Cmd", "plain", "-Path", com.to_win(path), "-ShapeId", str(pg), "-Row", com.to_win(str(f)))
        f.unlink()
    step("plain pages 2-3")
    for n in gen_wavedrom.NAMES:
        f = scratch / f"{n}.wavedrom.json"
        f.write_text(mat.wd_text[n], encoding="utf-8")
        st.rc[n], st.out[n] = run_cli(["wave", "import", "--via", "com", "--doc", path, "--wavedrom", str(f), "--page", str(W_PAGES[n]),
                                       "--unit-in", str(unit_in(wdocs[n])), "--origin", f"1.0,{origin_y(wdocs[n])}"])
        step(f"wave import {n}")
    for n in gen_vcd.SCENARIOS:
        f = scratch / f"{n}.wavedrom.json"
        f.write_text(pwd[n], encoding="utf-8")
        st.rc[n], st.out[n] = run_cli(["wave", "import", "--via", "com", "--doc", path, "--wavedrom", str(f), "--page", str(P_PAGES[n]),
                                       "--unit-in", str(unit_in(pdocs[n])), "--origin", f"1.0,{origin_y(pdocs[n])}"])
        step(f"wave import {n}")
    if read:                    # a whole-document read costs ~25 min for these 8 pages; deliver.py checks the reopened copy instead
        st.doc = com.read(path)
        step("read")
    st.wdocs, st.pdocs = wdocs, pdocs
    return st
