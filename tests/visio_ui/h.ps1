# real-UI harness. Own visible Visio (started as InvisibleApp, PID proven), fresh Temp copy of a doc+stencil pair; USER ACTIONS are
# real input: mouse drag from the Shapes pane, left/right clicks at the shape's screen point, context-menu items clicked at their UIA
# rectangles, Ctrl+Z / typing by SendInput. COM is used only to open files and to READ state (and for the optional cdrop setup step).
# Steps (';'-separated):  drop | cdrop | ins:<k>:below|above | del:<k> | undo | name:<k>:<text> | bmenu:<k>:<cell>:<item> |
#   btype:<k>:<cell>:<text> | bdrag:<k>:<from>:<to> | save | reopen          k = visual row (1 = top) among visible (Del=0) lanes
param([string]$Steps = 'drop', [string]$Tag = 'run', [string]$Src = ((Join-Path $env:TEMP 'visiowork\q9\stagec') + '\'), [double]$DropX = 3.6, [double]$DropY = 3.9, [switch]$StopOnInvalid, [switch]$PreClick, [string]$DocPath = '', [string]$Mode = 'wave')
. (Join-Path $PSScriptRoot 'ui_lib.ps1'); . (Join-Path $PSScriptRoot 'rb_lib.ps1')
$RUN = $TMP + $Tag + '\'; if (Test-Path $RUN) { Remove-Item $RUN -Recurse -Force }; $null = New-Item -ItemType Directory -Force -Path $RUN
# -DocPath <win path>: drive an EXISTING (e.g. generated) document instead of the stage doc: no 'drop' needed, the stage stencil is not docked.
if ($DocPath) { Copy-Item $DocPath ($RUN + 'q5_ui_test.vsdx') } else { Copy-Item ($Src + 'q5_ui_test.vsdx') $RUN }; Copy-Item ($Src + 'q5_blocks.vssx') $RUN
$script:fails = 0; $script:nstep = 0; $script:hist = New-Object System.Collections.ArrayList
function VisLanes { ,@((AllLanes $script:pg) | ? { [int](Rs $_ 'User.Del') -eq 0 } | Sort-Object @{Expression = { - (Top $_) } }) }
function LaneK($k) { $ls = VisLanes; if ($k -lt 1 -or $k -gt $ls.Count) { throw "no visible lane $k (have $($ls.Count))" }; $script:pg.Shapes.ItemFromID($ls[$k - 1].ID) }
function NamePt($lane) { ShapeScreen $lane.Shapes.Item(1) 0.5 0.5 }      # the lane's name hit area (its body sub-shape)
function CellK($lane, $c) { $b = LBlocks $script:pg $lane; if ($c -lt 1 -or $c -gt $b.Count) { throw "lane $(LName $lane) has no cell $c ($($b.Count))" }; $script:pg.Shapes.ItemFromID($b[$c - 1].ID) }
function Snapshot { $h = @{}; foreach ($l in (AllLanes $script:pg)) { $ms = LMembers $script:pg $l; $h[[string]$l.ID] = @{ del = (Rs $l 'User.Del'); name = (LName $l); n = @($ms).Count; xs = @($ms | % { Left $_ } | Sort-Object); vals = (LVals $script:pg $l) } }; $h }
function MaxDx($a, $b) { if ($a.Count -ne $b.Count) { return 99 }; $m = 0.0; for ($i = 0; $i -lt $a.Count; $i++) { $m = [math]::Max($m, [math]::Abs($a[$i] - $b[$i])) }; [math]::Round($m, 5) }
function SameX($a, $b) { if ($a.Count -ne $b.Count) { return $false }; for ($i = 0; $i -lt $a.Count; $i++) { if ([math]::Abs($a[$i] - $b[$i]) -gt 0.001) { return $false } }; $true }
function Chk($tag, $cond, $info) { if (-not $cond) { $script:fails++ }; L "  $(if($cond){'PASS'}else{'FAIL'}) $tag $info"; $cond }
function ClickSel($pt, $wantId) {
  L "  selection before the click: [$(Selected)] mode1280=[$(SelAll)] target=$($pt -join ',') $script:lastView"
  if (-not $PreClick) { return "(no pre-click)" }
  LClick $pt[0] $pt[1]; WaitIdle 500
  $sel = @($v.ActiveWindow.Selection); $ids = @($sel | % { $_.ID })
  if ($wantId -and -not ($ids -contains $wantId)) { L "  (click at $($pt -join ',') selected [$(Selected)], want #$wantId; retry)"; LClick $pt[0] $pt[1]; WaitIdle 300 }
  Selected
}
function SelAll { $sel = $v.ActiveWindow.Selection; $sel.IterationMode = 0; (@($sel | % { "$($_.NameU)#$($_.ID)" }) -join ',') }

# ---- block-diagram mode (-Mode block): drag a block, connectors must stay glued and re-route; undo restores ----
function BlkByText($t) { foreach ($s in $script:pg.Shapes) { if ([string]$s.Text -like "$t*" -and -not $s.OneD) { return $s } }; throw "no block with text '$t'" }
function ConnState { $o = @(); foreach ($s in $script:pg.Shapes) { if ($s.OneD) { $f = @($s.Connects); $r = @{ id = $s.ID; glued = $f.Count; geom = ('{0:F4},{1:F4},{2:F4},{3:F4},{4}' -f $s.Cells('BeginX').ResultIU, $s.Cells('BeginY').ResultIU, $s.Cells('EndX').ResultIU, $s.Cells('EndY').ResultIU, $s.RowCount(240)); to = (@($s.Connects | % { "$($_.FromCell.Name)>$($_.ToSheet.ID)" }) -join ',') }; $o += ,$r } }; ,@($o) }
function ConnSig($cs) { (@($cs | Sort-Object { $_.id } | % { "$($_.id)/$($_.glued)/$($_.to)" }) -join ' ') }
function BlkPos { ((@($script:pg.Shapes | ? { -not $_.OneD -and [string]$_.Text } | Sort-Object ID | % { '{0}:{1:F3},{2:F3}' -f $_.ID, $_.Cells('PinX').ResultIU, $_.Cells('PinY').ResultIU }) -join ' ')) }
function BlockStep($st) {
  $p = $st.Split(':'); $op = $p[0]; $script:nstep++; $t0 = Get-Date; $info = ''
  $cb = ConnState; $pb = BlkPos; $before = $null
  switch ($op) {
    'mdrag' { $bl = BlkByText $p[1]; $id = $bl.ID; $dx = [double]$p[2]; $dy = [double]$p[3]; [double]$px = $bl.Cells('PinX').ResultIU; [double]$py = $bl.Cells('PinY').ResultIU
      $script:ptf = { $b = $script:pg.Shapes.ItemFromID($id); PageToScreen $b.Cells('PinX').ResultIU $b.Cells('PinY').ResultIU }
      WithFocus { WaitView; $pt = & $script:ptf; $s = ClickSel $pt $id; WaitView; $pt = & $script:ptf; $pt2 = PageToScreen ($px + $dx) ($py + $dy); LDrag2 $pt[0] $pt[1] $pt2[0] $pt2[1] 30; $script:info2 = "sel=[$s]" } 'mdrag'
      WaitIdle 2500; $info = "block#$id [$($p[1])] by ($dx,$dy) $script:info2" }
    'undo' { WithFocus { CtrlKey 0x5A } 'ctrl-z'; WaitIdle 2500 }
    'save' { WithFocus { CtrlKey 0x53 } 'ctrl-s'; WaitIdle 2500; $info = "saved=$($script:doc.Saved)" }
    'reopen' { $fn = $script:doc.FullName; $script:doc.Close(); WaitIdle 800; $script:doc = $v.Documents.OpenEx($fn, 0); $script:pg = $script:doc.Pages(1); WaitIdle 1500; $info = "reopened $fn" }
    default { throw "unknown block step $st" }
  }
  $ca = ConnState; $pa = BlkPos
  L "STEP $($script:nstep) [$st] ($([int]((Get-Date) - $t0).TotalMilliseconds) ms) $info"
  L "  blocks before: $pb"; L "  blocks after : $pa"
  $gb = ($cb | ? { $_.glued -ge 2 }).Count; $ga = ($ca | ? { $_.glued -ge 2 }).Count
  [void](Chk "step $($script:nstep) [$st] connectors all glued (both ends)" ($ga -eq $ca.Count -and $ca.Count -eq $cb.Count) "connectors=$($ca.Count) glued-both=$ga (before $gb)")
  [void](Chk "step $($script:nstep) [$st] connections unchanged (same from/to sheets)" ((ConnSig $cb) -eq (ConnSig $ca)) "")
  $moved = ($pb -ne $pa); $rerouted = 0; foreach ($c in $ca) { $o = $cb | ? { $_.id -eq $c.id }; if ($o -and $o.geom -ne $c.geom) { $rerouted++ } }
  L "  blocks moved=$moved connectors with changed geometry=$rerouted"
  if ($op -eq 'mdrag') { $script:blkBefore = $pb; $script:connBefore = $cb; [void](Chk "step $($script:nstep) block really moved" $moved "") ; [void](Chk "step $($script:nstep) connectors re-routed (geometry changed)" ($rerouted -ge 1) "n=$rerouted") }
  if ($op -eq 'undo') { [void](Chk "step $($script:nstep) undo restored block positions" ($pa -eq $script:blkBefore) "now [$pa] want [$($script:blkBefore)]"); [void](Chk "step $($script:nstep) undo restored connector geometry" ((($ca | Sort-Object id | % { $_.geom }) -join ';') -eq (($script:connBefore | Sort-Object id | % { $_.geom }) -join ';')) "") }
  $png = $RUN + ('{0:d2}_{1}.png' -f $script:nstep, $op); $script:pg.Export($png); L "  png $png"
}

# ---- Finding G view dumps: window view + every top-level shape (z-order) + lane lines; written to $RUN\view_<label>.txt ----
function ViewText {
  $w = $script:v.ActiveWindow; [double]$l = 0; [double]$t = 0; [double]$wd = 0; [double]$h = 0; $w.GetViewRect([ref]$l, [ref]$t, [ref]$wd, [ref]$h)
  $hv = ViewHwnd; $r = New-Object Q10W+RECT; [void][Q10W]::GetClientRect($hv, [ref]$r); $o = New-Object Q10W+POINT; $o.X = 0; $o.Y = 0; [void][Q10W]::ClientToScreen($hv, [ref]$o)
  $sx = ''; try { $sx = "ScrollX=$($w.ScrollX)" } catch { $sx = 'ScrollX=n/a' }
  "VIEW zoom=$($w.Zoom) viewRect(l,t,w,h)=($l,$t,$wd,$h) client=$($r.R - $r.L)x$($r.B - $r.T) origin=$($o.X),$($o.Y) $sx page=$($script:pg.Name) pageW=$(CellVal $script:pg.PageSheet 'PageWidth') pageH=$(CellVal $script:pg.PageSheet 'PageHeight') dst=$(CellVal $script:pg.PageSheet 'DrawingSizeType') drt=$(CellVal $script:pg.PageSheet 'DrawingResizeType')"
}
function ShapesText {
  $o = @(); foreach ($x in $script:pg.Shapes) { [double]$l = 0; [double]$b = 0; [double]$r = 0; [double]$t = 0; try { $x.BoundingBox(16, [ref]$l, [ref]$b, [ref]$r, [ref]$t) } catch {}
    $o += ('z{0} #{1} {2} pin=({3:F4},{4:F4}) wh=({5:F4},{6:F4}) bbox=({7:F4},{8:F4})-({9:F4},{10:F4}) subs={11}' -f $x.Index, $x.ID, $x.NameU, $x.Cells('PinX').ResultIU, $x.Cells('PinY').ResultIU, $x.Cells('Width').ResultIU, $x.Cells('Height').ResultIU, $l, $b, $r, $t, $x.Shapes.Count) }
  $o -join "`n"
}
function LaneLines { $o = @(); foreach ($l in (VisLanes)) { $s1 = $l.Shapes.Item(1); [double]$cx = 0; [double]$cy = 0; $s1.XYToPage($s1.Cells('Width').ResultIU * 0.5, $s1.Cells('Height').ResultIU * 0.5, [ref]$cx, [ref]$cy); $o += ("lane#{0} [{1}] top={2} left={3} sub1#{4} centre=({5:F3},{6:F3})" -f $l.ID, (LName $l), (Top $l), (Left $l), $s1.ID, $cx, $cy) }; $o -join "`n" }
function SpatialAt($x, $y) { $o = @(); foreach ($rel in 1, 3) { try { $sel = $script:pg.SpatialSearch($x, $y, $rel, 0.01, 16); $ids = @(); foreach ($e in $sel) { $ids += "$($e.NameU)#$($e.ID)" }; $o += "rel=$rel [$($ids -join ' > ')]" } catch { $o += "rel=$rel ERR $($_.Exception.Message)" } }; $o -join '; ' }
function DoStep($st) {
  if ($Mode -eq 'block') { BlockStep $st; return }
  $p = $st.Split(':'); $op = $p[0]; $script:nstep++
  $b = Snapshot; $keep = @{}; foreach ($k in $b.Keys) { if ([double]$b[$k].del -eq 0) { $keep[$k] = 1 } }
  $t0 = Get-Date; $info = ''
  $stBefore = St $script:pg
  switch ($op) {
    'drop' { $tile = StencilTile 'WaveDiagram'; $tc = ElCenter $tile; $dst = PageToScreen $DropX $DropY
      WithFocus { LDrag $tc[0] $tc[1] $dst[0] $dst[1] 25 } 'drag-WaveDiagram'; WaitIdle 1500; $info = "tile $($tc -join ',') -> $($dst -join ',')" }
    'cdrop' { [void]$script:pg.Drop((@($v.Documents | ? { $_.Type -eq 2 })[0]).Masters.ItemU('WaveDiagram'), $DropX, $DropY); $v.ActiveWindow.DeselectAll(); WaitIdle 800 }
    'ins' { $ln = LaneK ([int]$p[1]); $keep.Remove([string]$ln.ID) | Out-Null; $keep[[string]$ln.ID] = 1; $item = if ($p[2] -eq 'above') { '在上方新增訊號' } else { '在下方新增訊號' }
      $script:ptf = { NamePt ($script:pg.Shapes.ItemFromID($id)) }; $id = $ln.ID; $pt = NamePt $ln
      WithFocus { WaitView; $pt = & $script:ptf; $s = ClickSel $pt $id; $script:info2 = "sel=[$s] " + (ContextPath $pt @('visiowork', $item)) } "ins-$($p[1])-$($p[2])"; WaitIdle 2500; $info = "lane#$id [$(LName $ln)] $script:info2" }
    'del' { $ln = LaneK ([int]$p[1]); $keep.Remove([string]$ln.ID) | Out-Null; $script:ptf = { NamePt ($script:pg.Shapes.ItemFromID($id)) }; $id = $ln.ID; $pt = NamePt $ln
      WithFocus { WaitView; $pt = & $script:ptf; $s = ClickSel $pt $id; $script:info2 = "sel=[$s] " + (ContextPath $pt @('visiowork', '刪除這條訊號')) } "del-$($p[1])"; WaitIdle 2000; $info = "lane#$id $script:info2" }
    'ldump' { $o = @(); foreach ($l in (VisLanes)) { $s1 = $l.Shapes.Item(1); [double]$cx = 0; [double]$cy = 0; $s1.XYToPage($s1.Cells('Width').ResultIU * 0.5, $s1.Cells('Height').ResultIU * 0.5, [ref]$cx, [ref]$cy)
        $o += ("lane#{0} [{1}] top={2} left={3} | sub1#{4} {5} centre=({6:F3},{7:F3}) w={8:F3} h={9:F3} PinX={10}[{11}] PinY={12}[{13}] subs={14}" -f $l.ID, (LName $l), (Top $l), (Left $l), $s1.ID, $s1.NameU, $cx, $cy, $s1.Cells('Width').ResultIU, $s1.Cells('Height').ResultIU, $s1.Cells('PinX').ResultIU, $s1.Cells('PinX').FormulaU, $s1.Cells('PinY').ResultIU, $s1.Cells('PinY').FormulaU, $l.Shapes.Count) }
      $info = "`n    " + ($o -join "`n    ") }
    'hit' { $ln = LaneK ([int]$p[1]); $s1 = $ln.Shapes.Item(1); [double]$cx = 0; [double]$cy = 0; $s1.XYToPage($s1.Cells('Width').ResultIU * 0.5, $s1.Cells('Height').ResultIU * 0.5, [ref]$cx, [ref]$cy); $o = @()
      function HitW($shapes, $d) { foreach ($x in $shapes) { [double]$l = 0; [double]$b = 0; [double]$r = 0; [double]$t = 0; $x.BoundingBox(1, [ref]$l, [ref]$b, [ref]$r, [ref]$t); if ($cx -ge $l -and $cx -le $r -and $cy -ge $b -and $cy -le $t) { $script:o2 += ("{0}z{1} {2}#{3} bb=({4:F2},{5:F2})-({6:F2},{7:F2}) fill={8} type={9}" -f ('  ' * $d), $x.Index, $x.NameU, $x.ID, $l, $b, $r, $t, $x.Cells('FillPattern').ResultIU, $x.Type) ; if ($x.Type -eq 2 -or $x.Shapes.Count -gt 0) { HitW $x.Shapes ($d + 1) } } } }
      $script:o2 = @(); HitW $script:pg.Shapes 0; $info = "lane $($p[1])#$($ln.ID) point=($([math]::Round($cx,3)),$([math]::Round($cy,3)))`n    " + ($script:o2 -join "`n    ") }
    'shot' { $f = $RUN + ('shot{0:d2}.png' -f $script:nstep); ShotWin $f; $info = "window screenshot $f" }
    'probe' { $ln = LaneK ([int]$p[1]); $id = $ln.ID; $script:res = @()
      WithFocus { WaitView; foreach ($fx in 0.08, 0.3, 0.5, 0.8, 0.95) { $s1 = $script:pg.Shapes.ItemFromID($id).Shapes.Item(1); $pt = ShapeScreen $s1 $fx 0.5; LClick $pt[0] $pt[1]; WaitIdle 400; $script:res += ("fx=$fx at $($pt -join ',') -> [$(Selected)]") } } 'probe'
      $info = "`n    " + ($script:res -join "`n    ") }
    'vdump' { $txt = (ViewText) + "`n" + (ShapesText) + "`n" + (LaneLines); [IO.File]::WriteAllText($RUN + 'view_' + $p[1] + '.txt', $txt, (New-Object System.Text.UTF8Encoding($false))); $info = "`n" + $txt }
    'vclick' { $ln = LaneK ([int]$p[1]); $id = $ln.ID; $s1 = $ln.Shapes.Item(1); [double]$cx = 0; [double]$cy = 0; $s1.XYToPage($s1.Cells('Width').ResultIU * 0.5, $s1.Cells('Height').ResultIU * 0.5, [ref]$cx, [ref]$cy)
      $script:vc = @(); $script:vc += (ViewText); $pt = PageToScreen $cx $cy; $script:vc += "target lane#$id page=($([math]::Round($cx,4)),$([math]::Round($cy,4))) screen=$($pt -join ',')"; $script:vc += "SpatialSearch: " + (SpatialAt $cx $cy)
      WithFocus { WaitView; $script:vc += (ViewText); $pt = PageToScreen $cx $cy; LClick $pt[0] $pt[1]; WaitIdle 500; $script:vc += "click1 at $($pt -join ',') -> [$(Selected)]"
        $ids = @($v.ActiveWindow.Selection | % { $_.ID }); if (-not ($ids -contains $id)) { LClick $pt[0] $pt[1]; WaitIdle 500; $script:vc += "retry at $($pt -join ',') -> [$(Selected)]" } } 'vclick'
      $txt = $script:vc -join "`n"; [IO.File]::WriteAllText($RUN + 'view_click_' + $p[1] + '.txt', $txt, (New-Object System.Text.UTF8Encoding($false))); $info = "`n" + $txt }
    'blank' { $pt = PageToScreen 8.6 0.3; WithFocus { LClick $pt[0] $pt[1] } 'blank-click'; WaitIdle 400; $info = "sel now [$(Selected)]" }
    'zorder' { $info = 'z: ' + ((@($script:pg.Shapes) | % { "$($_.Index):$($_.NameU)#$($_.ID)" }) -join ' ') }
    'esc' { WithFocus { Press 0x1B } 'esc'; WaitIdle 300; $info = "sel now [$(Selected)]" }
    'undo' { WithFocus { CtrlKey 0x5A } 'ctrl-z'; WaitIdle 2500; $keep = @{} }
    'name' { $ln = LaneK ([int]$p[1]); $script:ptf = { NamePt ($script:pg.Shapes.ItemFromID($id)) }; $id = $ln.ID; $pt = NamePt $ln
      WithFocus { WaitView; $pt = & $script:ptf; $s = ClickSel $pt $id; TypeText $p[2]; Start-Sleep -Milliseconds 300; Press 0x1B; WaitView; $script:info2 = "sel=[$s]" } "name-$($p[1])"; WaitIdle 800; $info = "lane#$id $script:info2 text now [$(LName ($script:pg.Shapes.ItemFromID($id)))]"; $keep.Remove([string]$id) | Out-Null }
    'bmenu' { $ln = LaneK ([int]$p[1]); $c = CellK $ln ([int]$p[2]); $id = $c.ID; $script:ptf = { ShapeScreen ($script:pg.Shapes.ItemFromID($id)) 0.5 0.5 }; $pt = ShapeScreen $c 0.5 0.5; $keep.Remove([string]$ln.ID) | Out-Null
      WithFocus { WaitView; $pt = & $script:ptf; $s = ClickSel $pt $id; $script:info2 = "sel=[$s] " + (ContextPath $pt @('visiowork', $p[3])) } "bmenu"; WaitIdle 1500; $info = "cell#$id $script:info2" }
    'btype' { $ln = LaneK ([int]$p[1]); $c = CellK $ln ([int]$p[2]); $id = $c.ID; $script:ptf = { ShapeScreen ($script:pg.Shapes.ItemFromID($id)) 0.5 0.5 }; $pt = ShapeScreen $c 0.5 0.5; $keep.Remove([string]$ln.ID) | Out-Null
      WithFocus { WaitView; $pt = & $script:ptf; $s = ClickSel $pt $id; TypeText $p[3]; Start-Sleep -Milliseconds 300; Press 0x1B; WaitView; $script:info2 = "sel=[$s]" } "btype"; WaitIdle 1200; $info = "cell#$id $script:info2" }
    'bdrag' { $ln = LaneK ([int]$p[1]); $c = CellK $ln ([int]$p[2]); $c2 = CellK $ln ([int]$p[3]); $id = $c.ID; $id2 = $c2.ID; $script:ptf = { ShapeScreen ($script:pg.Shapes.ItemFromID($id)) 0.5 0.5 }; $script:ptf2 = { ShapeScreen ($script:pg.Shapes.ItemFromID($id2)) 0.25 0.5 }; $pt = ShapeScreen $c 0.5 0.5; $keep.Remove([string]$ln.ID) | Out-Null
      WithFocus { WaitView; $pt = & $script:ptf; $s = ClickSel $pt $id; WaitView; $pt = & $script:ptf; $pt2 = & $script:ptf2; LDrag2 $pt[0] $pt[1] $pt2[0] $pt2[1] 30; $script:info2 = "sel=[$s]" } "bdrag"; WaitIdle 1500; $info = "cell#$id -> slot of cell $($p[3]) $script:info2" }
    'save' { WithFocus { CtrlKey 0x53 } 'ctrl-s'; WaitIdle 2500; $info = "saved=$($script:doc.Saved) path=$($script:doc.FullName)" }
    'reopen' { $fn = $script:doc.FullName; $script:doc.Close(); WaitIdle 800; $script:doc = $v.Documents.OpenEx($fn, 0); $script:pg = $script:doc.Pages(1); WaitIdle 1500; $info = "reopened $fn" }
    default { throw "unknown step $st" }
  }
  $ms = [int]((Get-Date) - $t0).TotalMilliseconds
  L "STEP $($script:nstep) [$st] ($ms ms) $info"
  L (DumpQ $script:pg "after $st")
  L "  selection after: [$(SelAll)]"
  foreach ($l in (VisLanes)) { $bad = @((LMembers $script:pg $l) | ? { [math]::Abs((Top $_) - (Top $l)) -gt 0.001 }); if ($bad.Count) { L "   lane#$($l.ID) top=$(Top $l) h=$(CellVal $l 'Height') misaligned members: $(($bad | % { "#$($_.ID):top=$(Top $_),h=$(CellVal $_ 'Height')" }) -join ' ')" } }
  $r = ValidQ $script:pg; $ok = Chk "step $($script:nstep) [$st] VALID" $r[0] $r[1]
  $a = Snapshot
  foreach ($k in $keep.Keys) { $x = $b[$k]; $y = $a[$k]; [void](Chk "   lane#$k '$($x.name)' unchanged" ($y -and [double]$y.del -eq 0 -and $y.n -eq $x.n -and (SameX $x.xs $y.xs) -and $y.vals -eq $x.vals) "n $($x.n)->$($y.n) vals $($x.vals)->$($y.vals) maxdx=$(MaxDx $x.xs $y.xs) xs=$(($y.xs | % { [math]::Round($_,4) }) -join '/') was $(($x.xs | % { [math]::Round($_,4) }) -join '/')") }
  if ($op -eq 'undo') { if ($script:hist.Count -gt 0) { $exp = $script:hist[$script:hist.Count - 1]; $script:hist.RemoveAt($script:hist.Count - 1); [void](Chk "   undo restored the state before the undone op" ((St $script:pg) -eq $exp) "expected [$exp] got [$(St $script:pg)]") } }
  elseif ($op -notin 'blank', 'esc', 'zorder', 'save', 'reopen', 'drop', 'cdrop') { [void]$script:hist.Add($stBefore) }
  $png = $RUN + ('{0:d2}_{1}.png' -f $script:nstep, ($op)); $script:pg.Export($png); L "  png $png"
  if ($StopOnInvalid -and -not $ok) { throw "stop on invalid after step $st" }
}
Start-OwnVisible
try {
  $script:doc = $v.Documents.OpenEx($RUN + 'q5_ui_test.vsdx', 0); $script:pg = $script:doc.Pages(1)
  Show-Own
  if ($Mode -eq 'block') { $script:blkBefore = BlkPos; $script:connBefore = ConnState; L "BLOCK start: connectors=$(@($script:connBefore).Count) $(ConnSig $script:connBefore)" }
  foreach ($st in ($Steps -split ';' | ? { $_ })) { DoStep $st }
  $script:doc.SaveAs($RUN + 'final.vsdx')
} catch { $script:fails++; L "ERROR $_ $($_.ScriptStackTrace)" } finally { try { L "FINAL $(St $script:pg)" } catch {}; Stop-Own; L "RESULT tag=$Tag fails=$($script:fails)" }
