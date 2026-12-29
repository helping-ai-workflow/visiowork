"""C008 and a box that holds other shapes, decided line by line: the box is the ground of a wire between two shapes in it, and of one that
leaves a block in it; it is an obstacle for every other line when its own name stands in the middle of it."""
import math

import pytest
from hand_page import HandDoc, geometry


def found(d, tmp_path):
    from visiowork.check import check
    return sorted((v.rule, *sorted(v.shape_ids)) for v in check(d.save(tmp_path / "d.vsdx")).violations)


FORMS = {"filled": {}, "unfilled": dict(fill=0), "dashed": dict(fill=0, line=2), "group": None}
CAPTIONS = {"centre": {}, "left": dict(halign=0), "right": dict(halign=2), "top": dict(valign=0), "none": {}}


class Frame:
    """A page with a container w x h round (5.5, 4.25) and blocks in it; `at(x, y)`: page point of a place counted from its centre."""

    def __init__(self, w, h, blocks, form="filled", caption="centre", scale=1.0, text="s0") -> None:
        self.d = HandDoc()
        self.p = p = self.d.page(w=14, scale=scale)
        self.size = 8 * scale
        cx, cy, name, kw = 7, 4.25, "" if caption == "none" else "chip_top", CAPTIONS[caption]
        self.w, self.h, self.c = w, h, (cx, cy)
        self.out = [p.box(cx + dx, 0.6, 1, 0.4, "alarm_hub", size=self.size) for dx in (-5, 5)]
        if form == "group":
            self.q = into = p.group(cx, cy, w, h, text=name)
            va, ha = kw.get("valign", 1), kw.get("halign", 1)
            p.xml[into][1] = p.xml[into][1].replace('<Cell N="VerticalAlign" V="0"/>', f'<Cell N="VerticalAlign" V="{va}"/>') + \
                f'<Section N="Character"><Row IX="0"><Cell N="Size" V="{self.size / 72}"/></Row></Section>' \
                f'<Section N="Paragraph"><Row IX="0"><Cell N="HorzAlign" V="{ha}"/></Row></Section>' + \
                geometry([(0, 0), (w, 0), (w, h), (0, h), (0, 0)])
            ox, oy = w / 2, h / 2
        else:
            self.q, into, (ox, oy) = p.box(cx, cy, w, h, name, size=self.size, **kw, **FORMS[form]), None, (cx, cy)
        self.into, self.o = into, (ox, oy)
        self.blocks = [self.box(*b, text) for b in blocks]

    def box(self, x, y, w, h, text="") -> int:
        return self.p.box(self.o[0] + x, self.o[1] + y, w, h, text, into=self.into, size=self.size)

    def at(self, x, y) -> tuple:
        return self.c[0] + x, self.c[1] + y

    def wire(self, a, b, txt, begin=None, end=None, text="req", **kw) -> int:
        glue = {k: (v, "pin") for k, v in (("begin", begin), ("end", end)) if v is not None}
        return self.p.line(self.at(*a), self.at(*b), text, txt=self.at(*txt), size=self.size, **glue, **kw)


def row(n, w, h, y, pitch):
    return [((i - (n - 1) / 2) * pitch, y, w, h) for i in range(n)]


# ---------------------------------------------------------------- containers whose blocks fill less than a quarter of them
SPARSE = {"6x4 of 2": (6, 4, row(2, 1.2, 0.6, 1, 3)), "8x5 of 4": (8, 5, row(2, 1.2, 0.6, 1.5, 3) + row(2, 1.2, 0.6, -1.5, 3)),
          "10x6 of 6": (10, 6, row(3, 1.2, 0.6, 1.5, 3) + row(3, 1.2, 0.6, -1.5, 3)),
          "6x4 of 6": (6, 4, row(3, 1.2, 0.8, 1.2, 2) + row(3, 1.2, 0.8, -1.2, 2))}


