"""Live-edit check on an opened document (generated or reference): the formulas must be alive.
Edits through visiowork's own ops (the lane / cell menu actions): InsNext, InsPrev, set a cell value, delete the last cell,
add a lane below, delete a lane (+ sweep). Expected result computed in Python from the readback before the edits.
usage: python3 -m spikes.vsdx_direct.live_check <name> [--settle]"""
from __future__ import annotations

import json
import sys
import time

from spikes.vsdx_direct.harness import TMP, Own, com, visio_procs
from spikes.vsdx_direct.open_read import retry
from visiowork.ops import Ops
from visiowork.wave import build, readback
from visiowork.wave import struct as st


def lanes(pg):
    d = st.diagrams(pg)[0]
    return d, st.live_lanes(pg, d)


def model(pg):
    wd = readback.to_wavedoc(pg)
    return [(ln.name, [(c.value, c.label or "", c.node or "") for c in ln.cells]) for ln in wd.lanes]


def run(name):
    path = str(TMP / f"{name}.vsdx")
    res = {}
    with Own(path) as v:
        pg = com.read(path, 1).pages[0]
        d, ls = lanes(pg)
        before = model(pg)
        exp = [list(x) for x in before]
        lane = ls[2]                 # row 3
        k = 2
        steps = []
        t = time.time()
        # 1 InsNext at column 5 (copies cell 4)
        com.apply(path, build.insert_cycle(pg, 5, [str(lane.id)], d.id), 1)
        exp[k][1].insert(5, exp[k][1][4]); steps.append("InsNext@5")
        pg = com.read(path, 1).pages[0]
        # 2 InsPrev at column 0 (copies cell 0)
        com.apply(path, build.insert_cycle(pg, 0, [str(lane.id)], d.id), 1)
        exp[k][1].insert(0, exp[k][1][0]); steps.append("InsPrev@0")
        pg = com.read(path, 1).pages[0]
        # 3 set the value of cell 3 to '1' (Shape Data edit, as a user would)
        cells = st.lane_cells(pg, pg.shapes[lane.id])
        o = Ops(); o.add("set_data", shape=cells[3].id, data={"Value": "1", "Label": ""})
        com.apply(path, o, 1)
        exp[k][1][3] = ("1", "", exp[k][1][3][2]); steps.append("set cell3=1")
        # 4 delete the last cell
        pg = com.read(path, 1).pages[0]
        cells = st.lane_cells(pg, pg.shapes[lane.id])
        o = Ops(); o.add("delete", shape=cells[-1].id)
        com.apply(path, o, 1)
        exp[k][1].pop(); steps.append("delete last")
        # 5 add a lane below row 2, 6 cycles of 'x'
        pg = com.read(path, 1).pages[0]
        com.apply(path, build.add_lane(pg, st.lane_name(pg, ls[1]), "nw", cycles=6, value="x", diagram_id=d.id), 1)
        exp.insert(2, ["nw", [("x", "", "")] * 6]); steps.append("add lane nw below row 2")
        # 6 delete lane row 1 (+ sweep)
        pg = com.read(path, 1).pages[0]
        com.apply(path, build.delete_lane(pg, st.lane_name(pg, lanes(pg)[1][0]), d.id), 1)
        exp.pop(0); steps.append("delete lane row 1")
        res["edit_time"] = time.time() - t
        pg = com.read(path, 1).pages[0]
        got = model(pg)
        exp = [(n, [tuple(c) for c in cs]) for n, cs in exp]
        res["steps"] = steps
        res["ok"] = got == exp
        if not res["ok"]:
            res["got"] = got
            res["exp"] = exp
        # structural sanity: every lane's cells abut, members in one list, D registry count
        d, ls2 = lanes(pg)
        res["lanes_after"] = [(st.lane_name(pg, l), len(st.lane_cells(pg, l))) for l in ls2]
        gaps = 0
        for l in ls2:
            cs = st.lane_cells(pg, l)
            for a, b in zip(cs, cs[1:]):
                if abs(a.bbox()[2] - b.bbox()[0]) > 1e-3:
                    gaps += 1
        res["gaps"] = gaps
        com.export_png(path, 1, str(TMP / f"{name}-live.png"))
    return res


if __name__ == "__main__":
    print("procs before:", visio_procs())
    r = retry(run, sys.argv[1])
    print("LIVE", json.dumps(r, default=str)[:3000])
    print("procs after:", visio_procs())
