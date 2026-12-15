# visiowork stencil builder: dot-sourced by vw.ps1 for -Cmd build-stencil.
# Input -Src: JSON from visiowork/stencil/build.py (every formula already expanded). Output: -Path <.vssx>,
# -Out <manifest json> (read back from the saved stencil), optional -Png <preview of all visible masters>.
# Runs in a Visio instance it creates itself and quits it (never touches a running user instance).

function SetF($s, [string]$cell, $formula) {
  if ($formula -eq $null -or [string]$formula -eq '') { return }
  F $s $cell ([string]$formula)
}
function NewPids($before) {
  # VISIO processes started since $before that are automation-only (/Invisible): never a user's instance
  @(Get-CimInstance Win32_Process -Filter "Name='VISIO.EXE'" -ErrorAction SilentlyContinue |
    Where-Object { $before -notcontains [int]$_.ProcessId -and [string]$_.CommandLine -match '/Invisible' } |
    ForEach-Object { [int]$_.ProcessId })
}

function Has($s, [string]$cell) { try { $s.CellExists($cell, 0) -ne 0 } catch { $false } }

function Apply-Spec($s, $m) {
  # rows + formulas of one master spec onto shape $s (a fresh shape, or a base master's shape: rows that already exist are kept)
  # pass 1: rows (formulas may reference any of them)
  foreach ($u in @($m['user'])) { if (-not (Has $s ('User.' + $u['name']))) { AddRowU $s 242 $u['name'] } }
  foreach ($p in @($m['props'])) { if (-not (Has $s ('Prop.' + $p['name']))) { AddRowU $s 243 $p['name'] } }
  foreach ($c in @($m['cps'])) { if (-not (Has $s ('Connections.' + $c['name']))) { AddRowU $s 7 $c['name'] } }
  foreach ($a in @($m['actions'])) { if (-not (Has $s ('Actions.' + $a['name']))) { AddRowU $s 240 $a['name'] } }
  # pass 2: formulas
  foreach ($u in @($m['user'])) { F $s ('User.' + $u['name']) $u['formula'] }
  foreach ($p in @($m['props'])) {
    $n = 'Prop.' + $p['name']
    F $s "$n.Label" (Q $p['label']); F $s "$n.Type" ([string]$p['type'])
    if ($p['format']) { F $s "$n.Format" (Q $p['format']) }
    if ($p['prompt']) { F $s "$n.Prompt" (Q $p['prompt']) }
    F $s "$n.SortKey" (Q $p['sort'])
    F $s $n $p['value']
  }
  foreach ($c in @($m['cells'])) { F $s $c['cell'] $c['formula'] }
  $gi = 0
  foreach ($g in @($m['geometry'])) {
    $sec = 10 + $gi
    [void]$s.AddSection([int16]$sec)
    [void]$s.AddRow([int16]$sec, [int16]0, [int16]137)   # component row first (visTagComponent), data rows are 1..n
    $r = 1
    foreach ($row in @($g['rows'])) {
      [void]$s.AddRow([int16]$sec, [int16]-2, [int16]$row['tag'])
      if ($s.RowType($sec, $r) -ne [int]$row['tag']) { throw "geometry $($g['role']) row $r has type $($s.RowType($sec, $r)), want $($row['tag'])" }
      $col = 0
      foreach ($k in 'x', 'y', 'a', 'b', 'c', 'd') {
        if ($row.ContainsKey($k)) { try { $s.CellsSRC($sec, $r, $col).FormulaForceU = [string]$row[$k] } catch { throw "geometry $($g['role']) row $r $k = $($row[$k]) ($_)" } }
        $col++
      }
      $r++
    }
    $gn = 'Geometry' + ($gi + 1)
    F $s "$gn.NoShow" $g['noshow']; F $s "$gn.NoFill" $g['nofill']; F $s "$gn.NoLine" $g['noline']
    $gi++
  }
  foreach ($c in @($m['cps'])) { $n = 'Connections.' + $c['name']; F $s "$n.X" $c['x']; F $s "$n.Y" $c['y']
    if ($c['dx'] -ne $null) { F $s "$n.DirX" $c['dx'] }; if ($c['dy'] -ne $null) { F $s "$n.DirY" $c['dy'] } }
  foreach ($a in @($m['actions'])) {
    $n = 'Actions.' + $a['name']
    F $s "$n.Menu" $a['menu']
    if ($a['action']) { F $s "$n.Action" $a['action'] }
    SetF $s "$n.Checked" $a['checked']; SetF $s "$n.Invisible" $a['invisible']
    if ($a['sort']) { F $s "$n.SortKey" (Q ([string]$a['sort'])) }
    if ($a['flyout']) { F $s "$n.FlyoutChild" 'TRUE' }
    if ($a['begin_group']) { F $s "$n.BeginGroup" 'TRUE' }
  }
  $t = $m['text']
  if ($t -and $t['field']) { $s.Characters.Text = ''; [void]$s.Characters.AddCustomFieldU([string]$t['field'], 0) }
  elseif ($t -and $t['static']) { $s.Text = [string]$t['static'] }
  elseif ($t -and $t['clear']) { $s.Text = '' }
  if ($t) { foreach ($c in @($t['cells'])) { F $s $c['cell'] $c['formula'] } }
}

