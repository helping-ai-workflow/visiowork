"""WaveDrom (WaveJSON) <-> WaveDoc codec. Pure Python.

Rules ported from md2doc lib/editor/wave-codec.js: every wave character (including
'.' repeaters and '|' gaps) is one cell; '.' continues the previous level (a gap
does not reset it); data labels are consumed in order by non-repeater data cells
('=' and '2'-'9'); a node string is indexed by cell.

A visiowork span covers a contiguous block of lanes (it is glued from the first lane's first cell to the last lane's last cell, and
reads back as every lane in between): the Visio builder rejects a span whose lanes are not adjacent.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from .color import norm_color
from .model import Cell, Edge, Lane, Span, WaveDoc

GAP = "|"
DATA_CHARS = "=23456789"
SHAPES = ["-", "~", "-~", "~-", "-|", "|-", "-|-", "->", "~>", "-~>", "~->", "-|>", "|->",
          "-|->", "<->", "<~>", "<-~>", "<-|>", "<-|->", "+"]
EXT_KEY = "visiowork"


# ---------------------------------------------------------------- relaxed JSON
_UNDEF = object()
_NUM = re.compile(r"[+-]?(?:0[xX][0-9a-fA-F]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)")
_IDENT = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
_ESC = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "0": "\0"}


class _P:
    def __init__(self, s: str):
        self.s, self.i = s, 0

    def err(self, msg):
        raise ValueError(f"WaveJSON parse error at {self.i}: {msg}")

    def trivia(self):
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if c.isspace() or c == "\ufeff":
                self.i += 1
            elif s.startswith("//", self.i):
                j = s.find("\n", self.i)
                self.i = len(s) if j < 0 else j + 1
            elif s.startswith("/*", self.i):
                j = s.find("*/", self.i + 2)
                if j < 0:
                    self.err("unterminated comment")
                self.i = j + 2
            else:
                break

    def value(self, depth=0):
        if depth > 64:
            self.err("nesting too deep")
        self.trivia()
        if self.i >= len(self.s):
            self.err("unexpected end")
        c = self.s[self.i]
        if c == "{":
            return self.obj(depth)
        if c == "[":
            return self.arr(depth)
        if c in "\"'":
            return self.string()
        m = _NUM.match(self.s, self.i)
        if m:
            self.i = m.end()
            t = m.group()
            if re.match(r"[+-]?0[xX]", t):
                return int(t, 16)
            return float(t) if re.search(r"[.eE]", t) else int(t)
        m = _IDENT.match(self.s, self.i)
        if m:
            self.i = m.end()
            w = m.group()
            if w in ("true", "false", "null", "undefined"):
                return {"true": True, "false": False, "null": None, "undefined": None}[w]
        self.err(f"unexpected {c!r}")

    def string(self):
        q = self.s[self.i]
        self.i += 1
        out = []
        while self.i < len(self.s):
            c = self.s[self.i]
            if c == q:
                self.i += 1
                return "".join(out)
            if c == "\\":
                self.i += 1
                e = self.s[self.i : self.i + 1]
                if e == "u":
                    out.append(chr(int(self.s[self.i + 1 : self.i + 5], 16)))
                    self.i += 4
                else:
                    out.append(_ESC.get(e, e))
            else:
                out.append(c)
            self.i += 1
        self.err("unterminated string")

    def obj(self, depth):
        self.i += 1
        out = {}
        while True:
            self.trivia()
            if self.s[self.i : self.i + 1] == "}":
                self.i += 1
                return out
            if self.s[self.i : self.i + 1] in ("\"", "'"):
                k = self.string()
            else:
                m = _IDENT.match(self.s, self.i) or _NUM.match(self.s, self.i)
                if not m:
                    self.err("bad key")
                k, self.i = m.group(), m.end()
            self.trivia()
            if self.s[self.i : self.i + 1] != ":":
                self.err("expected ':'")
            self.i += 1
            out[k] = self.value(depth + 1)
            self.trivia()
            c = self.s[self.i : self.i + 1]
            if c == ",":
                self.i += 1
            elif c != "}":
                self.err("expected ',' or '}'")

    def arr(self, depth):
        self.i += 1
        out = []
        while True:
            self.trivia()
            if self.s[self.i : self.i + 1] == "]":
                self.i += 1
                return out
            out.append(self.value(depth + 1))
            self.trivia()
            c = self.s[self.i : self.i + 1]
            if c == ",":
                self.i += 1
            elif c != "]":
                self.err("expected ',' or ']'")


def _loads(text: str) -> Any:
    p = _P(text)
    v = p.value()
    p.trivia()
    if p.i != len(text):
        p.err("trailing content")
    return v


# ---------------------------------------------------------------------- parse
def _num(v, default):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    return int(v) if float(v).is_integer() else v


RUN_EPS = 1e-9          # relative: two run times this close are one instant written twice (float noise: 230.2 / 230.20000000000002)


def _run_cell(name, v: str) -> Cell:
    if v.startswith("="):
        return Cell("=", v[1:] or None)
    if len(v) == 1 and v not in ".":
        return Cell(v)
    raise ValueError(f"lane {name!r}: run value {v!r} must be one WaveDrom character or \"=<label>\"")


def _parse_runs(obj: dict) -> tuple:
    """`runs: [[t, v], ...]` (integer base units, increasing; v a WaveDrom character or "=<label>") -> (cells with their durations,
    [cell index of each run]); the last run's duration is filled in later from `end` (or the window end). A run at the same instant
    as the one before (float noise) replaces it: a zero-width cell draws nothing and its node had no place."""
    runs = obj.get("runs")
    name = obj.get("name")
    if not isinstance(runs, list) or not runs:
        raise ValueError(f"lane {name!r}: runs must be a non-empty list of [time, value]")
    cells, times, index = [], [], []
    for r in runs:
        if not (isinstance(r, list) and len(r) == 2 and isinstance(r[0], (int, float)) and not isinstance(r[0], bool)
                and isinstance(r[1], str) and r[1]):
            raise ValueError(f"lane {name!r}: a run must be [time, value], got {r!r}")
        t, v = r
        if times and t <= times[-1]:
            raise ValueError(f"lane {name!r}: run times must increase ({times[-1]} then {t})")
        c = _run_cell(name, v)
        if times and t - times[-1] <= RUN_EPS * max(1.0, abs(t)):
            cells[-1] = c                 # the same instant: the later value wins, the run keeps the earlier time
            index.append(len(cells) - 1)
            continue
        cells.append(c)
        times.append(t)
        index.append(len(cells) - 1)
    for k in range(len(cells) - 1):
        cells[k].dur = times[k + 1] - times[k]
    cells[-1].dur = None
    return cells, index, times


def _parse_lane(obj: dict, group: list) -> Lane:
    lane = _parse_lane_body(obj, group)
    lane.marks = _parse_marks(obj, lane)
    return lane


def _parse_marks(obj: dict, lane: Lane) -> dict:
    """`marks: {"n": 81}` (visiowork extension): node `n` at exactly time 81 (base units) on this lane, wherever the cells start; an
    arrow end there is drawn at that x, not at the start of the cell holding it (a node string can only name a cell)."""
    m = obj.get("marks")
    if m is None:
        return {}
    if not isinstance(m, dict):
        raise ValueError(f"lane {lane.name!r}: marks must be an object {{node: time}}, got {m!r}")
    nodes = {c.node for c in lane.cells if c.node}
    out = {}
    for k, t in m.items():
        if not (isinstance(k, str) and len(k) == 1 and k.isalpha()):
            raise ValueError(f"lane {lane.name!r}: mark {k!r} must be one letter (a WaveDrom node)")
        if k in nodes:
            raise ValueError(f"lane {lane.name!r}: mark {k!r} is also in the lane's node string: give it once")
        if isinstance(t, bool) or not isinstance(t, (int, float)):
            raise ValueError(f"lane {lane.name!r}: mark {k!r} time must be a number (base units), got {t!r}")
        out[k] = _num(t, t)
    return out


def _parse_lane_body(obj: dict, group: list) -> Lane:
    if "runs" in obj:
        if "wave" in obj:
            raise ValueError(f"lane {obj.get('name')!r}: give `wave` or `runs`, not both")
        cells, index, times = _parse_runs(obj)
        start = times[0]
        end = obj.get("end")
        if end is not None:
            if not isinstance(end, (int, float)) or isinstance(end, bool) or end <= obj["runs"][-1][0]:
                raise ValueError(f"lane {obj.get('name')!r}: end must be after the last run's time")
            cells[-1].dur = end - times[-1]
        name, src = obj.get("name"), obj.get("src")
        weight = obj.get("weight")
        weight = _num(weight, None) if isinstance(weight, (int, float)) and not isinstance(weight, bool) and weight > 0 else None
        aliases = {}
        for i, ch in enumerate(obj.get("node") or ""):
            if ch != "." and i < len(index):
                c = cells[index[i]]
                if c.node and c.node != ch:
                    aliases[ch] = c.node      # two marks on one instant (merged runs): one node, the edges of both use it
                else:
                    c.node = ch
        lane = Lane(src=src if isinstance(src, str) else None, name=name if isinstance(name, str) else "", period=1, phase=start,
                    cells=cells, group=list(group), color=norm_color(obj.get("color")), weight=None if weight == 1 else weight,
                    role=_role(obj), runs=True, alias=obj.get("alias") is True)
        lane.node_aliases = aliases
        return lane
    wave = obj.get("wave")
    wave = wave if isinstance(wave, str) else ""
    data = obj.get("data")
    if isinstance(data, str):
        data = data.split()
    data = [str(d) for d in data] if isinstance(data, list) else []
    node = obj.get("node")
    node = node if isinstance(node, str) else ""
    cells, level, level_label, slot = [], None, None, 0
    for ch in wave:
        if ch == ".":
            # A leading '.' has nothing to continue; WaveDrom draws it as x. A repeater carries the segment's value AND label
            # (every drawn block holds its own value).
            cells.append(Cell(level, level_label, cont=True) if level is not None else Cell("x"))
            continue
        label = None
        if ch in DATA_CHARS:
            if slot < len(data) and data[slot] != "":
                label = data[slot]
            slot += 1
        cells.append(Cell(ch, label))
        if ch != GAP:
            level, level_label = ch, label
    for i, ch in enumerate(node):
        if ch != "." and i < len(cells):
            cells[i].node = ch
    end = obj.get("end")
    if end is not None and cells:                    # `end` clips the last cell (a lane ends exactly at the window end)
        per, ph = _num(obj.get("period"), 1), _num(obj.get("phase"), 0)
        last = ph + (len(cells) - 1) * per
        if not isinstance(end, (int, float)) or isinstance(end, bool) or not last < end <= last + per:
            raise ValueError(f"lane {obj.get('name')!r}: end {end!r} must fall inside its last cell ({last}, {last + per}]")
        if end < last + per:
            cells[-1].dur = end - last
    name = obj.get("name")
    src = obj.get("src")
    weight = obj.get("weight")
    weight = _num(weight, None) if isinstance(weight, (int, float)) and not isinstance(weight, bool) and weight > 0 else None
    return Lane(src=src if isinstance(src, str) else None, name=name if isinstance(name, str) else "",
                period=_num(obj.get("period"), 1), phase=_num(obj.get("phase"), 0),
                cells=cells, group=list(group), async_=obj.get("async") is True,
                lead=obj.get("lead") if isinstance(obj.get("lead"), str) else None,
                color=norm_color(obj.get("color")), weight=None if weight == 1 else weight, role=_role(obj),
                alias=obj.get("alias") is True)


def _role(obj: dict) -> Optional[str]:
    from .style import ROLES
    r = obj.get("role")
    if r is None:
        return None
    if r not in ROLES:
        raise ValueError(f"lane {obj.get('name')!r}: role must be one of {' | '.join(ROLES)}, got {r!r}")
    return r


def _walk(items: list, group: list, out: list):
    for it in items:
        if isinstance(it, dict):
            out.append(_parse_lane(it, group))
        elif isinstance(it, list):
            title = it[0] if it and isinstance(it[0], str) else ""
            _walk(it[1:] if it and isinstance(it[0], str) else it, group + [title], out)


def _parse_edge(entry: Any) -> Optional[Edge]:
    if not isinstance(entry, str) or not entry.strip():
        return None
    text = entry.strip()
    head = text.split()[0]
    rest = text[len(head):].strip()
    if len(head) == 1 and head.isalpha():
        return Edge(head, "", rest, "")
    if (len(head) >= 3 and head[0].isalpha() and head[-1].isalpha() and head[1:-1] in SHAPES):
        return Edge(head[0], head[-1], rest, head[1:-1])
    return None


def parse_wavedrom(text: str) -> WaveDoc:
    """Parse WaveJSON (relaxed JSON allowed). Raises ValueError on malformed input."""
    root = _loads(text)
    if not isinstance(root, dict):
        raise ValueError("WaveJSON root must be an object")
    lanes: list = []
    sig = root.get("signal")
    if isinstance(sig, list):
        _walk(sig, [], lanes)
    seen: dict = {}
    for ln in lanes:
        for k in list({c.node for c in ln.cells if c.node}) + list(ln.marks):
            if k in ln.marks and k in seen:
                raise ValueError(f"mark {k!r} of lane {ln.name!r} is already a node of lane {seen[k]!r}")
            seen.setdefault(k, ln.name)
    edges = [e for e in map(_parse_edge, root.get("edge") or []) if e]
    alias = {k: v for ln in lanes for k, v in getattr(ln, "node_aliases", {}).items()}
    for e in edges:                       # an edge naming a node merged into another (one instant, one cell) uses that one
        e.src_node = alias.get(e.src_node, e.src_node)
        if e.dst_node:
            e.dst_node = alias.get(e.dst_node, e.dst_node)
    doc = WaveDoc(lanes=lanes, edges=edges)
    ext = root.get(EXT_KEY)
    if isinstance(ext, dict):
        u = ext.get("unit_ns")
        doc.unit_ns = float(u) if isinstance(u, (int, float)) and not isinstance(u, bool) else None
        doc.title = ext["title"] if isinstance(ext.get("title"), str) else ""
        doc.vcd = ext["vcd"] if isinstance(ext.get("vcd"), str) else ""
        w = ext.get("window_ns")
        if w is not None:
            if not (isinstance(w, list) and len(w) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in w)
                    and w[0] <= w[1]):
                raise ValueError(f"visiowork window_ns must be [t_start, t_end] in ns, got {w!r}")
            doc.window_ns = (float(w[0]), float(w[1]))
        doc.note = ext["note"] if isinstance(ext.get("note"), str) else ""
        r = ext.get("edge_route")
        if r is not None:
            if r not in ("auto", "straight", "elbow"):
                raise ValueError(f"visiowork edge_route must be auto | straight | elbow, got {r!r}")
            doc.edge_route = r
        if isinstance(ext.get("ruler"), bool):
            doc.ruler = ext["ruler"]
        if ext.get("edge_color") is not None:
            c = norm_color(ext.get("edge_color"))
            if c is None:
                raise ValueError(f"visiowork edge_color must be #rgb / #rrggbb or a colour name, got {ext.get('edge_color')!r}")
            doc.edge_color = c
        gc = ext.get("group_colors")
        if isinstance(gc, dict):
            doc.group_colors = {str(k): c for k, v in gc.items() if (c := norm_color(v))}
        for s in ext.get("spans") or []:
            if isinstance(s, dict):
                for k in ("start", "end"):
                    v = s.get(k, 0)
                    if isinstance(v, bool) or not isinstance(v, int):
                        raise ValueError(
                            f"visiowork span '{k}' must be an integer, got {v!r}")
                doc.spans.append(Span(list(s.get("lanes", [])), s.get("start", 0),
                                      s.get("end", 0), str(s.get("label", "")),
                                      str(s.get("color", "")), s.get("exact") is True))
    _close_runs(doc)
    from .model import cell_spans
    for ln in doc.lanes:
        sp = cell_spans(ln)
        for k, t in ln.marks.items():
            if not sp or not sp[0][0] <= t <= sp[-1][1]:
                raise ValueError(f"lane {ln.name!r}: mark {k!r} at {t} is outside the lane's cells")
    return doc


def _close_runs(doc: WaveDoc) -> None:
    """A run lane without `end` ends at the window end (visiowork.window_ns, in base units), else where the longest other lane ends."""
    from .model import lane_end
    open_ = [ln for ln in doc.lanes if ln.runs and ln.cells and ln.cells[-1].dur is None]
    if not open_:
        return
    end = None
    if doc.window_ns is not None and doc.unit_ns:
        end = (doc.window_ns[1] - doc.window_ns[0]) / doc.unit_ns
    if end is None:
        others = [lane_end(ln) for ln in doc.lanes if not (ln.runs and ln.cells and ln.cells[-1].dur is None)]
        end = max(others) if others else None
    for ln in open_:
        last_start = lane_end(Lane(ln.name, phase=ln.phase, cells=ln.cells[:-1], runs=True))
        ln.cells[-1].dur = (end - last_start) if end is not None and end > last_start else 1
        if float(ln.cells[-1].dur).is_integer():
            ln.cells[-1].dur = int(ln.cells[-1].dur)


# ----------------------------------------------------------------------- emit
def _emit_lane(lane: Lane) -> dict:
    if not lane.cells and not lane.name:
        return {}
    wave, data, node = [], [], []
    level, level_label = None, None  # last non-gap value and its label
    for c in lane.cells:
        label = (c.label or None) if c.value in DATA_CHARS else None
        if c.value != GAP and c.value == level and label == level_label:
            wave.append(".")            # consecutive equal cells compress to '.' (the blocks themselves are never compressed)
        else:
            wave.append(c.value)
            if c.value in DATA_CHARS:
                data.append(c.label or "")
        node.append(c.node or ".")
        if c.value != GAP:
            level, level_label = c.value, label
    own = [i for i, c in enumerate(lane.cells) if c.dur is not None]
    if lane.runs or (own and own != [len(lane.cells) - 1]):
        return _emit_runs(lane)
    out: dict = {"name": lane.name, "wave": "".join(wave)}
    if lane.period != 1:
        out["period"] = lane.period
    if lane.phase != 0:
        out["phase"] = lane.phase
    while data and data[-1] == "":
        data.pop()
    if data:
        out["data"] = data
    n = "".join(node).rstrip(".")
    if n:
        out["node"] = n
    if lane.async_:
        out["async"] = True
    if lane.lead is not None:
        out["lead"] = lane.lead
    if lane.src is not None:
        out["src"] = lane.src
    if lane.alias:
        out["alias"] = True
    if lane.color:
        out["color"] = lane.color
    if lane.weight is not None:
        out["weight"] = lane.weight
    if lane.role is not None:
        out["role"] = lane.role
    if own:                                          # the last cell clipped at the window end
        from .model import lane_end
        out["end"] = _n(lane_end(lane))
    if lane.marks:
        out["marks"] = {k: _n(v) for k, v in lane.marks.items()}
    return out


def _emit_runs(lane: Lane) -> dict:
    from .model import cell_spans
    runs = []
    for c, (t0, _) in zip(lane.cells, cell_spans(lane)):
        runs.append([_n(t0), ("=" + (c.label or "")) if c.value == "=" else c.value])
    out: dict = {"name": lane.name, "runs": runs, "end": _n(cell_spans(lane)[-1][1])}
    node = "".join(c.node or "." for c in lane.cells).rstrip(".")
    if node:
        out["node"] = node
    for k in ("src", "color", "weight", "role"):
        if getattr(lane, k) is not None and getattr(lane, k) != "":
            out[k] = getattr(lane, k)
    if lane.alias:
        out["alias"] = True
    if lane.marks:
        out["marks"] = {k: _n(v) for k, v in lane.marks.items()}
    return out


def _emit_signal(lanes: list) -> list:
    def build_group(i: int, depth: int):
        prefix = lanes[i].group[:depth]
        sub: list = [prefix[-1]] if prefix[-1] != "" else []
        while i < len(lanes) and lanes[i].group[:depth] == prefix:
            if len(lanes[i].group) == depth:
                sub.append(_emit_lane(lanes[i]))
                i += 1
            else:
                nested, i = build_group(i, depth + 1)
                sub.append(nested)
        return sub, i

    top, i = [], 0
    while i < len(lanes):
        if not lanes[i].group:
            top.append(_emit_lane(lanes[i]))
            i += 1
        else:
            sub, i = build_group(i, 1)
            top.append(sub)
    return top


def _emit_edge(e: Edge) -> str:
    if e.dst_node == "":
        return f"{e.src_node} {e.label}".strip()
    return f"{e.src_node}{e.style}{e.dst_node}" + (f" {e.label}" if e.label else "")


def _n(x):
    return int(x) if float(x).is_integer() else float(x)


def emit_wavedrom(doc: WaveDoc) -> str:
    """Canonical (double-quoted) WaveJSON with equal runs compressed to '.'."""
    root: dict = {"signal": _emit_signal(doc.lanes)}
    if doc.edges:
        root["edge"] = [_emit_edge(e) for e in doc.edges]
    ext: dict = {}
    if doc.unit_ns is not None:
        ext["unit_ns"] = doc.unit_ns
    if doc.title:
        ext["title"] = doc.title
    if doc.vcd:
        ext["vcd"] = doc.vcd
    if doc.window_ns is not None:
        ext["window_ns"] = [_n(x) for x in doc.window_ns]
    if doc.note:
        ext["note"] = doc.note
    if doc.edge_route:
        ext["edge_route"] = doc.edge_route
    if doc.ruler is not None:
        ext["ruler"] = doc.ruler
    if doc.edge_color:
        ext["edge_color"] = doc.edge_color
    if doc.group_colors:
        ext["group_colors"] = dict(doc.group_colors)
    if doc.spans:
        ext["spans"] = [{"lanes": s.lanes, "start": s.start, "end": s.end,
                         "label": s.label, "color": s.color, **({"exact": True} if s.exact else {})} for s in doc.spans]
    if ext:
        root[EXT_KEY] = ext
    return json.dumps(root, ensure_ascii=False, indent=2)
