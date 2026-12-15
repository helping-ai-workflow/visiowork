"""Lane / group colours: "#rgb", "#rrggbb" or a theme name (blue / green / orange / red / grey ...) -> "#rrggbb"."""
from __future__ import annotations

import re
from typing import Optional

_THEME: dict = {}


def theme() -> dict:
    """The `wave:` section of stencil/src/_theme.yaml (the single source of the reference waveform look)."""
    if not _THEME:
        from visiowork.stencil.build import SRC_DIR, load_theme
        try:
            _THEME.update(load_theme()["wave"])
        except FileNotFoundError as e:
            raise RuntimeError(
                f"visiowork theme not found: expected {SRC_DIR / '_theme.yaml'} (the plugin root must be a repo checkout, "
                "run with PYTHONPATH=<plugin root> or `pip install -e <plugin root>`; non-editable installs are unsupported)") from e
    return _THEME


def norm_color(c) -> Optional[str]:
    """Lower-case "#rrggbb", or None when `c` is empty / not a colour."""
    if not isinstance(c, str):
        return None
    s = c.strip().lower()
    if s in theme()["colors"]:
        return theme()["colors"][s]
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", s)
    if not m:
        return None
    h = m.group(1)
    return "#" + ("".join(ch * 2 for ch in h) if len(h) == 3 else h)
