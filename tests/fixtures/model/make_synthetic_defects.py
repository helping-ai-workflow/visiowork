"""Regenerates synthetic_defects.json: a tiny schematic with deliberate dot defects, drawn and read back by visiowork itself.

    python -m tests.fixtures.model.make_synthetic_defects

Own headless instance (Visio.InvisibleApp via tests/visio/fixture.ps1), never visible, nothing saved, reaped at the end.
Content: 2 hidden dots that splice two lines each, 1 orphan hidden dot (no line), 1 visible dot joining 3 lines (a legit branch).
"""
from __future__ import annotations

import os
import pathlib
import re
import uuid

from visiowork import com
from visiowork.ops import Ops
from visiowork.stencil import build as sbuild
from tests.fixtures.acceptance import proof as pf

OUT = pathlib.Path(__file__).resolve().parent / "synthetic_defects.json"
HIDE = {"FillPattern": "0", "LinePattern": "0"}


def build(path: str) -> None:
    pf.ps("-Cmd", "blankpage", "-Path", com.to_win(path), "-ShapeId", "1", "-Row", "12,6,defects")
    o = Ops()
    st = sbuild.local_vssx()
    g = {n: o.add("drop", master=f"{st}!AND2", page=1, x=x, y=y) for n, x, y in
         (("a1", 1.5, 4.5), ("a2", 5.0, 4.5), ("b1", 1.5, 2.5), ("b2", 5.0, 2.5),
          ("c1", 7.5, 4.5), ("c2", 10.5, 5.2), ("c3", 10.5, 3.8))}
    hid1 = o.add("drop", master=f"{st}!junction", page=1, x=3.25, y=4.5, cells=HIDE)       # splice: 2 lines through a hidden dot
    hid2 = o.add("drop", master=f"{st}!junction", page=1, x=3.25, y=2.5, cells=HIDE)
    o.add("drop", master=f"{st}!junction", page=1, x=3.25, y=1.0, cells=HIDE)               # orphan: hidden, no line
    vis = o.add("drop", master=f"{st}!junction", page=1, x=9.0, y=4.5)                       # visible 3-line branch
    for a, b in ((g["a1"], hid1), (hid1, g["a2"]), (g["b1"], hid2), (hid2, g["b2"])):
        o.add("connect", from_shape=a, from_cp="out" if a in (g["a1"], g["b1"]) else "c", to_shape=b,
              to_cp="c" if b in (hid1, hid2) else "in1")
    o.add("connect", from_shape=g["c1"], from_cp="out", to_shape=vis, to_cp="c")
    o.add("connect", from_shape=vis, from_cp="c", to_shape=g["c2"], to_cp="in1")
    o.add("connect", from_shape=vis, from_cp="c", to_shape=g["c3"], to_cp="in1")
    com.apply(path, o, 1)


def main() -> int:
    before = pf.visio_pids()
    print(f"VISIO before: {len(before)}", flush=True)
    d = pathlib.Path(com.to_wsl(com.win_tmp())) / "acceptance"
    d.mkdir(parents=True, exist_ok=True)
    path = str(d / f"synthetic-{uuid.uuid4().hex[:6]}.vsdx")
    pid = int(re.search(r"PID (\d+)", pf.ps("-Cmd", "launch", "-Path", com.to_win(path))).group(1))
    try:
        build(path)
        doc = com.read(path)
        doc.path = "synthetic_defects.vsdx"
        OUT.write_text(doc.to_json(), encoding="utf-8")
        print("wrote", OUT)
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
