import pytest
import yaml

from visiowork.block import layout as L
from visiowork.block import spec as S

SMALL = """
kind: small
title: pipe_core
blocks:
  - {id: stage_in, name: reg_slice, note: input stage, role: datapath, cell: [1, 0], shared: true}
  - {id: check_unit, name: check_unit, role: datapath, cell: [1, 1]}
  - {id: fill_unit, name: fill_unit, role: datapath, cell: [1, 2], gated: "FILL_EN=1"}
  - {id: err_merge, name: err_merge, role: control, cell: [0, 1]}
  - {id: alarm_hub, name: alarm_hub, role: safety, cell: [2, 1]}
outside:
  - {id: up, name: upstream, role: neighbour, side: upstream}
  - {id: down, name: downstream, role: neighbour, side: downstream}
  - {id: clkrst, name: clk / rst, role: service, side: topleft}
  - {id: stat_regs, name: Status registers, role: service, side: service}
edges:
  - {from: up, to: stage_in, label: s_data, bus: true}
  - {from: stage_in, to: check_unit, label: data, bus: true}
  - {from: check_unit, to: fill_unit, label: data, bus: true}
  - {from: fill_unit, to: down, label: m_data, bus: true}
  - {from: err_merge, to: alarm_hub, label: err, kind: control}
"""

LARGE = """
kind: large
title: chip_top
bands:
  - {id: PART_A, name: PART_A}
  - {id: PART_B, name: PART_B}
containers:
  - {id: top_a, name: unit_a, band: PART_A, cell: [0, 0]}
  - {id: sub_a, name: sub_a, parent: top_a, cell: [0, 1]}
  - {id: top_b, name: unit_b, band: PART_B, cell: [0, 0]}
blocks:
  - {id: a1, name: a1, role: datapath, cell: [0, 0], parent: top_a}
  - {id: a2, name: a2, role: control, cell: [1, 0], parent: top_a}
  - {id: g1, name: g1, role: datapath, cell: [0, 0], parent: sub_a}
  - {id: g2, name: g2, role: datapath, cell: [0, 1], parent: sub_a}
  - {id: b1, name: b1, role: datapath, cell: [0, 0], parent: top_b}
edges:
  - {from: a1, to: b1, label: link}
"""


def small():
    return L.place(S.from_dict(yaml.safe_load(SMALL)))


def test_sizes_exact():
    r = small().rect
    assert r["check_unit"][2:] == (2.1, 1.25)
    assert r["up"][2:] == (2.2, 0.7)
    g = L.place(S.from_dict(yaml.safe_load(LARGE))).rect
    assert g["g1"][2:] == (1.4, 0.6)
    assert g["a1"][2:] == (2.1, 1.25)


def cy(r):
    return r[1] + r[3] / 2


def test_small_main_row_aligned():
    r = small().rect
    ys = {round(cy(r[i]), 4) for i in ("stage_in", "check_unit", "fill_unit")}
    assert len(ys) == 1
    assert r["err_merge"][1] > r["check_unit"][1] > r["alarm_hub"][1]
    f = r["frame"]
    assert r["up"][0] + r["up"][2] <= f[0]
    assert r["down"][0] >= f[0] + f[2]
    assert round(cy(r["up"]), 4) == round(cy(r["down"]), 4) == next(iter(ys))
    for i in ("stage_in", "err_merge", "alarm_hub"):
        assert f[0] < r[i][0] and r[i][0] + r[i][2] < f[0] + f[2]
        assert f[1] < r[i][1] and r[i][1] + r[i][3] < f[1] + f[3]


def test_services_outside_frame():
    lay = small()
    r, f = lay.rect, lay.rect["frame"]
    c = r["clkrst"]
    assert c[0] + c[2] <= f[0] and c[1] > r["up"][1]          # top-left, above upstream
    m = r["stat_regs"]
    assert m[0] >= f[0] + f[2] and m[1] + m[3] <= r["down"][1]  # right, below downstream
    assert lay.page[0] > m[0] + m[2]


def test_large_container_wraps_children():
    r = L.place(S.from_dict(yaml.safe_load(LARGE))).rect
    def inside(o, i, m=0.1):
        return (o[0] + m <= i[0] and o[1] + m <= i[1]
                and i[0] + i[2] + m <= o[0] + o[2] and i[1] + i[3] + m <= o[1] + o[3])
    for o, kids in (("top_a", ("a1", "a2", "sub_a")), ("sub_a", ("g1", "g2")), ("top_b", ("b1",))):
        for k in kids:
            assert inside(r[o], r[k]), (o, k)
    assert r["top_a"][1] > r["top_b"][1]        # bands horizontal, in declared order
    assert r["PART_A"][1] > r["PART_B"][1]
    assert inside(r["PART_A"], r["top_a"]) and inside(r["PART_B"], r["top_b"])


