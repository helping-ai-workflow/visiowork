# Q9 readback helpers (dot-source after q9_lib.ps1)
function Near($a,$b){ [math]::Abs($a-$b) -lt 0.001 }
function FindD($pg){ foreach($s in $pg.Shapes){ if($s.CellExists('User.IsWD',0)){ return $s } }; $null }
function AllLanes($pg){ $o=@(); foreach($s in $pg.Shapes){ if($s.CellExists('User.Join',0)){ $o+=$s } }; ,@($o) }
function LiveLanes($pg){ ,@((AllLanes $pg) | ? { [int](Rs $_ 'User.Del') -eq 0 -and [int](Rs $_ 'User.Row') -gt 0 } | Sort-Object @{Expression={ [int](Rs $_ 'User.Row') }}) }
function LMembers($pg,$L){ $o=@(); foreach($i in $L.ContainerProperties.GetMemberShapes(0)){ $x=$pg.Shapes.ItemFromID($i); if(-not $x.OneD){ $o+=$x } }; ,@($o | Sort-Object @{Expression={ if($_.CellExists('User.Ord',0)){ [int](Rs $_ 'User.Ord') } else { 0 } }}) }
function LBlocks($pg,$L){ ,@((LMembers $pg $L) | ? { $_.CellExists('User.Mat',0) }) }
function LVals($pg,$L){ ((LBlocks $pg $L) | % { $x=Rs $_ 'User.Val'; if($x){$x}else{'?'} }) -join '' }
function LEdges($pg,$L){ ((LBlocks $pg $L) | % { [int](Rs $_ 'User.Bd') }) -join '' }
function LName($L){ [string]$L.Text }
function DumpD($pg,$tag){
  $D=FindD $pg; $all=AllLanes $pg
  "[$tag] pageShapes=$($pg.Shapes.Count) sel=$(Selected) D: Seq=$(Rs $D 'User.Seq') NL=$(Rs $D 'User.NL') Max=$(Rs $D 'User.Max') top=$(Top $D) left=$(Left $D) w=$(CellVal $D 'Width') h=$(CellVal $D 'Height')"
  foreach($l in ($all | Sort-Object @{Expression={ [int](Rs $_ 'User.Row') }})){ $b=LBlocks $pg $l; "   lane#$($l.ID) row=$(Rs $l 'User.Row') key=$(Rs $l 'User.Key') del=$(Rs $l 'User.Del') fresh=$(Rs $l 'User.Fresh') name=[$(LName $l)] top=$(Top $l) left=$(Left $l) h=$(CellVal $l 'Height') members=$(@($l.ContainerProperties.GetMemberShapes(0)).Count) blocks=$($b.Count) vals=$(LVals $pg $l) edges=$(LEdges $pg $l) inD=$(Rs $l 'User.InD') memberOf=[$(@($l.MemberOfContainers) -join ',')]" }
}
function AlignOK($pg){
  $ls=LiveLanes $pg; $D=FindD $pg; $ok=$true; $msg=@()
  if($ls.Count -gt 0 -and -not (Near (Top $ls[0]) ((Top $D)-0.1))){ $ok=$false; $msg+='firstTop' }
  for($i=0;$i -lt $ls.Count-1;$i++){ if(-not (Near (Bot $ls[$i]) (Top $ls[$i+1]))){ $ok=$false; $msg+="gap$i" } }
  foreach($l in $ls){ if(-not (Near (Left $l) ((Left $D)+0.1))){ $ok=$false; $msg+="left#$($l.ID)" }; foreach($m in (LMembers $pg $l)){ if(-not (Near (Top $m) (Top $l))){ $ok=$false; $msg+="mtop#$($m.ID)" } } }
  $min=($ls|%{ (LBlocks $pg $_).Count }|measure -Minimum).Minimum
  for($k=0;$k -lt $min;$k++){ $xs=@($ls|%{ Left (LBlocks $pg $_)[$k] }); if((($xs|measure -Maximum).Maximum-($xs|measure -Minimum).Minimum) -gt 0.001){ $ok=$false; $msg+="col$($k+1)" } }
  foreach($l in $ls){ $bs=LBlocks $pg $l; for($k=1;$k -lt $bs.Count;$k++){ if(-not (Near (Left $bs[$k]) ((Left $bs[$k-1])+(CellVal $bs[$k-1] 'Width')))){ $ok=$false; $msg+="contig#$($l.ID)/$k" } } }
  ,@($ok, ("tops=" + (($ls|%{ Top $_ }) -join ',') + " " + ($msg -join ';')))
}