function Build-Shape($pg, $m, $theme) {
  $labels = @($m['labels'])
  $subIds = @()
  if ([string]$m['kind'] -eq '1d') {
    $ln = @($m['line']); $s = $pg.DrawLine([double]$ln[0], [double]$ln[1], [double]$ln[2], [double]$ln[3])
  } elseif ($labels.Count -gt 0) {
    $sel = $pg.CreateSelection(0)   # visSelTypeEmpty
    $k = 0
    foreach ($l in $labels) { $r = $pg.DrawRectangle(0.1 * $k, 0, 0.1 * $k + 0.3, 0.14); $sel.Select($r, 2); $subIds += [int]$r.ID; $k++ }
    $s = $sel.Group()
    F $s 'DisplayMode' '1'   # group geometry behind the label sub-shapes
  } else {
    $s = $pg.DrawRectangle(0, 0, 1, 1)
  }
  while ($s.SectionExists(10, 0)) { $s.DeleteSection(10) }
  $s.NameU = [string]$m['name']
  Apply-Spec $s $m
  # label sub-shapes: {P} = the group sheet; a local User.One dependency keeps the formulas live in the master
  $P = 'Sheet.' + $s.ID
  for ($i = 0; $i -lt $labels.Count; $i++) {
    $l = $labels[$i]; $x = $s.Shapes.ItemFromID($subIds[$i])
    $x.NameU = [string]$l['name']
    AddRowU $x 242 'One'; F $x 'User.One' '1'
    F $x 'Width' ('GUARD(' + $l['w'] + ')'); F $x 'Height' ('GUARD(' + $l['h'] + ')')
    $al = switch ([string]$l['align']) { 'right' { 2 } 'center' { 1 } default { 0 } }
    F $x 'LocPinX' (@('0', 'Width*0.5', 'Width')[$al]); F $x 'LocPinY' 'Height*0.5'
    F $x 'PinX' ('GUARD(User.One*(' + ([string]$l['x']).Replace('{P}', $P) + '))')
    F $x 'PinY' ('GUARD(User.One*(' + ([string]$l['y']).Replace('{P}', $P) + '))')
    F $x 'Geometry1.NoShow' 'TRUE'; F $x 'LinePattern' '0'; F $x 'FillPattern' '0'
    F $x 'Para.HorzAlign' ([string]$al); F $x 'Char.Size' $theme['label_size']; F $x 'Char.Font' $theme['font']
    F $x 'LeftMargin' '0 in'; F $x 'RightMargin' '0 in'; F $x 'TopMargin' '0 in'; F $x 'BottomMargin' '0 in'
    if ($l['show']) { F $x 'HideText' ('NOT(AND(User.One,' + ([string]$l['show']).Replace('{P}', $P) + '))') }
    if ($l['field']) { $x.Characters.Text = ''; [void]$x.Characters.AddCustomFieldU('IF(User.One=1,' + ([string]$l['field']).Replace('{P}', $P) + ',"")', 0) }
    else { $x.Text = [string]$l['text'] }
  }
  $s
}

function Find-BuiltinStencil($app, [string]$file) {
  # a stencil shipped with Visio (any locale folder; the English one wins)
  $root = Join-Path $app.Path 'Visio Content'
  $all = @(Get-ChildItem -LiteralPath $root -Recurse -Filter $file -ErrorAction SilentlyContinue)
  if ($all.Count -eq 0) { throw "built-in stencil not found: $file under $root" }
  $en = @($all | Where-Object { $_.FullName -match '[\\/]1033[\\/]' })
  if ($en.Count -gt 0) { return $en[0].FullName }
  $all[0].FullName
}

