#!/bin/bash
# publish the verified stage pair + checklist to Downloads (our own q5_* / Q5-UI-CHECKLIST.md only).
# Stop if a Visio/Office lock file for our files exists; copy to tmp names, re-check, then rename over the old files.
set -e
d=$(dirname "$(readlink -f "$0")"); DL="$(wslpath "$(cd /mnt/c && cmd.exe /c 'echo %USERPROFILE%' 2>/dev/null | tr -d '\r')")/Downloads"; ST="$(wslpath "$(cd /mnt/c && cmd.exe /c 'echo %TEMP%' 2>/dev/null | tr -d '\r')")/visiowork/visio_ui/stage"
locks() { ls -a "$DL" | grep -E '^~\$+(q5_ui_test|q5_blocks|Q5-UI-CHECKLIST)' || true; }
[ -n "$(locks)" ] && { echo "LOCKED: $(locks) - stop"; exit 3; }
cp "$ST/q5_blocks.vssx" "$DL/q5_blocks.vssx.visio_uitmp"; cp "$ST/q5_ui_test.vsdx" "$DL/q5_ui_test.vsdx.visio_uitmp"; cp "$d/Q5-UI-CHECKLIST.md" "$DL/Q5-UI-CHECKLIST.md.visio_uitmp"
[ -n "$(locks)" ] && { rm -f "$DL"/*.visio_uitmp; echo "LOCKED (re-check): $(locks) - stop"; exit 3; }
for f in q5_blocks.vssx q5_ui_test.vsdx Q5-UI-CHECKLIST.md; do mv -f "$DL/$f.visio_uitmp" "$DL/$f" || { rm -f "$DL"/*.visio_uitmp; echo "RENAME FAILED (in use?): $f - stop"; exit 4; }; done
ls -la "$DL"/q5_* "$DL"/Q5-UI-CHECKLIST.md; md5sum "$ST"/q5_* "$DL"/q5_*
