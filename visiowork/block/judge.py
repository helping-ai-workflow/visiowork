"""What is measured of a block page's stored routes and edge labels: ONE place for the builder, the tests and `check`.

`block build` places the edge labels and then lets a wire that runs through a label "give way" (it is routed again round the
labels). Such a re-route is kept only when the picture is not worse for it, and "worse" is what this module says (`worse`):

  labels    on a block; two that overlap or touch; under a wire of an edge or of a port; on a page text; off the page; outside
            the container the label first stood in
  `check`   what `check` would report of the labels and wires: D011 (label on a block, under a wire, two labels overlapping or
            too close in one row) and D004 (a wire through a text). `check` itself judges with the predicates below
            (`label_on_block`, `label_under`, `labels_clash`, `through_text`), so a count here is a count there.
  the wire  leaves the smallest container (or the frame) that holds both its ends; is more than LONGER times or MORE_IN inches
            longer than the router's first route; has a piece shorter than SHORT (a staircase jog) it did not have; an end that
            moved stands closer than END_GAP to another end on that side of its box; the page has more wire crossings

A `Picture` is plain geometry (page, boxes, containers, texts, wires, labels). `from_ops` reads one from a builder's Ops, so a test
measures a built page exactly as the builder judged it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from visiowork.textw import line_w, text_w

LABEL_PAD = 0.06         # the builder's label text is this much wider than its glyphs ...
BLOCK_PAD = 0.1          # ... and its stored text block this much wider again (0.05 in each side)
LINE_H = 1.45            # a label line's height in the builder, times its font size
CHECK_H = 1.2            # ... and in `check` / the preview
LABEL_GAP = 0.1          # D011: inches between two labels side by side in one row
END_GAP = 0.1            # two wire ends on one side of a box
SHORT = 0.1              # a piece of a route shorter than this is a jog
LONGER, MORE_IN = 1.5, 1.5

COUNTS = ("on_block", "overlap", "touch", "under", "on_text", "check_on_block", "check_under", "check_overlap", "check_close")


# ---------------------------------------------------------------- the predicates `check` uses too (boxes are x0, y0, x1, y1)
def hit(a: tuple, b: tuple, eps: float = 0.01) -> bool:
    return a[0] < b[2] - eps and a[2] > b[0] + eps and a[1] < b[3] - eps and a[3] > b[1] + eps


def label_on_block(box: tuple, block: tuple) -> bool:
    """D011 (error): an edge label's text box lies on a block."""
    return hit(box, block, 0.02)


def label_under(box: tuple, pts) -> bool:
    """D011 (warn): a wire's route runs through an edge label's text (its box less the margins)."""
    t = (box[0] + 0.05, box[1] + 0.02, box[2] - 0.05, box[3] - 0.02)
    if t[0] >= t[2]:
        return False
    return any(min(a[0], b[0]) < t[2] and max(a[0], b[0]) > t[0] and min(a[1], b[1]) < t[3] and max(a[1], b[1]) > t[1]
               for a, b in zip(pts, pts[1:]))


def labels_clash(A: tuple, B: tuple) -> str:
    """D011 (warn): "overlap", "close" (side by side in one row, less than LABEL_GAP apart) or ""."""
    if hit(A, B):
        return "overlap"
    if A[1] < B[3] - 0.01 and B[1] < A[3] - 0.01 and max(B[0] - A[2], A[0] - B[2]) < LABEL_GAP - 0.02:
        return "close"
    return ""


def seg_in(p0, p1, box, eps: float = 0.02) -> bool:
    """A segment p0-p1 passes through the INSIDE of box (shrunk by eps)."""
    x0, y0, x1, y1 = box[0] + eps, box[1] + eps, box[2] - eps, box[3] - eps
    if x0 >= x1 or y0 >= y1:
        return False
    (ax, ay), (bx, by) = p0, p1
    t0, t1 = 0.0, 1.0
    for p_, q_ in ((-(bx - ax), ax - x0), (bx - ax, x1 - ax), (-(by - ay), ay - y0), (by - ay, y1 - ay)):
        if p_ == 0:
            if q_ < 0:
                return False
            continue
        r = q_ / p_
        if p_ < 0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
        if t0 > t1:
            return False
    return True


def through_text(pts, box: tuple) -> list:
    """D004 (warn, one for each piece): the pieces [(a, b)] of a wire that run through a text's box. None for the text its own
    end stands in (a block glued where its text is)."""
    def inside(q, m=0.05):
        return box[0] - m <= q[0] <= box[2] + m and box[1] - m <= q[1] <= box[3] + m
    if inside(pts[0]) or inside(pts[-1]):
        return []
    return [(a, b) for a, b in zip(pts, pts[1:]) if seg_in(a, b, box, 0.005)]


