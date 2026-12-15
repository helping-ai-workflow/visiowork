#!/bin/bash
# like run.sh but forwards script args: run1.sh script.ps1 timeout -From x -To y
s=$1; t=$2; shift 2
ids() { powershell.exe -c "(Get-CimInstance Win32_Process -Filter \"Name='VISIO.EXE'\" | % { \$_.ProcessId }) -join ','" | tr -d '\r'; }
b=$(ids)
"$(dirname "$0")"/bom.sh >/dev/null; timeout $t powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w $s)" "$@" 2>&1 | tr -d '\r'
a=$(ids)
if [ "$a" != "$b" ]; then
  powershell.exe -c "\$old='$b' -split ','; Get-CimInstance Win32_Process -Filter \"Name='VISIO.EXE'\" | ? { \$old -notcontains [string]\$_.ProcessId -and [string]\$_.CommandLine -match '/Invisible' } | % { Stop-Process -Id \$_.ProcessId -Force; 'reaped '+\$_.ProcessId }" | tr -d '\r'
  a=$(ids)
fi
echo "WRAPPER VISIO pids before=[$b] after=[$a]"
# Document Recovery hygiene: an instance that ended abnormally leaves entries in AutoRecover11.ini; drop our own (under %TEMP%\visiowork)
echo "WRAPPER recovery scrubbed=$(cd "$(dirname "$0")/../.." && python3 -c 'from visiowork import com; print(com.scrub_recovery())')"
