"""A small ShapeSheet formula evaluator: enough of Visio's language for the generator to know the values Visio will compute for the
cells it needs (sizes of master instances for container growth, connection point positions, wave geometry).

Numbers carry no unit after parsing (lengths in inches; 'MM', 'PT', 'CM', 'DL', 'IN', 'FT' suffixes convert), strings are str,
booleans are 1 / 0. Names are resolved by a callback (`resolve(name) -> value`; raise EvalError when unknown). Unsupported syntax
or functions raise EvalError so a caller can fall back to the cached value."""
from __future__ import annotations

import math
import re
from functools import lru_cache


class EvalError(ValueError):
    pass


class StoredValue(EvalError):
    """The formula's value is Visio's to give (a theme value, the walking glue): the cell stands for the value it stores."""


VISIOS = ("THEMEVAL", "THEMEPROP", "ISTHEMED", "_WALKGLUE")     # functions only Visio can compute

_UNIT = {"MM": 1 / 25.4, "CM": 1 / 2.54, "IN": 1.0, "PT": 1 / 72, "DL": 1.0, "DT": 1.0, "FT": 12.0, "DP": 1 / 72, "IN_F": 1.0,
         "DA": 1.0, "DEG": math.pi / 180, "RAD": 1.0, "U": 1.0, "DE": 1.0}
_TOK = re.compile(r"""
    (?P<ws>\s+)
  | (?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)(?:\s*(?P<unit>MM|CM|IN|PT|DL|DT|FT|DP|DA|DEG|RAD|DE)\b)?
  | (?P<str>"(?:[^"]|"")*")
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*(?:!(?:[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*))?
             |Sheet\.\d+!(?:[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*))
  | (?P<op><>|<=|>=|[-+*/^&=<>(),])
""", re.X | re.I)


def tokenize(s: str) -> list:
    out, i = [], 0
    while i < len(s):
        m = _TOK.match(s, i)
        if not m:
            raise EvalError(f"cannot tokenize at {s[i:i + 20]!r}")
        i = m.end()
        k = m.lastgroup
        if m.group("ws"):
            continue
        if m.group("num") is not None:
            v = float(m.group("num")) * _UNIT.get((m.group("unit") or "IN").upper(), 1.0)
            out.append(("num", v))
        elif m.group("str") is not None:
            out.append(("str", m.group("str")[1:-1].replace('""', '"')))
        elif m.group("name") is not None:
            out.append(("name", m.group("name")))
        else:
            out.append(("op", m.group("op")))
    return out


def _num(x):
    if isinstance(x, bool):
        return 1.0 if x else 0.0
    if isinstance(x, (int, float)):
        return float(x)
    try:
        return float(x)
    except (TypeError, ValueError):
        raise EvalError(f"not a number: {x!r}")


def _str(x):
    if isinstance(x, float):
        return str(int(x)) if x == int(x) else repr(x)
    return str(x)