function Add-IconStrokes($inst, $ic) {
  # hand-drawn icon: a temporary geometry section (strokes on a 32x32 grid, as fractions of Width / Height) drawn in the icon colour;
  # returns its section index so the caller deletes it again once the master (and its icon) exists. The line weight is a fraction of
  # the shape's width (a fixed 3 pt line on a 2.5 in wide container is ~0.5 px in the 32 px icon and drops out of the palette).
  $n = 0; while ($inst.SectionExists([int16](10 + $n), 0)) { $n++ }
  $tmpSec = 10 + $n
  [void]$inst.AddSection([int16]$tmpSec)
  [void]$inst.AddRow([int16]$tmpSec, [int16]0, [int16]137)
  $r = 1
  foreach ($poly in @($ic['strokes'])) {
    $first = $true
    foreach ($p in @($poly)) {
      [void]$inst.AddRow([int16]$tmpSec, [int16]-2, [int16]$(if ($first) { 138 } else { 139 }))
      $inst.CellsSRC($tmpSec, $r, 0).FormulaForceU = ('Width*' + ([double]$p[0] / 32.0).ToString('R', $script:Inv))
      $inst.CellsSRC($tmpSec, $r, 1).FormulaForceU = ('Height*' + (1.0 - [double]$p[1] / 32.0).ToString('R', $script:Inv))
      $first = $false; $r++
    }
  }
  F $inst ('Geometry' + ($n + 1) + '.NoFill') 'TRUE'
  $c = @($ic['color'])
  F $inst 'LinePattern' '1'; F $inst 'LineWeight' 'Width*0.06'; F $inst 'LineColor' ('RGB(' + $c[0] + ',' + $c[1] + ',' + $c[2] + ')')
  $tmpSec
}

function Freeze-Icon($master) {
  # Visio renders a master's icon lazily (some time after the drop): without this the icon may be taken from the master AFTER the temporary
  # icon-only strokes / cells were removed again (blank or half-drawn icons, different on every build). Exporting it once forces the
  # render now; IconUpdate = 0 then keeps it.
  $master.IconUpdate = 0
  $f = [IO.Path]::Combine([IO.Path]::GetTempPath(), 'vw-icon-' + [guid]::NewGuid().ToString('N') + '.bmp')
  try { $master.ExportIcon($f, 2, 16711935) } finally { Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue }
}

