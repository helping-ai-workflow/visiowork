# Test-only helper for tests/visio/test_wave_live.py: runs the "live wave" scenarios against the PRODUCT stencil in a Visio.InvisibleApp
# of its own (never a user instance; never visible), and writes every readback as JSON to -Out. Assertions live in Python.
# Covers: the dropped WaveDiagram (D + clk + rst_n, group ungrouped), the live slot registry, the lane menu actions (insert below / above,
# soft delete) driven exactly like a click (select + Trigger inside an undo scope), the C2 v3 cell behaviour (S*, T*), tool-driven Unit /
# NameCol (D*), and the real-UI fixes as stored in the masters (MASTERS). It reaps exactly the instance it started.
param([Parameter(Mandatory=$true)][string]$Stencil, [Parameter(Mandatory=$true)][string]$Out, [string]$Scen = 'all', [string]$PngDir = '')
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
function F($s, $n, $f) { try { $s.Cells($n).FormulaForceU = $f } catch { throw "F failed: $n = $f ($_)" } }
function CellVal($s, $n) { [math]::Round($s.Cells($n).ResultIU, 4) }
function Rs($s, $c) { if (-not $s.CellExists($c, 0)) { return '' }; $s.Cells($c).ResultStr(0) }
function Left($s) { [math]::Round($s.Cells('PinX').ResultIU - $s.Cells('LocPinX').ResultIU, 4) }
function Top($s) { [math]::Round($s.Cells('PinY').ResultIU - $s.Cells('LocPinY').ResultIU + $s.Cells('Height').ResultIU, 4) }
function Bot($s) { [math]::Round($s.Cells('PinY').ResultIU - $s.Cells('LocPinY').ResultIU, 4) }
function Num($s, $c) { if (-not $s.CellExists($c, 0)) { return 0.0 }; [math]::Round([double]$s.Cells($c).ResultIU, 6) }
function Near($a, $b) { [math]::Abs($a - $b) -lt 0.001 }
function LogPid($v) {   # pytest leak guard registry (VISIOWORK_PID_LOG): only pids a session's own scripts created are ever reaped. Application.ProcessID is NOT the OS pid: the owner of the app's main window is
  try {
    if (-not $env:VISIOWORK_PID_LOG) { return }
    if (-not ('VwLog.U' -as [type])) { Add-Type -Namespace VwLog -Name U -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);' }
    $p = [uint32]0; [void][VwLog.U]::GetWindowThreadProcessId([IntPtr]$v.WindowHandle32, [ref]$p)
    if ($p -gt 0) { Add-Content -Path $env:VISIOWORK_PID_LOG -Value ([string][int]$p) -Encoding ASCII }
  } catch {}
}
function Pids { @(Get-CimInstance Win32_Process -Filter "Name='VISIO.EXE'" -ErrorAction SilentlyContinue | Where-Object { [string]$_.CommandLine -match '/Invisible' } | ForEach-Object { [int]$_.ProcessId }) }   # automation (/Invisible) instances only: a GUI Visio the user opens mid-run is never counted
# ---- readback (list-based wave structure: D = WaveFrame, every lane is ONE list on the page) ----
function FindD($pg) { foreach ($s in $pg.Shapes) { if ($s.CellExists('User.IsWD', 0)) { return $s } }; $null }
function AllLanes($pg) { $o = @(); foreach ($s in $pg.Shapes) { if ($s.CellExists('User.Join', 0)) { $o += $s } }; , @($o) }
function LiveLanes($pg) { , @((AllLanes $pg) | Where-Object { [int](Rs $_ 'User.Del') -eq 0 -and [int](Rs $_ 'User.Row') -gt 0 } | Sort-Object @{Expression = { [int](Rs $_ 'User.Row') } }) }
function LMembers($pg, $L) { $o = @(); foreach ($i in $L.ContainerProperties.GetMemberShapes(0)) { $x = $pg.Shapes.ItemFromID($i); if (-not $x.OneD) { $o += $x } }; , @($o | Sort-Object @{Expression = { if ($_.CellExists('User.Ord', 0)) { [int](Rs $_ 'User.Ord') } else { 0 } } }) }
function LBlocks($pg, $L) { , @((LMembers $pg $L) | Where-Object { $_.CellExists('User.Mat', 0) }) }
function LVals($pg, $L) { ((LBlocks $pg $L) | ForEach-Object { $x = Rs $_ 'User.Val'; if ($x) { $x } else { '?' } }) -join '' }
function LName($L) { [string]$L.Text }
function Ghosts($pg) { @((AllLanes $pg) | Where-Object { [int](Rs $_ 'User.Del') -eq 0 -and [int](Rs $_ 'User.Row') -eq 0 }) }
function St($pg) { ((LiveLanes $pg) | ForEach-Object { "$(LName $_):$(LVals $pg $_)" }) -join ' ' }
function AlignOK($pg) {
  $ls = LiveLanes $pg; $D = FindD $pg; $ok = $true; $msg = @()
  if ($ls.Count -gt 0 -and -not (Near (Top $ls[0]) ((Top $D) - 0.1))) { $ok = $false; $msg += 'firstTop' }
  for ($i = 0; $i -lt $ls.Count - 1; $i++) { if (-not (Near (Bot $ls[$i]) (Top $ls[$i + 1]))) { $ok = $false; $msg += "gap$i" } }
  foreach ($l in $ls) { if (-not (Near (Left $l) ((Left $D) + 0.1))) { $ok = $false; $msg += "left#$($l.ID)" }; foreach ($m in (LMembers $pg $l)) { if (-not (Near (Top $m) (Top $l))) { $ok = $false; $msg += "mtop#$($m.ID)" } } }
  $min = ($ls | ForEach-Object { (LBlocks $pg $_).Count } | Measure-Object -Minimum).Minimum
  for ($k = 0; $k -lt $min; $k++) { $xs = @($ls | ForEach-Object { Left (LBlocks $pg $_)[$k] }); if ((($xs | Measure-Object -Maximum).Maximum - ($xs | Measure-Object -Minimum).Minimum) -gt 0.001) { $ok = $false; $msg += "col$($k + 1)" } }
  foreach ($l in $ls) { $bs = LBlocks $pg $l; for ($k = 1; $k -lt $bs.Count; $k++) { if (-not (Near (Left $bs[$k]) ((Left $bs[$k - 1]) + (CellVal $bs[$k - 1] 'Width')))) { $ok = $false; $msg += "contig#$($l.ID)/$k" } } }
  , @($ok, ("tops=" + (($ls | ForEach-Object { Top $_ }) -join ',') + " " + ($msg -join ';')))
}
# strict validity: rows 1..n contiguous, no ghost lane, D.NL = n, no gap / overlap, every column aligned, no loose cell, 0/1 edges consistent
function Valid($pg) {
  $ls = LiveLanes $pg; $n = $ls.Count; $rows = @($ls | ForEach-Object { [int](Rs $_ 'User.Row') })
  $okRows = (($rows -join ',') -eq ((1..$n) -join ',')); $gh = @(Ghosts $pg).Count; $D = FindD $pg; $nl = if ($D) { [int](Rs $D 'User.NL') } else { -1 }
  $r = AlignOK $pg; $ov = 0; for ($i = 0; $i -lt $n - 1; $i++) { if ((Top $ls[$i]) - (Top $ls[$i + 1]) -lt 0.399) { $ov++ } }
  $loose = 0; foreach ($s in $pg.Shapes) { if ($s.CellExists('User.Mat', 0) -and @($s.MemberOfContainers).Count -eq 0) { $loose++ } }
  $bade = 0; foreach ($l in $ls) { $bs = LBlocks $pg $l; for ($k = 0; $k -lt $bs.Count; $k++) { $cv = Rs $bs[$k] 'User.Val'; $bd = [int][double](Rs $bs[$k] 'User.Bd')
      if ($k -eq 0) { if ($cv -in '0', '1' -and $bd -ne 0) { $bade++ }; continue }
      $pv = Rs $bs[$k - 1] 'User.Val'; if ($cv -in '0', '1' -and $pv -in '0', '1') { $exp = if ($cv -eq $pv) { 0 } elseif ($cv -eq '1') { 1 } else { 2 }; if ($bd -ne $exp) { $bade++ } } } }
  [ordered]@{ ok = [bool]($bade -eq 0 -and $okRows -and $gh -eq 0 -and $nl -eq $n -and $ov -eq 0 -and $r[0] -and $n -ge 1 -and $loose -eq 0); info = "edgeErr=$bade rows=$($rows -join ',') ghosts=$gh NL=$nl overlaps=$ov loose=$loose $($r[1]) :: $(St $pg)" }
}
function Registry($D) { $o = @(); foreach ($k in 1..6) { $o += [ordered]@{ slot = $k; A = (Num $D "User.A$k"); P = (Num $D "User.P$k"); N = (Num $D "User.N$k"); W = (Num $D "User.W$k"); Q = (Num $D "User.Q$k"); R = (Num $D "User.R$k"); Nx = (Num $D "User.Nx$k"); Pv = (Num $D "User.Pv$k") } }; , $o }
function DState($pg) { $D = FindD $pg; [ordered]@{ NL = (Num $D 'User.NL'); Free = (Num $D 'User.Free'); Max = (Num $D 'User.Max'); MaxW = (Num $D 'User.MaxW'); Unit = (Num $D 'Prop.Unit'); NameCol = (Num $D 'Prop.NameCol'); reg = (Registry $D)
  lanes = @((LiveLanes $pg) | ForEach-Object { [ordered]@{ name = (LName $_); row = [int](Rs $_ 'User.Row'); slot = [int](Rs $_ 'User.Slot'); vals = (LVals $pg $_); n = (LBlocks $pg $_).Count; top = (Top $_); left = (Left $_) } }) } }
