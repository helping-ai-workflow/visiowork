"""Common lint rules C001-C006 (valid for schematic and waveform pages)."""
from __future__ import annotations

from visiowork.ops import Ops
from .runner import LintCtx, Violation

EPS = 1e-3          # inches; touching / abutting is not overlap
DOT_MAX = 0.1       # a non-1-D shape no bigger than this (no text) is a dot / junction candidate


def _v(msg, ids, page=1, fix=None):
    return Violation("", "error", list(ids), msg, fix, page)


def _bbox(s):
    return s.bbox()


def _is_junction(s) -> bool:
    """A junction / dot: the visiowork junction master, or an unmastered tiny (<=0.1in, no text) shape."""
    if s.one_d:
        return False
    if s.master and s.master.lower().endswith("junction"):
        return True
    return s.master is None and not s.text and max(s.size) <= DOT_MAX


def _is_bend(s) -> bool:
    """A bend waypoint of a schematic net (`jog_x` / `via`): an invisible Text shape, Shape Data Role = Bend, that the net's connectors
    are glued through. Not a junction (no dot, no branch); rules that follow a net pass through it like through a dot."""
    if s.one_d:
        return False
    for k, v in s.data.items():
        if k.lower() == "role":
            return (v or "").strip().lower() == "bend"
    return False


def _is_label(s) -> bool:
    """A net-label tag of a schematic net drawn with `style: label` (Shape Data Role = NetLabel, Net): the net continues at every tag
    with the same Net (on the same page / scope)."""
    if s.one_d:
        return False
    for k, v in s.data.items():
        if k.lower() == "role":
            return (v or "").strip().lower() == "netlabel"
    return False


def _passes(s) -> bool:
    """A net passes through this shape (a junction dot or a bend waypoint)."""
    return _is_junction(s) or _is_bend(s)


def _is_block_port(s) -> bool:
    """A port symbol of a block diagram (the schematic's port master with Shape Data BkKind = port): the B rules judge it, it is
    no schematic component (it belongs to no module container)."""
    return any(k.lower() == "bkkind" and (v or "").strip().lower() == "port" for k, v in s.data.items())


def _components(p):
    """Mastered, non-1-D, non-container, non-junction shapes. Free text (master Text: page title, notes) and the waveform
    group label / separator (WaveHeader, drawn across the lanes it names) are annotations, not components."""
    return [s for s in p.shapes.values()
            if not s.one_d and s.master and s.id not in p.containers and not _is_junction(s)
            and s.master.lower() not in ("text", "waveheader") and not _is_block_port(s)]


