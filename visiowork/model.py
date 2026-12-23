"""Model JSON: what the COM layer reads out of a live Visio document."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Shape:
    id: int
    name: str
    master: Optional[str]
    text: str
    data: dict  # Shape Data (Prop.*) by row name; values as strings
    user: dict  # User.* cells by row name; values as strings
    pin: tuple
    size: tuple
    one_d: bool
    page: int
    hidden: bool = False  # nothing drawn on the page: all geometry NoShow / no visible fill+line, and no visible text
    style: dict = field(default_factory=dict)  # LineColor / LineWeight / LinePattern / FillForegnd as Visio prints them (ResultStr)
    loc: Optional[tuple] = None  # (LocPinX, LocPinY): where `pin` sits inside the shape (a list / D is pinned at its top-left: (0, Height)); None = centred
    verts: Optional[list] = None  # connector only: the vertices of its route as page points [[x, y], ...] (begin .. end); None = unknown
    dynamic: Optional[bool] = None  # connector only: a Visio DYNAMIC connector (re-routes itself when a glued shape moves); None = unknown
    layers: list = field(default_factory=list)  # names of the page layers the shape belongs to
    link: Optional[str] = None  # name of the page its (first) hyperlink points to (Visio sub-address, same document); None = no link
    line: dict = field(default_factory=dict)  # connector line look: weight_pt (float), pattern (1 solid / 2 dashed ...), color ("#rrggbb"), end_arrow (int);
    #                                           the COM reader fills all four for every 1-D shape, the simulator only what an op set
    walk: Optional[list] = None  # connector only: the stored route of a walking connector Visio has not walked yet (vsdx/read.py `provisional`):
    #                              what other readers draw; Visio replaces it, so only D004 judges it (a straight hop) and `verts` stays empty. Not serialised

    def bbox(self) -> tuple:
        """(x0, y0, x1, y1) on the page (ignores rotation); the pin is the centre unless the shape says where it sits."""
        (px, py), (w, h) = self.pin, self.size
        lx, ly = self.loc if self.loc is not None and not self.one_d else (w / 2, h / 2)
        return px - lx, py - ly, px - lx + w, py - ly + h

    def to_dict(self) -> dict:
        d = self._to_dict()
        if self.style:
            d["style"] = dict(self.style)
        if self.loc is not None:
            d["loc"] = list(self.loc)
        if self.verts is not None:
            d["verts"] = [list(v) for v in self.verts]
        if self.dynamic is not None:
            d["dynamic"] = self.dynamic
        if self.layers:
            d["layers"] = list(self.layers)
        if self.link is not None:
            d["link"] = self.link
        if self.line:
            d["line"] = dict(self.line)
        return d

    def _to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "master": self.master, "text": self.text,
                "data": dict(self.data), "user": dict(self.user),
                "pin": list(self.pin), "size": list(self.size),
                "one_d": self.one_d, "page": self.page, "hidden": self.hidden}

    @classmethod
    def from_dict(cls, d: dict) -> "Shape":
        return cls(d["id"], d["name"], d["master"], d["text"],
                   dict(d["data"]), dict(d["user"]),
                   tuple(d["pin"]), tuple(d["size"]), d["one_d"], d["page"], bool(d.get("hidden", False)),
                   dict(d.get("style") or {}), tuple(d["loc"]) if d.get("loc") is not None else None,
                   [tuple(v) for v in d["verts"]] if d.get("verts") is not None else None, d.get("dynamic"),
                   list(d.get("layers") or []), d.get("link"), dict(d.get("line") or {}))


@dataclass
class Connect:
    connector_id: int
    end: str  # "begin" | "end"
    to_id: int
    to_cp: Optional[str] = None  # connection-point row name; None = dynamic glue
    to_cp_noshow: bool = False  # glued to a point the master currently parks as unused (e.g. in5 of a 2-input gate)
    x: Optional[float] = None  # page position (inch) of the glued connector end (None: unknown, e.g. simulated)
    y: Optional[float] = None

    def to_dict(self) -> dict:
        d = {"connector_id": self.connector_id, "end": self.end,
             "to_id": self.to_id, "to_cp": self.to_cp, "to_cp_noshow": self.to_cp_noshow}
        if self.x is not None and self.y is not None:
            d["x"], d["y"] = self.x, self.y
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Connect":
        return cls(d["connector_id"], d["end"], d["to_id"], d.get("to_cp"), bool(d.get("to_cp_noshow", False)),
                   d.get("x"), d.get("y"))


@dataclass
class Container:
    id: int
    kind: str  # "plain" | "list"
    members: list = field(default_factory=list)  # ordered for lists; may include 1-D shapes
    direction: Optional[int] = None  # Visio list direction cell; None for plain

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "members": list(self.members),
                "direction": self.direction}

    @classmethod
    def from_dict(cls, d: dict) -> "Container":
        return cls(d["id"], d["kind"], list(d.get("members", [])), d.get("direction"))


@dataclass
class Page:
    index: int
    name: str
    width: float
    height: float
    shapes: dict = field(default_factory=dict)
    connects: list = field(default_factory=list)
    containers: dict = field(default_factory=dict)
    layers: dict = field(default_factory=dict)  # layer name -> {"visible": bool, "printable": bool}

    def list_blocks(self, container_id: int) -> list:
        """Members of the container in order, excluding 1-D shapes (connectors)."""
        c = self.containers[container_id]
        return [m for m in c.members if not (m in self.shapes and self.shapes[m].one_d)]

    def to_dict(self) -> dict:
        return {"index": self.index, "name": self.name, "width": self.width,
                "height": self.height,
                "shapes": [s.to_dict() for s in self.shapes.values()],
                "connects": [c.to_dict() for c in self.connects],
                "containers": [c.to_dict() for c in self.containers.values()],
                **({"layers": {k: dict(v) for k, v in self.layers.items()}} if self.layers else {})}

    @classmethod
    def from_dict(cls, d: dict) -> "Page":
        shapes = {s["id"]: Shape.from_dict(s) for s in d.get("shapes", [])}
        conts = {c["id"]: Container.from_dict(c) for c in d.get("containers", [])}
        return cls(d["index"], d["name"], d["width"], d["height"], shapes,
                   [Connect.from_dict(c) for c in d.get("connects", [])], conts,
                   {k: dict(v) for k, v in (d.get("layers") or {}).items()})


@dataclass
class Document:
    path: str
    pages: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"path": self.path, "pages": [p.to_dict() for p in self.pages]}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True)

    @classmethod
    def from_dict(cls, d: dict) -> "Document":
        return cls(d["path"], [Page.from_dict(p) for p in d.get("pages", [])])


SPAN_LABEL_ROLE = "WaveSpanLabel"     # Shape Data Role of a span's label shape (0.6.8): a text-only Text shape in front of the page
LEADER_ROLE = "WaveLeader"            # Shape Data Role of a span label's leader: a 1-D line (WaveEdge master, no arrow, no text) glued to
#                                       the label shape and the span's cell (0.6.12); before, a Text shape drawing the line, its ends in
#                                       Shape Data X0 / Y0 / X1 / Y1


def is_leader(s) -> bool:
    """A span label's leader line (either kind): not an arrow, not a label."""
    return s is not None and (s.data or {}).get("Role") == LEADER_ROLE


