"""What Visio stores when the COM layer writes a formula with FormulaForceU: a constant formula becomes a plain value (V + unit U,
no F) - "18.4 in", "15 pt", "\"text\"", "RGB(0,0,0)", "1" - anything else stays a formula F whose value Visio computes on open."""
from __future__ import annotations

import re

_UNITS = {"in": ("IN", 1.0), "pt": ("PT", 1 / 72), "mm": ("MM", 1 / 25.4), "cm": ("CM", 1 / 2.54), "ft": ("FT", 12.0),
          "deg": ("DEG", None), "dl": ("DL", 1.0)}
_NUMU = re.compile(r"^\s*(-?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?)\s*([A-Za-z]+)?\s*$")
_RGB = re.compile(r"^\s*RGB\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)\s*$", re.I)
_STR = re.compile(r'^\s*"((?:[^"]|"")*)"\s*$')
_FONT = re.compile(r'^\s*FONT\(\s*"((?:[^"]|"")+)"\s*\)\s*$', re.I)


class Cell:
    __slots__ = ("v", "f", "u")

    def __init__(self, v, f=None, u=None):
        self.v, self.f, self.u = v, f, u

    def __repr__(self):
        return f"Cell(v={self.v!r}, f={self.f!r}, u={self.u!r})"


def _shortest(x: float) -> float:
    for nd in range(1, 17):
        y = float(f"{x:.{nd}g}")
        if y == x:
            return y
    return x


def parse(formula: str) -> Cell:
    """The (V, F, U) Visio keeps for `formula` written through FormulaForceU."""
    s = str(formula)
    m = _STR.match(s)
    if m:
        return Cell(m.group(1).replace('""', '"'), None, "STR")
    m = _RGB.match(s)
    if m:
        r, g, b = (int(x) for x in m.groups())
        return Cell("#%02x%02x%02x" % (r, g, b), None, None)
    m = re.match(r"^\s*(-?\d+(?:\.\d*)?)\s*%\s*$", s)
    if m:
        return Cell(_shortest(float(m.group(1)) / 100), None, None)
    m = _NUMU.match(s)
    if m:
        x = float(m.group(1))
        unit = (m.group(2) or "").lower()
        if not unit:
            return Cell(int(x) if x == int(x) and "." not in m.group(1) and "e" not in m.group(1).lower() else x)
        if unit in _UNITS and _UNITS[unit][1] is not None:
            u, k = _UNITS[unit]
            return Cell(_shortest(x * k) if u != "IN" else x, None, u)
    m = _FONT.match(s)
    if m:                                     # FONT("Arial"): Visio keeps the formula and caches the font's name
        return Cell(m.group(1).replace('""', '"'), s, None)
    return Cell(None, s, None)
