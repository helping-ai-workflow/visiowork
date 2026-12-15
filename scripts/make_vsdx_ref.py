#!/usr/bin/env python3
"""Build the reference fixtures tests/fixtures/vsdx_ref/<name>/ through the CURRENT COM path (needs Windows Visio via WSL).

    python3 scripts/make_vsdx_ref.py [name ...]        # default: every fixture except wave_big
    python3 scripts/make_vsdx_ref.py wave_big          # 2 diagrams x 8 lanes x 150 cells: ~1 h through COM

Per fixture: one own headless Visio (scripts/com/own.ps1, InvisibleApp, reaped by pid + creation-time proof), the abstract Ops of each
step applied with visiowork.com.apply, the document saved, a PNG per page, and the saved package dumped to a cell-level JSON
(visiowork.vsdxdump). Output: ops.json (the generator's input), ref.vsdx, dump.json, page<N>.png. See tests/fixtures/vsdx_ref/README.md.
Never run two Visio scripts at the same time."""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from visiowork import com, vsdxdump  # noqa: E402
from visiowork.ops import Ops  # noqa: E402
from visiowork.stencil import build as sbuild  # noqa: E402
from visiowork.wave import build as wbuild  # noqa: E402
from visiowork.wave.codec import parse_wavedrom  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "vsdx_ref"
OWN = ROOT / "scripts" / "com" / "own.ps1"
UNIT = 0.5
MAX_REF = 3 * 1024 * 1024      # a ref.vsdx above this is not committed (ops.json + dump.json only)
PLACEHOLDER = "@STENCIL@"
PIDLOG = os.environ.get("VISIOWORK_REF_PIDLOG", "")


def own(cmd: str, path: str, timeout=1800) -> str:
    r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", com.to_win(str(OWN)),
                        "-Cmd", cmd, "-Path", com.to_win(path)], capture_output=True, timeout=timeout)
    out = r.stdout.decode("utf-8", "replace").strip()
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace") + out)
    return out


# ------------------------------------------------------------------ fixture definitions
def wavejson(lanes: list, extra: str = "") -> str:
    return "{signal:[" + ",".join(lanes) + "]" + extra + "}"


def _wave_small():
    n = 40
    clk = "p" * n
    data = ("x" + "=..." * 4 + "z" + "=.." * 3 + "x" + "=....." + "=.." * 3 + "=" + "." * 5)[:n]
    data = data.ljust(n, ".")
    labels = [f"D{i}" for i in range(data.count("="))]
    ctl = ("0" + ".1" * 5 + "0" + "..1" * 3 + ".0.1." + "x" + "1." * 6 + "0" * 5 + "1")[:n].ljust(n, "1")
    nodes_a = "." * 3 + "a" + "." * (n - 4)
    nodes_c = "." * 9 + "b" + "." * (n - 10)
    src = wavejson([
        "{name:'clk',wave:'%s'}" % clk,
        "{name:'data',wave:'%s',data:%s,node:'%s'}" % (data, json.dumps(labels), nodes_a),
        "{name:'ctl',wave:'%s',phase:3,lead:'0',node:'%s'}" % (ctl, nodes_c)],
        ",edge:['a~>b setup'],visiowork:{title:'wave_small',note:'3 lanes x 40 cycles: clock, data labels, phase 3 / lead 0',"
        "spans:[{lanes:['data','ctl'],start:4,end:12,label:'window',color:'#fc0'}]}")
    return [("page_size", 1, 24.0, 4.5), ("wave", 1, src, (1.0, 3.6))]


def _wave_p2ph1():
    """The A5 repro (tests/visio/test_bulk.py on feat/v0.1.1-bulk, seed 1): 4 lanes x 110 cells, lane s3 period 2 / phase 1."""
    import random
    from visiowork.wave.model import Cell, Lane, WaveDoc
    r = random.Random(1)
    lanes = []
    for i in range(4):
        n = 110 if i != 1 else 5
        if i == 2:
            n = 8
        cells = []
        for k in range(n):
            v = r.choice("01xz=p|n") if i else "p"
            cells.append(Cell(v, label=f"d{k}" if v == "=" else None, node="a" if (i, k) == (0, 3) else ("b" if (i, k) == (3, 4) else None)))
        lanes.append(Lane(f"s{i}", cells=cells, period=1 if i != 3 else 2, phase=0 if i != 3 else 1))
    return [("page_size", 1, 70.0, 4.0), ("wavedoc", 1, WaveDoc(lanes=lanes), (1.0, 3.2))]