def one_line(text: str) -> str:
    """A label as written in the source: a label shape drawn on two lines (0.6.12: an explicit line break) reads as one line."""
    return re.sub(r"\s*[\r\n\v\u2028\u2029]+\s*", " ", text or "").strip()


def span_label_shape(page, s):
    """The label shape of WaveSpan `s` (0.6.8): the Text shape with Role WaveSpanLabel whose Shape Data LabelKey equals the span's
    (the lowest id when several do); None when the span has no key (built before 0.6.8) or its label shape was deleted."""
    key = str((s.data or {}).get("LabelKey") or "").strip()
    if page is None or not key:
        return None
    n = len(page.shapes)
    idx = page.__dict__.get("_span_labels")
    if idx is None or idx[0] != n:
        by: dict = {}
        for x in sorted(page.shapes.values(), key=lambda x: x.id):
            if x.data.get("Role") == SPAN_LABEL_ROLE and str(x.data.get("LabelKey") or "").strip():
                by.setdefault(str(x.data["LabelKey"]).strip(), x)
        idx = (n, by)
        page.__dict__["_span_labels"] = idx
    t = idx[1].get(key)
    return t if t is not None and t.id in page.shapes else None


def wave_label(s, page=None) -> str:
    """The label of a WaveSpan / WaveEdge. A span built by 0.6.8 shows its label as a separate text-only shape in front of the page
    (span_label_shape, `page` given): its text wins, so an edit made in Visio is read. Else the shape's own text (the builder wrote the
    label as plain text in 0.6.6 / 0.6.7; an arrow's label still is), else Shape Data Label (pages built before 0.6.6 show it through
    the master's field). A label shape deleted or emptied by hand falls back the same way."""
    t = span_label_shape(page, s)
    if t is not None and (t.text or "").strip():
        return one_line(t.text)
    t = (s.text or "").strip()
    if t:
        return one_line(t)
    for k, v in s.data.items():
        if k.lower() == "label":
            return (v or "").strip()
    return ""


def load_model(path: str) -> Document:
    with open(path, encoding="utf-8-sig") as f:  # utf-8-sig: PowerShell may write a BOM
        return Document.from_dict(json.load(f))
