#!/usr/bin/env python3
"""Sweep for the give-way step of `block build` (a wire that runs through an edge label is routed again round the labels).

Random made-up pages (neutral names only) are built three ways and measured with visiowork.block.judge:

    off      no wire gives way (build.GIVE_WAY = False)
    on       the tree the script is run in
    before   another checkout (--before DIR, e.g. a `git worktree` of an older commit), built there in a child process

    python3 scripts/sweep_give_way.py run --out DIR --family small --n 200 [--before OLD_TREE] [--jobs 4]
    python3 scripts/sweep_give_way.py report DIR [DIR ...]

Families: small (flow page, 4-12 blocks, 12-25 edges, 3-7 outside boxes, frame edges, gated blocks), lanes (2-3 lanes, 2-3
containers, 4-18 blocks, 4-24 edges), lanes_ports (the same with 2-8 ports on container edges and blocks). Each page is built
with router ports and router maze, written to a .vsdx and judged by `visiowork check` as well.

The report, for each family and router, on / before against off: pages the step changed; of those, pages worse on any measure of
judge.worse (expected 0); labels under a wire; the longest re-route relative to the router's first route; pages `check` passes
with off and fails with on (expected 0); pages with more `check` warnings than off (expected 0).
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import pathlib
import pickle
import random
import subprocess
import sys
import tempfile

NAMES = ["pulse_a", "pulse_b", "xfer_a", "xfer_b", "pipe_core", "pipe_mux", "check_unit", "alarm_hub", "line_io", "regs_core", "idle_src"]
LABELS = ["data", "req", "ack", "cfg", "st", "en", "tick", "fault", "hold_req", "stop_req", "done_ack", "path_is_idle",
          "select_path_mode", "force_idle_request"]
ROLES = ["datapath", "control", "safety"]
FAMILIES = ("small", "lanes", "lanes_ports")


def small(seed: int) -> dict:
    r = random.Random(seed)
    n = r.randint(4, 12)
    blocks = []
    for i in range(n):
        b = {"id": f"u{i}", "name": r.choice(NAMES), "role": r.choice(ROLES)}
        if r.random() < 0.2:
            b["gated"] = "OPT_EN=1"
        blocks.append(b)
    sides = ["upstream", "downstream", "topleft", "service"]
    outside = [{"id": f"e{i}", "name": f"ext_{i}", "role": r.choice(["neighbour", "service"]), "side": r.choice(sides)} for i in range(r.randint(3, 7))]
    edges, seen = [], set()

    def add(a, b, **kw):
        if a != b and (a, b) not in seen:
            seen.add((a, b))
            edges.append({"from": a, "to": b, "label": r.choice(LABELS), **kw})
    for i in range(n - 1):
        if r.random() < 0.6:
            add(f"u{i}", f"u{i + 1}", bus=True)
    for o in outside:
        k = r.random()
        if k < 0.35:
            add(o["id"], "frame", kind="control")
        elif k < 0.5:
            add("frame", o["id"], kind="control")
        elif k < 0.75:
            add(o["id"], f"u{r.randrange(n)}", bus=True)
    want = r.randint(12, 25)
    for _ in range(200):
        if len(edges) >= want:
            break
        a, b = r.randrange(n), r.randrange(n)
        add(f"u{a}", f"u{b}", kind="control")
        if r.random() < 0.4:
            add(f"u{b}", f"u{a}", kind="control")
    return {"kind": "small", "title": "pipe_core", "show_id": False, "layout": "flow", "blocks": blocks, "outside": outside, "edges": edges}


def lanes(seed: int, ports: bool = False) -> dict:
    r = random.Random(seed * 7919 + (1 if ports else 0))
    nl, nc = r.randint(2, 3), r.randint(2, 3)
    cells = [(c, ln, row, col) for c in range(nc) for ln in range(nl) for row in range(2) for col in range(3)]
    r.shuffle(cells)
    blocks = []
    for i, (c, ln, row, col) in enumerate(sorted(cells[:r.randint(4, 18)])):
        blocks.append({"id": f"b{i}", "name": r.choice(NAMES), "role": r.choice(ROLES), "parent": f"k{c}", "lane": f"l{ln}", "cell": [row, col]})
    n = len(blocks)
    edges, seen = [], set()

    def add(a, b, **kw):
        if a != b and (a, b) not in seen:
            seen.add((a, b))
            edges.append({"from": a, "to": b, "label": r.choice(LABELS), **kw})
    for i in range(n - 1):
        x, y = blocks[i], blocks[i + 1]
        if (x["parent"], x["lane"], x["cell"][0]) == (y["parent"], y["lane"], y["cell"][0]) and r.random() < 0.7:
            add(x["id"], y["id"], bus=True)
    want = r.randint(4, 24)
    for _ in range(200):
        if len(edges) >= want:
            break
        a, b = r.randrange(n), r.randrange(n)
        add(f"b{a}", f"b{b}", kind="control")
        if r.random() < 0.4:
            add(f"b{b}", f"b{a}", kind="control")
    d = {"kind": "large", "title": "chip_top", "layout": "lanes", "show_id": False, "show_control": True,
         "lanes": [{"id": f"l{i}"} for i in range(nl)],
         "containers": [{"id": f"k{i}", "name": ["xfer_a", "xfer_b", "pipe_core"][i], "cell": [0, i]} for i in range(nc)],
         "blocks": blocks, "edges": edges}
    if ports:
        out = []
        for i in range(r.randint(2, 8)):
            blk = r.choice(blocks)
            p = {"id": f"p{i}", "name": r.choice(LABELS), "dir": r.choice(["in", "out", "in", "out", "inout"])}
            k = r.random()
            if k < 0.7:
                p.update(at=blk["parent"], to=blk["id"], side=r.choice(["top", "bottom", "left", "right"]))
            elif k < 0.85:
                p.update(at=blk["parent"], side=r.choice(["top", "bottom", "left", "right"]))
            else:
                p.update(at=blk["id"], side=r.choice(["left", "right"]))
            if r.random() < 0.6:
                p["kind"] = "control"
            else:
                p["bus"] = r.random() < 0.5
            out.append(p)
        d["ports"] = out
    return d


def page(family: str, seed: int) -> dict:
    return small(seed) if family == "small" else lanes(seed, family == "lanes_ports")


_MEMO: dict = {}


def _memo(mod, name: str) -> None:
    """The router's answer for one page is the same with the give-way step on and off: route it once. With SWEEP_ROUTE_CACHE
    (a directory) the answers are kept on disk and shared by every run, also by the run in the --before tree: only for a tree
    whose routers (ports.route_ports, route.route_all) are the ones of this tree."""
    fn = getattr(mod, name)
    if getattr(fn, "memo", False):
        return
    disk = os.environ.get("SWEEP_ROUTE_CACHE")

    def again(*a, **k):
        key = (name, repr(a), repr(sorted(k.items())))
        if key not in _MEMO:
            path = pathlib.Path(disk) / (hashlib.sha256(repr(key).encode()).hexdigest() + ".pickle") if disk else None
            if path is not None and path.exists():
                _MEMO[key] = pickle.loads(path.read_bytes())
            else:
                _MEMO[key] = fn(*a, **k)
                if path is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_suffix(f".{os.getpid()}.tmp")
                    tmp.write_bytes(pickle.dumps(_MEMO[key]))
                    tmp.replace(path)
        return {i: list(pts) for i, pts in _MEMO[key].items()}
    again.memo = True
    setattr(mod, name, again)


def build_one(family: str, seed: int, router: str, off: bool):
    """{"ops": [...], "check": {"status", "errors", "warnings", "lines"}} or None when the spec is refused. The page is built
    by the command line's own `block build` into a .vsdx and judged by `visiowork check`."""
    import yaml
    from visiowork import __main__ as cli
    from visiowork import check as chk
    from visiowork.block import build as B
    from visiowork.block import ports as P
    from visiowork.block import route as R
    from visiowork.block import spec as S
    d = page(family, seed)
    try:
        S.validate(S.from_dict(json.loads(json.dumps(d))))
    except ValueError:
        return None
    _memo(P, "route_ports")
    _memo(R, "route_all")
    real = {k: getattr(B, k) for k in ("GIVE_WAY", "_reroute_edge", "_reroute_port", "block_ops") if hasattr(B, k)}
    if off and "GIVE_WAY" in real:                      # no wire gives way: the switch of this tree,
        B.GIVE_WAY = False
    elif off:                                           # or (a tree from before the switch) re-routes that find no way
        B._reroute_edge = lambda *a, **k: None
        B._reroute_port = lambda *a, **k: None
    seen = []

    def block_ops(*a, **k):
        seen.append(real["block_ops"](*a, **k))
        return seen[-1]
    B.block_ops = block_ops
    try:
        with tempfile.TemporaryDirectory() as tmp:
            spec, doc = os.path.join(tmp, "s.yaml"), os.path.join(tmp, "d.vsdx")
            pathlib.Path(spec).write_text(yaml.safe_dump(d))
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                cli.main(["page", "add", "--doc", doc, "--name", "p"])
                rc = cli.main(["block", "build", "--doc", doc, "--spec", spec, "--page", "1", "--check", "warn", "--router", router])
            if not seen or rc == 2:
                return {"error": err.getvalue()[-300:]}
            rep = chk.check(doc, pages=[1])
    finally:
        for k, v in real.items():
            setattr(B, k, v)
    vs = [v for v in rep.violations if v.severity in ("error", "warn")]
    return {"ops": seen[-1].ops, "check": {"status": rep.status, "errors": sum(v.severity == "error" for v in vs), "warnings": sum(v.severity == "warn" for v in vs),
                                           "lines": sorted(f"{v.rule} {v.severity}: {' '.join(v.message.split())}" for v in vs)}}