def _wave_two():
    a = wavejson(["{name:'clk',wave:'p.......'}", "{name:'rst_n',wave:'0.1.....'}", "{name:'d',wave:'x=.=.=.x',data:['A','B','C']}"],
                 ",visiowork:{title:'first diagram'}")
    b = wavejson(["{name:'clk',wave:'p.......'}", "{name:'q',wave:'0.1.0.1.',phase:1,lead:'1'}"],
                 ",visiowork:{title:'second diagram',note:'stacked below the first'}")
    return [("page_size", 1, 8.0, 7.0), ("wave", 1, a, (1.0, 6.0)), ("wave", 1, b, (1.0, 3.0))]


def _schem_sync2():
    return [("schem", 1, "skills/drawing-logic-schematic/example-sync2.yaml", None, "", (0, 0)),
            ("add_page", "two_scopes", 24.0, 8.5),
            ("schem", 2, "skills/drawing-logic-schematic/example-sync2.yaml", None, "a", (0, 0)),
            ("schem", 2, "skills/drawing-logic-schematic/example-sync2.yaml", None, "b", (11, 0))]


def _block_small():
    return [("block", 1, "skills/drawing-block-diagram/example-small.yaml", "", (0, 0))]


def _block_large():
    # page 2 = the small diagram, named after the block the large page links to; page 1 = the large diagram (its `link: alarm_hub`)
    return [("add_page", "alarm_hub", 11.0, 8.5),
            ("block", 2, "skills/drawing-block-diagram/example-small.yaml", "", (0, 0)),
            ("block", 1, "skills/drawing-block-diagram/example-large.yaml", "", (0, 0))]


def _wave_big():
    import random
    from visiowork.wave.model import Cell, Lane, WaveDoc
    docs = []
    for di in range(2):
        r = random.Random(di + 1)
        lanes = []
        for i in range(8):
            cells = []
            for k in range(150):
                v = "p" if i == 0 else r.choice("01xz=")
                cells.append(Cell(v, label=f"d{k}" if v == "=" else None))
            lanes.append(Lane(f"s{i}", cells=cells))
        docs.append(WaveDoc(lanes=lanes))
    h = 8 * 0.4 + 1.5
    steps = [("page_size", 1, 4 + 150 * UNIT, 1.5 + 2 * h)]
    for di, d in enumerate(docs):
        steps.append(("wavedoc", 1, d, (1.5, 1.0 + 2 * h - di * h)))
    return steps


FIXTURES = {"wave_small": _wave_small, "wave_p2ph1": _wave_p2ph1, "wave_two": _wave_two, "schem_sync2": _schem_sync2,
            "block_small": _block_small, "block_large": _block_large, "wave_big": _wave_big}
DEFAULT = [k for k in FIXTURES if k != "wave_big"]


# ------------------------------------------------------------------ step interpreter (what the CLI commands do)
def run_step(step, path: str, vssx: str, log: list) -> None:
    kind = step[0]

    def apply(ops: Ops, page: int):
        com.apply(path, ops, page)
        log.append({"page": page, "ops": json.loads(ops.to_json())})

    if kind == "page_size":
        o = Ops()
        o.add("set_page_size", page=step[1], width=step[2], height=step[3])
        apply(o, step[1])
    elif kind == "add_page":
        o = Ops()
        o.add("add_page", name=step[1], width=step[2], height=step[3])
        apply(o, 1)
    elif kind in ("wave", "wavedoc"):
        doc = parse_wavedrom(step[2]) if kind == "wave" else step[2]
        apply(wbuild.wave_ops(doc, step[1], step[3], UNIT, stencil=vssx), step[1])
    elif kind == "schem":
        from visiowork.schem import build, spec
        sp = spec.load_spec(str(ROOT / step[2]))
        if step[5] != (0, 0):
            sp = spec.translate(sp, *step[5])
        apply(build.schem_ops(sp, step[1], vssx, step[4]), step[1])
    elif kind == "block":
        from visiowork.block import build, spec
        sp = spec.load(str(ROOT / step[2]))
        doc = com.read(path, step[1])
        build.check_page_empty(doc, step[1], step[3])
        pages = set(com.page_names(path))
        layers = set(next(p for p in doc.pages if p.index == step[1]).layers)
        apply(build.block_ops(sp, step[1], vssx, step[3], step[4], pages, layers), step[1])
    else:
        raise ValueError(kind)


def scrub(obj, vssx: str):
    """Replace the local stencil path in every string (the Windows Temp copy of the stencil carries a user name)."""
    if isinstance(obj, str):
        return obj.replace(vssx, PLACEHOLDER)
    if isinstance(obj, list):
        return [scrub(x, vssx) for x in obj]
    if isinstance(obj, dict):
        return {k: scrub(v, vssx) for k, v in obj.items()}
    return obj