function Build-BaseMaster($app, $pg, $sten, $m) {
  # master = copy of a built-in master (e.g. the list master Entity). Its icon is rendered when the shape is dropped into
  # the stencil (it never refreshes after in-place edits), so the shape is prepared on the scratch page first (sub-shapes
  # deleted, a temporary waveform drawn for the icon), dropped into the stencil, then finished in place on the master.
  $b = $m['base']
  $bs = $null
  foreach ($d in @($app.Documents)) { if ($d.Type -eq 2 -and $d.Name -ieq [string]$b['stencil']) { $bs = $d } }
  if (-not $bs) { $bs = $app.Documents.OpenEx((Find-BuiltinStencil $app ([string]$b['stencil'])), 2 + 64) }
  $inst = $pg.Drop($bs.Masters.ItemU([string]$b['master']), 5, 5)
  foreach ($i in @($b['delete_subshapes'])) { $inst.Shapes.Item([int]$i).Delete() }
  $tmpSec = $null
  $ic = $m['icon_draw']
  if ($ic) {
    foreach ($c in 'LinePattern', 'FillPattern') { F $inst.Shapes.Item(1) $c '0' }   # the container body would frame / cover the strokes in the icon (the real cells are applied below)
    $tmpSec = Add-IconStrokes $inst $ic
  }
  $had = @($sten.Masters | ForEach-Object { $_.NameU })
  [void]$sten.Drop($inst, 0, 0)
  $inst.Delete()
  $new = @($sten.Masters | Where-Object { $had -notcontains $_.NameU })
  $mm = $null
  foreach ($x in $new) { if ($x.NameU -match '^Master\.\d+$') { $mm = $x } }   # the page-shape drop is named Master.N; the others are its dependencies
  if (-not $mm) { throw "base master $($b['master']) did not arrive (got: $(($new | ForEach-Object { $_.NameU }) -join ', '))" }
  foreach ($x in $new) { if ($x.NameU -ne $mm.NameU) { try { $x.Delete() } catch { throw "could not delete dependency master $($x.NameU): $_" } } }
  $mm.NameU = [string]$m['name']
  Freeze-Icon $mm
  $s = $mm.Shapes.Item(1)
  if ($tmpSec) { $s.DeleteSection([int16]$tmpSec) }
  # rows / actions the copy must not inherit are removed BEFORE the spec rebuilds its own (glob patterns on the row name)
  foreach ($pat in @($b['pre_delete_user_rows'])) {
    for ($r = $s.RowCount(242) - 1; $r -ge 0; $r--) { if ($s.CellsSRC(242, $r, 0).RowNameU -like [string]$pat) { $s.DeleteRow(242, $r) } }
  }
  if ($b['delete_all_actions'] -and $s.SectionExists(240, 0)) { for ($r = $s.RowCount(240) - 1; $r -ge 0; $r--) { $s.DeleteRow(240, $r) } }
  Apply-Spec $s $m
  foreach ($un in @($b['delete_user_rows'])) { $s.DeleteRow(242, [int]$s.CellsU("User.$un").Row) }
  $sf = $b['subshape_fields']
  # the field reads a local User cell holding the cross-sheet reference: Visio re-targets cell formulas (not field strings) on drop
  if ($sf) { foreach ($k in @($sf.Keys)) { $sub = $s.Shapes.Item([int]$k); AddRowU $sub 242 'FieldSrc'; F $sub 'User.FieldSrc' (([string]$sf[$k]).Replace('{P}', 'Sheet.' + $s.ID)); $sub.Characters.Text = ''; [void]$sub.Characters.AddCustomFieldU('User.FieldSrc', 0) } }
  $sc = $b['subshape_cells']
  if ($sc) { foreach ($k in @($sc.Keys)) { $sub = $s.Shapes.Item([int]$k); foreach ($cn in @($sc[$k].Keys)) { F $sub $cn (([string]$sc[$k][$cn]).Replace('{P}', 'Sheet.' + $s.ID)) } } }
  $mm
}

function IconInk($master, [string]$bmp) {
  # number of non-transparent icon pixels (transparency exported as magenta); 0 = blank icon
  Add-Type -AssemblyName System.Drawing
  if (Test-Path -LiteralPath $bmp) { Remove-Item -LiteralPath $bmp -Force }
  $master.ExportIcon($bmp, 2, 16711935)   # visIconFormatBMP, transparent = RGB(255,0,255)
  $b = New-Object System.Drawing.Bitmap $bmp
  try {
    $bg = [System.Drawing.Color]::FromArgb(255, 255, 0, 255).ToArgb(); $n = 0
    for ($y = 0; $y -lt $b.Height; $y++) { for ($x = 0; $x -lt $b.Width; $x++) { if ($b.GetPixel($x, $y).ToArgb() -ne $bg) { $n++ } } }
    $n
  } finally { $b.Dispose(); Remove-Item -LiteralPath $bmp -Force -ErrorAction SilentlyContinue }
}

function StencilManifest($sten) {
  $ms = New-Object System.Collections.ArrayList
  $tmp = [IO.Path]::Combine([IO.Path]::GetDirectoryName($Path), 'icon-' + [guid]::NewGuid().ToString('N') + '.bmp')
  foreach ($m in $sten.Masters) {
    $s = $m.Shapes.Item(1)
    $props = New-Object System.Collections.ArrayList
    if ($s.SectionExists(243, 0)) {
      for ($r = 0; $r -lt $s.RowCount(243); $r++) {
        $n = $s.CellsSRC(243, $r, 0).RowNameU
        [void]$props.Add([ordered]@{ name = [string]$n; type = [int]$s.CellsU("Prop.$n.Type").ResultIU
          format = [string]$s.CellsU("Prop.$n.Format").ResultStr(0); value = [string]$s.CellsU("Prop.$n").ResultStr(0) })
      }
    }
    $cps = @(); if ($s.SectionExists(7, 0)) { for ($r = 0; $r -lt $s.RowCount(7); $r++) { $cps += [string](RowNameOf $s 7 $r) } }
    $acts = @(); if ($s.SectionExists(240, 0)) { for ($r = 0; $r -lt $s.RowCount(240); $r++) { $acts += [string](RowNameOf $s 240 $r) } }
    [void]$ms.Add([ordered]@{ name = [string]$m.NameU; label = [string]$m.Name; prompt = [string]$m.Prompt
      hidden = [bool]($m.Hidden -ne 0); props = $props; cps = $cps; actions = $acts; icon_ink = [int](IconInk $m $tmp) })
  }
  $ms
}

