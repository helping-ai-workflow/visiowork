"""Opt-in guard for the real-UI harness: it starts a VISIBLE Visio and takes mouse / keyboard focus, so it never runs by accident
(e.g. via a command-line `-m` that replaces pytest.ini's addopts). Set VISIOWORK_UI_GATE=1 to run it (final gate, user agreed)."""
import os

import pytest


@pytest.fixture(scope="module", autouse=True)
def _ui_gate():
    # module scope + autouse: instantiated before the module-scoped `stage` fixture, so nothing is started when the gate is closed
    if os.environ.get("VISIOWORK_UI_GATE") != "1":
        pytest.fail("real-UI harness refused: it opens a visible Visio and takes mouse/keyboard focus. "
                    "Set VISIOWORK_UI_GATE=1 to opt in (final gate only, after the user agreed).", pytrace=False)
