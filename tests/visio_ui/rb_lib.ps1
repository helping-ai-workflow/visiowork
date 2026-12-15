# readback helpers shared by the harness: state dump and validity check
function F($s, $n, $f) { try { $s.Cells($n).FormulaForceU = $f } catch { throw "F failed: $n = $f ($_)" } }
function CellVal($s, $n) { [math]::Round($s.Cells($n).ResultIU, 4) }
function Rs($s, $c) { if (-not $s.CellExists($c, 0)) { return '' }; $s.Cells($c).ResultStr(0) }
function Left($s) { [math]::Round($s.Cells('PinX').ResultIU - $s.Cells('LocPinX').ResultIU, 4) }
function Top($s) { [math]::Round($s.Cells('PinY').ResultIU - $s.Cells('LocPinY').ResultIU + $s.Cells('Height').ResultIU, 4) }
function Bot($s) { [math]::Round($s.Cells('PinY').ResultIU - $s.Cells('LocPinY').ResultIU, 4) }
function Selected { $o = @(); foreach ($s in $script:v.ActiveWindow.Selection) { $o += "$($s.NameU)#$($s.ID)" }; $o -join ',' }
. (Join-Path $PSScriptRoot 'q9_dump.ps1')
function PL($pg, $s) { # page-coordinate left/top (works for shapes inside groups too)
  [double]$x = 0; [double]$y = 0; $s.XYToPage(0, $s.Cells('Height').ResultIU, [ref]$x, [ref]$y); @([math]::Round($x, 4), [math]::Round($y, 4)) }
function Ghosts($pg) { @((AllLanes $pg) | ? { [int](Rs $_ 'User.Del') -eq 0 -and [int](Rs $_ 'User.Row') -eq 0 }) }
function St($pg) { ((LiveLanes $pg) | % { "$(LName $_):$(LVals $pg $_)" }) -join ' ' }
function DumpQ($pg, $tag) {
  $o = @(); $D = FindD $pg
  if ($D) { $o += "[$tag] shapes=$($pg.Shapes.Count) D#$($D.ID) NL=$(Rs $D 'User.NL') Free=$(Rs $D 'User.Free') Max=$(Rs $D 'User.Max') top=$(Top $D) left=$(Left $D) A=" + ((1..8 | % { Rs $D "User.A$_" }) -join '') + ' P=' + ((1..6 | % { $D.Cells("User.P$_").FormulaU + '=' + (Rs $D "User.P$_") }) -join ' ') }
  else { $o += "[$tag] shapes=$($pg.Shapes.Count) NO D" }
  foreach ($l in ((AllLanes $pg) | Sort-Object @{Expression = { - (Top $_) } })) {
    $ms = LMembers $pg $l
    $o += "   lane#$($l.ID) [$(LName $l)] slot=$(Rs $l 'User.Slot') pos=$(Rs $l 'User.Pos') hp=$(Rs $l 'User.HP') row=$(Rs $l 'User.Row') del=$(Rs $l 'User.Del') fresh=$(Rs $l 'User.Fresh') gn=$(Rs $l 'User.GN') sp=$(Rs $l 'User.Sp') top=$(Top $l) left=$(Left $l) w=$(CellVal $l 'Width') n=$($ms.Count) vals=$(LVals $pg $l) ords=" + (($ms | % { "$(Rs $_ 'User.Ord')@$([math]::Round((Left $_),3))" }) -join ',')
  }
  $o -join "`n"
}
# strict validity: rows 1..n contiguous, no ghosts, D.NL = n, no gap/overlap, every column aligned (AlignOK from q9_dump), no loose blocks
function ValidQ($pg) {
  $ls = LiveLanes $pg; $n = $ls.Count; $rows = @($ls | % { [int](Rs $_ 'User.Row') })
  $okRows = (($rows -join ',') -eq ((1..$n) -join ','))
  $gh = @(Ghosts $pg).Count; $D = FindD $pg; $nl = if ($D) { [int](Rs $D 'User.NL') } else { -1 }
  $r = AlignOK $pg
  $ov = 0; for ($i = 0; $i -lt $n - 1; $i++) { if ((Top $ls[$i]) - (Top $ls[$i + 1]) -lt 0.399) { $ov++ } }
  # loose members: WaveBlock-like top-level shapes that are in no lane (ejected) and visible
  $loose = 0; foreach ($s in $pg.Shapes) { if ($s.CellExists('User.Mat', 0) -or $s.NameU -like 'WaveBlock*') { if (@($s.MemberOfContainers).Count -eq 0) { $loose++ } } }
  # edges: for 0/1 neighbours the drawn edge (User.Bd) must match the values (first cell: none) - catches stale previous-value slots
  $bade = 0; foreach ($l in $ls) { $bs = LBlocks $pg $l; for ($k = 0; $k -lt $bs.Count; $k++) { $cv = Rs $bs[$k] 'User.Val'; $bd = [int][double](Rs $bs[$k] 'User.Bd')
      if ($k -eq 0) { if ($cv -in '0', '1' -and $bd -ne 0) { $bade++ }; continue }
      $pv = Rs $bs[$k - 1] 'User.Val'; if ($cv -in '0', '1' -and $pv -in '0', '1') { $exp = if ($cv -eq $pv) { 0 } elseif ($cv -eq '1') { 1 } else { 2 }; if ($bd -ne $exp) { $bade++ } } } }
  $ok = ($bade -eq 0 -and $okRows -and $gh -eq 0 -and $nl -eq $n -and $ov -eq 0 -and $r[0] -and $n -ge 1 -and $loose -eq 0)
  ,@($ok, "edgeErr=$bade rows=$($rows -join ',') ghosts=$gh NL=$nl overlaps=$ov loose=$loose $($r[1]) :: $(St $pg)")
}