# ---- driving ----
function NewDiag() { $d = $script:v.Documents.Add(''); $script:doc = $d; $script:pg = $d.Pages(1); F $script:pg.PageSheet 'PageWidth' '11 in'; F $script:pg.PageSheet 'PageHeight' '8 in'
  [void]$script:pg.Drop($script:sten.Masters.ItemU('WaveDiagram'), 4, 7); $script:v.ActiveWindow.DeselectAll() }
function Close-Doc { $script:doc.Saved = $true; $script:doc.Close() }
function Snap($tag) { if ($PngDir) { $script:pg.Export((Join-Path $PngDir "wl_$tag.png")) } }
function Lane($name) { foreach ($l in (LiveLanes $script:pg)) { if ((LName $l) -eq $name) { return $l } }; $null }
function Sel($s) { $w = $script:v.ActiveWindow; $w.DeselectAll(); $w.Select($script:pg.Shapes.ItemFromID($s.ID), 2) }   # never select a COM object taken from a PS array: re-fetch by ID
function UI($shape, $act) { $s = $script:pg.Shapes.ItemFromID($shape.ID); Sel $s; $id = $script:v.BeginUndoScope("visiowork $act")
  $s.Cells("Actions.$act.Action").Trigger(); $script:v.EndUndoScope($id, $true) }
