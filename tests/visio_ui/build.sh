#!/bin/bash
# build.sh [stage]: build the stage pair from the product stencil (headless), then patch the docked-stencil path to the bare file name.
# The real-UI runs (acc.sh) take MOUSE / KEYBOARD FOCUS: never run them while somebody is working; ask first.
d=$(dirname "$(readlink -f "$0")"); st=${1:-stage}
root=$(readlink -f "$d/../..")
python3 - "$root" <<'PY' > /tmp/visio_ui_stencil.txt
import sys; sys.path.insert(0, sys.argv[1])
from visiowork.stencil import build; print(build.local_vssx())
PY
"$d/run.sh" "$d/build_stage.ps1" 600 -Stencil "$(cat /tmp/visio_ui_stencil.txt)" -Stage $st
python3 "$d/patch_dock.py" "$(wslpath "$(cd /mnt/c && cmd.exe /c 'echo %TEMP%' 2>/dev/null | tr -d '\r')")/visiowork/visio_ui/$st/q5_ui_test.vsdx"