def test_large_band_no_span():
    x = yaml.safe_load(LARGE)
    x["containers"][1]["band"] = "PART_B"
    with pytest.raises(S.SpecError, match="band"):
        L.place(S.from_dict(x))


def test_legend_bottom_right():
    lay = small()
    lx, ly, lw, lh = lay.legend_rect
    assert lx + lw < lay.page[0] and ly < min(v[1] for v in lay.rect.values())


SMALL_FULL = """
kind: small
title: m
blocks:
""" + "".join(f"  - {{id: b{r}{c}, name: n{r}{c}, role: datapath, cell: [{r}, {c}]}}\n"
              for r in range(3) for c in range(3)) + """outside:
  - {id: u1, name: u1, side: upstream}
  - {id: u2, name: u2, side: upstream}
  - {id: d1, name: d1, side: downstream}
  - {id: d2, name: d2, side: downstream}
  - {id: t1, name: t1, role: service, side: topleft}
  - {id: t2, name: t2, role: service, side: topleft}
  - {id: s1, name: s1, role: service, side: service}
  - {id: s2, name: s2, role: service, side: service}
  - {id: s3, name: s3, role: service, side: service}
"""

SMALL_NO_MAIN = """
kind: small
title: m
blocks:
  - {id: x0, name: x0, role: datapath, cell: [0, 0]}
  - {id: x2, name: x2, role: datapath, cell: [2, 0]}
  - {id: x3, name: x3, role: datapath, cell: [2, 1]}
outside:
  - {id: u, name: u, side: upstream}
  - {id: t, name: t, role: service, side: topleft}
  - {id: s, name: s, role: service, side: service}
"""

LARGE_MULTI = """
kind: large
title: chip
bands:
  - {id: PART_A, name: A}
  - {id: PART_B, name: B}
containers:
  - {id: c1, name: c1, band: PART_A, cell: [0, 0]}
  - {id: c2, name: c2, band: PART_A, cell: [0, 1]}
  - {id: c3, name: c3, band: PART_A, cell: [1, 0]}
  - {id: c4, name: c4, band: PART_B, cell: [0, 0]}
  - {id: n1, name: n1, parent: c4, cell: [0, 1]}
blocks:
  - {id: p1, name: p1, cell: [0, 0], parent: c1}
  - {id: p2, name: p2, cell: [0, 1], parent: c1}
  - {id: p3, name: p3, cell: [0, 0], parent: c2}
  - {id: p4, name: p4, cell: [0, 0], parent: c3}
  - {id: p5, name: p5, cell: [0, 0], parent: c4}
  - {id: g1, name: g1, cell: [0, 0], parent: n1}
  - {id: g2, name: g2, cell: [1, 0], parent: n1}
  - {id: g3, name: g3, cell: [1, 1], parent: n1}
"""


def _ancestors(sp):
    par = {c.id: c.parent or c.band for c in sp.containers}
    par.update({b.id: b.parent for b in sp.blocks})
    if sp.frame:
        for b in sp.blocks:
            par[b.id] = sp.frame["id"]
    out = {}
    for k in par:
        chain, p = set(), par[k]
        while p is not None:
            chain.add(p)
            p = par.get(p)
        out[k] = chain
    return out


def _overlap(a, b, eps=1e-6):
    return (a[0] < b[0] + b[2] - eps and b[0] < a[0] + a[2] - eps
            and a[1] < b[1] + b[3] - eps and b[1] < a[1] + a[3] - eps)


@pytest.mark.parametrize("src", [SMALL_FULL, SMALL_NO_MAIN, LARGE_MULTI])
def test_no_overlap_and_in_page(src):
    sp = S.from_dict(yaml.safe_load(src))
    lay = L.place(sp)
    anc = _ancestors(sp)
    items = dict(lay.rect)
    items["__legend__"] = lay.legend_rect
    W, H = lay.page
    for k, (x, y, w, h) in items.items():
        assert x >= -1e-6 and y >= -1e-6 and x + w <= W + 1e-6 and y + h <= H + 1e-6, k
    ks = list(items)
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            if a in anc and b in anc.get(a, ()) or b in anc and a in anc.get(b, ()):
                continue
            assert not _overlap(items[a], items[b]), (a, b)


def test_large_container_rows_stack_in_band():
    sp = S.from_dict(yaml.safe_load(LARGE_MULTI))
    r = L.place(sp).rect
    assert r["c1"][1] >= r["c3"][1] + r["c3"][3]
    assert abs(r["c1"][0] - r["c3"][0]) < 1e-6          # same column origin
    assert r["c1"][0] + r["c1"][2] <= r["c2"][0]
    a = r["PART_A"]
    assert a[1] <= r["c3"][1] and r["c1"][1] + r["c1"][3] <= a[1] + a[3]
    assert a[1] >= r["PART_B"][1] + r["PART_B"][3]


def test_small_without_main_row():
    r = L.place(S.from_dict(yaml.safe_load(SMALL_NO_MAIN))).rect
    assert r["x0"][1] > r["x2"][1]