function Cell($lane, $k) { $script:pg.Shapes.ItemFromID(((LBlocks $script:pg (Lane $lane))[$k - 1]).ID) }
function Typ($lane, $k, $text) { (Cell $lane $k).Text = $text }
function Act($lane, $k, $row) { UI (Cell $lane $k) $row }
function MkLane($after, $name, $vals, $labels) {
  UI (Lane $after) 'InsBelow'
  $l = $null; foreach ($x in (LiveLanes $script:pg)) { if ((LName $x) -eq 'Signal') { $l = $x } }
  $l.Text = $name
  for ($i = 0; $i -lt $vals.Count; $i++) { $bl = Cell $name ($i + 1); if ($labels.ContainsKey($i + 1)) { F $bl 'Prop.Label' ('"' + $labels[$i + 1] + '"') }; F $bl 'Prop.Value' ('"' + $vals[$i] + '"') }
}
$A8 = @('0', '0', '0', '1', '1', '1', '0', '0'); $D8 = @('x', 'x', '=', '=', '=', '=', 'x', 'x'); $DL = @{ 3 = 'A'; 4 = 'A'; 5 = 'B'; 6 = 'B' }
# a diagram with the built-in clk + rst_n lanes and two new signals a / d (values set on the cells)
function Fresh() { NewDiag; MkLane 'rst_n' 'a' $A8 @{}; MkLane 'a' 'd' $D8 $DL }
# readback of one lane: values / labels / text shown / edge kind / displayed text / which geometry sections are on (one char per Geometry2..13)
function Rb($L) {
  $B = LBlocks $script:pg $L
  $vals = ($B | ForEach-Object { Rs $_ 'User.Val' }) -join ''
  $lbl = ($B | ForEach-Object { $x = Rs $_ 'User.Lbl'; if ($x) { $x } else { '-' } }) -join ','
  $shown = ($B | ForEach-Object { if ([int]($_.Cells('Char.ColorTrans').ResultIU) -eq 0) { 'S' } else { 'h' } }) -join ''
  $edges = ($B | ForEach-Object { [int](Rs $_ 'User.Bd') }) -join ''
  $txt = ($B | ForEach-Object { $t = [string]$_.Text; if ($t.Contains([string][char]0xFFFC)) { $t = Rs $_ 'User.FLab' }; if ($t) { $t } else { '-' } }) -join ','
  $geo = ($B | ForEach-Object { $s = $_; (2..13 | ForEach-Object { if ([int]$s.Cells("Geometry$_.NoShow").ResultIU -eq 0) { '1' } else { '0' } }) -join '' }) -join ' '
  [ordered]@{ n = $B.Count; vals = $vals; labels = $lbl; shown = $shown; edges = $edges; text = $txt; geo = $geo; idx = (($B | ForEach-Object { Rs $_ 'User.Idx' }) -join ',') }
}
function RbAll($names) { $o = [ordered]@{}; foreach ($n in $names) { $o[$n] = Rb (Lane $n) }; $o }
function Reorder($lane, $from, $to) { (Lane $lane).ContainerProperties.ReorderListMember((Cell $lane $from), [int16]($to + 3)) }   # list order = cell index + 3 (tail, pad, phase)
function Menu($s, $sec) { $rows = @(); for ($r = 0; $r -lt $s.RowCount(240); $r++) { $rn = $s.CellsSRC(240, $r, 0).RowNameU; $rows += ("{0}|{1}|{2}|{3}|{4}|{5}" -f $rn, $s.Cells("Actions.$rn.Menu").ResultStr(0), [int]$s.Cells("Actions.$rn.FlyoutChild").ResultIU, $s.Cells("Actions.$rn.SortKey").ResultStr(0), $s.Cells("Actions.$rn.Action").FormulaU, $s.Cells("Actions.$rn.Invisible").FormulaU) }; , $rows }

