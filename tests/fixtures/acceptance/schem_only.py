"""Builds ONLY page 1 (the schematic) of the proof in our own headless Visio, lints it, exports the PNG, reaps the instance.

    python -m tests.fixtures.acceptance.schem_only [--png <wsl path>]

Dev tool for iterating on schem.yaml (the full build is deliver.py / test_acceptance.py).  Nothing is saved; the Temp doc is removed.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import re
import uuid

from visiowork import audit as audit_mod
from visiowork import com
from visiowork.lint import runner, schem_rules
from visiowork.model import Document
from visiowork.rtl.yosys import elaborate

from . import gen_vcd
from . import proof as pf


def report_drops(pg):
    """Every connector into a set / async clr / sync rst pin: does its LAST segment drop vertically onto the pin (and is a branch one straight 2-vertex line)?"""
    ok, bad = 0, []
    for cid, e in sorted(schem_rules._ends(pg).items()):
        en, sh = e.get("end"), pg.shapes.get(cid)
        tgt = pg.shapes.get(en.to_id) if en else None
        if tgt is None or sh is None or not sh.verts or not schem_rules._vertical_entry(tgt, en.to_cp):
            continue
        straight = abs(sh.verts[-2][0] - en.x) < 0.01
        if straight:
            ok += 1
        else:
            bad.append((sh.data.get("Net"), tgt.data.get("Inst"), len(sh.verts)))
    return ok, bad


def orthogonal_report(pg) -> list:
    """Connectors that are not glued on both ends or have a diagonal segment: [(net, why)]."""
    ends = schem_rules._ends(pg)
    bad = []
    for cid, sh in sorted(pg.shapes.items()):
        if not sh.one_d:
            continue
        e = ends.get(cid, {})
        if "begin" not in e or "end" not in e:
            bad.append((sh.data.get("Net"), "unglued"))
        elif sh.verts and any(abs(a[0] - b[0]) > 0.02 and abs(a[1] - b[1]) > 0.02 for a, b in zip(sh.verts, sh.verts[1:])):
            bad.append((sh.data.get("Net"), "diagonal"))
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--png", default=None)
    ap.add_argument("--moved-png", default=None, help="also move 2 flip-flops (COM) and export this PNG")
    a = ap.parse_args(argv)
    out_dir = pathlib.Path(com.to_wsl(com.win_tmp())) / "acceptance"
    out_dir.mkdir(parents=True, exist_ok=True)
    png = a.png or str(out_dir / "schem_only.png")
    path = str(out_dir / f"schem_only-{uuid.uuid4().hex[:6]}.vsdx")
    before = pf.visio_pids()
    print(f"VISIO before: {len(before)}", flush=True)
    pid = int(re.search(r"PID (\d+)", pf.ps("-Cmd", "launch", "-Path", com.to_win(path))).group(1))
    try:
        pf.ps("-Cmd", "blankpage", "-Path", com.to_win(path), "-ShapeId", "1", "-Row", f"{pf.SCHEM_W},{pf.SCHEM_H},電路圖")
        rc, out = pf.run_cli(["schem", "build", "--via", "com", "--doc", path, "--spec", str(pf.ACC / "schem.yaml"), "--page", "1", *pf.RTL_ARGS])
        print("schem build rc", rc, out[-1500:], flush=True)
        doc = com.read(path)
        pg = doc.pages[0]
        sub = Document(doc.path, [pg])
        rtl = elaborate([str(f) for f in gen_vcd.RTL_FILES], gen_vcd.TOP, gen_vcd.RTL_PARAMS, defines=gen_vcd.RTL_DEFINES)
        ctx = runner.LintCtx(rtl=rtl, kind="schematic")
        rep = runner.run(sub, audit_mod.default_rules("schematic"), ctx)
        print("lint:", [(v.rule, v.severity, v.message) for v in rep.violations])
        print("S007/S008:", schem_rules.s007(sub, ctx) == [] and schem_rules.s008(sub, ctx) == [])
        for cid, sh in sorted(pg.shapes.items()):
            if sh.one_d and sh.data.get("Net") in os.environ.get("SCHEM_DEBUG_NETS", "").split("|"):
                print("DEBUG", cid, sh.data.get("Net"), "verts", sh.verts,
                      [(c.end, c.to_id, c.to_cp, c.x, c.y) for c in pg.connects if c.connector_id == cid])
        straight = report_drops(pg)
        print(f"vertical-entry drops: {straight[0]} straight vertical, {len(straight[1])} not: {straight[1]}")
        conns = [c for c, sh in pg.shapes.items() if sh.one_d]
        juncs = [sh for sh in pg.shapes.values() if sh.master == "junction"]
        print(f"connectors: {len(conns)} (dynamic {sum(bool(pg.shapes[c].dynamic) for c in conns)}), junctions: {len(juncs)}, "
              f"rails: {sum(1 for s_ in pg.shapes.values() if s_.master == 'rail')}")
        bad = orthogonal_report(pg)
        print("diagonal / unglued connectors as built:", bad)
        print(com.export_png(path, 1, png))
        print("PNG", png)
        if a.moved_png:
            by_inst = {sh.data.get("Inst"): sid for sid, sh in pg.shapes.items() if sh.data.get("Inst")}
            for inst, cell, val in (("ff_toggle_a", "PinX", "4.8 in"), ("sync_s2", "PinY", "4.6 in")):     # one move in X, one in Y
                sid = by_inst[inst]
                pf.ps("-Cmd", "setcell", "-Path", com.to_win(path), "-ShapeId", str(sid), "-Cell", cell, "-Row", val)
            pg2 = com.read(path).pages[0]
            print("after moving ff_toggle_a (X) and sync_s2 (Y): diagonal / unglued connectors:", orthogonal_report(pg2))
            print(com.export_png(path, 1, a.moved_png))
            print("PNG moved", a.moved_png)
    finally:
        pf.ps("-Cmd", "quit", "-Path", com.to_win(path), "-ProcId", str(pid))
        for x in (path, path + ".pid"):
            if os.path.exists(x):
                os.remove(x)
    after = pf.visio_pids()
    print(f"VISIO after: {len(after)}", flush=True)
    return 0 if after <= before else 1


if __name__ == "__main__":
    raise SystemExit(main())