class _P:
    def __init__(self, toks, resolve, funcs):
        self.t, self.i, self.resolve, self.funcs = toks, 0, resolve, funcs

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self, op=None):
        tok = self.peek()
        if op is not None and tok != ("op", op):
            raise EvalError(f"expected {op}, got {tok}")
        self.i += 1
        return tok

    def parse(self):
        v = self.cmp()
        if self.i != len(self.t):
            raise EvalError(f"trailing tokens {self.t[self.i:]}")
        return v

    def cmp(self):
        a = self.cat()
        while self.peek()[0] == "op" and self.peek()[1] in ("=", "<>", "<", ">", "<=", ">="):
            op = self.take()[1]
            b = self.cat()
            if isinstance(a, str) or isinstance(b, str):
                x, y = _str(a).lower(), _str(b).lower()
            else:
                x, y = _num(a), _num(b)
            a = 1.0 if {"=": x == y, "<>": x != y, "<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op] else 0.0
        return a

    def cat(self):
        a = self.add()
        while self.peek() == ("op", "&"):
            self.take()
            a = _str(a) + _str(self.add())
        return a

    def add(self):
        a = self.mul()
        while self.peek()[0] == "op" and self.peek()[1] in "+-" and self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            b = self.mul()
            a = _num(a) + _num(b) if op == "+" else _num(a) - _num(b)
        return a

    def mul(self):
        a = self.unary()
        while self.peek()[0] == "op" and self.peek()[1] in ("*", "/"):
            op = self.take()[1]
            b = self.unary()
            if op == "*":
                a = _num(a) * _num(b)
            else:
                if _num(b) == 0:
                    raise EvalError("division by zero")
                a = _num(a) / _num(b)
        return a

    def unary(self):
        if self.peek() == ("op", "-"):
            self.take()
            return -_num(self.unary())
        if self.peek() == ("op", "+"):
            self.take()
            return self.unary()
        return self.power()

    def power(self):
        a = self.atom()
        if self.peek() == ("op", "^"):
            self.take()
            return _num(a) ** _num(self.unary())
        return a

    def args(self):
        out = []
        self.take("(")
        if self.peek() == ("op", ")"):
            self.take()
            return out
        while True:
            start = self.i
            out.append((start, None))
            depth = 0
            # lazy: remember token span of each argument; evaluated on demand (IF / IFERROR short-circuit)
            while True:
                tok = self.peek()
                if tok[0] is None:
                    raise EvalError("unclosed (")
                if tok == ("op", "(") :
                    depth += 1
                elif tok == ("op", ")"):
                    if depth == 0:
                        break
                    depth -= 1
                elif tok == ("op", ",") and depth == 0:
                    break
                self.i += 1
            out[-1] = (start, self.i)
            if self.take()[1] == ")":
                return out
        return out

    def eval_span(self, span):
        sub = _P(self.t[span[0]:span[1]], self.resolve, self.funcs)
        return sub.parse()

    def atom(self):
        kind, v = self.take()
        if kind == "num" or kind == "str":
            return v
        if kind == "op" and v == "(":
            x = self.cmp()
            self.take(")")
            return x
        if kind == "name":
            if self.peek() == ("op", "("):
                spans = self.args()
                return self.call(v.upper(), spans)
            up = v.upper()
            if up == "TRUE":
                return 1.0
            if up == "FALSE":
                return 0.0
            return self.resolve(v)
        raise EvalError(f"unexpected token {kind} {v}")

    def call(self, fn, spans):
        ev = self.eval_span
        if fn == "IF":
            c = _num(ev(spans[0]))
            return ev(spans[1]) if c else (ev(spans[2]) if len(spans) > 2 else 0.0)
        if fn == "IFERROR":
            try:
                return ev(spans[0])
            except StoredValue:
                raise
            except EvalError:
                return ev(spans[1])
        if fn in VISIOS:
            raise StoredValue(f"unsupported function {fn}")
        vals = [ev(s) for s in spans]
        if fn == "GUARD":
            return vals[0]
        if fn in ("MAX", "MIN"):
            return (max if fn == "MAX" else min)(_num(x) for x in vals)
        if fn == "BOUND":        # BOUND(value, type, ignore, low, high [, ignore, low, high]...): type 0 clamps to the nearest range, 2 is off
            x, lims = _num(vals[0]), []
            if _num(vals[1]) == 2:                      # type 2: the bound is disabled
                return x
            if _num(vals[1]) != 0:
                raise EvalError("unsupported BOUND type")
            for i in range(2, len(vals) - 2, 3):
                if not _num(vals[i]):
                    lims.append(sorted((_num(vals[i + 1]), _num(vals[i + 2]))))
            return min((min(max(x, lo), hi) for lo, hi in lims), key=lambda y: abs(y - x), default=x)
        if fn == "LEN":
            return float(len(_str(vals[0])))
        if fn == "AND":
            return 1.0 if all(_num(x) for x in vals) else 0.0
        if fn == "OR":
            return 1.0 if any(_num(x) for x in vals) else 0.0
        if fn == "NOT":
            return 0.0 if _num(vals[0]) else 1.0
        if fn == "ABS":
            return abs(_num(vals[0]))
        if fn == "SQRT":
            return math.sqrt(_num(vals[0]))
        if fn == "INT":
            return float(math.floor(_num(vals[0])))
        if fn == "ROUND":
            return float(round(_num(vals[0]), int(_num(vals[1]))))
        if fn == "STRSAME":
            return 1.0 if (_str(vals[0]).lower() == _str(vals[1]).lower() if len(vals) < 3 or _num(vals[2]) else
                           _str(vals[0]) == _str(vals[1])) else 0.0
        if fn == "MODULUS":
            return math.fmod(_num(vals[0]), _num(vals[1])) % _num(vals[1])
        if fn == "LOOKUP":       # 0-based index of the key in a delimited list (default ";"), -1 when it is missing
            items = _str(vals[1]).split(_str(vals[2]) if len(vals) > 2 and _str(vals[2]) else ";")
            key = _str(vals[0])
            return float(next((i for i, x in enumerate(items) if x.lower() == key.lower()), -1))
        if fn in self.funcs:
            return self.funcs[fn](*vals)
        raise EvalError(f"unsupported function {fn}")


@lru_cache(maxsize=1 << 16)
def _tokens(formula: str) -> tuple:
    """tokenize(), once per formula text (a check evaluates the same master formulas on every shape)."""
    return tuple(tokenize(formula))


def evaluate(formula: str, resolve, funcs: dict | None = None):
    return _P(list(_tokens(formula)), resolve, funcs or {}).parse()