$S = [ordered]@{}
# ---- DROP: what a user gets from dragging WaveDiagram onto a page ----
$S['DROP'] = { NewDiag; $D = FindD $script:pg; $grp = 0; foreach ($s in $script:pg.Shapes) { if ($s.Type -eq 2) { $grp++ } }
  $r = [ordered]@{ shapes = $script:pg.Shapes.Count; groups = $grp; names = (@($script:pg.Shapes | ForEach-Object { $_.NameU }) -join ','); state = (DState $script:pg); valid = (Valid $script:pg); align = (AlignOK $script:pg)[0]
    clk = (Rb (Lane 'clk')); rst_n = (Rb (Lane 'rst_n')); 
    d_fill = [int]$D.Cells('FillPattern').ResultIU; d_line = [int]$D.Cells('LinePattern').ResultIU; lane_select_mode = [int](Lane 'clk').Cells('SelectMode').ResultIU
    selection = $script:v.ActiveWindow.Selection.Count; pad_order = (Rs (Lane 'clk') 'User.PdO'); phase_order = (Rs (Lane 'clk') 'User.PhO')
    members = ((LMembers $script:pg (Lane 'clk')) | ForEach-Object { $_.NameU -replace '\.\d+$','' }) -join ',' }
  Snap DROP; Close-Doc; $r }
