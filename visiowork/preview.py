"""Preview a page as SVG / PNG without Visio or LibreOffice: an APPROXIMATION drawn from the document model (issue #26 item 7).

A .vsdx generated with `--via vsdx` holds the formulas Visio evaluates on open, and an agent in a container cannot open Visio. The
preview does not replay Visio's geometry (LibreOffice draws the stored one: `visiowork render`, a second opinion where it is installed). It draws what the page means, from what the generator wrote and what the model can compute:

* schematic: Module containers dashed and tinted by DomainColor (theme `domains`), domain regions / black boxes / text boxes from their
  own cells, ports as arrow tags and parts (gates, flip-flops, sync cells) as simple glyphs in their domain colour with their Inst,
  junction dots, net labels (`style: label`: a stub and a name tag at every pin), and every connector (drawn over the parts, as in Visio) routed orthogonally between the connection points it is glued to (a Visio-saved file's own route
  is used when it really starts and ends there);
* waveform: each lane's blocks laid out from the lane's Period / Phase and its diagram's Unit / NameCol (a generated file caches the
  master's block size), levels / clocks / data hexagons / x, the lead before a phase, names right-aligned in the lane colour, group
  labels with the dashed separator, spans behind the lanes (between the blocks they are glued to, at their exact Start / End times
  when they carry them), edges as arrows.

Fonts, exact master outlines, line jumps and Visio's own connector routing are not reproduced; every image says it is a preview.
SVG needs nothing; PNG needs Pillow."""
from __future__ import annotations

import math
import re
from html import escape

from visiowork.model import is_leader, span_label_shape, wave_label
from visiowork.textw import line_w, text_w
from visiowork.wave.struct import frame_box
from visiowork.vsdx.effective import load
from visiowork.vsdx.read import _values, read
from visiowork.vsdx.view import ShapeView
from visiowork.vsdx.xml import V

FOOTER = "visiowork preview: an approximation drawn from the document model, not rendered by Visio"
FONT = "Microsoft JhengHei, Noto Sans CJK TC, WenQuanYi Zen Hei, DejaVu Sans, sans-serif"
EDGE_COLOR = "#c00000"
_LEVEL_LO, _LEVEL_HI = "0lLd", "1hHu"


def _hex(rgb: str) -> str:
    """"RGB(20,80,190)" / "#1450be" -> "#1450be"."""
    m = re.fullmatch(r"\s*RGB\((\d+),\s*(\d+),\s*(\d+)\)\s*", rgb or "")
    if m:
        return "#" + "".join(f"{int(v):02x}" for v in m.groups())
    return (rgb or "").lower()


def _num(v, d=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _g(s, key: str, default: str = "") -> str:
    k = key.lower()
    for n, v in s.data.items():
        if n.lower() == k:
            return (v or "").strip()
    return default


class Scene:
    """Drawing primitives in page inches (y up). Each item: k = rect | poly | circle | text, plus a `tag` naming what it shows."""

    def __init__(self, width: float, height: float) -> None:
        self.width, self.height = width, height
        self.items: list = []

    def add(self, **kw) -> dict:
        self.items.append(kw)
        return kw

    def text(self, x, y, s, size=8.0, color="#000000", anchor="start", valign="middle", tag="text", **kw) -> dict:
        return self.add(k="text", x=x, y=y, s=s, size=size, color=color, anchor=anchor, valign=valign, tag=tag, **kw)

    # ---- extent
    def bounds(self) -> tuple:
        xs, ys = [0.0, self.width], [0.0, self.height]
        for p in self.items:
            if p["k"] == "rect":
                xs += [p["x0"], p["x1"]]
                ys += [p["y0"], p["y1"]]
            elif p["k"] == "poly":
                xs += [q[0] for q in p["pts"]]
                ys += [q[1] for q in p["pts"]]
            elif p["k"] == "circle":
                xs += [p["cx"] - p["r"], p["cx"] + p["r"]]
                ys += [p["cy"] - p["r"], p["cy"] + p["r"]]
        return min(xs) - 0.2, min(ys) - 0.45, max(xs) + 0.2, max(ys) + 0.2

    # ---- SVG
    def to_svg(self, scale: float = 72.0) -> str:
        x0, y0, x1, y1 = self.bounds()
        W, H = (x1 - x0) * scale, (y1 - y0) * scale

        def X(x):
            return f"{(x - x0) * scale:.2f}"

        def Y(y):
            return f"{(y1 - y) * scale:.2f}"

        def stroke(p):
            if not p.get("stroke"):
                return 'stroke="none"'
            w = max(_num(p.get("w"), 1.0), 0.25)
            dash = f' stroke-dasharray="{4 * w:.1f},{3 * w:.1f}"' if p.get("dash") else ""
            return f'stroke="{p["stroke"]}" stroke-width="{w:.2f}"{dash}'

        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.2f} {H:.2f}">',
               f"<title>{escape(FOOTER)}</title>", f'<rect x="0" y="0" width="{W:.2f}" height="{H:.2f}" fill="#ffffff"/>']
        for p in self.items:
            k = p["k"]
            fill = p.get("fill") or "none"
            op = f' fill-opacity="{p["opacity"]}"' if p.get("opacity") is not None else ""
            if k == "rect":
                out.append(f'<rect x="{X(p["x0"])}" y="{Y(p["y1"])}" width="{(p["x1"] - p["x0"]) * scale:.2f}" '
                           f'height="{(p["y1"] - p["y0"]) * scale:.2f}" fill="{fill}"{op} {stroke(p)}/>')
            elif k == "poly" and len(p["pts"]) < 2:
                continue                            # a record without a drawing (a data block: its bus segment is drawn)
            elif k == "poly":
                pts = " ".join(f"{X(a)},{Y(b)}" for a, b in p["pts"])
                tagname = "polygon" if p.get("closed") else "polyline"
                out.append(f'<{tagname} points="{pts}" fill="{fill if p.get("closed") else "none"}"{op} {stroke(p)} '
                           f'stroke-linejoin="round"/>')
                if p.get("arrow"):
                    out.append(self._svg_arrow(p, X, Y))
            elif k == "circle":
                out.append(f'<circle cx="{X(p["cx"])}" cy="{Y(p["cy"])}" r="{p["r"] * scale:.2f}" fill="{fill}" {stroke(p)}/>')
            elif k == "text":
                lines = str(p["s"]).split("\n")
                lh = p["size"] * 1.2
                n = len(lines)
                base = {"top": p["size"], "middle": p["size"] * 0.35 - (n - 1) * lh / 2, "bottom": -(n - 1) * lh}[p["valign"]]
                for i, ln in enumerate(lines):
                    y = (y1 - p["y"]) * scale + base + i * lh
                    out.append(f'<text x="{X(p["x"])}" y="{y:.2f}" font-family="{FONT}" font-size="{p["size"]:.1f}" '
                               f'fill="{p["color"]}" text-anchor="{p["anchor"]}">{escape(ln)}</text>')
        out.append(f'<text x="4" y="{H - 5:.0f}" font-family="{FONT}" font-size="8" fill="#888888">{escape(FOOTER)}</text>')
        out.append("</svg>")
        return "\n".join(out)

    @staticmethod
    def _svg_arrow(p, X, Y) -> str:
        (ax, ay), (bx, by) = p["pts"][-2], p["pts"][-1]
        pts = _arrow_head(ax, ay, bx, by)
        return f'<polygon points="{" ".join(f"{X(a)},{Y(b)}" for a, b in pts)}" fill="{p["stroke"]}" stroke="none"/>'

    # ---- PNG
    def to_png(self, path: str, dpi: float = 100.0) -> None:
        from PIL import Image, ImageDraw     # optional dependency (pip install Pillow)
        x0, y0, x1, y1 = self.bounds()
        dpi = min(dpi, 6000 / max(x1 - x0, 1e-6), 6000 / max(y1 - y0, 1e-6))
        W, H = int((x1 - x0) * dpi) + 1, int((y1 - y0) * dpi) + 1
        img = Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(img, "RGBA")

        def P(x, y):
            return ((x - x0) * dpi, (y1 - y) * dpi)

        def lw(p):
            # a wire / lane line is at least 2 px: a 1 px coloured line loses its hue when a viewer scales the page down
            floor = 2 if p.get("tag") in ("wire", "cell", "lead", "edge") else 1
            return max(floor, round(_num(p.get("w"), 1.0) / 72 * dpi))

        def line(pts, p):
            if not p.get("stroke"):
                return
            if p.get("dash"):
                for a, b in zip(pts, pts[1:]):
                    for seg in _dashes(a, b, 4 * lw(p) + 2, 3 * lw(p) + 2):
                        d.line(seg, fill=p["stroke"], width=lw(p))
            else:
                d.line(pts, fill=p["stroke"], width=lw(p), joint="curve")

        def rgba(c, op):
            c = c.lstrip("#")
            return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) + (int(255 * (1.0 if op is None else op)),)

        for p in self.items:
            k = p["k"]
            if k == "rect":
                pts = [P(p["x0"], p["y1"]), P(p["x1"], p["y1"]), P(p["x1"], p["y0"]), P(p["x0"], p["y0"]), P(p["x0"], p["y1"])]
                if p.get("fill"):
                    d.polygon(pts[:4], fill=rgba(p["fill"], p.get("opacity")))
                line(pts, p)
            elif k == "poly" and len(p["pts"]) < 2:
                continue
            elif k == "poly":
                pts = [P(*q) for q in p["pts"]]
                if p.get("closed"):
                    if p.get("fill"):
                        d.polygon(pts, fill=rgba(p["fill"], p.get("opacity")))
                    pts = pts + pts[:1]
                line(pts, p)
                if p.get("arrow"):
                    (ax, ay), (bx, by) = p["pts"][-2], p["pts"][-1]
                    d.polygon([P(*q) for q in _arrow_head(ax, ay, bx, by)], fill=p["stroke"])
            elif k == "circle":
                cx, cy = P(p["cx"], p["cy"])
                r = p["r"] * dpi
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=p.get("fill"), outline=p.get("stroke"))
            elif k == "text":
                font = _font(p["size"] / 72 * dpi)
                lines = str(p["s"]).split("\n")
                lh = p["size"] / 72 * dpi * 1.2
                x, y = P(p["x"], p["y"])
                n = len(lines)
                top = {"top": y, "middle": y - n * lh / 2, "bottom": y - n * lh}[p["valign"]]
                anc = {"start": "la", "middle": "ma", "end": "ra"}[p["anchor"]]
                for i, ln in enumerate(lines):
                    d.text((x, top + i * lh), ln, fill=p["color"], font=font, anchor=anc)
        d.text((4, H - 14), FOOTER, fill="#888888", font=_font(11))
        img.save(path)