def text_box(x: float, y: float, text: str, size_pt: float, anchor: str = "start", valign: str = "middle") -> tuple:
    """The box of a text drawn at (x, y): its widest line by its lines, CHECK_H a line."""
    lines = str(text).split("\n")
    w = max(line_w(t, size_pt) for t in lines)
    h = size_pt / 72.0 * CHECK_H * len(lines)
    x0 = x if anchor == "start" else x - w / 2 if anchor == "middle" else x - w
    y0 = y - h if valign == "top" else y - h / 2 if valign == "middle" else y
    return x0, y0, x0 + w, y0 + h


# ---------------------------------------------------------------- a page as plain geometry
@dataclass
class Static:
    """What a re-route does not move: page (W, H); boxes (blocks, outside boxes) and holders (frame, containers) id -> (x, y, w,
    h); texts [(text, box x0 y0 x1 y1)] of every 2-D shape; port_at: wire key of a `to` port -> the id of its `at` holder."""
    page: tuple
    boxes: dict
    holders: dict
    texts: list
    port_at: dict = field(default_factory=dict)


@dataclass
class Picture:
    """wires: key -> points (an edge: its index in the spec; a port's wire: "port:<id>"); labels: edge index -> (text, font size
    pt, centre)."""
    static: Static
    wires: dict
    labels: dict

    def rect(self, key, kind: str = "block") -> tuple:
        """A label as (x, y, w, h): "text" = the builder's bare text, "block" = its stored text block (0.05 in wider each side),
        both LINE_H a line (the real text height at its font size); "check" = the box `check` judges."""
        text, pt, (cx, cy) = self.labels[key]
        n = text.count("\n") + 1
        if kind == "check":
            w, h = text_w(text, pt), pt / 72.0 * CHECK_H * n
        else:
            w, h = text_w(text, pt) + LABEL_PAD + (BLOCK_PAD if kind == "block" else 0.0), pt * LINE_H / 72 * n
        return (cx - w / 2, cy - h / 2, w, h)

    def box(self, key, kind: str = "check") -> tuple:
        x, y, w, h = self.rect(key, kind)
        return (x, y, x + w, y + h)


def _pt(v, default: float = 8.0) -> float:
    try:
        return float(str(v).split()[0])
    except (ValueError, IndexError):
        return default


def texts_of(ops: list) -> list:
    """[(text, box)] of the 2-D shapes a builder's ops drop: where the preview (and so `check` D004) sees each text, from the
    shape's box, its alignment, its margins and its font size."""
    said = {o["shape"]: o["text"] for o in ops if o["kind"] == "set_text"}
    out = []
    for o in ops:
        text = said.get(o.get("ref"), "") if o["kind"] == "drop" else ""
        if not str(text).strip():
            continue
        c = o.get("cells") or {}
        x0, y0, x1, y1 = o["x"] - o["w"] / 2, o["y"] - o["h"] / 2, o["x"] + o["w"] / 2, o["y"] + o["h"] / 2
        lm, rm, tm, bm = (_pt(c.get(k), 0.03) for k in ("LeftMargin", "RightMargin", "TopMargin", "BottomMargin"))
        h, va = int(_pt(c.get("Para.HorzAlign"), 1)), int(_pt(c.get("VerticalAlign"), 1))
        x = {0: x0 + lm, 1: (x0 + x1) / 2, 2: x1 - rm}.get(h, (x0 + x1) / 2)
        y = {0: y1 - tm, 1: (y0 + bm + y1 - tm) / 2, 2: y0 + bm}.get(va, (y0 + y1) / 2)
        out.append((text, text_box(x, y, text, _pt(c.get("Char.Size")), {0: "start", 1: "middle", 2: "end"}.get(h, "middle"),
                                   {0: "top", 1: "middle", 2: "bottom"}.get(va, "middle"))))
    return out