def analyse_slots(dump: dict) -> dict:
    """Per lane: the slots (User.Sl<i>) the COM path left vs what the cells say (User.Sig of the cell with Idx i)."""
    res = {}
    for pg in dump["pages"]:
        by = {s["id"]: s for s in pg["shapes"]}

        def user(s, n):
            for r in s["sections"].get("User", []):
                if r.get("N") == n:
                    return r["cells"]["Value"][0]
            return None
        for s in pg["shapes"]:
            if user(s, "Join") is None:
                continue
            ids = [i for m in s["members"] if m["kind"] == 2 for i in m["ids"]]
            want = {}
            for i in ids:
                c = by.get(i)
                if c is not None and user(c, "Mat") is not None:
                    idx = int(float(user(c, "Idx") or 0))
                    if idx >= 1:
                        want[idx] = (user(c, "Sig") or "").strip('"')
            have = {k: (user(s, f"Sl{k}") or "").strip('"') for k in want}
            stale = {k: {"slot": have[k], "cells_say": want[k]} for k in want if have[k] != want[k]}
            if not want:
                continue      # nested spawner copies of the lane master carry no cells
            res[f"page{pg['index']}:lane{s['id']}"] = {"cells": len(want), "stale": len(stale), "examples": dict(list(stale.items())[:8])}
    return res


class _Offline:
    """Stands in for com.apply: records the ops only (no Visio); used by --ops-only."""
    @staticmethod
    def apply(path, ops, page=1):
        return {}


def build_ops_only(name: str) -> None:
    """ops.json without Visio (wave_big: its reference is built in the local verification phase)."""
    vssx = sbuild.local_vssx()
    log: list = []
    global com
    real = com
    com = type("C", (), {"apply": staticmethod(_Offline.apply), "read": real.read, "page_names": real.page_names})
    try:
        for st in FIXTURES[name]():
            run_step(st, "", vssx, log)
    finally:
        com = real
    dest = OUT / name
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "ops.json").write_text(json.dumps({"stencil": PLACEHOLDER, "steps": scrub(log, vssx)}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{name}] ops.json written without Visio ({len(log)} steps)")


def build_fixture(name: str) -> None:
    steps = FIXTURES[name]()
    vssx = sbuild.local_vssx()
    d = com._tmpdir()
    path = os.path.join(d, f"ref-{name}-{uuid.uuid4().hex[:6]}.vsdx")
    dest = OUT / name
    dest.mkdir(parents=True, exist_ok=True)
    log: list = []
    t0 = time.time()
    print(f"[{name}] launching own Visio", flush=True)
    launched = own("launch", path)
    print(f"[{name}] {launched}", flush=True)
    if PIDLOG:
        with open(PIDLOG, "a") as f:
            f.write(f"{name}: {launched}\n")
    try:
        for st in steps:
            t1 = time.time()
            run_step(st, path, vssx, log)
            print(f"[{name}] {st[0]} done in {time.time() - t1:.1f}s", flush=True)
        own("save", path)
        npages = len(com.page_names(path))
        for p in range(1, npages + 1):
            com.export_png(path, p, str(dest / f"page{p}.png"))
        own("save", path)
    finally:
        print(f"[{name}] {own('quit', path)}", flush=True)
    elapsed = time.time() - t0
    size = os.path.getsize(path)
    dump = vsdxdump.dump_vsdx(path)
    (dest / "dump.json").write_text(vsdxdump.dumps(dump), encoding="utf-8")
    (dest / "ops.json").write_text(json.dumps({"stencil": PLACEHOLDER, "steps": scrub(log, vssx)}, ensure_ascii=False, indent=1), encoding="utf-8")
    if size <= MAX_REF:
        shutil.copyfile(path, dest / "ref.vsdx")
        from visiowork.stencil.build import scrub_author
        scrub_author(str(dest / "ref.vsdx"))
    else:
        print(f"[{name}] ref.vsdx is {size} B (> {MAX_REF}): not stored; ops.json + dump.json only")
    os.remove(path)
    slots = analyse_slots(dump)
    (dest / "slots.json").write_text(json.dumps(slots, indent=1), encoding="utf-8")
    print(f"[{name}] done in {elapsed:.0f}s; ref.vsdx {size} B; stale lanes: {[k for k, v in slots.items() if v['stale']]}", flush=True)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--ops-only", action="store_true", help="write ops.json only, no Visio (wave_big)")
    a = ap.parse_args(argv)
    for n in a.names or DEFAULT:
        (build_ops_only if a.ops_only else build_fixture)(n)


if __name__ == "__main__":
    main()
