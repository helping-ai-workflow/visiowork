"""Exact text widths and line breaks, for judging a page a person drew (lint/hand.py). NOT used by the builders, the preview or the
rules for generated pages: those keep visiowork.textw's estimate (Arial x 1.15 for every font), so what is generated does not change.

Widths are the plain advance widths of the font the text is set in (fontw_data.py: Times New Roman, Arial, Courier New, Calibri,
regular and bold), which is what GDI+ measures to 0.001 in. An italic counts as its upright face. A CJK character counts 1 em; any
other character the table lacks 0.6 em.

A font without a table is estimated: by its name a monospaced one (0.6 em a character; a CJK character 1.2 em in one made for a CJK
region), any other as wide as Arial. A finding must not rest on a guess, so where a text ENDS is judged with `low`: 0.85 of that, about what
a narrow font takes. Where it wraps follows the plain estimate."""
from __future__ import annotations

import re
from functools import lru_cache

from visiowork.fontw_data import WIDTHS

ALIAS = {"times": "times new roman", "liberation serif": "times new roman", "helvetica": "arial", "liberation sans": "arial",
         "courier": "courier new", "liberation mono": "courier new", "carlito": "calibri"}
LOW = 0.85                        # of Arial's widths: an unknown font is taken to be at least so wide
_MONO = re.compile(r"mono|consolas|courier|code", re.I)
_CJK_FACE = re.compile(r"\b(?:CN|JP|TW|HK|SC|TC|KR)\b")
FIT_TOL = 0.01                    # inches a line may be wider than its block before it wraps (rounding of the stored cells)


def known(font: str) -> bool:
    f = (font or "").strip().lower()
    return (ALIAS.get(f, f), False) in WIDTHS


@lru_cache(maxsize=4096)
def char_em(ch: str, font: str, bold: bool = False, low: bool = False) -> float:
    """Advance width of one character, in em. `low`: the least a font without a table is taken to need."""
    o = ord(ch)
    f = (font or "").strip().lower()
    t = WIDTHS.get((ALIAS.get(f, f), bool(bold)))
    mono = t is None and _MONO.search(f)
    if o >= 0x2E80:
        return 1.2 if mono and _CJK_FACE.search(font) else 1.0
    if mono:
        return 0.6
    if t is None:
        return char_em(ch, "arial", bold) * (LOW if low else 1.0)
    if 32 <= o <= 126:
        return t[0][o - 32] / 2048
    if 160 <= o <= 255:
        return t[1][o - 160] / 2048
    return t[2][o] / 2048 if o in t[2] else 0.6


def width(text: str, size_pt: float, font: str, bold: bool = False, low: bool = False) -> float:
    """Inches one line of text is wide at `size_pt`."""
    return sum(char_em(c, font, bold, low) for c in text) * size_pt / 72


def _breaks_after(a: str, b: str) -> bool:
    """A line may end between the characters a and b (a space, a hyphen between two words, beside a CJK character)."""
    return a in " \t" or (a == "-" and b not in " -" and not b.isdigit()) or (b not in " \t" and (ord(a) >= 0x2E80 or ord(b) >= 0x2E80))


def wrap(chars: list, room: float | None) -> list:
    """The lines a text is shown in: `chars` = [(character, its width in inches, ...)], `room` = the inches between the block's margins
    (None: no limit). Explicit breaks first, then words wrapped greedily; a word wider than the block is broken inside, as Visio does.
    Returns the same tuples, a list a line; spaces at a line's end are dropped (they take no room)."""
    paras, cur = [], []
    for c in chars:
        if c[0] in "\n\v\u2028\u2029":
            paras.append(cur)
            cur = []
        elif c[0] != "\r":
            cur.append(c)
    paras.append(cur)
    out = []
    for p in paras:
        if room is None or _sum(_rstrip(p)) <= room + FIT_TOL:
            out.append(_rstrip(p))
            continue
        words, cur = [], []
        for i, c in enumerate(p):
            cur.append(c)
            if i + 1 == len(p) or (_breaks_after(c[0], p[i + 1][0]) and p[i + 1][0] not in " \t"):
                words.append(cur)
                cur = []
        line: list = []
        for w in words:
            if line and _sum(line) + _sum(_rstrip(w)) > room + FIT_TOL:
                out.append(_rstrip(line))
                line = []
            while _sum(_rstrip(line + w)) > room + FIT_TOL and len(w) > 1:      # a word wider than the block
                k, used = 0, 0.0
                while k < len(w) and used + w[k][1] <= room + FIT_TOL:
                    used += w[k][1]
                    k += 1
                k = max(k, 1)
                out.append(w[:k])
                w = w[k:]
            line = line + w
        out.append(_rstrip(line))
    return out


def _sum(chars: list) -> float:
    return sum(c[1] for c in chars)


def _rstrip(chars: list) -> list:
    n = len(chars)
    while n and chars[n - 1][0] in " \t":
        n -= 1
    return chars[:n]