_FONTS: dict = {}
_FONT_FILES = ("C:/Windows/Fonts/msjh.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
               "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
               "C:/Windows/Fonts/arial.ttf", "/Library/Fonts/Arial Unicode.ttf")


def _font(px: float):
    from PIL import ImageFont
    px = max(6, int(round(px)))
    if px not in _FONTS:
        for f in _FONT_FILES:
            try:
                _FONTS[px] = ImageFont.truetype(f, px)
                break
            except OSError:
                continue
        else:
            _FONTS[px] = ImageFont.load_default(size=px)
    return _FONTS[px]


def _dashes(a, b, on, off):
    (ax, ay), (bx, by) = a, b
    L = math.hypot(bx - ax, by - ay)
    if L == 0:
        return []
    ux, uy = (bx - ax) / L, (by - ay) / L
    out, t = [], 0.0
    while t < L:
        e = min(t + on, L)
        out.append([(ax + ux * t, ay + uy * t), (ax + ux * e, ay + uy * e)])
        t = e + off
    return out


def _arrow_head(ax, ay, bx, by, size=0.08):
    L = math.hypot(bx - ax, by - ay) or 1.0
    ux, uy = (bx - ax) / L, (by - ay) / L
    return [(bx, by), (bx - size * ux + size * 0.4 * uy, by - size * uy - size * 0.4 * ux),
            (bx - size * ux - size * 0.4 * uy, by - size * uy + size * 0.4 * ux)]


# ------------------------------------------------------------------------------------------------ the page
class _Page:
    def __init__(self, src, page: int) -> None:
        doc = read(src, page)
        if not doc.pages:
            raise ValueError(f"page {page} does not exist")
        self.pg = doc.pages[0]
        self.pkg = load(src)            # the same parse as read() above
        _p, root = self.pkg.pages[page - 1]
        box = root.find(V + "Shapes")
        self.el = {int(s.get("ID")): s for s in (box.findall(V + "Shape") if box is not None else [])}
        self._vals: dict = {}

    def vals(self, sid: int) -> dict:
        if sid not in self._vals:
            el = self.el[sid]
            self._vals[sid] = _values(self.pkg, el, el.get("Master"))
        return self._vals[sid]

    def cell(self, sid: int, key: str, default=None):
        v = self.vals(sid).get(key)
        return default if v is None else v

    def cp_xy(self, sid: int, cp):
        """Page position of connection point `cp` of shape sid (named row, or X<n> = row n); the shape centre when unknown."""
        s = self.pg.shapes[sid]
        x0, y0, x1, y1 = s.bbox()
        if cp:
            el = self.el[sid]
            m = self.pkg.masters[el.get("Master")][2] if el.get("Master") is not None else None
            view = ShapeView(None, el, m)
            keys = [cp]
            mm = re.fullmatch(r"X(\d+)", cp)
            if mm:
                keys = [f"Row_{mm.group(1)}"]
            for k in keys:
                try:
                    return x0 + float(view.value(f"connections.{k}.X")), y0 + float(view.value(f"connections.{k}.Y"))
                except Exception:      # noqa: BLE001 - an unevaluable formula falls back to the cached value
                    pass
            for k, v in self.vals(sid).items():
                parts = k.split("/")
                if len(parts) == 3 and parts[0] == "Connection" and parts[1].lower() == cp.lower() and parts[2] == "X":
                    return x0 + _num(v), y0 + _num(self.vals(sid).get(f"Connection/{parts[1]}/Y"))
        return (x0 + x1) / 2, (y0 + y1) / 2

    def cp_dir(self, sid: int, cp) -> tuple:
        if not cp:
            return 0.0, 0.0
        v = self.vals(sid)
        for k in v:
            parts = k.split("/")
            if len(parts) == 3 and parts[0] == "Connection" and parts[1].lower() == cp.lower() and parts[2] == "DirX":
                return _num(v[k]), _num(v.get(f"Connection/{parts[1]}/DirY"))
        return 0.0, 0.0


def _schem_theme():
    from visiowork.schem.build import theme
    return theme()


def _domain(key: str) -> tuple:
    """(line, fill) hex of a DomainColor key ('' / unknown = none)."""
    doms = {d["key"]: d for d in _schem_theme()["domains"]}
    d = doms.get(key or "none", doms["none"])
    return _hex(d["rgb"]), _hex(d["fill"])