function StencilPreview($app, $sten, [string]$png) {
  $doc = $app.Documents.Add(''); $pg = $doc.Pages.Item(1)
  $vis = @($sten.Masters | Where-Object { $_.Hidden -eq 0 })
  # flow layout: rows of at most $pw inches; each cell is at least $cw wide (wider masters take more room)
  $pw = 10.5; $cw = 2.1; $ch = 2.0
  $cells = @(); $x = 0; $row = 0
  foreach ($m in $vis) {
    $w = [math]::Max($cw, $m.Shapes.Item(1).Cells('Width').ResultIU + 0.6)
    if ($x + $w -gt $pw + 0.01) { $row++; $x = 0 }
    $cells += , @($m, ($x + $w / 2), $row, $w); $x += $w
  }
  $rows = $row + 1
  F $pg.PageSheet 'PageWidth' ("{0} in" -f $pw); F $pg.PageSheet 'PageHeight' ("{0} in" -f ($rows * $ch))
  foreach ($c in $cells) {
    $cx = $c[1]; $cy = ($rows - $c[2]) * $ch - $ch / 2 + 0.25; $w = $c[3]
    [void]$pg.Drop($c[0], $cx, $cy)
    $cap = $pg.DrawRectangle($cx - $w / 2 + 0.05, $cy - 0.95, $cx + $w / 2 - 0.05, $cy - 0.7)
    F $cap 'LinePattern' '0'; F $cap 'FillPattern' '0'; F $cap 'Char.Size' '9 pt'; F $cap 'Char.Font' 'FONT("Arial")'
    $cap.Text = [string]$c[0].Name
    # the master's own stencil icon (what the stencil pane shows), enlarged: invisible / container masters are blank as an instance
    $bmp = [IO.Path]::Combine([IO.Path]::GetDirectoryName($png), 'icon-' + [guid]::NewGuid().ToString('N') + '.bmp')
    try {
      $c[0].ExportIcon($bmp, 2, 16777215)
      $pic = $pg.Import($bmp)
      $pic.CellsU('Width').FormulaU = '0.5 in'; $pic.CellsU('Height').FormulaU = '0.5 in'
      $pic.CellsU('PinX').FormulaU = ("{0} in" -f ($cx + $w / 2 - 0.4)); $pic.CellsU('PinY').FormulaU = ("{0} in" -f ($cy + 0.65))
      $pic.CellsU('LineColor').FormulaU = 'RGB(190,190,190)'; $pic.CellsU('LinePattern').FormulaU = '1'
    } finally { Remove-Item -LiteralPath $bmp -Force -ErrorAction SilentlyContinue }
  }
  try { $app.Settings.SetRasterExportResolution(3, 150.0, 150.0, 0) } catch {}
  $pg.Export($png)
  $doc.Saved = $true; $doc.Close()
}

# ---------------- composite masters (Q10 wave structure; spikes/Q10_ui_harness/q10_stencil.ps1) ----------------
function AddUF($s, [string]$name, [string]$f) { if (-not (Has $s "User.$name")) { AddRowU $s 242 $name }; F $s "User.$name" $f }

