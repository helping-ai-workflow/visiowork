#!/bin/bash
# acc.sh [stage]: STEP-4 acceptance in the real UI (fresh copy of the stage pair per run); summary in acc_result.txt
d=$(dirname "$(readlink -f "$0")"); st=${1:-stage}; WT=$(cd /mnt/c && cmd.exe /c 'echo %TEMP%' 2>/dev/null | tr -d '\r'); S="$WT\\visiowork\\visio_ui\\$st\\"
out=$d/acc_result.txt; : > $out
run() { tag=$1; shift; "$d/run.sh" "$d/h.ps1" 1800 -PreClick -Src "$S" -Tag $tag -Steps "$1" > /tmp/visio_ui/$tag.txt 2>&1
  echo "== $tag: $1" >> $out; grep -E 'STEP|FAIL|ERROR|RESULT|WRAPPER|focus held|VISIO before|VISIO after' /tmp/visio_ui/$tag.txt | cut -c1-260 >> $out
  echo "   checks PASS=$(grep -c ' PASS ' /tmp/visio_ui/$tag.txt) FAIL=$(grep -c ' FAIL ' /tmp/visio_ui/$tag.txt)" >> $out; tail -3 $out; }
mkdir -p /tmp/visio_ui
run accA 'drop;ins:2:below;ins:3:below;del:4;ins:1:above'
run accB1 'drop;ins:1:below;ins:1:above;ins:4:above;ins:4:above;ins:1:below;ins:1:above;ins:7:above;del:1'
run accB2 'drop;ins:1:below;ins:2:below;ins:3:below;ins:5:above;ins:5:below;ins:5:below;del:3;ins:6:above'
run accB3 'drop;ins:1:below;ins:3:above;ins:1:above;del:1;ins:3:above;del:2;ins:4:below;del:5'
run accC 'drop;ins:2:below;undo;ins:1:above;undo;ins:2:below;del:3;undo;name:1:clock;undo;bmenu:2:3:設為 0;undo;bmenu:2:2:設為 data;undo;btype:2:4:0;undo;ins:1:below;ins:2:below;ins:3:above;undo;undo;undo;del:2;del:2;undo;undo;undo'
run accDEF 'drop;ins:2:below;bmenu:2:1:設為 1;name:3:data_valid;btype:3:2:1;btype:3:3:1;bmenu:3:2:設為 0;bmenu:3:4:設為 data;btype:3:4:A;bmenu:3:5:設為 data;bdrag:3:3:1;btype:3:6:1;bdrag:3:6:3;ins:3:below;name:4:foo;bmenu:4:6:設為 1;save;reopen;del:2;undo;ins:1:below;name:2:bar;bmenu:2:3:設為 1;undo;del:3;undo;ins:5:above;save;reopen'