def from_ops(ops: list) -> Picture:
    """The picture a builder's ops draw (routes: fixed). An edge's key is its place among the edge connectors (= its index in
    the spec), a port wire's "port:<id>"."""
    ref = {o["ref"]: o for o in ops if "ref" in o}
    said = {o["shape"]: o["text"] for o in ops if o["kind"] == "set_text"}
    page = next(((o["width"], o["height"]) for o in ops if o["kind"] == "set_page_size"), (0.0, 0.0))
    boxes, holders, port_at = {}, {}, {}
    for o in ops:
        d = o.get("data") or {}
        if o["kind"] != "drop" or "BkKind" not in d:
            continue
        r = (round(o["x"] - o["w"] / 2, 4), round(o["y"] - o["h"] / 2, 4), o["w"], o["h"])
        if d["BkKind"] in ("block", "outside"):
            boxes[d["BkId"]] = r
        elif d["BkKind"] in ("frame", "container"):
            holders[d["BkId"]] = r
        elif d["BkKind"] == "port" and d.get("BkTo"):
            port_at[f"port:{d['BkId']}"] = d.get("BkAt")
    port_at = {k: v for k, v in port_at.items() if v in holders}
    edge_no = {o["ref"]: n for n, o in enumerate(o for o in ops if o["kind"] == "connect" and not (o.get("data") or {}).get("BkPort"))}
    wires, labels = {}, {}
    for o in ops:
        if o["kind"] != "route":
            continue
        c = ref[o["shape"]]
        pts = [tuple(p) for p in o["points"]]
        if c["data"].get("BkPort"):
            wires[f"port:{c['data']['BkPort']}"] = pts
            continue
        i = edge_no[c["ref"]]
        wires[i] = pts
        if o.get("label_at"):
            labels[i] = (said.get(c["ref"], ""), _pt((c.get("cells") or {}).get("Char.Size")), tuple(o["label_at"]))
    return Picture(Static(page, boxes, holders, texts_of(ops), port_at), wires, labels)


# ---------------------------------------------------------------- measuring
def _over(a, q, tol: float = 0.0) -> bool:          # rects (x, y, w, h)
    return a[0] < q[0] + q[2] - tol and q[0] < a[0] + a[2] - tol and a[1] < q[1] + q[3] - tol and q[1] < a[1] + a[3] - tol


def _seg_hits(a, b, r) -> bool:
    """Does the axis-parallel segment a-b enter rect r = (x, y, w, h)?"""
    return min(a[0], b[0]) < r[0] + r[2] and max(a[0], b[0]) > r[0] and min(a[1], b[1]) < r[1] + r[3] and max(a[1], b[1]) > r[1]


def _inside(r, k, tol: float = 1e-6) -> bool:       # rect r inside rect k, edges included
    return r[0] >= k[0] - tol and r[1] >= k[1] - tol and r[0] + r[2] <= k[0] + k[2] + tol and r[1] + r[3] <= k[1] + k[3] + tol


def route_len(pts) -> float:
    return sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(pts, pts[1:]))


def bends(pts) -> int:
    return max(0, len(pts) - 2)


def jogs(pts) -> int:
    """Pieces shorter than SHORT."""
    return sum(1 for a, b in zip(pts, pts[1:]) if abs(a[0] - b[0]) + abs(a[1] - b[1]) < SHORT - 1e-6)


def crossings(pic: Picture) -> int:
    """Proper crossings of the page's wires: a horizontal piece of one through a vertical piece of another."""
    hs, vs = [], []
    for k, pts in pic.wires.items():
        for a, b in zip(pts, pts[1:]):
            if abs(a[1] - b[1]) < 1e-9 and abs(a[0] - b[0]) > 1e-9:
                hs.append((k, a[1], min(a[0], b[0]), max(a[0], b[0])))
            elif abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) > 1e-9:
                vs.append((k, a[0], min(a[1], b[1]), max(a[1], b[1])))
    return sum(1 for k, y, x0, x1 in hs for j, x, y0, y1 in vs if j != k and x0 + 1e-6 < x < x1 - 1e-6 and y0 + 1e-6 < y < y1 - 1e-6)


def side_of(rect, p, tol: float = 1e-6):
    """(side W|E|S|N, place along it) of a point on the outline of rect (x, y, w, h); None when it is not on it."""
    x, y, w, h = rect
    if abs(p[0] - x) < tol and y - tol <= p[1] <= y + h + tol:
        return "W", p[1]
    if abs(p[0] - x - w) < tol and y - tol <= p[1] <= y + h + tol:
        return "E", p[1]
    if abs(p[1] - y) < tol and x - tol <= p[0] <= x + w + tol:
        return "S", p[0]
    if abs(p[1] - y - h) < tol and x - tol <= p[0] <= x + w + tol:
        return "N", p[0]
    return None


def ends(pic: Picture) -> list:
    """[(wire key, 0 | -1, box id, side, place along the side)] for every wire end that stands on a block / outside box."""
    out = []
    for k, pts in pic.wires.items():
        for n in (0, -1):
            for bid, r in pic.static.boxes.items():
                s = side_of(r, pts[n])
                if s:
                    out.append((k, n, bid, s[0], s[1]))
                    break
    return out