def _work(args):
    family, seed, router, modes, out = args
    _MEMO.clear()
    for off in modes:
        path = pathlib.Path(out) / f"{family}-{seed}-{router}-{'off' if off else 'on'}.json"
        if not path.exists():
            path.write_text(json.dumps(build_one(family, seed, router, off)))
    return seed


def cmd_build(a) -> int:
    from multiprocessing import Pool
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(a.family, seed, router, (False, True) if a.with_off else (False,), str(out)) for seed in range(a.first, a.first + a.n)
            for router in ("ports", "maze")]
    with Pool(a.jobs) as pool:
        for n, _ in enumerate(pool.imap_unordered(_work, jobs, chunksize=2)):
            if n % 100 == 0:
                print(f"{a.family}: {n}/{len(jobs)}", flush=True)
    return 0


def cmd_run(a) -> int:
    """on + off in this tree, and `on` in the tree given by --before (a child process with that tree first on its path)."""
    out = pathlib.Path(a.out)
    me = [sys.executable, str(pathlib.Path(__file__).resolve()), "build", "--family", a.family, "--n", str(a.n), "--first", str(a.first), "--jobs", str(a.jobs)]
    here = str(pathlib.Path(__file__).resolve().parents[1])
    rc = subprocess.run(me + ["--out", str(out / "after"), "--with-off"], env={**os.environ, "PYTHONPATH": here}).returncode
    if a.before:
        rc |= subprocess.run(me + ["--out", str(out / "before")], env={**os.environ, "PYTHONPATH": str(pathlib.Path(a.before).resolve())}).returncode
    return rc


