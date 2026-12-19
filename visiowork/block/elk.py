"""elkjs (the Eclipse Layout Kernel, run by Node.js) as an OPTIONAL helper of the stored routes: it orders the ports.

What ELK is asked, and what it is not. ELK's layered algorithm does not lay edges out around boxes that stay where they are: it
places the boxes itself. Fed with our positions and its interactive strategies it keeps every box's row (y) exactly and the
left-to-right order of the columns, but it moves the columns (inches), and an edge between two boxes of one column pushes one of
them into a column of its own. So its routes and label spots belong to a different picture and are not used. What carries over
to our picture is the result of its crossing minimisation: on which side of a box an edge ends (the layer sweep turns an edge that
runs right to left) and in which ORDER the edges of one side follow each other. `rank` returns that; `ports.py` puts the ports on
our boxes in that order and `route.py` routes between them.

The graph ELK gets: the boxes with our coordinates (scaled, y down), the edges between boxes of different columns (an edge inside
one column is a vertical hop: its sides are the facing ones and it has no rival for the order), no hierarchy (the containers do
not move the boxes). Options: layered, direction RIGHT, cycle breaking / layering / node placement INTERACTIVE (from the
coordinates), crossing minimisation LAYER_SWEEP with semiInteractive (box order kept, ports sorted).

Node and elkjs are looked for, never installed: `node` on PATH (or VISIOWORK_NODE), elkjs in VISIOWORK_ELKJS, in the plugin's own
node_modules/ (`npm install` there) or on NODE_PATH."""
from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess

from .ports import sides

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "elk_rank.js")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))        # the plugin directory (a clone of the repo)
K = 100.0            # inches -> ELK units (its defaults and tolerances are sized for pixels)
TIMEOUT = 60
OPTIONS = {
    "elk.algorithm": "layered",
    "elk.direction": "RIGHT",
    "elk.edgeRouting": "ORTHOGONAL",
    "elk.interactiveLayout": "true",
    "elk.separateConnectedComponents": "false",
    "elk.layered.cycleBreaking.strategy": "INTERACTIVE",
    "elk.layered.layering.strategy": "INTERACTIVE",
    "elk.layered.nodePlacement.strategy": "INTERACTIVE",
    "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
    "elk.layered.crossingMinimization.semiInteractive": "true",
    "elk.spacing.nodeNode": "10",
    "elk.spacing.edgeNode": "10",
    "elk.spacing.edgeEdge": "10",
    "elk.layered.spacing.nodeNodeBetweenLayers": "40",
    "elk.layered.spacing.edgeNodeBetweenLayers": "15",
    "elk.layered.spacing.edgeEdgeBetweenLayers": "10",
}


class ElkError(RuntimeError):
    pass


def node() -> str:
    """Path of the Node.js binary, or "" (VISIOWORK_NODE names it; else `node` on PATH)."""
    given = os.environ.get("VISIOWORK_NODE")
    if given:
        return given if os.path.isfile(given) else (shutil.which(given) or "")
    return shutil.which("node") or ""


def elkjs() -> str:
    """Folder of the elkjs package, or "": VISIOWORK_ELKJS, the plugin's node_modules/, NODE_PATH."""
    given = os.environ.get("VISIOWORK_ELKJS")
    places = [given] if given else [os.path.join(ROOT, "node_modules", "elkjs")] + [
        os.path.join(p, "elkjs") for p in os.environ.get("NODE_PATH", "").split(os.pathsep) if p]
    return next((p for p in places if p and os.path.isfile(os.path.join(p, "package.json"))), "")


def available() -> bool:
    return bool(node() and elkjs())


MISSING = ("router: elk needs Node.js and the elkjs package: install Node.js, then run `npm install` in the plugin directory "
           f"({ROOT}), or set VISIOWORK_ELKJS to the elkjs folder (VISIOWORK_NODE names the node binary)")


