"""Scaled check: generate nd x nl x nc offline, open in an own headless Visio, heal, probe, read back every diagram and compare with
the source WaveDocs, export PNG, SaveAs (Visio-native copy). usage: python3 -m spikes.vsdx_direct.big_check <name> nd nl nc"""
import json
import sys
import time

from spikes.vsdx_direct.harness import TMP, Own, com, ps, visio_procs
from spikes.vsdx_direct.open_read import retry
from spikes.vsdx_direct.ref_build import mkdoc
from spikes.vsdx_direct.run_gen import generate
from spikes.vsdx_direct import gen
from visiowork.wave import readback
from visiowork.wave.codec import emit_wavedrom
from visiowork.wave import struct as st


def check(name, nd, nl, nc):
    path = str(TMP / f"{name}.vsdx")
    tm = {}
    with Own(path) as v:
        tm["open_ms_visio"] = v.open_ms
        t = time.time(); tm["heal_out"] = v.heal(); tm["heal"] = time.time() - t
        tm["probe"] = ps("-Cmd", "probe", "-Path", com.to_win(path))
        t = time.time(); pg = com.read(path, 1).pages[0]; tm["read"] = time.time() - t
        ok = []
        for di, d in enumerate(st.diagrams(pg)):
            src = mkdoc(nl, nc, seed=di + 1)
            got = readback.to_wavedoc(pg, d.id)
            ok.append(emit_wavedrom(got) == emit_wavedrom(src))
        tm["readback_equal_per_diagram"] = ok
        t = time.time(); com.export_png(path, 1, str(TMP / f"{name}-p1.png")); tm["export"] = time.time() - t
        t = time.time(); ps("-Cmd", "saveas", "-Path", com.to_win(path), "-Out", com.to_win(str(TMP / f"{name}-visio.vsdx"))); tm["saveas"] = time.time() - t
        v.path = str(TMP / f"{name}-visio.vsdx")   # the doc is open under its new name now (quit binds it there)
        import os
        os.replace(path + ".own", v.path + ".own")
    return tm


if __name__ == "__main__":
    name, nd, nl, nc = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    gen.PATCH = "pubpos"
    g = generate(str(TMP / "template.vsdx"), str(TMP / f"{name}.vsdx"), nd, nl, nc, False)
    print("GEN", json.dumps(g), flush=True)
    print("procs before:", visio_procs())
    print("CHECK", json.dumps(retry(check, name, nd, nl, nc), default=str))
    print("procs after:", visio_procs())
