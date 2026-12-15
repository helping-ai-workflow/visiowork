"""Idealised event model of the toggle pulse synchronizer (rtl/pulse_sync_*.sv), used for the W pages.

source (clk_a, async rst_a_n -> 1):    on pulse_a:  toggle_a <= toggle_a ^ pulse_a
destination (clk_b, async rst_b_n -> 1): sync1 <= toggle_a ; toggle_b <= sync1 ; toggle_b_q <= toggle_b
                                         pulse_b = toggle_b ^ toggle_b_q      (combinational)
No metastability: a clk_b edge samples the value toggle_a had BEFORE a coinciding clk_a edge.
"""
CLK_A, CLK_B = 10.0, 12.0
PH_A, PH_B = 5.0, 7.0
POR_A, POR_B = 25.0, 31.0          # power-on reset release, on the clk_a / clk_b edge grid


def a_edge(n: int) -> float:
    return PH_A + CLK_A * n


def b_edge(n: int) -> float:
    return PH_B + CLK_B * n


def edges(period, t_end, phase, stops=()):
    """rising-edge times; stops = [(t0, t1)] windows without edges (a stopped / gated clock)."""
    out, t = [], phase
    while t < t_end:
        if not any(a <= t < b for a, b in stops):
            out.append(round(t, 3))
        t += period
    return out


def simulate(sc):
    """sc: t_end, optional stop_a / stop_b (stopped-clock windows), trig {clk_a edge time: label}, rst_a / rst_b: [(assert, release)] active-low windows (the power-on window is added)."""
    T = sc["t_end"]
    es, ed = edges(CLK_A, T, PH_A, sc.get("stop_a", ())), edges(CLK_B, T, PH_B, sc.get("stop_b", ()))
    rs, rd = [(0.0, POR_A)] + list(sc.get("rst_a", [])), [(0.0, POR_B)] + list(sc.get("rst_b", []))
    in_rst = lambda t, w: any(a <= t < b for a, b in w)
    ev = [(t, 2, "ca") for t in es] + [(t, 2, "cb") for t in ed] + [(a, 0, "ra") for a, _ in rs] + [(a, 0, "rb") for a, _ in rd]
    ev.sort(key=lambda e: (e[0], e[1]))
    toggle, s1, s2, q = 1, 1, 1, 1
    hist, delivered = [], []
    rec = lambda t, k, v: hist.append((t, k, v))
    for k, v in (("toggle_a", 1), ("toggle_b", 1), ("toggle_b_q", 1), ("pulse_b", 0), ("pulse_a", 0)):
        rec(0.0, k, v)
    pulse_b = lambda: int(s2 != q)
    prev_pb = 0
    for t, _, kind in ev:
        if kind == "ra":
            toggle = 1
            rec(t, "toggle_a", 1)
        elif kind == "rb":
            s1 = s2 = q = 1
            rec(t, "toggle_b", 1); rec(t, "toggle_b_q", 1); rec(t, "pulse_b", 0)
            prev_pb = 0
        elif kind == "ca":
            if t in sc["trig"]:
                rec(t - CLK_A / 2, "pulse_a", 1); rec(t + CLK_A / 2, "pulse_a", 0)
                if not in_rst(t, rs):
                    toggle ^= 1
                    rec(t, "toggle_a", toggle)
        elif kind == "cb":
            if in_rst(t, rd):
                continue
            # toggle value seen by this edge: the value before any clk_a update at the same instant
            last = [v for tt, k, v in hist if k == "toggle_a" and tt < t]
            s1_new = last[-1] if last else 0
            s1, s2, q = s1_new, s1, s2
            rec(t, "toggle_b", s2); rec(t, "toggle_b_q", q); rec(t, "pulse_b", pulse_b())
            if pulse_b() and not prev_pb:
                delivered.append(t)
            prev_pb = pulse_b()
    return dict(es=es, ed=ed, hist=hist, delivered=delivered, t_end=T)


def check(sc, r):
    assert len(r["delivered"]) == sc["expect"], (sc["name"], len(r["delivered"]), sc["expect"])


def reset_table():
    """Per toggle_a level x reset case (the reset value is 1): does the destination see a change on toggle_b (= a pulse_b)?"""
    rows = []
    for lvl in (0, 1):
        rows.append(dict(level=lvl, spurious=lvl == 0))
    return rows


W1 = dict(name="W1", title="W1 normal operation: 4 pulses, 4 pulse_b", t_end=300,
          trig={a_edge(4): "A", a_edge(10): "B", a_edge(16): "C", a_edge(22): "D"}, expect=4)
W2 = dict(name="W2", title="W2 reset of the clk_a domain only, toggle_a = 0: one spurious pulse_b", t_end=300,
          trig={a_edge(4): "A", a_edge(20): "B"}, rst_a=[(a_edge(10), a_edge(13))], expect=3)
W3 = dict(name="W3", title="W3 both domains reset together: no spurious pulse_b", t_end=300,
          trig={a_edge(4): "A", a_edge(20): "B"}, rst_a=[(a_edge(10), a_edge(13))], rst_b=[(b_edge(8), b_edge(11))], expect=2)
W4 = dict(name="W4", title="W4 clk_b stopped while the clk_a domain is reset: the spurious pulse_b comes when clk_b resumes", t_end=320,
          trig={a_edge(4): "A", a_edge(24): "B"}, stop_b=[(b_edge(10), b_edge(18))], rst_a=[(a_edge(14), a_edge(17))], expect=3)
W5 = dict(name="W5", title="W5 clk_a stopped while the clk_b domain is reset: an async reset needs no clock", t_end=320,
          trig={a_edge(4): "A", a_edge(24): "B"}, stop_a=[(a_edge(10), a_edge(22))], rst_b=[(b_edge(10), b_edge(14))], expect=3)
W6 = dict(name="W6", title="W6 the two resets overlap, released at different times", t_end=320,
          trig={a_edge(4): "A", a_edge(20): "B"}, rst_a=[(a_edge(10), a_edge(14))], rst_b=[(b_edge(10), b_edge(15))], expect=2)
W7 = dict(name="W7", title="W7 two pulse_a closer than one clk_b period: both toggles are lost (not a fake pulse_b)", t_end=320,
          trig={a_edge(5): "A", a_edge(6): "B", a_edge(20): "C"}, expect=1)
SCEN = [W1, W2, W3, W4, W5, W6, W7]