function Build-WaveTail($app, $sten, $m, $dref) {
  # WaveTail = group(converted WaveName pad + dormant EMPTY lane). "Add signal" = DOCMD(2219)+DOCMD(2271)+DOCMD(1052)+DOCMD(2499): see wave_tail.yaml.
  $c = $m['composite']
  $sd = $app.Documents.Add(''); $sp = $sd.Pages(1)
  $pad = $sp.Drop($sten.Masters.ItemU([string]$c['pad']), 3, 5)
  $inner = $sp.Drop($sten.Masters.ItemU([string]$c['lane']), 3, 5)
  F $inner 'User.Fresh' '1'; F $inner 'Width' ([string]$c['tail_width']); F $inner 'Height' '0.4'
  $w = $app.ActiveWindow; $w.DeselectAll(); $w.Select($pad, 2); $w.Selection.ConvertToGroup(); $padG = $w.Selection.Item(1)
  $inner.Cells('PinX').ResultIU = $padG.Cells('PinX').ResultIU; $inner.Cells('PinY').ResultIU = $padG.Cells('PinY').ResultIU
  $w.DeselectAll(); $w.Select($padG, 2); $w.Select($inner, 2); $w.Selection.AddToGroup()
  $mn = $sten.Drop($padG, 0, 0); $mn.NameU = [string]$m['name']; $mn.Name = [string]$m['label']; $mn.Prompt = [string]$m['prompt']; $mn.Hidden = 1
  $L = $sten.Masters.ItemU([string]$c['lane']).Shapes.Item(1)
  F $L 'User.msvSDListItemMaster1' ('USE("' + [string]$m['name'] + '")')      # the zero-width spawner tail is the FIRST member of every lane
  $S = $mn.Shapes.Item(1)
  $lq = $null; foreach ($q in $S.Shapes) { if ($q.CellExists('User.Join', 0)) { $lq = $q } }
  if (-not $lq) { throw 'WaveTail: the dormant lane is not inside the group' }
  # member formulas (the pad's own: Fy / Fx / GUARD sizes ...), then the tail's own overrides
  foreach ($u in @($m['user'])) { AddUF $S $u['name'] $u['formula'] }
  foreach ($x in @($m['cells'])) { F $S $x['cell'] $x['formula'] }
  if ($S.GeometryCount -gt 0) { F $S 'Geometry1.NoShow' 'IFERROR(LISTSHEETREF()!User.Del=1,FALSE)' }
  foreach ($k in @($c['s_user'].Keys)) { if (Has $S "User.$k") { F $S "User.$k" ([string]$c['s_user'][$k]) } }
  foreach ($k in @($c['s_cells'].Keys)) { F $S $k ([string]$c['s_cells'][$k]) }
  F $lq 'User.msvSDListItemMaster1' ('USE("' + [string]$m['name'] + '")')
  $lq.Text = [string]$c['lq_text']
  foreach ($k in @($c['lq_cells'].Keys)) { F $lq $k ([string]$c['lq_cells'][$k]).Replace('{S}', 'Sheet.' + $S.ID) }
  $LQ = 'Sheet.' + $lq.ID
  $refs = (@($dref) | ForEach-Object { 'SETF(GetRef(' + $LQ + '!User.' + [string]$_[0] + '),"Sheet."&LISTSHEETREF()!User.DID&"!' + [string]$_[1] + '")' }) -join '+'
  AddUF $S 'Go' ([string]$c['go']).Replace('{REFS}', $refs).Replace('{LQ}', $LQ)
  $sd.Saved = $true; $sd.Close()
  $mn
}