def _row(J, on, off) -> dict:
    """One page: `on` (or before) against `off`."""
    po, pf = J.from_ops(on["ops"]), J.from_ops(off["ops"])
    changed = [k for k in po.wires if k in pf.wires and list(po.wires[k]) != list(pf.wires[k])]
    mo, mf = J.measure(po), J.measure(pf)
    co, cf = on.get("check"), off.get("check")
    return {"changed": bool(changed), "worse": J.worse(po, pf) if changed else [],
            "under_on": len(mo["check_under"]), "under_off": len(mf["check_under"]),
            "ratio": max([J.route_len(po.wires[k]) / max(J.route_len(pf.wires[k]), 1e-9) for k in changed], default=1.0),
            "pass_to_fail": bool(co and cf and cf["errors"] == 0 and co["errors"] > 0),
            "more_warnings": bool(co and cf and co["warnings"] > cf["warnings"]),
            "mirror": (J.check_counts(po), _label_wire_counts(co)) if co else None}


def _label_wire_counts(c: dict) -> tuple:
    """(errors, warnings) among `check`'s lines that judge.check_counts mirrors."""
    err = sum(1 for x in c["lines"] if x.startswith("D011 error") and "lies on block" in x)
    warn = sum(1 for x in c["lines"] if (x.startswith("D011 warn") and ("lies under the wire" in x or "overlap" in x or "too close" in x))
               or (x.startswith("D004 warn") and "a wire runs through text" in x))
    return err, warn