def scene(src, page: int = 1) -> Scene:
    """The preview of page `page` (1-based) of a .vsdx (path or bytes)."""
    P = _Page(src, page)
    pg = P.pg
    sc = Scene(pg.width, pg.height)
    shapes = pg.shapes
    lane_ids = {c.id for c in pg.containers.values() if c.id in shapes and "Lane" in shapes[c.id].data}
    in_lane = {m for c in pg.containers.values() if c.id in lane_ids for m in c.members}
    wave_1d = {"WaveSpan", "WaveEdge"}

    def master(s) -> str:
        return s.master or re.sub(r"\.\d+$", "", s.name or "")

    # 1. module containers, largest first
    mods = [s for s in shapes.values() if master(s) == "Module"]
    for s in sorted(mods, key=lambda s: -s.size[0] * s.size[1]):
        x0, y0, x1, y1 = s.bbox()
        line, fill = _domain(_g(s, "DomainColor"))
        sc.add(k="rect", x0=x0, y0=y0, x1=x1, y1=y1, stroke=line, fill=fill, w=0.75, dash=True, tag="module", label=_g(s, "Title"))
        sc.text(x0 + 0.08, y1 - 0.06, _g(s, "Title") or _g(s, "Inst"), 10, line, valign="top", tag="txt_module")
    # 2. domain regions (behind the module's contents)
    for s in shapes.values():
        if _g(s, "Role").lower() == "region":
            _textbox(P, sc, s, "region")
    # 3. wave groups and spans (behind the lanes)
    lanes = _wave_layout(P, lane_ids)
    cells = {cid: r for ln in lanes for cid, r in ln["cells"].items()}
    lane_of = {cid: ln for ln in lanes for cid in ln["cells"]}
    right = max((r[1] for r in cells.values()), default=0.0)
    for s in shapes.values():
        if master(s) == "WaveHeader":
            x0, y0, x1, y1 = s.bbox()
            col = _hex(_g(s, "Color")) or "#000000"
            v = P.vals(s.id)
            size = _num(v.get("Character/0/Size"), 8 / 72) * 72
            title = _g(s, "Title")
            tw = _num(v.get("TxtWidth"), 0.8)
            cx = x0 + _num(v.get("TxtPinX"), 0.4) - _num(v.get("TxtLocPinX"), tw / 2) + tw / 2
            w = len(title) * size / 72 * 0.6
            align = int(_num(v.get("Paragraph/0/HorzAlign"), 0))
            if align == 2:                                # right-aligned (next to its lanes' names)
                xr = cx + tw / 2 - _num(v.get("RightMargin"), 0.0)
                bx = (xr - w, (y0 + y1) / 2 - size / 72 * 0.6, xr, (y0 + y1) / 2 + size / 72 * 0.6)
                sc.text(xr, (y0 + y1) / 2, title, size, col, "end", tag="group", label=title, box=bx, sid=s.id)
            else:
                xl = cx - tw / 2 + _num(v.get("LeftMargin"), 0.05)
                bx = (xl, (y0 + y1) / 2 - size / 72 * 0.6, xl + w, (y0 + y1) / 2 + size / 72 * 0.6)
                sc.text(xl, (y0 + y1) / 2, title, size, col, tag="group", label=title, box=bx, sid=s.id)
            if _g(s, "Sep") in ("1", "1.0"):
                sc.add(k="poly", pts=[(x0, y1), (max(right, x1 if x1 < right + 1 else right), y1)], stroke="#787878", w=0.75, dash=True,
                       tag="sep")
    ends = {}
    for c in pg.connects:
        ends.setdefault(c.connector_id, {})[c.end] = c
    used_labels: set = set()              # span label shapes drawn with their span
    for s in shapes.values():
        if master(s) == "WaveSpan":
            e = ends.get(s.id, {})
            b, n = e.get("begin"), e.get("end")
            if b is None or n is None or b.to_id not in cells or n.to_id not in cells:
                continue
            rb, rn = cells[b.to_id], cells[n.to_id]
            x0, x1 = rb[0], rn[1]
            t0, t1 = _g(s, "Start"), _g(s, "End")        # exact times (an end inside a cell): x = name column + t * Unit of its lane
            if t0:
                lb = lane_of[b.to_id]
                x0 = lb["x_name"] + _num(t0) * lb["unit"]
            if t1:
                ln_ = lane_of[n.to_id]
                x1 = ln_["x_name"] + _num(t1) * ln_["unit"]
            from visiowork.wave.build import span_rgb
            fill = "#" + "".join(f"{v:02x}" for v in span_rgb(_g(s, "Color")))
            lab = wave_label(s, pg)
            stroke, sw = None, 0.75
            if _num(s.style.get("LinePattern"), 0) != 0:   # outlined (0.6.10: a span touching one of its colour), the fill's darker shade
                stroke = "#" + "".join(f"{int(v * 0.7):02x}" for v in span_rgb(_g(s, "Color")))
                sw = _num(s.style.get("LineWeight"), 0.5 / 72) * 72
            sc.add(k="rect", x0=x0, y0=rn[2], x1=x1, y1=rb[3], stroke=stroke, fill=fill, w=sw, tag="span", label=lab)
            # its label: the label shape in front of the page (0.6.8; drawn here, with its span, as before), else the span's own text
            ls = span_label_shape(pg, s)
            ls = ls if ls is not None and (ls.text or "").strip() else None
            if ls is not None:
                used_labels.add(ls.id)
            if lab:
                lay = text_layout(P, ls, lab) if ls is not None else label_layout(P, s, lab)
                if lay is None:
                    sc.text((rb[0] + rn[1]) / 2, rb[3] - 0.02, lab, 7, "#000000", "middle", "top", tag="txt_span")
                else:
                    bx, lines, size = lay
                    sc.text((bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2, "\n".join(lines), size, "#000000", "middle",
                            "middle", tag="txt_span", box=bx, sid=s.id, label=lab, lid=ls.id if ls is not None else s.id)
    # 3b. each waveform diagram's frame (D's own outline, 0.6.9: a thin line, no fill), in front of the spans, behind the lanes
    for s in shapes.values():
        if s.user.get("IsWD") == "1" and _num(s.style.get("LinePattern"), 0) != 0:
            lc = s.style.get("LineColor") if str(s.style.get("LineColor", "")).startswith("#") else None
            if lc:
                x0, y0, x1, y1 = frame_box(pg, s)
                sc.add(k="rect", x0=x0, y0=y0, x1=x1, y1=y1, stroke=lc, fill=None,
                       w=_num(s.style.get("LineWeight"), 0.75 / 72) * 72, tag="frame", sid=s.id)
    # 4. parts, ports, text boxes, junctions
    for s in shapes.values():
        if s.one_d or s.id in lane_ids or s.id in in_lane or master(s) in ("Module", "WaveHeader") or s.user.get("IsWD") == "1":
            continue
        if _g(s, "Role").lower() == "region" or s.id in used_labels:
            continue
        if is_leader(s):                                  # a span label's leader of a page built before 0.6.12 (its ends in Shape Data)
            q = [_num(_g(s, k), math.nan) for k in ("X0", "Y0", "X1", "Y1")]
            if not any(math.isnan(v) for v in q):
                sc.add(k="poly", pts=[(q[0], q[1]), (q[2], q[3])], stroke="#5a5a5a", w=0.5, tag="leader", sid=s.id)
            continue
        m = master(s)
        bk = _g(s, "BkKind")
        if bk == "port" or bk == "boundary" or (bk == "legend" and _g(s, "BkId").endswith(".sample")):
            # a block diagram's port symbol / boundary line / legend line sample: the outline the file stores, in its stored look
            if not _stored_outline(P, sc, s, "blockport" if bk == "port" else bk if bk == "boundary" else "sample"):
                _textbox(P, sc, s, "textbox")
        elif m.startswith("Port"):
            _port(sc, s, m)
        elif m == "junction":
            x0, y0, x1, y1 = s.bbox()
            sc.add(k="circle", cx=(x0 + x1) / 2, cy=(y0 + y1) / 2, r=max((x1 - x0) / 2, 0.03), fill="#000000", stroke="#000000",
                   tag="junction")
        elif m == "Text" or (m not in _PARTS and not m.startswith(("DFF", "SYNC"))):
            if not s.hidden or s.text:
                role = _g(s, "Role").lower()
                _textbox(P, sc, s, {"blackbox": "blackbox", "netlabel": "netlabel"}.get(role, "textbox"))
        else:
            _part(sc, s, m, P)
    # 5. wires over the parts, as Visio draws them: a wire run through a body stays visible
    for s in shapes.values():
        if s.one_d and master(s) not in wave_1d:
            _wire(P, sc, s, ends.get(s.id, {}))
    # 6. lanes and edges
    for ln in lanes:
        _lane(sc, ln)
    for s in shapes.values():
        if master(s) == "WaveEdge" and is_leader(s):     # a span label's leader (0.6.12: a 1-D line glued to the label and the span)
            v = P.vals(s.id)
            q = [_num(v.get(k), math.nan) for k in ("BeginX", "BeginY", "EndX", "EndY")]
            if not any(math.isnan(x) for x in q):
                sc.add(k="poly", pts=[(q[0], q[1]), (q[2], q[3])], stroke="#5a5a5a", w=0.5, tag="leader", sid=s.id)
            continue
        if master(s) == "WaveEdge":
            e = ends.get(s.id, {})
            b, n = e.get("begin"), e.get("end")
            if b is None or b.to_id not in cells:
                continue
            rb = cells[b.to_id]
            rn = cells[n.to_id] if n is not None and n.to_id in cells else rb
            a, z = (rb[0], rb[3]), (rn[0], rn[3])
            v = P.vals(s.id)
            bz = tuple(_num(v.get(k), math.nan) for k in ("BeginX", "BeginY", "EndX", "EndY"))
            pts = None
            if s.verts and len(s.verts) >= 2 and math.dist(s.verts[0], bz[:2]) < 0.01 and math.dist(s.verts[-1], bz[2:]) < 0.01:
                a, z = tuple(s.verts[0]), tuple(s.verts[-1])     # the stored route (as saved, consistent): each end at its mark
                pts = [tuple(q) for q in s.verts]                # every leg of an elbow
            arrow = ">" in _g(s, "Arrow")
            col = _hex(v.get("LineColor"))                         # the arrow's stored colour (an annotation colour no lane uses)
            col = col if col.startswith("#") else EDGE_COLOR
            tcol = _hex(v.get("Character/0/Color"))
            tcol = tcol if tcol.startswith("#") else col
            lab = wave_label(s, pg)
            sc.add(k="poly", pts=pts or [a, z], stroke=col, w=1.0, arrow=arrow and a != z, tag="edge", label=lab,
                   x0=a[0], y0=a[1], sid=s.id)
            if lab:
                lay = label_layout(P, s, lab)
                if lay is None:
                    sc.text((a[0] + z[0]) / 2, (a[1] + z[1]) / 2 + 0.03, lab, 7, tcol, "middle", "bottom",
                            tag="txt_edge")
                else:
                    bx, lines, size = lay
                    sc.text((bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2, "\n".join(lines), size, tcol, "middle",
                            "middle", tag="txt_edge", box=bx, sid=s.id, label=lab)
    return sc


def label_layout(P: "_Page", s, text: str):
    """(page box (x0, y0, x1, y1), lines, size in pt) of a 1-D shape's label from its STORED cells (TxtPin / TxtWidth / TxtHeight in the shape's rotated
    frame, the text kept level by TxtAngle = -Angle): the text's own extent (one line, about 0.55 em a character), centred in its block
    (VerticalAlign middle, the Visio default). None when the cells are missing."""
    v = P.vals(s.id)
    try:
        px, py, lx, ly = (float(v[k]) for k in ("PinX", "PinY", "LocPinX", "LocPinY"))
        tx, ty = float(v["TxtPinX"]), float(v["TxtPinY"])
    except (KeyError, ValueError):
        return None
    a = _num(v.get("Angle"))
    tw, th = _num(v.get("TxtWidth")), _num(v.get("TxtHeight"))
    tlx, tly = _num(v.get("TxtLocPinX"), tw / 2), _num(v.get("TxtLocPinY"), th / 2)
    ta = _num(v.get("TxtAngle"))
    ox, oy = tw / 2 - tlx, th / 2 - tly                        # the block's centre from its TxtPin, in the text's frame
    cx = tx + ox * math.cos(ta) - oy * math.sin(ta)
    cy = ty + ox * math.sin(ta) + oy * math.cos(ta)
    dx, dy = cx - lx, cy - ly
    X = px + dx * math.cos(a) - dy * math.sin(a)
    Y = py + dx * math.sin(a) + dy * math.cos(a)
    size = _num(v.get("Character/0/Size"), 8 / 72)
    lines = wrap_lines(text, size * 72, tw, _num(v.get("LeftMargin"), 4 / 72) + _num(v.get("RightMargin"), 4 / 72))
    w = max(text_w(x, size * 72) for x in lines)
    h = size * 1.2 * len(lines)
    return (X - w / 2, Y - h / 2, X + w / 2, Y + h / 2), lines, size * 72


def text_layout(P: "_Page", s, text: str):
    """label_layout of a 2-D text shape (a span's label shape, 0.6.8): its text block is the shape's box (centred on its pin, as wide
    as the shape), unrotated."""
    v = P.vals(s.id)
    x0, y0, x1, y1 = s.bbox()
    tw = x1 - x0
    size = _num(v.get("Character/0/Size"), 8 / 72)
    lines = wrap_lines(text, size * 72, tw, _num(v.get("LeftMargin"), 4 / 72) + _num(v.get("RightMargin"), 4 / 72))
    w = max(text_w(x, size * 72) for x in lines)
    h = size * 1.2 * len(lines)
    X, Y = (x0 + x1) / 2, (y0 + y1) / 2
    return (X - w / 2, Y - h / 2, X + w / 2, Y + h / 2), lines, size * 72


def wrap_lines(text: str, size_pt: float, width: float, pad: float = 2 * 4 / 72) -> list:
    """The lines a text block `width` inches wide (`pad`: its left + right margins) shows `text` in at `size_pt` (visiowork.textw's
    estimate): every explicit line break (0.6.12: a label drawn on two lines), and in each line words wrapped greedily when it does not
    fit (a label of a page built before 0.6.12, whose block was narrower than its text)."""
    out = []
    for para in re.split(r"\r\n|\r|\n|\v|\u2028", text):
        if not width or line_w(para, size_pt) + pad <= width + 0.01 or " " not in para:
            out.append(para)
            continue
        cur = ""
        for word in para.split(" "):
            nxt = f"{cur} {word}" if cur else word
            if cur and line_w(nxt, size_pt) + pad > width + 0.01:
                out.append(cur)
                cur = word
            else:
                cur = nxt
        out.append(cur)
    return out


def label_box(P: "_Page", s, text: str):
    """The page box (x0, y0, x1, y1) of a 1-D shape's label (see label_layout); None when its cells are missing."""
    lay = label_layout(P, s, text)
    return None if lay is None else lay[0]


def _arc3(p0, pc, p1, n=12) -> list:
    """Points of the circular arc from p0 through pc to p1 (a straight line when the three are collinear)."""
    (ax, ay), (bx, by), (cx, cy) = p0, pc, p1
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [p1]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.dist((ux, uy), p0)
    t0, tm, t1 = (math.atan2(q[1] - uy, q[0] - ux) for q in (p0, pc, p1))

    def norm(t):
        return (t - t0) % (2 * math.pi)
    sweep = norm(t1)
    if norm(tm) > sweep:                       # pc lies on the other way round
        sweep -= 2 * math.pi
    return [(ux + r * math.cos(t0 + sweep * i / n), uy + r * math.sin(t0 + sweep * i / n)) for i in range(1, n + 1)]


def _ell_arc(p0, row) -> list:
    """An EllipticalArcTo row (X, Y end; A, B a point on the arc; C the major axis angle; D major / minor): the circle arc through the
    three points in the frame where the ellipse is a circle, mapped back."""
    c, d = _num(row.get("C")), _num(row.get("D"), 1.0) or 1.0
    cs, sn = math.cos(c), math.sin(c)

    def fwd(q):                                # rotate by -C, squeeze the major axis by 1/D
        x, y = q[0] * cs + q[1] * sn, -q[0] * sn + q[1] * cs
        return x / d, y

    def back(q):
        x, y = q[0] * d, q[1]
        return x * cs - y * sn, x * sn + y * cs
    pts = _arc3(fwd(p0), fwd((_num(row.get("A")), _num(row.get("B")))), fwd((_num(row.get("X")), _num(row.get("Y")))))
    return [back(q) for q in pts]


def _sections(P: "_Page", el, mid) -> list:
    """[(section IX, [(row IX, T)])] of a shape's Geometry sections, the master's rows under the shape's own (row types are not cells)."""
    types: dict = {}
    srcs = []
    if el.get("Master") is not None:
        srcs.append(P.pkg.masters[el.get("Master")][2])
    elif el.get("MasterShape") is not None and mid is not None:
        srcs.append(P.pkg.masters[mid][1][el.get("MasterShape")])
    srcs.append(el)
    for src in srcs:
        for sec in src.findall(V + "Section"):
            if sec.get("N") != "Geometry":
                continue
            for r in sec.findall(V + "Row"):
                if r.get("T"):
                    types.setdefault(sec.get("IX"), {})[r.get("IX")] = r.get("T")
    return [(ix, sorted(rows.items(), key=lambda kv: int(kv[0]))) for ix, rows in sorted(types.items(), key=lambda kv: int(kv[0]))]


def stored_part(P: "_Page", sc: "Scene", s, col: str) -> bool:
    """Draw a part as Visio shows it from the file: every Geometry section whose stored NoShow is 0 (leads, bubbles, enable / QN / set /
    clr pins appear and disappear with the props through it), and every label sub-shape whose stored HideText is 0, with its stored
    text (SET / CLR, QN, EN ...). Closed filled sections are the body (tag `part`), small closed ones bubbles. False: no geometry."""
    el = P.el[s.id]
    v = P.vals(s.id)
    secs = _sections(P, el, None)
    if not secs:
        return False
    (px, py), (w, h) = s.pin, s.size
    lx, ly = s.loc if s.loc is not None else (w / 2, h / 2)
    a = _num(v.get("Angle"))
    fx, fy = _num(v.get("FlipX")) != 0, _num(v.get("FlipY")) != 0

    def page(q, ww=w, hh=h, llx=lx, lly=ly, ppx=px, ppy=py, aa=a):
        x, y = (ww - q[0] if fx else q[0]) - llx, (hh - q[1] if fy else q[1]) - lly
        return ppx + x * math.cos(aa) - y * math.sin(aa), ppy + x * math.sin(aa) + y * math.cos(aa)
    for ix, rows in secs:
        k = f"Geometry[{ix}]"
        if _num(v.get(f"{k}//NoShow")) != 0:
            continue
        nofill, noline = _num(v.get(f"{k}//NoFill")) != 0, _num(v.get(f"{k}//NoLine")) != 0
        paths: list = []
        cur: list = []
        for rk, t in rows:
            row = {c: v.get(f"{k}/{rk}/{c}") for c in ("X", "Y", "A", "B", "C", "D")}
            q = (_num(row["X"]), _num(row["Y"]))
            if t in ("MoveTo", "RelMoveTo"):
                if len(cur) > 1:
                    paths.append(cur)
                cur = [q]
            elif t in ("LineTo", "RelLineTo"):
                cur.append(q)
            elif t == "EllipticalArcTo" and cur:
                cur += _ell_arc(cur[-1], row)
            elif t == "ArcTo" and cur:
                p0, bow = cur[-1], _num(row["A"])
                mx, my, dx, dy = (p0[0] + q[0]) / 2, (p0[1] + q[1]) / 2, q[0] - p0[0], q[1] - p0[1]
                ln = math.hypot(dx, dy) or 1.0
                cur += _arc3(p0, (mx + bow * dy / ln, my - bow * dx / ln), q) if abs(bow) > 1e-9 else [q]
            elif t == "Ellipse":
                cx, cy = q
                ax_, ay_ = _num(row["A"]) - cx, _num(row["B"]) - cy
                bx_, by_ = _num(row["C"]) - cx, _num(row["D"]) - cy
                paths.append([(cx + math.cos(u) * ax_ + math.sin(u) * bx_, cy + math.cos(u) * ay_ + math.sin(u) * by_)
                              for u in (2 * math.pi * i / 24 for i in range(25))])
        if len(cur) > 1:
            paths.append(cur)
        for pts in paths:
            closed = math.dist(pts[0], pts[-1]) < 1e-6
            pg = [page(q) for q in pts]
            xs, ys = [q[0] for q in pg], [q[1] for q in pg]
            small = max(xs) - min(xs) < 0.15 and max(ys) - min(ys) < 0.15
            tag = "bubble" if closed and small else "part" if closed and not nofill else "pinlead"
            item = dict(k="poly", pts=pg, closed=closed, stroke=None if noline else col, w=1.0, tag=tag, sec=int(ix))
            if closed and not nofill:
                item["fill"] = "#ffffff"
            if tag == "part":                  # the body as drawn (D004 / the tests judge text and wires against it)
                item.update(label=_g(s, "Inst"), x0=min(xs), y0=min(ys), x1=max(xs), y1=max(ys))
            sc.add(**item)
    subs = el.find(V + "Shapes")
    for c in (subs.findall(V + "Shape") if subs is not None else []):
        cv = _values(P.pkg, c, el.get("Master"))
        if _num(cv.get("HideText")) != 0:
            continue
        t = c.find(V + "Text")
        if t is None and el.get("Master") is not None and c.get("MasterShape") is not None:
            t = P.pkg.masters[el.get("Master")][1][c.get("MasterShape")].find(V + "Text")
        txt = "".join(t.itertext()).strip() if t is not None else ""
        if t is not None and t.find(V + "fld") is not None and cv.get("Field/0/Value"):
            txt = str(cv["Field/0/Value"])
        if not txt:
            continue
        cx, cy = page((_num(cv.get("PinX")), _num(cv.get("PinY"))))
        cw, clx = _num(cv.get("Width")), _num(cv.get("LocPinX"))   # the label's pin is its anchor: LocPinX 0 / Width*0.5 / Width
        al = int(_num(cv.get("Paragraph/0/HorzAlign"), 0 if clx < 1e-6 else 2 if abs(clx - cw) < 1e-6 else 1))
        size = _num(cv.get("Character/0/Size"), 7 / 72) * 72
        sc.text(cx, cy, txt, size, "#000000", ("start", "middle", "end")[min(max(al, 0), 2)], tag="txt_pin", label=txt)
    return True


def _stored_outline(P: "_Page", sc: "Scene", s, tag: str) -> bool:
    """Draw an unrotated shape's first stored Geometry section as one path in the shape's stored line colour / weight / pattern
    (dashed stays dashed). False when the shape stores no rows."""
    el = P.el[s.id]
    v = P.vals(s.id)
    x0, y0, _, _ = s.bbox()
    rows = [(rk, t) for ix, rs in _sections(P, el, None) if ix == "0" for rk, t in rs]
    pts = []
    for rk, t in rows:
        if t not in ("MoveTo", "LineTo") or v.get(f"Geometry[0]/{rk}/X") is None:
            continue
        pts.append((x0 + _num(v.get(f"Geometry[0]/{rk}/X")), y0 + _num(v.get(f"Geometry[0]/{rk}/Y"))))
    if len(pts) < 2 or _num(v.get("Geometry[0]//NoShow")) != 0:
        return False
    st = s.style
    col = st.get("LineColor") if str(st.get("LineColor", "")).startswith("#") else "#000000"
    pat = _num(st.get("LinePattern"), 1)
    closed = math.dist(pts[0], pts[-1]) < 1e-6
    sc.add(k="poly", pts=pts, closed=closed, stroke=col if pat != 0 else None, w=_num(st.get("LineWeight"), 0.75 / 72) * 72, dash=pat >= 2,
           pattern=int(pat), fill="#ffffff" if closed and tag == "blockport" else None, tag=tag, label=_g(s, "BkId"), sid=s.id)
    return True


# ------------------------------------------------------------------------------------------------ schematic glyphs
_PARTS = ("AND2", "NAND2", "OR2", "NOR2", "XOR2", "XNOR2", "INV", "BUF", "gate", "ff", "sync_cell")


def _textbox(P: _Page, sc: Scene, s, tag: str) -> None:
    x0, y0, x1, y1 = s.bbox()
    st = s.style
    line_on = _num(st.get("LinePattern"), 1) != 0
    fill_on = _num(st.get("FillPattern"), 1) != 0
    lc = st.get("LineColor") if line_on and str(st.get("LineColor", "")).startswith("#") else None
    fc = st.get("FillForegnd") if fill_on and str(st.get("FillForegnd", "")).startswith("#") else None
    if lc or fc:
        sc.add(k="rect", x0=x0, y0=y0, x1=x1, y1=y1, stroke=lc, fill=fc, w=_num(st.get("LineWeight"), 0.75 / 72) * 72,
               dash=_num(st.get("LinePattern"), 1) >= 2, tag=tag, label=s.text)
    if not s.text:
        return
    color = _hex(P.cell(s.id, "Character/0/Color", "#000000"))
    color = color if color.startswith("#") else "#000000"
    size = _num(P.cell(s.id, "Character/0/Size"), 8 / 72) * 72
    h = int(_num(P.cell(s.id, "Paragraph/0/HorzAlign"), 1))
    va = int(_num(P.cell(s.id, "VerticalAlign"), 1))
    lm, rm = _num(P.cell(s.id, "LeftMargin"), 0.03), _num(P.cell(s.id, "RightMargin"), 0.03)
    tm, bm = _num(P.cell(s.id, "TopMargin"), 0.03), _num(P.cell(s.id, "BottomMargin"), 0.03)
    x = {0: x0 + lm, 1: (x0 + x1) / 2, 2: x1 - rm}.get(h, (x0 + x1) / 2)
    y = {0: y1 - tm, 1: (y0 + bm + y1 - tm) / 2, 2: y0 + bm}.get(va, (y0 + y1) / 2)     # middle: of the box inside its margins
    sc.text(x, y, s.text, size, color, {0: "start", 1: "middle", 2: "end"}.get(h, "middle"), {0: "top", 1: "middle", 2: "bottom"}.get(va, "middle"),
            tag="txt_" + tag)


def _port(sc: Scene, s, m: str) -> None:
    if _g(s, "Hidden") in ("1", "1.0") or s.hidden:
        return
    x0, y0, x1, y1 = s.bbox()
    ym = (y0 + y1) / 2
    t = min(_num(s.user.get("T"), 0.1), (x1 - x0) / 3)
    col = _domain(_g(s, "DomainColor"))[0]
    if m == "PortOut":
        pts = [(x0, y0), (x1 - t, y0), (x1, ym), (x1 - t, y1), (x0, y1), (x0 + t, ym)]
    elif m == "PortInOut":
        pts = [(x0 + t, y0), (x1 - t, y0), (x1, ym), (x1 - t, y1), (x0 + t, y1), (x0, ym)]
    else:
        pts = [(x0, y0), (x1 - t, y0), (x1, ym), (x1 - t, y1), (x0, y1)]
    name = _g(s, "Port")
    nc = _g(s, "NC") in ("1", "1.0")
    sc.add(k="poly", pts=pts, closed=True, stroke=col, fill="#ffffff", w=1.0, tag="port", label=name, x0=x0, y0=y0)
    sc.text((x0 + x1) / 2, ym, name + (" NC" if nc else ""), 8, col, "middle", tag="txt_port")


def _inst_name(sc: Scene, s, m: str, inst: str, col: str) -> None:
    """The instance name as Visio shows it: below a flip-flop / gate, above a sync cell; left of a clr label stub (User.InstLeft)."""
    x0, y0, x1, y1 = s.bbox()
    if m.startswith("SYNC") or m == "sync_cell":
        sc.text((x0 + x1) / 2, y1 + 0.04, inst, 8, col, "middle", "bottom", tag="txt_inst")
        return
    # a flip-flop's name moved clear of the wires: User.InstDX right / InstDY down from its side's spot
    dx, dy = _num(str(s.user.get("InstDX") or 0).strip('"'), 0), _num(str(s.user.get("InstDY") or 0).strip('"'), 0)
    x0, x1, y0 = x0 + dx, x1 + dx, y0 - dy
    if not (m.startswith("DFF") or m == "ff"):
        sc.text((x0 + x1) / 2, y0 - 0.1, inst, 8, col, "middle", "top", tag="txt_inst")
    elif str(s.user.get("InstSide") or "").strip('"') == "right":
        sc.text((x0 + x1) / 2 + 0.12, y0 - 0.1, inst, 8, col, "start", "middle", tag="txt_inst")
    elif str(s.user.get("InstSide") or "").strip('"') == "left":
        sc.text((x0 + x1) / 2 - 0.12, y0 - 0.1, inst, 8, col, "end", "middle", tag="txt_inst")
    elif str(s.user.get("InstSide") or "").strip('"') != "below" and s.user.get("InstLeft") == "1":
        sc.text((x0 + x1) / 2 - 0.06, y0 - 0.1, inst, 8, col, "end", "middle", tag="txt_inst")
    else:
        sc.text((x0 + x1) / 2, y0 - 0.1, inst, 8, col, "middle", "top", tag="txt_inst")


def _part(sc: Scene, s, m: str, P: "_Page" = None) -> None:
    x0, y0, x1, y1 = s.bbox()
    w, h = x1 - x0, y1 - y0
    col = _domain(_g(s, "DomainColor"))[0]
    inst = _g(s, "Inst")
    lead = min(_num(s.user.get("Lead"), 0.15), w / 4)
    typ = (_g(s, "Type") or m).upper()
    rec = dict(stroke=col, w=1.0, tag="part", label=inst, x0=x0, y0=y0)
    if P is not None and stored_part(P, sc, s, col):
        if inst:
            _inst_name(sc, s, m, inst, col)
        return
    if m.startswith(("DFF", "SYNC")) or m in ("ff", "sync_cell"):
        sc.add(k="rect", **{**rec, "x0": x0 + lead, "y0": y0}, x1=x1 - lead, y1=y1, fill="#ffffff")
        sync = m.startswith("SYNC") or m == "sync_cell"
        yd = y1 - (0.2 if sync else 0.4)
        yclk = y0 + (0.4 if sync else 0.4)
        sc.add(k="poly", pts=[(x0, yd), (x0 + lead, yd)], stroke=col, w=1.0, tag="pinlead")
        sc.add(k="poly", pts=[(x1 - lead, yd), (x1, yd)], stroke=col, w=1.0, tag="pinlead")
        sc.add(k="poly", pts=[(x0, yclk), (x0 + lead, yclk)], stroke=col, w=1.0, tag="pinlead")
        sc.add(k="poly", pts=[(x0 + lead, yclk + 0.08), (x0 + lead + 0.1, yclk), (x0 + lead, yclk - 0.08)], stroke=col, w=1.0, tag="clk")
        sc.text(x0 + lead + 0.05, yd, "D", 7, "#000000", tag="txt_pin")
        sc.text(x1 - lead - 0.05, yd, "Q", 7, "#000000", "end", tag="txt_pin")
        reset = _g(s, "Reset").upper()
        if sync:
            sc.text((x0 + x1) / 2, (y0 + y1) / 2 + 0.05, f"SYNC×{_g(s, 'Stages') or re.sub(r'[^0-9]', '', m) or '2'}", 7, "#000000",
                    "middle", tag="txt_pin")
        if reset in ("ACLR", "CLR", "") and ("CLR" in m or reset == "ACLR" or sync):
            sc.text((x0 + x1) / 2, y0 + 0.12, "CLR", 7, "#000000", "middle", tag="txt_pin")
        elif reset in ("ASET", "SET") or "SET" in m:
            sc.text((x0 + x1) / 2, y1 - 0.12, "SET", 7, "#000000", "middle", tag="txt_pin")
        if inst:
            _inst_name(sc, s, m, inst, col)
        return
    # gates
    bx0, bx1 = x0 + lead, x1 - lead
    ym = (y0 + y1) / 2
    n = max(int(_num(_g(s, "Inputs") or s.user.get("N"), 2)), 1)
    for i in range(1, n + 1):
        yi = y0 + h * (1 - (i - 0.5) / n)
        sc.add(k="poly", pts=[(x0, yi), (bx0 + (0.05 if typ.startswith(("OR", "NOR", "XOR", "XNOR")) else 0), yi)], stroke=col, w=1.0,
               tag="pinlead")
    sc.add(k="poly", pts=[(bx1, ym), (x1, ym)], stroke=col, w=1.0, tag="pinlead")
    inv = typ.startswith(("NAND", "NOR", "XNOR", "INV"))
    tip = bx1 - (0.08 if inv else 0)
    if typ.startswith(("AND", "NAND")):
        r = (y1 - y0) / 2
        pts = [(bx0, y0), (tip - r, y0)] + [(tip - r + r * math.sin(a), ym - r * math.cos(a)) for a in [i * math.pi / 12 for i in range(13)]]
        pts += [(bx0, y1)]
    elif typ.startswith(("OR", "NOR", "XOR", "XNOR")):
        pts = [(bx0, y0)] + [(bx0 + (tip - bx0) * math.sin(a * math.pi / 2) ** 0.5 * 1.0, ym - (ym - y0) * math.cos(a * math.pi / 2))
                             for a in [i / 10 for i in range(1, 11)]]
        pts += [(bx0 + (tip - bx0) * math.sin(a * math.pi / 2) ** 0.5, ym + (y1 - ym) * math.cos(a * math.pi / 2))
                for a in [i / 10 for i in range(10, 0, -1)]]
        pts += [(bx0, y1)] + [(bx0 + 0.06 * math.sin(math.pi * i / 10), y1 - (y1 - y0) * i / 10) for i in range(1, 10)]
        if typ.startswith("X"):
            sc.add(k="poly", pts=[(bx0 - 0.05 + 0.06 * math.sin(math.pi * i / 10), y1 - (y1 - y0) * i / 10) for i in range(11)], stroke=col,
                   w=1.0, tag="xor")
    else:                      # INV / BUF: a triangle
        pts = [(bx0, y0), (tip, ym), (bx0, y1)]
    sc.add(k="poly", pts=pts, closed=True, fill="#ffffff", **rec)
    if inv:
        sc.add(k="circle", cx=tip + 0.04, cy=ym, r=0.04, fill="#ffffff", stroke=col, w=1.0, tag="bubble")


def _wire(P: _Page, sc: Scene, s, e: dict) -> None:
    b, n = e.get("begin"), e.get("end")
    st = s.style
    col = _wire_color(P, s)
    w = _num(st.get("LineWeight"), 1 / 72) * 72
    if b is None or n is None or b.to_id not in P.pg.shapes or n.to_id not in P.pg.shapes:
        if s.verts:
            sc.add(k="poly", pts=list(s.verts), stroke=col, w=w, tag="wire", label=_g(s, "Net"), routed=True)
        return
    a = P.cp_xy(b.to_id, b.to_cp)
    z = P.cp_xy(n.to_id, n.to_cp)
    v = [tuple(p) for p in s.verts or s.walk or []]
    hop = False                                # a provisional route Visio will draw the same way: one straight piece between facing boxes
    if len(v) >= 2:                            # glued to a whole shape: the end stands on the outline, wherever the route put it
        a = v[0] if not b.to_cp and _on_outline(v[0], P.pg.shapes[b.to_id].bbox()) else a
        z = v[-1] if not n.to_cp and _on_outline(v[-1], P.pg.shapes[n.to_id].bbox()) else z
    if len(v) >= 2 and math.dist(v[0], a) < 0.05 and math.dist(v[-1], z) < 0.05:
        pts = [a] + v[1:-1] + [z]               # the stored route
        routed = bool(s.verts)                  # False: a provisional one (Shape.walk), drawn; only D004 judges it, and only a hop
        ba, bz = P.pg.shapes[b.to_id].bbox(), P.pg.shapes[n.to_id].bbox()
        hop = not routed and len(pts) == 2 and not _holds(ba, bz) and not _holds(bz, ba)
    else:
        pts = _route(a, z, _dir(P, b), _dir(P, n))
        routed = len(pts) == 2      # a straight run is drawn straight by Visio too; a bent one is the preview's guess
    edge = bool(_g(s, "BkEdge"))               # a block-diagram edge: its arrow head and its label where the file stores it
    pat = _num(st.get("LinePattern"), _num(P.vals(s.id).get("LinePattern"), 1))
    sc.add(k="poly", pts=pts, stroke=col, w=w, tag="wire", label=_g(s, "Net"), routed=routed, hop=hop, dash=edge and pat >= 2, pattern=int(pat),
           sid=s.id, edge=_g(s, "BkLabel") if edge else "", port=_g(s, "BkPort"),
           arrow=edge and _num(st.get("EndArrow"), _num(P.vals(s.id).get("EndArrow"))) != 0 and pts[0] != pts[-1])
    lab = (s.text or "").strip() if edge and v and (routed or s.walk) else ""       # an unrouted connector's label has no place yet
    if lab:
        lay = label_layout(P, s, lab)
        if lay is not None:
            bx, lines, size = lay
            sc.text((bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2, "\n".join(lines), size, "#000000", "middle", "middle",
                    tag="txt_edge" if s.verts else "txt_walk", box=bx, sid=s.id, label=lab)     # txt_walk: its place is provisional too


def _holds(b, q, tol: float = 1e-6) -> bool:
    return b[0] <= q[0] + tol and b[1] <= q[1] + tol and b[2] >= q[2] - tol and b[3] >= q[3] - tol


def _on_outline(p, b, tol: float = 0.05) -> bool:
    return (b[0] - tol <= p[0] <= b[2] + tol and b[1] - tol <= p[1] <= b[3] + tol
            and min(abs(p[0] - b[0]), abs(p[0] - b[2]), abs(p[1] - b[1]), abs(p[1] - b[3])) <= tol)


def _dir(P: _Page, c) -> tuple:
    """Direction of the glued connection point: its DirX / DirY, else (0, 1) for a pin entered vertically (ff set / async clr,
    sync-cell rst), the same set lint S011 uses."""
    d = P.cp_dir(c.to_id, c.to_cp)
    if d != (0.0, 0.0):
        return d
    from visiowork.lint.schem_rules import _vertical_entry
    return (0.0, 1.0) if _vertical_entry(P.pg.shapes[c.to_id], c.to_cp) else d


def _wire_color(P: _Page, s) -> str:
    """A connector's line colour: its own LineColor formula RGB(...) (a Visio-saved file may cache a palette index beside it), else a
    cached #rrggbb that is the shape's own, else the colour of its net Role (theme net roles), else the cached / black."""
    from visiowork.vsdx.xml import find_cell
    el = P.el.get(s.id)
    c = find_cell(el, "LineColor") if el is not None else None
    if c is not None:
        for v in (c.get("F"), c.get("V")):
            h = _hex(v or "")
            if re.fullmatch(r"#[0-9a-f]{6}", h):
                return h
    role = _g(s, "Role").lower()
    roles = _schem_theme()["net"]["roles"]
    if role in roles:
        return _hex(roles[role])
    cached = str(s.style.get("LineColor", ""))
    return cached if cached.startswith("#") else (s.line.get("color") or "#000000")


def _route(a, z, da, dz) -> list:
    """Orthogonal route a -> z: straight on one row / column, else one or two bends (a vertically entered pin is entered vertically)."""
    (ax, ay), (zx, zy) = a, z
    if abs(ay - zy) < 1e-6 or abs(ax - zx) < 1e-6:
        return [a, z]
    if abs(dz[1]) > 0.5 and abs(dz[0]) < 0.5:
        return [a, (zx, ay), z]
    if abs(da[1]) > 0.5 and abs(da[0]) < 0.5:
        return [a, (ax, zy), z]
    mx = (ax + zx) / 2
    return [a, (mx, ay), (mx, zy), z]


# ------------------------------------------------------------------------------------------------ waveforms
def _wave_layout(P: _Page, lane_ids: set) -> list:
    """Per lane: its cells' rects (x0, x1, y0, y1) laid out from Period / Phase / Unit / NameCol, plus its look."""
    pg = P.pg
    diagrams = [s for s in pg.shapes.values() if s.user.get("IsWD") == "1"]
    out = []
    for lid in sorted(lane_ids, key=lambda i: -pg.shapes[i].bbox()[3]):
        ln = pg.shapes[lid]
        lx0, ly0, lx1, ly1 = ln.bbox()
        holder = [d for d in diagrams if d.id in pg.containers and lid in pg.containers[d.id].members]
        if not holder:
            holder = sorted(diagrams, key=lambda d: math.dist(d.bbox()[::3], (lx0, ly1)))
        d = holder[0] if holder else None
        unit = _num(_g(d, "Unit"), 0.3) if d is not None else 0.3
        namecol = _num(_g(d, "NameCol"), 1.5) if d is not None else 1.5
        period, phase = _num(_g(ln, "Period"), 1), _num(_g(ln, "Phase"), 0)
        start = lx0 + namecol + phase * unit
        cw = period * unit
        cells, x = {}, start
        order = []
        for m in pg.containers[lid].members:
            s = pg.shapes.get(m)
            if s is None or "Value" not in s.data:
                continue
            w = _num(_g(s, "Dur"), period) * unit if _g(s, "Dur") else cw
            cells[m] = (x, x + w, ly0, ly1)
            order.append(s)
            x += w
        out.append({"shape": ln, "name": ln.text or _g(ln, "Lane"), "cells": cells, "order": order, "x_name": lx0 + namecol, "unit": unit,
                    "lead": _g(ln, "Lead") if phase > 0 else "", "y0": ly0, "y1": ly1,
                    "color": _hex(_g(ln, "Color")) or "#000000", "weight": _num(_g(ln, "Weight"), 1.0) or 1.0,
                    "name_size": _num(P.cell(lid, "Character/0/Size"), 10 / 72) * 72})
    return out


def _lane(sc: Scene, ln: dict) -> None:
    y0, y1 = ln["y0"], ln["y1"]
    h = y1 - y0
    hi, lo, mid = y0 + 0.8 * h, y0 + 0.2 * h, (y0 + y1) / 2          # the WaveBlock master: YH = Height*0.8, YL = Height*0.2
    col, w = ln["color"], ln["weight"]
    sc.text(ln["x_name"] - 0.1, mid, ln["name"], ln.get("name_size", 10), col, "end", tag="lanename", label=ln["name"], x0=ln["x_name"],
            y0=y0, sid=ln["shape"].id)

    def level(v):
        return lo if v in _LEVEL_LO else hi if v in _LEVEL_HI else mid if v == "z" else None

    prev_y = level(ln["lead"]) if ln["lead"] else None
    if ln["lead"] and ln["order"]:
        first = ln["cells"][ln["order"][0].id][0]
        if prev_y is not None and first > ln["x_name"]:
            sc.add(k="poly", pts=[(ln["x_name"], prev_y), (first, prev_y)], stroke=col, w=w, tag="lead")
    runs: list = []
    for s in ln["order"]:
        x0, x1, _, _ = ln["cells"][s.id]
        v = _g(s, "Value") or "x"
        label = _g(s, "Label")
        rec = dict(stroke=col, w=w, tag="cell", lane=ln["name"], v=v, text=label, x0=x0, x1=x1, y0=y0, y1=y1)
        y = level(v)
        if v == "|":
            sc.add(k="poly", pts=[(x0, mid), (x0, mid)], **rec)
            prev_y = None
            runs.append({"key": None, "x0": x0, "x1": x0})
            continue
        if v in "pPnN":
            # as the WaveBlock's clock_p / clock_n geometry: the cell ALWAYS draws its starting edge, from its own base level (p from
            # low, n from high) whatever came before; so a lead / previous cell already at the edge's target level shows the same
            # spike (glitch) Visio shows. Visio derives no edge from a clock cell into the next cell (Bd = 0), hence prev_y = None.
            a, b = (hi, lo) if v in "pP" else (lo, hi)
            half = _num(_g(s, "Half"), 0) * ln["unit"]           # a clipped last cycle: its edge half a period in, cut at the cell end
            xm = min(x0 + half, x1) if half else (x0 + x1) / 2
            pts = [(x0, b), (x0, a), (xm, a)] + ([(xm, b), (x1, b)] if xm < x1 - 1e-9 else [])
            sc.add(k="poly", pts=pts, **rec)
            prev_y = None
            continue
        if y is not None:
            pts = ([(x0, prev_y)] if prev_y is not None and prev_y != y else []) + [(x0, y), (x1, y)]
            sc.add(k="poly", pts=pts, **rec)
            prev_y = y
            continue
        # data / x: the block itself is recorded (no drawing); equal neighbours (same value and label) form ONE bus segment, drawn
        # once below, as Visio's WaveBlock draws them (no crossing when the previous block's signal equals its own, label on the first)
        sc.add(k="poly", pts=[], **rec)
        key = (v, label if v != "x" else "")
        if runs and runs[-1]["key"] == key and abs(runs[-1]["x1"] - x0) < 1e-6:
            runs[-1]["x1"] = x1
        else:
            runs.append({"key": key, "x0": x0, "x1": x1})
        prev_y = None
    for r in runs:
        if r["key"] is None:
            continue
        (v, label), x0, x1 = r["key"], r["x0"], r["x1"]
        s_ = min(0.05, (x1 - x0) / 4)
        hexa = [(x0, mid), (x0 + s_, hi), (x1 - s_, hi), (x1, mid), (x1 - s_, lo), (x0 + s_, lo)]
        sc.add(k="poly", pts=hexa, closed=True, fill="#ffffff", stroke=col, w=w, tag="bus", lane=ln["name"], v=v, text=label, x0=x0, x1=x1)
        if v == "x":
            sc.add(k="poly", pts=[(x0 + s_, hi), (x1 - s_, lo)], stroke=col, w=0.75, tag="xhatch")
            sc.add(k="poly", pts=[(x0 + s_, lo), (x1 - s_, hi)], stroke=col, w=0.75, tag="xhatch")
        elif label:
            sc.text(x0 + s_ + 0.04, mid, label, 7, "#000000", tag="txt_cell")


def shared_scene(src, page: int = 1) -> Scene:
    """scene(src, page), built once per page of the same document content (the check rules each judge the same preview). The Scene
    is shared: callers must not change it. A page the preview cannot draw raises its error again on every call."""
    cache = load(src).__dict__.setdefault("_scenes", {})
    if page not in cache:
        try:
            cache[page] = (scene(src, page), None)
        except Exception as e:                      # noqa: BLE001 - remembered and re-raised, as scene() would raise it again
            cache[page] = (None, e)
    sc, err = cache[page]
    if err is not None:
        raise err
    return sc


def write(src, page: int, out: str, dpi: float = 100.0) -> Scene:
    """Write the preview of `page` to `out` (.svg, or .png with Pillow)."""
    sc = scene(src, page)
    if out.lower().endswith(".png"):
        sc.to_png(out, dpi)
    else:
        with open(out, "w", encoding="utf-8") as f:
            f.write(sc.to_svg())
    return sc
