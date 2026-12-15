"""Real-UI acceptance of the waveform masters (marker `visio_ui`, excluded by default; NEVER run during development).

It starts its own visible Visio (own PID, proven) and drives the real mouse / keyboard: the user's focus is taken for a few seconds per
operation. Run only at the final gate, after the user has agreed to the time slot:

    VISIOWORK_UI_GATE=1 rtk proxy python3 -m pytest -m visio_ui tests/visio_ui -q

Without VISIOWORK_UI_GATE=1 every test here fails immediately (tests/visio_ui/conftest.py) and nothing is started.

The sequences are the acceptance runs of the list-based wave structure; every step reads the state back and checks validity (rows contiguous,
no ghost, aligned columns, edges consistent, Ctrl+Z restores the previous state exactly). A run passes when its RESULT line says fails=0.
"""
import pathlib
import re
import subprocess

import pytest

from visiowork import com

pytestmark = pytest.mark.visio_ui
HERE = pathlib.Path(__file__).resolve().parent
SEQUENCES = {
    "accA": "drop;ins:2:below;ins:3:below;del:4;ins:1:above",
    "accB1": "drop;ins:1:below;ins:1:above;ins:4:above;ins:4:above;ins:1:below;ins:1:above;ins:7:above;del:1",
    "accC": "drop;ins:2:below;undo;ins:1:above;undo;ins:2:below;del:3;undo;name:1:clock;undo;bmenu:2:3:設為 0;undo;bmenu:2:2:設為 data;undo",
    "accDEF": "drop;ins:2:below;bmenu:2:1:設為 1;name:3:data_valid;btype:3:2:1;bdrag:3:3:1;save;reopen;del:2;undo;ins:1:below;save;reopen",
}


@pytest.fixture(scope="module")
def stage():
    subprocess.run(["bash", str(HERE / "build.sh"), "stage"], check=True, timeout=900)
    return com.win_tmp() + "\\visio_ui\\stage\\"


@pytest.mark.parametrize("tag", sorted(SEQUENCES))
def test_real_ui_sequence(stage, tag):
    r = subprocess.run(["bash", str(HERE / "run.sh"), str(HERE / "h.ps1"), "1800", "-PreClick", "-Src", stage, "-Tag", tag,
                        "-Steps", SEQUENCES[tag]], capture_output=True, timeout=2400)
    out = r.stdout.decode("utf-8", "replace")
    m = re.search(r"RESULT tag=\S+ fails=(\d+)", out)
    assert m, out[-2000:]
    assert int(m.group(1)) == 0, out[-4000:]
    b = re.search(r"WRAPPER VISIO pids before=\[([^\]]*)\] after=\[([^\]]*)\]", out)
    assert b and b.group(1) == b.group(2), "a Visio instance was left behind"