# ---- INS: the user's sequence (insert below rst_n, below the new lane, delete it) and insert above clk with clk at 10 cells ----
$S['INS'] = { NewDiag; $r = [ordered]@{ start = (Valid $script:pg) }
  UI (Lane 'rst_n') 'InsBelow'; $r['below'] = [ordered]@{ valid = (Valid $script:pg); state = (DState $script:pg) }
  UI (Lane 'Signal') 'InsBelow'; $r['below2'] = [ordered]@{ valid = (Valid $script:pg); state = (DState $script:pg) }
  $ls = LiveLanes $script:pg; UI $ls[3] 'DelSig'; $r['deleted'] = [ordered]@{ valid = (Valid $script:pg); state = (DState $script:pg)
    dead = @((AllLanes $script:pg) | Where-Object { [int](Rs $_ 'User.Del') -eq 1 } | ForEach-Object { [ordered]@{ n_members = (LMembers $script:pg $_).Count; row = [int](Rs $_ 'User.Row'); member_h = (((LMembers $script:pg $_) | ForEach-Object { CellVal $_ 'Height' } | Select-Object -Unique) -join ',') } }) }
  Snap INS; Close-Doc
  NewDiag; Act 'clk' 8 'InsNext'; Act 'clk' 9 'InsNext'; $r['grown_start'] = Valid $script:pg; UI (Lane 'clk') 'InsAbove'
  $r['above'] = [ordered]@{ valid = (Valid $script:pg); state = (DState $script:pg) }; Snap INSA; Close-Doc
  NewDiag; UI (Lane 'clk') 'InsBelow'; UI (Lane 'clk') 'InsAbove'; UI (Lane 'rst_n') 'InsAbove'; $r['mixed'] = [ordered]@{ valid = (Valid $script:pg); state = (DState $script:pg) }; Close-Doc
  $r }
# ---- C2 v3 cell behaviour on the new structure (S = values on the blocks / drags, T = typed text) ----
$S['S0'] = { Fresh; $r = RbAll 'a', 'd'; $r['rst_n'] = Rb (Lane 'rst_n'); $r['valid'] = Valid $script:pg; Snap S0; Close-Doc; $r }
$S['S1'] = { Fresh; Reorder 'a' 5 2; $r = RbAll 'a'; $r['valid'] = Valid $script:pg; Snap S1; Close-Doc; $r }
$S['S2'] = { Fresh; Reorder 'a' 4 8; $r = RbAll 'a'; $r['valid'] = Valid $script:pg; Snap S2; Close-Doc; $r }
$S['S4'] = { Fresh; Act 'a' 3 'InsNext'; $r = RbAll 'a'; $r['valid'] = Valid $script:pg; Snap S4; Close-Doc; $r }
$S['S5'] = { Fresh; Reorder 'd' 5 1; $r = RbAll 'd'; $r['valid'] = Valid $script:pg; Snap S5; Close-Doc; $r }
$S['S6'] = { Fresh; F (Cell 'a' 1) 'Prop.Value' '"1"'; $r = RbAll 'a'; Snap S6; Close-Doc; $r }
$S['S7'] = { Fresh; Act 'd' 5 'InsPrev'; $r = RbAll 'd'; $r['valid'] = Valid $script:pg; Snap S7; Close-Doc; $r }
$S['T1'] = { Fresh; Typ 'd' 2 'C'; $r = RbAll 'd'; Snap T1; Close-Doc; $r }
$S['T2'] = { Fresh; Typ 'd' 2 'C'; Typ 'd' 3 'C'; $r = RbAll 'd'; Snap T2; Close-Doc; $r }
$S['T3'] = { Fresh; Typ 'd' 2 'C'; Typ 'd' 3 'C'; Typ 'd' 4 'C'; Typ 'd' 3 'D'; $r = RbAll 'd'; Snap T3; Close-Doc; $r }
$S['T4'] = { Fresh; Typ 'a' 2 '1'; $r = RbAll 'a'; Snap T4; Close-Doc; $r }
$S['T5'] = { Fresh; Typ 'd' 7 '=1'; $r = RbAll 'd'; Snap T5; Close-Doc; $r }
$S['T6'] = { Fresh; Typ 'd' 2 'C'; Typ 'd' 7 'C'; Reorder 'd' 7 3; $r = [ordered]@{}; $r['a'] = Rb (Lane 'd'); Act 'd' 2 'InsNext'; $r['b'] = Rb (Lane 'd'); Snap T6; Close-Doc; $r }
$S['T7'] = { Fresh; Typ 'd' 3 'C'; $b = Cell 'd' 3; Act 'd' 3 'V0'; $r = RbAll 'd'; $r['d_3_text'] = [string](Cell 'd' 3).Text; $r['d_3_ign'] = Rs (Cell 'd' 3) 'User.Ign'; Snap T7; Close-Doc; $r }
# 設為 data (no dialog): label of the previous cell when that cell is data (extends its segment), else empty
$S['Q1'] = { Fresh; Act 'd' 4 'Vq'; $r = [ordered]@{ keep = (Rb (Lane 'd')) }; Act 'd' 2 'Vq'; $r['after_x'] = Rb (Lane 'd'); Act 'a' 5 'Vq'; $r['a'] = Rb (Lane 'a'); Snap Q1; Close-Doc; $r }
# ---- menus, as stored in the masters ----
$S['T8'] = { Fresh; $r = [ordered]@{ block = (Menu (Cell 'd' 3)); lane = (Menu (Lane 'd')) }; Close-Doc; $r }
# ---- D*: Unit / NameCol are tool-driven under DeferRecalc ----
$S['D4'] = { NewDiag; $D = FindD $script:pg; $mc = { (@('clk', 'rst_n') | ForEach-Object { (LMembers $script:pg (Lane $_)).Count }) -join ',' }
  $r = [ordered]@{ w05 = (CellVal (Cell 'clk' 1) 'Width'); members_before = & $mc; align05 = (AlignOK $script:pg)[0] }
  $script:v.DeferRecalc = 1; F $D 'Prop.Unit' '0.3'; $script:v.DeferRecalc = 0
  $r['members_after'] = & $mc; $r['w03'] = CellVal (Cell 'clk' 1) 'Width'; $r['valid03'] = Valid $script:pg; $r['phase_w'] = CellVal ((LMembers $script:pg (Lane 'clk'))[2]) 'Width'
  $script:v.DeferRecalc = 1; F $D 'Prop.NameCol' '2'; $script:v.DeferRecalc = 0
  $r['namecol_w'] = CellVal ((LMembers $script:pg (Lane 'clk'))[1]) 'Width'; $r['members_after_nc'] = & $mc; $r['valid_nc'] = Valid $script:pg; $r['d_w'] = CellVal (FindD $script:pg) 'Width'; Snap D4; Close-Doc; $r }