def home(pic: Picture, key):
    """The rect a wire belongs in: a `to` port's `at`; else the smallest holder (container, frame) that holds both boxes its
    ends stand on. None when there is none."""
    st = pic.static
    if key in st.port_at:
        return st.holders[st.port_at[key]]
    mine = [st.boxes[bid] for k, _, bid, _, _ in ends(pic) if k == key]
    if len(mine) < 2:
        return None
    ks = [k for k in st.holders.values() if all(_inside(r, k) for r in mine)]
    return min(ks, key=lambda k: k[2] * k[3]) if ks else None


def kept_in(pic: Picture, key, k) -> bool:
    """The wire lies inside rect k (a port's wire: all of it but its end on the symbol, which stands outside)."""
    pts = pic.wires[key]
    if key in pic.static.port_at:
        a, z = k[0] <= pts[0][0] <= k[0] + k[2] and k[1] <= pts[0][1] <= k[1] + k[3], k[0] <= pts[-1][0] <= k[0] + k[2] and k[1] <= pts[-1][1] <= k[1] + k[3]
        pts = pts[1:] if (z and not a) else pts[:-1] if (a and not z) else pts
    return all(k[0] - 1e-6 <= q[0] <= k[0] + k[2] + 1e-6 and k[1] - 1e-6 <= q[1] <= k[1] + k[3] + 1e-6 for q in pts)


def label_home(pic: Picture, key):
    """The smallest holder a label's text block lies in; the page when in none; None when it is not even on the page."""
    r = pic.rect(key)
    ks = [k for k in pic.static.holders.values() if _inside(r, k)]
    if ks:
        return min(ks, key=lambda k: k[2] * k[3])
    page = (0.0, 0.0, pic.static.page[0], pic.static.page[1])
    return page if _inside(r, page) else None


def measure(pic: Picture, labels: bool = True, wires: bool = True) -> dict:
    """`labels`: every count of COUNTS as the list of what is counted. `wires`: `d004` {(wire key, text number)}, `check_d004`
    (the pieces `check` warns about) and `crossings`."""
    st = pic.static
    out: dict = {}
    if labels:
        keys = list(pic.labels)
        solid = list(st.boxes.values())
        rs = {i: pic.rect(i) for i in keys}                  # whole text blocks
        ts = {i: pic.rect(i, "text") for i in keys}
        cs = {i: pic.box(i, "check") for i in keys if pic.labels[i][0].strip()}
        blocks = [(r[0], r[1], r[0] + r[2], r[1] + r[3]) for r in solid]
        out.update({
            "on_block": [i for i in keys if any(_over(rs[i], q, 0.02) for q in solid)],
            "overlap": [(i, j) for n, i in enumerate(keys) for j in keys[n + 1:] if _over(rs[i], rs[j])],
            "touch": [(i, j) for n, i in enumerate(keys) for j in keys[n + 1:]
                      if _over((rs[i][0], rs[i][1] - 0.01, rs[i][2], rs[i][3] + 0.02), rs[j])],
            "under": [(i, k) for i in keys for k, pts in pic.wires.items() if k != i and any(_seg_hits(a, b, ts[i]) for a, b in zip(pts, pts[1:]))],
            "on_text": [i for i in cs if any(hit(cs[i], b) for _, b in st.texts)],
            "check_on_block": [i for i in cs if any(label_on_block(cs[i], b) for b in blocks)],
            "check_under": [i for i in cs if any(k != i and label_under(cs[i], pts) for k, pts in pic.wires.items())],
        })
        clash = [(i, j, labels_clash(cs[i], cs[j])) for n, i in enumerate(cs) for j in list(cs)[n + 1:]]
        out["check_overlap"] = [(i, j) for i, j, c in clash if c == "overlap"]
        out["check_close"] = [(i, j) for i, j, c in clash if c == "close"]
    if wires:
        cut = {(k, n): len(through_text(pts, b)) for k, pts in pic.wires.items() for n, (_, b) in enumerate(st.texts)}
        out["d004"] = {kn for kn, n in cut.items() if n}
        out["check_d004"] = sum(cut.values())               # `check` warns once for each piece
        out["crossings"] = crossings(pic)
    return out


def check_counts(pic: Picture) -> tuple:
    """(errors, warnings) `check` reports of this page's labels and wires: D011 label on a block; D011 label under a wire, two
    labels overlapping or too close, D004 a wire through a text."""
    m = measure(pic)
    return len(m["check_on_block"]), len(m["check_under"]) + len(m["check_overlap"]) + len(m["check_close"]) + m["check_d004"]


