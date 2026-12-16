"""Finding the list-based wave structure in a read model.

Ungrouped instances carry no Master, so everything is found by its User cells: D (the control shape) has `IsWD`, a lane (ONE list
[tail, pad, phase, cells...]) has `Join`, a cell has `Mat`. D publishes the live slot registry: slot k (1..32) is alive when `A<k>`
is 1; `I<k>` is its lane's shape id and `R<k>` its row (1 = top). Nothing stores an order string or a count: a lane that is gone (an
Undo) simply turns its slot dead. A soft-deleted lane (`Del` = 1) is invisible, has no slot and waits for the tool to sweep it.
"""
from __future__ import annotations

from visiowork.model import Page, Shape

SLOTS = 32


def num(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def is_diagram(s: Shape) -> bool:
    return "IsWD" in s.user


def is_lane(s: Shape) -> bool:
    return "Join" in s.user


def is_cell(s: Shape) -> bool:
    return "Mat" in s.user


def diagrams(page: Page) -> list:
    """The diagrams (D) of the page, top first (D is pinned at its top-left: LocPin = (0, Height))."""
    ds = [s for s in page.shapes.values() if is_diagram(s)]
    return sorted(ds, key=lambda s: (-s.pin[1], s.id))


def registry(d: Shape) -> list:
    """[(row, lane id)] of the live slots of D, top row first."""
    out = []
    for k in range(1, SLOTS + 1):
        if num(d.user.get(f"A{k}")) == 1 and num(d.user.get(f"I{k}")) > 0:
            out.append((int(num(d.user.get(f"R{k}"))), int(num(d.user.get(f"I{k}")))))
    return sorted(out)


def live_lanes(page: Page, d: Shape) -> list:
    """The live lanes of D, top first (read from the registry; a slot whose lane is not on the page is skipped)."""
    return [page.shapes[i] for _, i in registry(d) if i in page.shapes and is_lane(page.shapes[i])]


def frame_box(page: Page, d: Shape) -> tuple:
    """(x0, y0, x1, y1) of D's outline on the page, its frame (0.6.9): D's top-left pin, then its margin User.M right of / below its
    live lanes (D's Width / Height = 2 M + the longest lane / the rows, which Visio computes on open; a generated file's reader
    cannot evaluate that registry formula, so the box is taken from the lanes it sizes to). No live lane: D's own box."""
    lanes = live_lanes(page, d)
    if not lanes:
        return d.bbox()
    m = num(d.user.get("M"), 0.1)
    x0, _y0, _x1, y1 = d.bbox()
    return x0, min(ln.bbox()[1] for ln in lanes) - m, max(ln.bbox()[2] for ln in lanes) + m, y1


def dead_lanes(page: Page) -> list:
    """Soft-deleted lanes still on the page (User.Del = 1)."""
    return sorted((s for s in page.shapes.values() if is_lane(s) and num(s.user.get("Del")) == 1), key=lambda s: s.id)


def lane_cells(page: Page, lane: Shape) -> list:
    """The cells of a lane, left to right (User.Ord = list order; the tail / pad / phase spacer have no Mat)."""
    c = page.containers.get(lane.id)
    cs = [page.shapes[m] for m in (c.members if c else []) if m in page.shapes and is_cell(page.shapes[m]) and not page.shapes[m].one_d]
    return sorted(cs, key=lambda s: (num(s.user.get("Ord"), 1e9), s.pin[0]))


def lane_name(page: Page, lane: Shape) -> str:
    return lane.text or lane.data.get("Lane", "") or str(lane.id)