function Build-WaveDiagram($app, $sten, $m, $dref) {
  # WaveDiagram = group of [D + clk lane + rst_n lane, fully built]; EventDrop ungroups it on drop
  $c = $m['composite']
  $dd = $app.Documents.Add(''); $dp = $dd.Pages(1)
  $Dg = $dp.Drop($sten.Masters.ItemU([string]$c['frame']), [double]$c['drop_x'], [double]$c['drop_y'])
  $ix = 0
  foreach ($sp2 in @($c['lanes'])) {
    $ix++
    $ln = $dp.Drop($sten.Masters.ItemU([string]$c['lane']), [double]$c['lane_x'], [double]$c['lane_y'] - [double]$c['lane_dy'] * ($ix - 1))    # near its final place: a far jump of a lane ejects its members
    F $ln 'User.Slot' "$ix"; F $ln 'User.Pos' "$ix"; F $ln 'User.HP' '1'
    F $Dg "User.P$ix" "Sheet.$($ln.ID)!User.PubPos"; F $Dg "User.I$ix" "Sheet.$($ln.ID)!User.MyID"
    F $ln 'User.IdRef' "Sheet.$($Dg.ID)!User.I$ix"; F $ln 'User.RowRef' "Sheet.$($Dg.ID)!User.R$ix"; F $ln 'User.NxRef' "Sheet.$($Dg.ID)!User.Nx$ix"; F $ln 'User.PvRef' "Sheet.$($Dg.ID)!User.Pv$ix"; F $ln 'User.QRef' "Sheet.$($Dg.ID)!User.Q$ix"
    foreach ($e in @($dref)) { F $ln ('User.' + [string]$e[0]) ("Sheet.$($Dg.ID)!" + [string]$e[1]) }    # BEFORE the members: the lane jumps to its row while still empty
    [void]$dp.DropIntoList($sten.Masters.ItemU([string]$c['tail']), $ln, 1); [void]$dp.DropIntoList($sten.Masters.ItemU([string]$c['name']), $ln, 2); [void]$dp.DropIntoList($sten.Masters.ItemU([string]$c['phase']), $ln, 3)
    $val = [string]$sp2['value']
    for ($i = 0; $i -lt $val.Length; $i++) { $bk = $dp.DropIntoList($sten.Masters.ItemU([string]$c['block']), $ln, [int16](4 + $i)); F $bk 'Prop.Value' ('"' + $val[$i] + '"') }
    $ln.Text = [string]$sp2['name']
  }
  $w = $app.ActiveWindow; $w.SelectAll(); $g = $w.Selection.Group()
  $ic = $m['icon_draw']; $saved = @{}; $tmpSec = $null
  if ($ic) { foreach ($k in 'LinePattern', 'LineWeight', 'LineColor', 'DisplayMode') { $saved[$k] = $g.CellsU($k).FormulaU }; F $g 'DisplayMode' '1'; $tmpSec = Add-IconStrokes $g $ic }   # DisplayMode 1: the group's own geometry (the icon strokes) is drawn behind its children
  $md = $sten.Drop($g, 0, 0); $md.NameU = [string]$m['name']; $md.Name = [string]$m['label']; $md.Prompt = [string]$m['prompt']
  if ($m['hidden']) { $md.Hidden = 1 } else { $md.Hidden = 0 }
  Freeze-Icon $md
  $G = $md.Shapes.Item(1)
  if ($tmpSec) { $G.DeleteSection([int16]$tmpSec); foreach ($k in @($saved.Keys)) { F $G $k $saved[$k] } }
  # the drop's ungroup leaves D + lanes + cells selected; a right-click on a lane in that selection ran the action on all of it (new lane in
  # the wrong row, Q10 f3). DOCMD(2219) swaps that selection for the members only: lanes are never pre-selected.
  F $G 'EventDrop' ([string]$c['event_drop'])
  $dd.Saved = $true; $dd.Close()
  $md
}

function Reopen-Stencil($app, $sten, [string]$path) {
  # a master created in this session is only dropped as the full group after the stencil was saved (pads came out flat)
  [void]$sten.Save(); [void]$sten.Close(); $d = $app.Documents.OpenEx($path, 0)
  return $d
}