@pytest.mark.parametrize("scale", [1.0, 0.5])
@pytest.mark.parametrize("caption", CAPTIONS)
@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("what", SPARSE)
def test_a_wire_in_a_container_or_leaving_it_has_its_label_on_the_containers_ground(tmp_path, what, form, caption, scale):
    f = Frame(*SPARSE[what], form, caption, scale)
    (x0, y, w, h), (x1, *_) = SPARSE[what][2][:2]
    f.wire((x0 + w / 2, y), (x1 - w / 2, y), ((x0 + x1) / 2, y + 0.1), *f.blocks[:2])                       # inside
    f.wire((x0, y - h / 2), (-5, 0.6 - f.c[1]), (x0 - 0.1, y - h / 2 - 0.3), f.blocks[0], f.out[0])            # leaving
    assert [v for v in found(f.d, tmp_path) if v[0] != "D004"] == []                  # one may run through a caption: D004's to say


@pytest.mark.parametrize("caption", ["left", "right"])
@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("n", [2, 5])
def test_a_band_with_its_caption_at_one_side(tmp_path, n, form, caption):
    f = Frame(10, 2, row(n, 0.8, 0.6, 0, 1.6), form, caption)
    x0, x1 = (b[0] for b in row(n, 0.8, 0.6, 0, 1.6)[:2])
    f.wire((x0 + 0.4, 0), (x1 - 0.4, 0), ((x0 + x1) / 2, 0.1), *f.blocks[:2])
    f.wire((-5.5, -0.7), (5.5, -0.7), (0, -0.6), *f.out)                                                     # past the blocks
    assert found(f.d, tmp_path) == []


@pytest.mark.parametrize("glued", [True, False])
@pytest.mark.parametrize("caption", CAPTIONS)
@pytest.mark.parametrize("form", FORMS)
def test_a_line_through_a_container_without_an_end_in_it(tmp_path, form, caption, glued):
    """With its name in the middle the box is judged as a block, else as a frame."""
    f = Frame(*SPARSE["6x4 of 2"], form, caption)
    n = f.wire((-4, -1), (4, -1), (0, -0.9), *(f.out if glued else ()))
    assert [v for v in found(f.d, tmp_path) if v[0] == "C008"] == [("C008", f.q, n)] * (caption == "centre")


@pytest.mark.parametrize("caption", ["centre", "left", "right", "top"])
@pytest.mark.parametrize("form", FORMS)
def test_a_label_on_the_caption_or_on_a_block_of_the_container_is_reported(tmp_path, form, caption):
    text = {"centre": (0, 0), "left": (-2.65, 0), "right": (2.65, 0), "top": (0, 1.87)}[caption]
    for end in (1, None):                                                       # the wire inside, or leaving
        f = Frame(*SPARSE["6x4 of 2"], form, caption)
        third = f.box(0, -1.2, 1.2, 0.6, "s1")
        ends = [f.blocks[0], f.blocks[1] if end else f.out[1]]
        to = (0.9, 1) if end else (5, 0.6 - f.c[1])
        n = f.wire((-0.9, 1), to, text, *ends)
        m = f.wire((-0.9, 0.8), (to[0], to[1] - 0.2), (0.4, -1.05), *ends, text="ack")
        assert [v for v in found(f.d, tmp_path) if v[0] != "D004"] == sorted([("C008", f.q, n), ("C008", *sorted((third, m)))])


def test_a_wire_whose_ends_only_stand_at_the_blocks(tmp_path):
    """Not glued: C001 says so, C008 is clean. An end on the empty ground of the container is at no shape."""
    f = Frame(*SPARSE["6x4 of 2"])
    a = f.wire((-0.9, 1), (0.9, 1), (0, 1.1))
    b = f.wire((-1.5, 0.7), (-5, 0.6 - f.c[1]), (-1.7, 0.3))
    assert found(f.d, tmp_path) == [("C001", a), ("C001", b)]
    f = Frame(*SPARSE["6x4 of 2"])
    a = f.wire((-2, -1), (2, -1), (0, -0.9))
    assert found(f.d, tmp_path) == [("C001", a), ("C008", f.q, a)]


def test_a_wire_from_a_port_square_of_a_block_in_the_container(tmp_path):
    """The square lies in the block, or half out of it: the wire leaves the block, and the container."""
    for x in (-0.95, -0.9):
        f = Frame(*SPARSE["6x4 of 2"])
        s = f.box(x, 1, 0.1, 0.1)
        f.wire((x, 1), (5, 0.6 - f.c[1]), (0, 0.6), s, f.out[1])
        assert found(f.d, tmp_path) == []


