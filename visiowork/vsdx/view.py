"""Values of a generated shape's cells: the local cell, else the master's, with formulas evaluated in the shape's own context
(visiowork.vsdx.evaluate). Used where the generator must know a result Visio computes (instance sizes, connection points)."""
from __future__ import annotations

from visiowork.vsdx.evaluate import EvalError, evaluate
from visiowork.vsdx.xml import V, find_cell

# names Visio resolves outside the shape (a drop on a 1:1 page)
_GLOBALS = {"DropOnPageScale": 1.0, "ThePage!PageScale": 1.0, "ThePage!DrawingScale": 1.0}
_SEC = {"prop": "Property", "user": "User", "char": "Character", "para": "Paragraph", "connections": "Connection"}


class ShapeView:
    def __init__(self, doc, shape, master_shape=None, funcs=None) -> None:
        self.doc = doc
        self.funcs = funcs            # extra functions for the evaluator (e.g. recalc's string functions)
        self.s = shape
        if master_shape is None and shape.get("Master") is not None:
            master_shape = doc.master_by_id(shape.get("Master"))[2]
        self.m = master_shape
        self._busy: set = set()

    def _locate(self, el, name: str):
        if el is None:
            return None
        parts = name.split(".")
        if len(parts) == 1:
            return find_cell(el, name)
        sec = _SEC.get(parts[0].lower())
        if sec is None:
            return None
        for s in el.findall(V + "Section"):
            if s.get("N") != sec:
                continue
            for i, r in enumerate(s.findall(V + "Row")):
                key = r.get("N") or (f"Row_{int(r.get('IX', i)) + 1}" if sec == "Connection" else r.get("IX"))
                if sec in ("Character", "Paragraph") and key is None:
                    key = str(i)
                if sec in ("Character", "Paragraph"):
                    cell = parts[1]
                    if r.get("IX", "0") == "0":
                        return find_cell(r, cell)
                    continue
                if (key or "").lower() == parts[1].lower():
                    cell = parts[2] if len(parts) > 2 else "Value"
                    return find_cell(r, cell)
        return None

    def value(self, name: str):
        if name in self._busy:
            raise EvalError(f"circular reference {name}")
        self._busy.add(name)
        try:
            for el in (self.s, self.m):
                c = self._locate(el, name)
                if c is None:
                    continue
                f = c.get("F")
                if f in (None, "No Formula"):
                    # a string cell (U="STR": "01000000", "00") stays text: as a number it lost its leading zeros
                    return c.get("V") if c.get("U") == "STR" and c.get("V") is not None else _val(c.get("V"))
                if f == "Inh":
                    continue
                return evaluate(f, self.value, self.funcs)
            if name in _GLOBALS:
                return _GLOBALS[name]
            raise EvalError(f"no cell {name}")
        finally:
            self._busy.discard(name)

    def num(self, name: str, default: float | None = None) -> float:
        try:
            return float(self.value(name))
        except (EvalError, TypeError, ValueError):
            if default is None:
                raise
            return default


def _val(v):
    if v is None:
        return 0.0
    try:
        return float(v)
    except ValueError:
        return v