function LogPid($v) {   # pytest leak guard registry (VISIOWORK_PID_LOG): only pids a session's own scripts created are ever reaped. Application.ProcessID is NOT the OS pid: the owner of the app's main window is
  try {
    if (-not $env:VISIOWORK_PID_LOG) { return }
    if (-not ('VwLog.U' -as [type])) { Add-Type -Namespace VwLog -Name U -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);' }
    $p = [uint32]0; [void][VwLog.U]::GetWindowThreadProcessId([IntPtr]$v.WindowHandle32, [ref]$p)
    if ($p -gt 0) { Add-Content -Path $env:VISIOWORK_PID_LOG -Value ([string][int]$p) -Encoding ASCII }
  } catch {}
}
function Do-BuildStencil {
  if (-not $Src) { throw 'missing -Src' }
  if (-not $Path) { throw 'missing -Path (output .vssx)' }
  $spec = $script:Json.DeserializeObject([IO.File]::ReadAllText($Src, [Text.Encoding]::UTF8))
  $theme = $spec['theme']
  $before = @(Get-Process VISIO -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
  $app = New-Object -ComObject Visio.InvisibleApp
  LogPid $app
  try {
    $app.AlertResponse = 1
    $sten = $app.Documents.AddEx('', 0, 512 + 64)   # visAddStencil + visAddHidden
    $scratch = $app.Documents.Add(''); $pg = $scratch.Pages.Item(1)
    $comps = @()
    foreach ($m in @($spec['masters'])) {
      if ($m['composite']) { $comps += , $m; continue }
      if ($m['base']) {
        $mm = Build-BaseMaster $app $pg $sten $m
        $mm.Name = [string]$m['label']; $mm.Prompt = [string]$m['prompt']
        if ($m['hidden']) { $mm.Hidden = 1 }
        continue
      }
      $s = Build-Shape $pg $m $theme
      $realW = $null
      if ($m['icon_w']) { $realW = $s.CellsU('Width').FormulaU; F $s 'Width' $m['icon_w'] }
      $realCells = @{}   # cells shown differently only while the icon is rendered (e.g. a thicker line)
      if ($m['icon_cells']) { foreach ($k in @($m['icon_cells'].Keys)) { $realCells[$k] = $s.CellsU($k).FormulaU; F $s $k ([string]$m['icon_cells'][$k]) } }
      $tmpSec = $null
      if ($m['icon_draw']) {
        # hand-drawn icon on a plain master: hide the real geometry / text and draw the strokes while the icon is rendered, then restore
        foreach ($k in 'LinePattern', 'LineWeight', 'LineColor', 'HideText') { if (-not $realCells.ContainsKey($k)) { $realCells[$k] = $s.CellsU($k).FormulaU } }
        $ng = 0; while ($s.SectionExists([int16](10 + $ng), 0)) { $ng++ }
        for ($k = 1; $k -le $ng; $k++) { $realCells["Geometry$k.NoShow"] = $s.CellsU("Geometry$k.NoShow").FormulaU; F $s "Geometry$k.NoShow" 'TRUE' }
        F $s 'HideText' 'TRUE'
        $tmpSec = Add-IconStrokes $s $m['icon_draw']
      }
      $had = @($sten.Masters | ForEach-Object { $_.NameU })
      [void]$sten.Drop($s, 0, 0)
      $nm = @($sten.Masters | Where-Object { $had -notcontains $_.NameU })
      if ($nm.Count -ne 1) { throw "drop of $($m['name']) made $($nm.Count) masters" }
      $mm = $nm[0]
      $mm.NameU = [string]$m['name']; $mm.Name = [string]$m['label']; $mm.Prompt = [string]$m['prompt']
      Freeze-Icon $mm
      if ($m['hidden']) { $mm.Hidden = 1 }
      if ($realW) { $mm.IconUpdate = 0; F ($mm.Shapes.Item(1)) 'Width' $realW }   # freeze the icon, restore the size
      if ($realCells.Count -gt 0) { $mm.IconUpdate = 0; foreach ($k in @($realCells.Keys)) { F ($mm.Shapes.Item(1)) $k $realCells[$k] } }
      if ($tmpSec) { $mm.Shapes.Item(1).DeleteSection([int16]$tmpSec) }
      $s.Delete()
    }
    $scratch.Saved = $true; $scratch.Close()
    if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Force }
    $sten.SaveAs($Path)
    if ($comps.Count -gt 0) {
      $sten = Reopen-Stencil $app $sten $Path
      foreach ($m in $comps) {
        $k = [string]$m['composite']['kind']
        if ($k -eq 'wave_tail') { [void](Build-WaveTail $app $sten $m $spec['wave_dref']) }
        elseif ($k -eq 'wave_diagram') { [void](Build-WaveDiagram $app $sten $m $spec['wave_dref']) }
        else { throw "unknown composite $k" }
        $sten = Reopen-Stencil $app $sten $Path
      }
    }
    $sten.Save(); $sten.Close()
    $sten = $app.Documents.OpenEx($Path, 2)   # read-only reopen: the manifest describes what was saved
    $man = [ordered]@{ path = $Path; masters = (StencilManifest $sten) }
    if ($Png) { StencilPreview $app $sten $Png }
    WriteJson $man $Out
  } finally {
    try { foreach ($d in @($app.Documents)) { try { $d.Saved = $true } catch {} }; $app.Quit() } catch {}
    [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($app)
    # wait until our instance has really exited (a fixed sleep left it half-dead: the next run's activation then failed with COM
    # errors / opened the stencil before the file was released); only then stop what is still there
    foreach ($w in 1..30) { if (@(NewPids $before).Count -eq 0) { break }; Start-Sleep -Milliseconds 500 }
    foreach ($p in (NewPids $before)) { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue }
  }
}