# ---- D5: a WaveSpan glued between two cells follows them when a cell is inserted / a lane is added ----
function SpanBox($sp) {
  $a = $sp.Cells('Angle').ResultIU; $px = $sp.Cells('PinX').ResultIU; $py = $sp.Cells('PinY').ResultIU; $lx = $sp.Cells('LocPinX').ResultIU; $ly = $sp.Cells('LocPinY').ResultIU
  $xs = @(); $ys = @(); for ($i = 1; $i -le 4; $i++) { $x = $sp.CellsSRC(10, $i, 0).ResultIU; $y = $sp.CellsSRC(10, $i, 1).ResultIU; $dx = $x - $lx; $dy = $y - $ly; $xs += ($px + $dx * [math]::Cos($a) - $dy * [math]::Sin($a)); $ys += ($py + $dx * [math]::Sin($a) + $dy * [math]::Cos($a)) }
  [ordered]@{ L = [math]::Round(($xs | Measure-Object -Minimum).Minimum, 4); R = [math]::Round(($xs | Measure-Object -Maximum).Maximum, 4); B = [math]::Round(($ys | Measure-Object -Minimum).Minimum, 4); T = [math]::Round(($ys | Measure-Object -Maximum).Maximum, 4) }
}
$S['D5'] = { Fresh; $sp = $script:pg.Drop($script:sten.Masters.ItemU('WaveSpan'), 2, 2); $sp.NameU = 'Span'
  $a2 = Cell 'a' 2; $d5 = Cell 'd' 5; $sp.Cells('BeginX').GlueTo($a2.Cells('Connections.X3')); $sp.Cells('EndX').GlueTo($d5.Cells('Connections.X6')); $sp.SendToBack()
  $exp = { $x = Cell 'a' 2; $y = Cell 'd' 5; [ordered]@{ L = (Left $x); R = ((Left $y) + (CellVal $y 'Width')); T = (Top $x); B = (Bot $y) } }
  $r = [ordered]@{ oned = [bool]$sp.OneD; box0 = (SpanBox $sp); exp0 = (& $exp) }
  Act 'clk' 2 'InsPrev'; $r['box1'] = SpanBox $sp; $r['exp1'] = & $exp; $r['valid1'] = Valid $script:pg
  UI (Lane 'clk') 'InsAbove'; $r['box2'] = SpanBox $sp; $r['exp2'] = & $exp; $r['valid2'] = Valid $script:pg; Snap D5; Close-Doc; $r }
