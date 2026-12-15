"""Step 1: reference document through the CURRENT COM path (own headless Visio).
usage: python3 -m spikes.vsdx_direct.ref_build <name> <diagrams> <lanes> <cells> [schem]"""
from __future__ import annotations

import json
import random
import sys
import time

from spikes.vsdx_direct.harness import TMP, Own, com, visio_procs
from visiowork.ops import Ops
from visiowork.schem import build as sbuild
from visiowork.schem import spec as sspec
from visiowork.stencil import build as stb
from visiowork.wave import build
from visiowork.wave.model import Cell, Lane, WaveDoc

UNIT = 0.5


def mkdoc(nl: int, nc: int, seed: int = 1) -> WaveDoc:
    r = random.Random(seed)
    lanes = []
    for i in range(nl):
        cells = []
        for k in range(nc):
            v = "p" if i == 0 else r.choice("01xz=")
            cells.append(Cell(v, label=f"d{k}" if v == "=" else None))
        lanes.append(Lane(f"s{i}", cells=cells))
    return WaveDoc(lanes=lanes)


def main():
    name, nd, nl, nc = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    with_schem = len(sys.argv) > 5
    vssx = stb.local_vssx()
    path = str(TMP / f"{name}.vsdx")
    print("procs before:", visio_procs())
    times = {}
    with Own(path) as v:
        print("own pid", v.pid)
        t = time.time()
        ps_ = Ops()
        ps_.add("set_page_size", page=1, width=4 + nc * UNIT, height=1.5 + nd * (nl * 0.4 + 1.5))
        com.apply(path, ps_, 1)
        for di in range(nd):
            doc = mkdoc(nl, nc, seed=di + 1)
            oy = 1.0 + nd * (nl * 0.4 + 1.5) - di * (nl * 0.4 + 1.5)
            t1 = time.time()
            com.apply(path, build.wave_ops(doc, 1, (1.5, oy), UNIT, stencil=vssx), 1)
            times[f"wave_d{di + 1}"] = time.time() - t1
            print(f"diagram {di + 1} built in {times[f'wave_d{di + 1}']:.1f}s", flush=True)
        times["wave"] = time.time() - t
        if with_schem:
            t = time.time()
            o = Ops()
            o.add("add_page", name="schem", width=11, height=8.5)
            com.apply(path, o, 1)
            sp = sspec.load_spec("skills/drawing-logic-schematic/example-sync2.yaml")
            com.apply(path, sbuild.schem_ops(sp, 2, vssx), 2)
            times["schem"] = time.time() - t
        v.save()
    print("procs after:", visio_procs())
    print("TIMES", json.dumps(times))
    print("saved", path)


if __name__ == "__main__":
    main()