def test_containers_in_a_container(tmp_path):
    """A wire between blocks of two inner ones: each of the three is its ground."""
    f = Frame(10, 4, [])
    inner = [f.p.box(*f.at(x, 0), 4, 3, "part", size=8) for x in (-2.5, 2.5)]
    a, b = (f.box(x, 1, 0.8, 0.5, "s0") for x in (-3.5, 3.5))
    for x in (-1.5, 0, 1.5):
        f.wire((-3.1, 1), (3.1, 1), (x, 1.1), a, b)
    assert [v for v in found(f.d, tmp_path) if v[0] == "C008"] == [] and len(inner) == 2


# ---------------------------------------------------------------- blocks that hold small things
@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("sub", [(0.4, 0.2, "cfg"), (0.5, 0.25, ""), (0.15, 0.15, "")])
def test_an_unrelated_line_over_a_block_is_reported(tmp_path, form, sub):
    """The block holds a labelled sub-box, a port box or a pin square, another line is glued to it; the label's own line runs outside the block,
    or through it."""
    for y in (-1.5, -0.6):
        f = Frame(3, 2, [], form)
        s = f.box(1.1, 0.7, *sub)
        f.wire((1.1, 0.7), (5, 0.6 - f.c[1]), (3, 0), s, f.out[1], text="")
        n = f.wire((-4, y), (4, y), (-0.7, -0.5), *f.out)
        assert found(f.d, tmp_path) == [("C008", f.q, n)]


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("glued", [True, False])
@pytest.mark.parametrize("size", [0.12, 0.2, 0.39])
def test_a_wire_from_a_pin_square_of_a_block_is_reported_on_the_block(tmp_path, form, glued, size):
    f = Frame(3, 2, [], form)
    s = f.box(-1.45 + size / 2, -0.6, size, 0.19)
    n = f.wire((-1.45 + size / 2, -0.6), (5, 0.6 - f.c[1]), (0.4, -0.75), s if glued else None, f.out[1])
    assert [v for v in found(f.d, tmp_path) if v[0] == "C008"] == [("C008", f.q, n)]


def test_the_size_of_the_block_at_the_end_counts_on_paper(tmp_path):
    for scale, want in ((1.0, 0), (0.5, 1)):                                     # 0.6 x 0.3 in, and half of it
        f = Frame(4, 3, [], scale=scale)
        s = f.box(-1.2, 1, 0.6, 0.3)
        n = f.wire((-0.9, 1), (5, 0.6 - f.c[1]), (0.3, 0.6), s, f.out[1])
        assert found(f.d, tmp_path) == [("C008", f.q, n)] * want


def test_a_line_from_the_blocks_own_border_is_judged_as_before(tmp_path):
    """Glued to the block itself, not to a thing in it."""
    f = Frame(3, 2, [])
    f.box(1.1, 0.7, 0.15, 0.15)
    n = f.wire((-1.5, 0), (-5, 0.6 - f.c[1]), (-0.9, -0.5), f.q, f.out[0])
    assert found(f.d, tmp_path) == [("C008", f.q, n)]


@pytest.mark.parametrize("angle", [0.0, math.pi / 2])
def test_a_name_is_in_the_middle_along_its_lines_too(tmp_path, angle):
    """A name aligned to one side of the box is a heading; one that fills the box from side to side, however aligned, is the block's name."""
    for text, want in (("s0", 0), ("pipe_core and check_unit", 1)):
        d = HandDoc()
        p = d.page()
        a, b = p.box(1, 1, 1, 0.6, "s0"), p.box(9, 1, 1, 0.6, "s1")
        w, h = 2, 2
        q = p.box(5, 4, w, h, text, halign=0, more=dict(TxtAngle=angle))
        p.box(5.7, 4.8, 0.45, 0.22, "cfg")
        n = p.line((1.5, 1), (8.5, 1), "req", begin=(a, 2), end=(b, 1), txt=(5.6, 3.3))
        assert found(d, tmp_path) == [("C008", q, n)] * want