def c001(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        ends = {(c.connector_id, c.end) for c in p.connects}
        for s in p.shapes.values():
            if not s.one_d:
                continue
            for e in ("begin", "end"):
                if (s.id, e) not in ends:
                    out.append(_v(f"connector {s.id}: {e} end is not glued to a shape", [s.id], p.index))
    return out


def c002(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        deg: dict = {}
        for c in p.connects:
            deg[c.to_id] = deg.get(c.to_id, 0) + 1
        for s in p.shapes.values():
            if not _is_junction(s):
                continue
            n = deg.get(s.id, 0)
            if s.hidden:
                out.append(_v(f"junction/dot {s.id} at {s.pin} is hidden ({n} line(s)): "
                              "do not splice lines through invisible dots; use one connector per pin", [s.id], p.index))
            elif n == 2:
                out.append(_v(f"junction {s.id} joins only 2 lines: a bend point, not a branch; "
                              "use one straight connector", [s.id], p.index))
    return out


def _contains(c, s) -> bool:
    x0, y0, x1, y1 = _bbox(c)
    return x0 - EPS <= s.pin[0] <= x1 + EPS and y0 - EPS <= s.pin[1] <= y1 + EPS


def c003(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        member = {m for c in p.containers.values() for m in c.members}
        boxes = [p.shapes[c.id] for c in p.containers.values() if c.id in p.shapes]
        for s in _components(p):
            if s.id in member:
                continue
            host = [c for c in boxes if _contains(c, s)]
            fix = None
            if len(host) == 1:
                fix = Ops()
                fix.add("container_add", container=host[0].id, shape=s.id)
            out.append(_v(f"component {s.id} ({s.master}) is not a member of any container or list",
                          [s.id], p.index, fix))
    return out


def c004(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        comps = sorted(_components(p), key=lambda s: s.id)
        for i, a in enumerate(comps):
            ax0, ay0, ax1, ay1 = _bbox(a)
            for b in comps[i + 1:]:
                bx0, by0, bx1, by1 = _bbox(b)
                if min(ax1, bx1) - max(ax0, bx0) > EPS and min(ay1, by1) - max(ay0, by0) > EPS:
                    out.append(_v(f"shapes {a.id} and {b.id} overlap", [a.id, b.id], p.index))
    return out


def c005(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        for s in p.shapes.values():
            if s.one_d:
                continue
            x0, y0, x1, y1 = _bbox(s)
            if x0 < -EPS or y0 < -EPS or x1 > p.width + EPS or y1 > p.height + EPS:
                out.append(_v(f"shape {s.id} extends outside the page ({p.width} x {p.height})", [s.id], p.index))
    return out


def c006(doc, ctx: LintCtx):
    out = []
    for p in doc.pages:
        for c in p.connects:
            if c.to_cp_noshow:
                out.append(_v(f"connector {c.connector_id} {c.end} is glued to hidden (noshow) connection point "
                              f"{c.to_cp} of shape {c.to_id}", [c.connector_id, c.to_id], p.index))
    return out


def c014(doc, ctx: LintCtx):
    """A master shapes of the page name and the document does not have, or holds without a shape in it (one finding a page and master): what
    those shapes took from it (outline, connection points, text place) is gone, and the other rules judge what is left. Also when only the
    contents of a master they use name such a one. On a page of
    visiowork's also a master that lost some of its inner shapes, and a group that lost its link while its children still name shapes of a
    master. Read from the file; a page read through Visio carries no such record."""
    from .hand import is_foreign
    out = []

    def say(p, m, what):
        n = len(m.ids)
        some = f"{n} shape{'s' if n > 1 else ''} of the page (" + ", ".join(str(i) for i in m.ids[:5]) + (", ...)" if n > 5 else ")")
        said = f"{what}, and {some} use{'' if n > 1 else 's'} it" if what else \
            f"{some} lost the link to a master, while the inner shapes still name shapes of one"
        out.append(_v(f"page {p.name!r}: {said}: the file is damaged", m.ids[:20], p.index))
    for p in doc.pages:
        src = p.__dict__.get("_source")
        if src is None:
            continue
        for index, m in src.pkg.lost:
            if index == src.index:
                say(p, m, f"the master {m.name!r} (ID {m.mid}) has no shape in it" if m.name is not None else
                    f"the document has no master with ID {m.mid}")
        for index, m, gone in src.pkg.nested:
            if index == src.index:
                say(p, m, f"the master {m.name!r} (ID {m.mid}) holds shapes of a master the document does not have or that has no shape in it "
                          f"(ID {', '.join(gone)})")
        torn = [m for index, m in src.pkg.torn if index == src.index]
        for m in torn if torn and not is_foreign(p) else ():
            say(p, m, f"the master {m.name!r} (ID {m.mid}) lacks inner shapes" if m.mid is not None else None)
    return out


# Masters whose label is drawn INSIDE the body (not beside it): a label wider than the body is clipped / wrapped.
INSIDE_TEXT = {"portin", "portout", "portinout", "port", "wavename"}
CHAR_W = 0.09       # inches per character at the stencil's label size (CJK counts double)


def _text_w(t: str) -> float:
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in t) * CHAR_W


def c007(doc, ctx: LintCtx):
    """Label wider than its shape (port names, lane names): illegible when drawn, so warn."""
    out = []
    for p in doc.pages:
        for s in p.shapes.values():
            if s.master and s.master.lower() in INSIDE_TEXT and s.text and not s.hidden and _text_w(s.text) > s.size[0] + EPS:
                out.append(Violation("", "warn", [s.id], f"label {s.text!r} of shape {s.id} needs {_text_w(s.text):.2f} in "
                                     f"but the shape is {s.size[0]:.2f} in wide (clipped / wrapped)", None, p.index))
    return out
