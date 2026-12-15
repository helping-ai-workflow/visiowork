"""W1-W7 source: the ideal model (model.py) -> traces -> visiowork quantizer -> WaveDrom.

The model is a behavioural stand-in (no metastability); visiowork has no built-in model, this only prepares acceptance
material.  Lane names are the RTL net names (name consistency), matching the schematic page and the P pages.
"""
from __future__ import annotations

import json

from visiowork.wave.codec import emit_wavedrom
from visiowork.wave.model import Span
from visiowork.wave.vcd import quantize

from . import model, style

SIGS = ["clk_a", "rst_a_n", "pulse_a", "toggle_a", "clk_b", "rst_b_n", "toggle_b", "toggle_b_q", "pulse_b"]
SCOPE = {"clk_a", "rst_a_n", "pulse_a", "toggle_a"}      # source side
NAMES = ["W1", "W2", "W3", "W4", "W5", "W6", "W7"]


def scenarios() -> dict:
    by = {sc["name"]: sc for sc in model.SCEN}
    return {n: by[n] for n in NAMES}


def _ns(t: float) -> int:
    assert abs(t - round(t)) < 1e-9, t
    return int(round(t))


def traces(sc: dict, r: dict) -> dict:
    T = _ns(sc["t_end"])
    hist: dict = {}
    for t, k, v in r["hist"]:
        hist.setdefault(k, {})[_ns(t)] = v      # last write at one instant wins
    out = {}
    for name in SIGS:
        if name in ("clk_a", "clk_b"):
            per = int(model.CLK_A if name == "clk_a" else model.CLK_B)
            pts = [(0, 0)]
            for t in (r["es"] if name == "clk_a" else r["ed"]):
                pts += [(_ns(t), 1), (min(_ns(t) + per // 2, T), 0)]
        elif name in ("rst_a_n", "rst_b_n"):
            pts = [(0, 0), (_ns(model.POR_A if name == "rst_a_n" else model.POR_B), 1)]
            for a, b in sc.get("rst_a" if name == "rst_a_n" else "rst_b", []):
                pts += [(_ns(a), 0), (_ns(b), 1)]
        else:
            pts = sorted(hist.get(name, {0: 0}).items())
        # drop same-instant duplicates (keep last) and keep times inside the window
        d = {}
        for t, v in pts:
            d[t] = v
        out[f"model.{name}"] = sorted((t, v) for t, v in d.items() if t <= T)
    return out


def wavedrom(name: str) -> str:
    sc = scenarios()[name]
    r = model.simulate(sc)
    model.check(sc, r)
    tr = traces(sc, r)
    clocks = ["model.clk_a", "model.clk_b"]
    doc = quantize(tr, _ns(sc["t_end"]), clocks, timescale_ns=1.0)
    g = int(doc.unit_ns)
    master = [x for x in SIGS if x in SCOPE]
    slave = [x for x in SIGS if x not in SCOPE]
    for a, b in sc.get("rst_a", []):
        doc.spans.append(Span(master, _ns(a) // g, _ns(b) // g, "source reset", "red"))
    for a, b in sc.get("rst_b", []):
        doc.spans.append(Span(slave, _ns(a) // g, _ns(b) // g, "destination reset", "red"))
    for key, lane, lab in (("stop_a", "clk_a", "clk_a stopped"), ("stop_b", "clk_b", "clk_b stopped")):
        for a, b in sc.get(key, []):
            doc.spans.append(Span([lane], _ns(a) // g, _ns(b) // g, lab, "gray"))
    style.decorate(doc, sc["title"], style.w_note(name))
    return emit_wavedrom(doc)


TITLES = {n: sc["title"] for n, sc in ((n, scenarios()[n]) for n in NAMES)}
