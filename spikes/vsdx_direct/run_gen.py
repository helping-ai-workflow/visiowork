"""Generate a document offline from the template, then (optionally) open it in an own headless Visio, read it back and save the
model JSON. usage: python3 -m spikes.vsdx_direct.run_gen <template.vsdx> <out-name> <diagrams> <lanes> <cells> [schem] [--no-open]"""
from __future__ import annotations

import json
import sys
import time

from spikes.vsdx_direct import gen
from spikes.vsdx_direct.harness import TMP, Own, com, visio_procs
from spikes.vsdx_direct.ref_build import UNIT, mkdoc
from visiowork.schem import build as sbuild
from visiowork.schem import spec as sspec


def generate(template: str, out: str, nd: int, nl: int, nc: int, schem: bool) -> dict:
    t0 = time.time()
    t = gen.Template(template)
    t1 = time.time()
    ids = gen.Ids()
    H = 1.5 + nd * (nl * 0.4 + 1.5)
    diagrams = []
    for di in range(nd):
        oy = 1.0 + nd * (nl * 0.4 + 1.5) - di * (nl * 0.4 + 1.5)
        diagrams.append((mkdoc(nl, nc, seed=di + 1), (1.5, oy)))
    pages = {1: gen.page_xml(gen.wave_page(t, diagrams, ids))}
    sizes = {1: (4 + nc * UNIT, H)}
    if schem:
        sp = sspec.load_spec("skills/drawing-logic-schematic/example-sync2.yaml")
        shapes, connects = gen.schem_page(t, sbuild.schem_ops(sp, 2, "visiowork.vssx"), gen.Ids())
        pages[2] = gen.page_xml(shapes, connects)
        sizes[2] = (11, 8.5)
    gen.write(t, out, pages, sizes, recalc="--no-recalc" not in sys.argv and "--pi" not in sys.argv)
    t2 = time.time()
    return {"template_load": t1 - t0, "generate_write": t2 - t1, "total": t2 - t0}


def main():
    tpl, name, nd, nl, nc = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
    schem = "schem" in sys.argv[6:]
    gen.D_LAST = "--d-last" in sys.argv
    gen.PI_MODE = "--pi" in sys.argv
    gen.PATCH = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--patch=")), "")
    out = str(TMP / f"{name}.vsdx")
    tm = generate(com.to_wsl(tpl) if ":" in tpl else tpl, out, nd, nl, nc, schem)
    print("GEN", json.dumps(tm))
    if "--no-open" in sys.argv:
        return
    print("procs before:", visio_procs())
    t = time.time()
    with Own(out) as v:
        tm["open_ms_visio"] = v.open_ms
        tm["open_wall"] = time.time() - t
        t = time.time()
        doc = com.read(out)
        tm["read"] = time.time() - t
        (TMP / f"{name}.model.json").write_text(doc.to_json(), encoding="utf-8")
        t = time.time()
        for p in range(1, len(doc.pages) + 1):
            com.export_png(out, p, str(TMP / f"{name}-p{p}.png"))
        tm["export"] = time.time() - t
        if "--save" in sys.argv:
            v.save()
    print("procs after:", visio_procs())
    print("TIMES", json.dumps(tm))


if __name__ == "__main__":
    main()