# ---- HOLE: insert next / previous in the lane an "insert signal" was clicked on (its list orders keep a hole: 1,3,4,..) ----
function HoleCase($mk, $cell, $act) { NewDiag; & $mk; $r = [ordered]@{ ords = ((LMembers $script:pg (Lane 'rst_n')) | ForEach-Object { Rs $_ 'User.Ord' }) -join ',' }
  Act 'rst_n' $cell $act; $r['lane'] = Rb (Lane 'rst_n'); $r['valid'] = Valid $script:pg; $r['names'] = (St $script:pg); Close-Doc; $r }
$S['HOLE'] = { $below = { UI (Lane 'rst_n') 'InsBelow' }; $above = { UI (Lane 'clk') 'InsAbove'; UI (Lane 'rst_n') 'InsBelow' }
  [ordered]@{ next_mid = (HoleCase $below 2 'InsNext'); prev_mid = (HoleCase $below 2 'InsPrev'); next_last = (HoleCase $below 8 'InsNext'); prev_first = (HoleCase $below 1 'InsPrev'); next_after_two = (HoleCase $above 6 'InsNext') } }
# ---- DELLAST: deleting the LAST cell of a lane (the one single-cell delete that keeps the lane in place headless); a span / connector glued to earlier cells stays ----
$S['DELLAST'] = { Fresh; $a2 = Cell 'a' 2; $a6 = Cell 'a' 6; $sp = $script:pg.Drop($script:sten.Masters.ItemU('WaveSpan'), 2, 2); $sp.Cells('BeginX').GlueTo($a2.Cells('Connections.X3')); $sp.Cells('EndX').GlueTo($a6.Cells('Connections.X6')); $sp.SendToBack()
  $c = $script:pg.Drop($script:v.ConnectorToolDataObject, 1, 1); $c.Cells('BeginX').GlueTo((Cell 'a' 3).Cells('Connections.X2')); $c.Cells('EndX').GlueTo((Cell 'a' 5).Cells('Connections.X1'))
  $r = [ordered]@{ before = (Rb (Lane 'd')); box0 = (SpanBox $sp); cbegin0 = "$(CellVal $c 'BeginX') $(CellVal $c 'EndX')" }
  (Cell 'd' 8).Delete()
  $r['after'] = Rb (Lane 'd'); $r['valid'] = Valid $script:pg; $r['state'] = DState $script:pg; $r['box1'] = SpanBox $sp; $r['cbegin1'] = "$(CellVal $c 'BeginX') $(CellVal $c 'EndX')"
  $r['a'] = Rb (Lane 'a'); Close-Doc; $r }
# ---- D7: a connector glued to two cells (different lanes) follows them when a lane is reordered by an insert above ----
$S['D7'] = { Fresh; $c = $script:pg.Drop($script:v.ConnectorToolDataObject, 1, 1); $c.NameU = 'Arrow'; $a4 = Cell 'a' 4; $d5 = Cell 'd' 5
  $c.Cells('BeginX').GlueTo($a4.Cells('Connections.X2')); $c.Cells('EndX').GlueTo($d5.Cells('Connections.X1')); F $c 'EndArrow' '4'
  $chk = { $x = Cell 'a' 4; $y = Cell 'd' 5; [ordered]@{ begin = "$(CellVal $c 'BeginX') $(CellVal $c 'BeginY')"; end = "$(CellVal $c 'EndX') $(CellVal $c 'EndY')"
      exp_begin = "$((Left $x) + (CellVal $x 'Width')) $([math]::Round(((Top $x) + (Bot $x)) / 2, 4))"; exp_end = "$(Left $y) $([math]::Round(((Top $y) + (Bot $y)) / 2, 4))" } }
  $r = [ordered]@{ initial = & $chk }; UI (Lane 'clk') 'InsAbove'; $r['after_insert_above'] = & $chk; Snap D7; Close-Doc; $r }
