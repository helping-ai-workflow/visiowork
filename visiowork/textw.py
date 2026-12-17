"""Text width estimates shared by the builders, the preview and `check` (0.6.12).

The labels used to be sized at 0.55 em a character: narrower than Arial's real advance widths for capitals and wide letters (W, M,
m), and with too little room for the label shape's own margins, so Visio wrapped a label, even inside one word. The estimate is now
Arial's advance widths (1/1000 em; Liberation Sans is metric-compatible) times SAFETY (screen hinting and Visio's own text layout
run a little wider than the advance widths), never below the old 0.55 em a character, so no label lays out narrower than before.
Calibri (the theme's other font) is narrower than Arial at every printable ASCII character. A CJK character counts 1 em, any other
character outside ASCII 0.6 em. The shapes themselves size by GUARD(TEXTWIDTH(TheText)) in Visio; this estimate places them and is
what every reader sees until Visio recalculates (vsdx.recalc evaluates TEXTWIDTH with it)."""
from __future__ import annotations

# Arial advance widths, 1/1000 em, for ' ' (32) .. '~' (126)
_ARIAL = (278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556,
          556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
          667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556,
          556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584)
SAFETY = 1.15                     # over Arial's advance widths
BOLD = 1.1                        # Arial Bold is about this much wider than Arial
OLD_K = 0.55                      # the old estimate (em a character): the floor


def em(line: str) -> float:
    """Arial width of one line, in em."""
    out = 0.0
    for ch in line:
        o = ord(ch)
        out += _ARIAL[o - 32] / 1000 if 32 <= o <= 126 else 1.0 if o >= 0x2E80 else 0.6
    return out


def line_w(line: str, size_pt: float, k: float = OLD_K, bold: bool = False) -> float:
    """Inches one line of text needs at `size_pt` (no margins)."""
    return max(len(line) * k, em(line) * SAFETY * (BOLD if bold else 1.0)) * size_pt / 72


def text_w(text: str, size_pt: float, k: float = OLD_K, bold: bool = False) -> float:
    """Inches the widest line of `text` (explicit line breaks) needs at `size_pt` (no margins)."""
    return max((line_w(x, size_pt, k, bold) for x in str(text).replace("\r", "\n").split("\n")), default=0.0)