def cmd_report(a) -> int:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
    from visiowork.block import judge as J
    print("| family | router | pages | tree | changed by give-way | of those worse | labels under a wire (off -> on) | max length ratio "
          "| check PASS -> FAIL | more warnings than off |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    bad = 0
    for d in a.dirs:
        d = pathlib.Path(d)
        offs = {p.name[:-len("-off.json")]: p for p in (d / "after").glob("*-off.json")}
        for family in FAMILIES:
            for router in ("ports", "maze"):
                for tree in ("before", "after"):
                    rows, mism = [], 0
                    for key, poff in sorted(offs.items()):
                        fam, _, rt = key.rsplit("-", 2)
                        pon = d / tree / f"{key}-on.json"
                        if fam != family or rt != router or not pon.exists():
                            continue
                        on, off = json.loads(pon.read_text()), json.loads(poff.read_text())
                        if not on or not off or "ops" not in on or "ops" not in off:
                            continue
                        rows.append(_row(J, on, off))
                        mism += bool(rows[-1]["mirror"] and rows[-1]["mirror"][0] != rows[-1]["mirror"][1])
                    if not rows:
                        continue
                    ch = [x for x in rows if x["changed"]]
                    worse = [x for x in ch if x["worse"]]
                    if tree == "after":
                        bad += len(worse) + sum(x["pass_to_fail"] for x in rows) + sum(x["more_warnings"] for x in rows) + mism
                    print(f"| {family} | {router} | {len(rows)} | {tree} | {len(ch)} | {len(worse)} | {sum(x['under_off'] for x in rows)} -> {sum(x['under_on'] for x in rows)} "
                          f"| {max(x['ratio'] for x in rows):.2f} | {sum(x['pass_to_fail'] for x in rows)} | {sum(x['more_warnings'] for x in rows)} |"
                          + (f" judge != check on {mism} pages" if mism else ""))
                    if a.verbose:
                        for x in worse[:a.verbose]:
                            print("    ", x["worse"])
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("run", cmd_run), ("build", cmd_build)):
        p = sub.add_parser(name)
        p.add_argument("--out", required=True)
        p.add_argument("--family", choices=FAMILIES, required=True)
        p.add_argument("--n", type=int, default=200)
        p.add_argument("--first", type=int, default=0)
        p.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
        p.add_argument("--with-off", action="store_true")
        p.add_argument("--before", default="")
        p.set_defaults(fn=fn)
    p = sub.add_parser("report")
    p.add_argument("dirs", nargs="+")
    p.add_argument("--verbose", type=int, default=0)
    p.set_defaults(fn=cmd_report)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