def _name(pic: Picture, key) -> str:
    return f"wire {key}" if key not in pic.labels else f"edge {key} ({pic.labels[key][0]})"


def route_faults(new: Picture, orig: Picture, key) -> list:
    """Why wire `key` of `new` is a worse route than the one the router first gave it (`orig`)."""
    out, pts, was = [], new.wires[key], orig.wires[key]
    k = home(orig, key)
    if k is not None and kept_in(orig, key, k) and not kept_in(new, key, k):
        out.append(f"{_name(new, key)} leaves the container it was routed in")
    page = (0.0, 0.0, new.static.page[0], new.static.page[1])
    if not all(page[0] - 1e-6 <= q[0] <= page[2] + 1e-6 and page[1] - 1e-6 <= q[1] <= page[3] + 1e-6 for q in pts):
        out.append(f"{_name(new, key)} leaves the page")
    a, b = route_len(pts), route_len(was)
    if a > b * LONGER + 1e-6 or a > b + MORE_IN + 1e-6:
        out.append(f"{_name(new, key)} is {a:.2f} in long, was {b:.2f} in (at most {LONGER:g} x and + {MORE_IN:g} in)")
    if jogs(pts) > jogs(was):
        out.append(f"{_name(new, key)} has a piece shorter than {SHORT:g} in")
    es, old = ends(new), {(n, bid, s): t for k2, n, bid, s, t in ends(orig) if k2 == key}
    for k2, n, bid, s, t in es:
        if k2 != key or abs(old.get((n, bid, s), 1e9) - t) < 1e-6:
            continue                                     # an end that stands where it stood is not judged again
        near = [o for o in es if o[0] != key and o[2] == bid and o[3] == s and abs(o[4] - t) < END_GAP - 1e-6]
        if near:
            out.append(f"{_name(new, key)}: an end on side {s} of {bid} stands {abs(near[0][4] - t):.2f} in from the end of wire {near[0][0]}")
    return out


def side_changes(new: Picture, orig: Picture) -> list:
    """[(wire key, box id, side it was on, side it is on)] for every wire end that stands on another side of its box than in `orig`."""
    was = {(k, n): (bid, s) for k, n, bid, s, _ in ends(orig)}
    return [(k, bid, was[(k, n)][1], s) for k, n, bid, s, _ in ends(new) if (k, n) in was and was[(k, n)] != (bid, s)]


def label_faults(new: Picture, orig: Picture) -> list:
    """Labels of `new` that left the page or the container their original (in `orig`) stood in."""
    out = []
    for i in new.labels:
        if i not in orig.labels or new.labels[i][2] == orig.labels[i][2]:
            continue
        k = label_home(orig, i)
        if k is not None and not _inside(new.rect(i), k):
            where = "the page" if label_home(new, i) is None else "the container it stood in"
            out.append(f"label of edge {i} ({new.labels[i][0]}) leaves {where}")
    return out


def worse(new: Picture, old: Picture, orig: Picture = None, labels: bool = True) -> list:
    """Why `new` is a worse picture than `old`; [] when it is not. `orig`: the picture before any wire gave way (the routes the
    router first drew, the labels as first placed), against which a route's length, its container and a label's container are
    judged; `old` when not given. `labels` False: the wires only (the labels are not placed yet)."""
    orig = orig or old
    a, b = measure(new, labels), measure(old, labels)
    out = [f"{name}: {len(b[name])} -> {len(a[name])}" for name in COUNTS if labels and len(a[name]) > len(b[name])]
    for k, n in sorted(a["d004"] - b["d004"], key=str):
        out.append(f"{_name(new, k)} runs through text {new.static.texts[n][0]!r}")
    if a["check_d004"] > b["check_d004"]:
        out.append(f"pieces of wire through a text: {b['check_d004']} -> {a['check_d004']}")
    if a["crossings"] > b["crossings"]:
        out.append(f"wire crossings: {b['crossings']} -> {a['crossings']}")
    for k in new.wires:
        if k in old.wires and list(new.wires[k]) != list(old.wires[k]):
            out += route_faults(new, orig, k)
    return out + (label_faults(new, orig) if labels else [])


def fewer_under(new: Picture, old: Picture) -> bool:
    """Fewer labels under a wire: what a wire gives way for."""
    return len(measure(new, wires=False)["under"]) < len(measure(old, wires=False)["under"])