# ---- MASTERS: the real-UI fixes as stored in the built stencil ----
$S['MASTERS'] = { $m = $script:sten.Masters
  $L = $m.ItemU('WaveLane').Shapes.Item(1); $G = $m.ItemU('WaveDiagram').Shapes.Item(1); $T = $m.ItemU('WaveTail').Shapes.Item(1); $Fr = $m.ItemU('WaveFrame').Shapes.Item(1)
  $B = $m.ItemU('WaveBlock').Shapes.Item(1); $N = $m.ItemU('WaveName').Shapes.Item(1); $P = $m.ItemU('WaveBlockPhase').Shapes.Item(1)
  $ims = @(); for ($k = 1; $k -le 70; $k++) { if ($L.CellExists("User.msvSDListItemMaster$k", 0)) { $ims += $L.Cells("User.msvSDListItemMaster$k").FormulaU } }
  $tl = $null; foreach ($q in $T.Shapes) { if ($q.CellExists('User.Join', 0)) { $tl = $q } }
  [ordered]@{
    lane_required = $L.Cells('User.msvSDContainerRequiredCategories').FormulaU; lane_select_mode = [int]$L.Cells('SelectMode').ResultIU; lane_structure = $L.Cells('User.msvStructureType').FormulaU
    lane_item_masters = ($ims -join ';'); lane_hidden = [int]$m.ItemU('WaveLane').Hidden
    lane_actions = (Menu $L); group_event_drop = $G.Cells('EventDrop').FormulaU; group_subs = $G.Shapes.Count; group_hidden = [int]$m.ItemU('WaveDiagram').Hidden
    d_fill = [int]$Fr.Cells('FillPattern').ResultIU; d_line = [int]$Fr.Cells('LinePattern').ResultIU; d_hidden = [int]$m.ItemU('WaveFrame').Hidden
    tail_width = $T.Cells('Width').FormulaU; tail_hidden = [int]$m.ItemU('WaveTail').Hidden; tail_has_lane = [bool]$tl; tail_lane_fresh = $(if ($tl) { $tl.Cells('User.Fresh').FormulaU }); tail_go = $T.Cells('User.Go').FormulaU
    block_idx = $B.Cells('User.Idx').FormulaU; block_fx = $B.Cells('User.Fx').FormulaU; block_fy = $B.Cells('User.Fy').FormulaU; pad_pd = $N.Cells('User.PD').FormulaU; pad_geo = $N.GeometryCount; phase_po = $P.Cells('User.PO').FormulaU
    lane_fx = $L.Cells('User.Fx').FormulaU; lane_fy = $L.Cells('User.Fy').FormulaU
    names = (@($m | ForEach-Object { $_.NameU + ':' + [int]$_.Hidden }) -join ',') } }

$before = Pids; $t0 = (Get-Date).AddSeconds(-1); $own = 0; $ownStart = 0
$result = [ordered]@{}
$v = $null
try {
  $v = New-Object -ComObject Visio.InvisibleApp; $v.AlertResponse = 1; LogPid $v
  # ownership proof: the only VISIO that is new, started after $t0 and carries /Invisible is ours; anything ambiguous is never stopped
  $new = @(Get-CimInstance Win32_Process -Filter "Name='VISIO.EXE'" -ErrorAction SilentlyContinue | Where-Object { $before -notcontains [int]$_.ProcessId -and [string]$_.CommandLine -match '/Invisible' })
  if ($new.Count -eq 1) { $own = [int]$new[0].ProcessId; $ownStart = (Get-Process -Id $own).StartTime.ToUniversalTime().Ticks }
  try {
    $st = $v.Documents.OpenEx($Stencil, 2 + 64)
    $sten = $st; $script:sten = $st
    $want = if ($Scen -eq 'all') { @($S.Keys | Where-Object { $_ -ne 'N1c' }) } else { @($Scen -split ',') }
    foreach ($k in $want) {
      $result[$k] = try { & $S[$k] } catch { try { $script:doc.Saved = $true; $script:doc.Close() } catch {}; [ordered]@{ error = "$_ @ $($_.ScriptStackTrace)" } }
    }
  } catch { $result['_fatal'] = "$_" }
} finally {
  try { foreach ($d in @($v.Documents)) { try { $d.Saved = $true } catch {} }; $v.Quit() } catch {}
  Start-Sleep -Milliseconds 800
  if ($own -gt 0) { $p = Get-Process -Id $own -ErrorAction SilentlyContinue; if ($p -and $p.ProcessName -eq 'VISIO' -and $p.StartTime.ToUniversalTime().Ticks -eq $ownStart) { Stop-Process -Id $own -Force -ErrorAction SilentlyContinue } }
}
[IO.File]::WriteAllText($Out, ($result | ConvertTo-Json -Depth 10), (New-Object System.Text.UTF8Encoding($false)))
