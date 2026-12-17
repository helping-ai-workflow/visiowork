"""No text the plugin draws has a text background (0.6.11, "文字區塊不要有底色"): a span label (Text, Role WaveSpanLabel; white since
0.6.8), a span (WaveSpan: the Connector style's page-background box) and an arrow label (WaveEdge, same) are written with TextBkgnd 0,
as is a block diagram's edge label (a dynamic connector: Visio's default label box). The preview draws no box behind any of them."""
from tests.unit.test_block_build import draw as block_draw
from tests.unit.test_wave_label_front import doc  # noqa: F401  (fixture)
from visiowork import preview as pv

NONE = ("0", "0.0")


def test_wave_text_has_no_background(doc):  # noqa: F811
    P = pv._Page(doc, 1)
    seen = {"WaveSpanLabel": 0, "WaveSpan": 0, "WaveEdge": 0}
    for s in P.pg.shapes.values():
        kind = "WaveSpanLabel" if s.data.get("Role") == "WaveSpanLabel" else s.master
        if kind in seen:
            seen[kind] += 1
            assert P.vals(s.id).get("TextBkgnd") in NONE, (kind, s.id, P.vals(s.id).get("TextBkgnd"))
        elif (s.text or "").strip():
            assert P.vals(s.id).get("TextBkgnd") in (None,) + NONE, (s.master, s.data.get("Role"), P.vals(s.id).get("TextBkgnd"))
    assert all(seen.values()), seen


def test_preview_draws_no_box_behind_text(doc):  # noqa: F811
    sc = pv.shared_scene(doc, 1)
    boxes = [t["box"] for t in sc.items if t.get("k") == "text" and t.get("box")]
    assert boxes
    rects = [(r["x0"], r["y0"], r["x1"], r["y1"]) for r in sc.items if r.get("k") == "rect"]
    for bx in boxes:
        assert not any(all(abs(a - b) < 0.02 for a, b in zip(bx, r)) for r in rects), bx


def test_block_edge_labels_have_no_background():
    pg, _ = block_draw("large")
    edges = [s for s in pg.shapes.values() if s.one_d and (s.text or "").strip()]
    assert edges and all(e.style.get("TextBkgnd") == "0" for e in edges), {e.style.get("TextBkgnd") for e in edges}