@functools.lru_cache(maxsize=64)
def _run(text: str, node_bin: str, elk_dir: str) -> str:
    try:
        r = subprocess.run([node_bin, SCRIPT], input=text, capture_output=True, text=True, timeout=TIMEOUT,
                           env={**os.environ, "VISIOWORK_ELKJS": elk_dir})
    except (OSError, subprocess.SubprocessError) as e:
        raise ElkError(f"elkjs did not run: {e}") from None
    if r.returncode != 0:
        raise ElkError(f"elkjs failed: {r.stderr.strip()[:300] or r.returncode}")
    return r.stdout


def layout(graph: dict) -> dict:
    """One ELK run: ELK JSON in, the laid-out graph out. ElkError when Node / elkjs are missing or the run fails."""
    if not available():
        raise ElkError(MISSING)
    try:
        return json.loads(_run(json.dumps(graph, sort_keys=True), node(), elkjs()))
    except ValueError as e:
        raise ElkError(f"elkjs gave no result: {e}") from None


def graph(blocks: dict, edges: list) -> dict:
    """The ELK graph of our boxes (id -> (x, y, w, h), inches, y up) and the edges [(key, src id, dst id, ...)] that join two
    columns."""
    top = max((y + h for _, y, _, h in blocks.values()), default=0.0)
    ids = list(blocks)
    name = {b: f"n{i}" for i, b in enumerate(ids)}                   # ELK ids: our ids never reach the command line or a log
    kids = []
    for b in ids:
        x, y, w, h = blocks[b]
        ex, ey = round(x * K, 3), round((top - y - h) * K, 3)
        kids.append({"id": name[b], "x": ex, "y": ey, "width": round(w * K, 3), "height": round(h * K, 3),
                     "layoutOptions": {"elk.position": f"({ex},{ey})"}})
    es = [{"id": f"e{i}", "sources": [name[e[1]]], "targets": [name[e[2]]]} for i, e in enumerate(edges)
          if e[1] != e[2] and sides(blocks[e[1]], blocks[e[2]])[0] in "EW"]
    return {"id": "root", "layoutOptions": dict(OPTIONS), "children": kids, "edges": es}


def rank(blocks: dict, edges: list) -> dict:
    """{(edge key, box id): number}: the order of the edge ends along their side of the box, ascending up the side (our y), for
    every edge that joins two columns. Ends ELK put on another side than ours (it turned the edge differently) are left out."""
    g = graph(blocks, edges)
    res = layout(g)
    ids = list(blocks)
    at = {c["id"]: c for c in res.get("children", [])}
    out = {}
    for e in res.get("edges", []):
        k, src, dst = edges[int(e["id"][1:])][:3]
        sec = (e.get("sections") or [None])[0]
        if not sec:
            continue
        sa, sz = sides(blocks[src], blocks[dst])
        for bid, side, p in ((src, sa, sec["startPoint"]), (dst, sz, sec["endPoint"])):
            n = at[f"n{ids.index(bid)}"]
            on = "W" if abs(p["x"] - n["x"]) < 0.5 else "E" if abs(p["x"] - n["x"] - n["width"]) < 0.5 else ""
            if on == side:
                out[(k, bid)] = -(p["y"] - n["y"])                   # ELK's y runs down
    return out


def moved(blocks: dict, edges: list) -> dict:
    """How far ELK moves our boxes (inches, after taking out the common shift): {"dx": max, "dy": max} -- the reason its routes
    are not used. For reports and tests."""
    g = graph(blocks, edges)
    res = layout(g)
    was = {c["id"]: c for c in g["children"]}
    dx = [c["x"] - was[c["id"]]["x"] for c in res["children"]]
    dy = [c["y"] - was[c["id"]]["y"] for c in res["children"]]
    mx, my = sorted(dx)[len(dx) // 2], sorted(dy)[len(dy) // 2]
    return {"dx": max(abs(v - mx) for v in dx) / K, "dy": max(abs(v - my) for v in dy) / K}
