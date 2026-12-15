# Test-only helper: builds fixture documents in a Visio instance the TEST creates, and quits only that instance.
param([string]$Cmd, [string]$Path = '', [int]$ProcId = 0, [int]$ShapeId = 0, [string]$Row = '', [string]$Cell = '')
$ErrorActionPreference = 'Stop'
$STENCIL_LIST = 'C:\Program Files\Microsoft Office\root\Office16\Visio Content\1028\DBUML_M.VSSX'
Add-Type -Namespace W -Name FG -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern System.IntPtr GetForegroundWindow(); [System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool ShowWindow(System.IntPtr h, int c); [System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool SetForegroundWindow(System.IntPtr h);'
Add-Type -Namespace W -Name U -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);'
function Pids { @(Get-CimInstance Win32_Process -Filter "Name='VISIO.EXE'" -ErrorAction SilentlyContinue | Where-Object { [string]$_.CommandLine -match '/Invisible' } | ForEach-Object { [int]$_.ProcessId }) }   # automation (/Invisible) instances only: a GUI Visio the user opens mid-run is never counted
function LogPid($v) {   # pytest leak guard registry (VISIOWORK_PID_LOG): only pids a session's own scripts created are ever reaped. Application.ProcessID is NOT the OS pid: the owner of the app's main window is
  try {
    if (-not $env:VISIOWORK_PID_LOG) { return }
    if (-not ('VwLog.U' -as [type])) { Add-Type -Namespace VwLog -Name U -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);' }
    $p = [uint32]0; [void][VwLog.U]::GetWindowThreadProcessId([IntPtr]$v.WindowHandle32, [ref]$p)
    if ($p -gt 0) { Add-Content -Path $env:VISIOWORK_PID_LOG -Value ([string][int]$p) -Encoding ASCII }
  } catch {}
}
function ShowNoSteal($v, $fg) {   # VISIOWORK_SHOW=1: visible without activation
  $v.Visible = $true
  try { $h = [IntPtr]$v.WindowHandle32; if ($h -ne [IntPtr]::Zero) { [void][W.FG]::ShowWindow($h, 4) } } catch {}
  if ($fg -ne [IntPtr]::Zero -and [W.FG]::GetForegroundWindow() -ne $fg) { [void][W.FG]::SetForegroundWindow($fg) }
}
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.Runtime.InteropServices.ComTypes;
namespace W { public static class Rot {
  [DllImport("ole32.dll")] static extern int GetRunningObjectTable(int r, out IRunningObjectTable t);
  [DllImport("ole32.dll")] static extern int CreateBindCtx(int r, out IBindCtx c);
  // true when a file moniker for `path` is registered in the Running Object Table. Pure lookup: nothing is activated or opened.
  public static bool IsOpen(string path) {
    IRunningObjectTable rot; IBindCtx bc; IEnumMoniker en; IMoniker[] m = new IMoniker[1];
    if (GetRunningObjectTable(0, out rot) != 0 || CreateBindCtx(0, out bc) != 0) return false;
    rot.EnumRunning(out en); en.Reset();
    while (en.Next(1, m, IntPtr.Zero) == 0) {
      string n; try { m[0].GetDisplayName(bc, null, out n); } catch { continue; }
      if (String.Equals(n, path, StringComparison.OrdinalIgnoreCase)) return true;
    }
    return false;
  } } }
'@
function Bound($path) {   # ROT lookup first: BindToMoniker on a closed file would open it in a running (user) Visio
  if (-not [W.Rot]::IsOpen($path)) { throw "document not open in any running Visio: $path" }
  [Runtime.InteropServices.Marshal]::BindToMoniker($path)
}
switch ($Cmd) {
  'launch' {   # new visible instance + saved fixture doc with rect "A" (id 1); prints PID
    $before = Pids; $t0 = (Get-Date).AddSeconds(-1); $fg = [W.FG]::GetForegroundWindow()
    # always InvisibleApp (a new own process; Visio.Application would attach to a running user Visio); SHOW only makes it visible
    $v = $null
    foreach ($try in 1..5) { try { $v = New-Object -ComObject Visio.InvisibleApp; break } catch { if ($try -eq 5) { throw }; Start-Sleep -Milliseconds (1000 * $try) } }   # a just-quit instance may still be shutting down
    $v.AlertResponse = 1; LogPid $v
    if ($env:VISIOWORK_SHOW -eq '1') { ShowNoSteal $v $fg }
    $d = $v.Documents.Add(''); $pg = $d.Pages(1)
    $a = $pg.DrawRectangle(1, 1, 2, 2); $a.NameU = 'A'; $a.Text = 'a'
    $d.SaveAs($Path)
    if ($env:VISIOWORK_SHOW -eq '1') { ShowNoSteal $v $fg }
    # ownership: only a process that is new AND started after our launch AND is the only such one is ours; its pid + start time go
    # to a sidecar so `quit` can prove ownership before Stop-Process. Anything ambiguous -> PID 0 (never kill by guess).
    $new = @(Pids | Where-Object { $before -notcontains $_ } | Where-Object { (Get-Process -Id $_ -ErrorAction SilentlyContinue).StartTime -ge $t0 })
    if ($new.Count -eq 1) {
      $st = (Get-Process -Id $new[0]).StartTime.ToUniversalTime().Ticks
      [IO.File]::WriteAllText("$Path.pid", "$($new[0]),$st")
      "PID $($new[0])"
    } else { "PID 0" }
  }
  'draw' {     # unsaved edit on the open doc
    $d = Bound $Path; $pg = $d.Pages(1)
    $r = $pg.DrawRectangle(3, 3, 4, 4); $r.NameU = 'Unsaved1'; $r.Text = 'hello'
    "Saved $($d.Saved)"
  }
  'mklist' {   # Entity list (4 members) + two rects joined by a dynamic-glue connector and a cp-glued connector; saved
    $d = Bound $Path; $v = $d.Application; $pg = $d.Pages(1)
    $st = $v.Documents.OpenEx($STENCIL_LIST, 2 + 64)
    $L = $pg.Drop($st.Masters.ItemU('Entity'), 6, 6); $L.NameU = 'LaneL'
    $b = $pg.DrawRectangle(1, 4, 2, 5); $b.NameU = 'B'
    [void]$b.AddSection([int16]7); [void]$b.AddRow([int16]7, [int16]0, [int16]0)
    $b.CellsSRC(7, 0, 0).FormulaForceU = 'Width*0.5'; $b.CellsSRC(7, 0, 1).FormulaForceU = 'Height'
    $c = $pg.DrawRectangle(1, 7, 2, 8); $c.NameU = 'C'
    $k1 = $pg.Drop($v.ConnectorToolDataObject, 0, 0); $k1.NameU = 'K_dyn'
    $k1.CellsU('BeginX').GlueTo($b.CellsU('PinX')); $k1.CellsU('EndX').GlueTo($c.CellsU('PinX'))
    $k2 = $pg.Drop($v.ConnectorToolDataObject, 0, 0); $k2.NameU = 'K_cp'
    $k2.CellsU('BeginX').GlueTo($b.CellsSRC(7, 0, 0)); $k2.CellsU('EndX').GlueTo($c.CellsU('PinX'))
    $d.Save()
    "L $($L.ID) B $($b.ID) C $($c.ID) Kdyn $($k1.ID) Kcp $($k2.ID)"
  }
  'mkhlist' {  # horizontal left-anchored Entity list (msvSDListDirection=0, like the waveform lanes); prints "L <id>"
    $d = Bound $Path; $v = $d.Application; $pg = $d.Pages(1)
    $st = $v.Documents.OpenEx($STENCIL_LIST, 2 + 64)
    $L = $pg.Drop($st.Masters.ItemU('Entity'), 6, 6); $L.NameU = 'LaneH'
    $L.Cells('User.msvSDListDirection').FormulaForceU = '0'
    $d.Save()
    "L $($L.ID) dir $($L.ContainerProperties.ListDirection)"
  }
  'activepage' { $d = Bound $Path; "Active $($d.Application.ActiveWindow.Page.Index)" }
  'info' {     # Saved flag of the open doc
    $d = Bound $Path; "Saved $($d.Saved)"
  }
  'blankpage' { # acceptance: empty page -ShapeId (1-based) and size/name it: -Row "<width in>,<height in>,<name>"
    $d = Bound $Path; $pg = $d.Pages($ShapeId); $a = $Row -split ',', 3
    foreach ($x in @($pg.Shapes | ForEach-Object { $_ })) { $x.Delete() }
    $pg.PageSheet.CellsU('PageWidth').FormulaU = "$($a[0]) in"; $pg.PageSheet.CellsU('PageHeight').FormulaU = "$($a[1]) in"; $pg.Name = $a[2]
    "OK"
  }
  'plain' {    # acceptance state / table pages: plain shapes from a JSON file (-Row) onto page -ShapeId; items: {t: rect|oval|line|text, x1, y1, x2, y2, text, size, arrow, fill, bold}
    $d = Bound $Path; $pg = $d.Pages($ShapeId)
    $items = [IO.File]::ReadAllText($Row, [Text.Encoding]::UTF8) | ConvertFrom-Json
    $made = @()
    foreach ($i in $items) {
      if ($i.t -eq 'conn') {   # glued connector between two earlier items (a, b = 0-based item index), curved
        $c = $pg.Drop($d.Application.ConnectorToolDataObject, 0, 0)
        $c.CellsU('BeginX').GlueTo($made[[int]$i.a].CellsU('PinX')); $c.CellsU('EndX').GlueTo($made[[int]$i.b].CellsU('PinX'))
        $c.CellsU('ShapeRouteStyle').FormulaU = '16'; $c.CellsU('ConLineRouteExt').FormulaU = '2'; $c.CellsU('EndArrow').FormulaU = '13'
        $made += $c; continue
      }
      if ($i.t -eq 'line') { $s = $pg.DrawLine([double]$i.x1, [double]$i.y1, [double]$i.x2, [double]$i.y2); if ($i.arrow) { $s.CellsU('EndArrow').FormulaU = '13' } }
      elseif ($i.t -eq 'oval') { $s = $pg.DrawOval([double]$i.x1, [double]$i.y1, [double]$i.x2, [double]$i.y2) }
      else { $s = $pg.DrawRectangle([double]$i.x1, [double]$i.y1, [double]$i.x2, [double]$i.y2) }
      if ($i.t -eq 'text') { $s.CellsU('LinePattern').FormulaU = '0'; $s.CellsU('FillPattern').FormulaU = '0' }
      if ($i.fill) { $s.CellsU('FillForegnd').FormulaU = $i.fill; $s.CellsU('FillPattern').FormulaU = '1' }
      if ($i.text) {
        $s.Text = [string]$i.text; $s.CellsU('Char.Font').FormulaU = 'FONT("Microsoft JhengHei")'
        $sz = if ($i.size) { [string]$i.size } else { '10' }; $s.CellsU('Char.Size').FormulaU = "$sz pt"
        if ($i.bold) { $s.CellsU('Char.Style').FormulaU = '1' }
        if ($i.t -eq 'text') { $s.CellsU('Para.HorzAlign').FormulaU = '0' }
      }
      $made += $s
    }
    "OK $($items.Count)"
  }
  'quit' {     # close OUR document; quit the app only if it is proven ours (sidecar pid + start time); never Quit an unproven app
    $side = "$Path.pid"; $ours = $false
    if ($ProcId -gt 0 -and (Test-Path -LiteralPath $side)) {
      $parts = ([IO.File]::ReadAllText($side)).Trim() -split ','
      $p = Get-Process -Id $ProcId -ErrorAction SilentlyContinue
      $ours = [bool]($p -and $p.ProcessName -eq 'VISIO' -and [int]$parts[0] -eq $ProcId -and $p.StartTime.ToUniversalTime().Ticks -eq [int64]$parts[1])
    }
    try {
      $d = Bound $Path; $d.Saved = $true
      if ($ours) { $v = $d.Application; foreach ($x in @($v.Documents)) { try { $x.Saved = $true } catch {} }; $v.Quit() } else { $d.Close() }
    } catch {}
    Start-Sleep -Milliseconds 1500
    if ($ours) { $p = Get-Process -Id $ProcId -ErrorAction SilentlyContinue; if ($p -and $p.ProcessName -eq 'VISIO') { Stop-Process -Id $ProcId -Force -ErrorAction SilentlyContinue } }
    Remove-Item -LiteralPath $side -Force -ErrorAction SilentlyContinue
  }
  'deliver' {  # acceptance delivery: SaveAs the open doc -Path to the NEW file -Row (never overwrites: stops if it exists), then close + Quit
               # OUR instance (ownership proven by the Temp sidecar "$Path.pid", as in `quit`). Prints the delivered Saved flag.
    if (Test-Path -LiteralPath $Row) { throw "refusing to overwrite existing file: $Row" }
    $side = "$Path.pid"; $ours = $false
    if ($ProcId -gt 0 -and (Test-Path -LiteralPath $side)) {
      $parts = ([IO.File]::ReadAllText($side)).Trim() -split ','
      $p = Get-Process -Id $ProcId -ErrorAction SilentlyContinue
      $ours = [bool]($p -and $p.ProcessName -eq 'VISIO' -and [int]$parts[0] -eq $ProcId -and $p.StartTime.ToUniversalTime().Ticks -eq [int64]$parts[1])
    }
    if (-not $ours) { throw "instance $ProcId is not proven to be ours: not delivering" }
    $d = Bound $Path; $v = $d.Application
    # auto-dock: a visiowork.vssx next to the target is docked in the drawing window before the save, so the saved workspace
    # re-opens it by its RELATIVE path (same folder)
    $sten = Join-Path (Split-Path $Row) 'visiowork.vssx'
    if (Test-Path -LiteralPath $sten) { try { $d.Windows.Item(1).Activate() } catch {}; [void]$v.Documents.OpenEx($sten, 4) }
    $d.SaveAs($Row)
    "Delivered $($d.FullName) Saved $($d.Saved)"
    foreach ($x in @($v.Documents)) { try { $x.Saved = $true } catch {} }
    $v.Quit()
    Start-Sleep -Milliseconds 1500
    $p = Get-Process -Id $ProcId -ErrorAction SilentlyContinue; if ($p -and $p.ProcessName -eq 'VISIO') { Stop-Process -Id $ProcId -Force -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath $side -Force -ErrorAction SilentlyContinue
  }
  'opencheck' { # acceptance: open the saved file -Path read-only in a NEW instance of our own, print its pages and the stencils it brought along;
                # -Row <dir> (optional): export every page as <dir>\pNN.png. Quits only that instance.
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $before = Pids
    $v = $null
    foreach ($try in 1..5) { try { $v = New-Object -ComObject Visio.InvisibleApp; break } catch { if ($try -eq 5) { throw }; Start-Sleep -Milliseconds (1000 * $try) } }
    try {
      $v.AlertResponse = 1; LogPid $v
      $d = $v.Documents.OpenEx($Path, 0 + 4)
      "PAGES $($d.Pages.Count): " + ((@($d.Pages) | ForEach-Object { $_.Name }) -join '|')
      "STENCILS " + ((@($v.Documents) | Where-Object { $_.Type -eq 2 } | ForEach-Object { $_.FullName }) -join '|')
      if ($Row) {
        New-Item -ItemType Directory -Force -Path $Row | Out-Null
        for ($i = 1; $i -le $d.Pages.Count; $i++) { $d.Pages.Item($i).Export((Join-Path $Row ('p{0:D2}.png' -f $i))) }
        "EXPORTED $($d.Pages.Count)"
      }
      foreach ($x in @($v.Documents)) { try { $x.Saved = $true } catch {} }
    } finally {
      try { $v.Quit() } catch {}
      foreach ($w in 1..30) { if (@(Pids | Where-Object { $before -notcontains $_ }).Count -eq 0) { break }; Start-Sleep -Milliseconds 500 }
      foreach ($i in @(Pids | Where-Object { $before -notcontains $_ })) { Stop-Process -Id $i -Force -ErrorAction SilentlyContinue }
    }
  }
  'cps' {      # connection points of shape -ShapeId: name x y ns(User.ns_<name>) per line
    $d = Bound $Path; $s = $d.Pages(1).Shapes.ItemFromID($ShapeId)
    for ($r = 0; $r -lt $s.RowCount(7); $r++) {
      $n = $s.CellsSRC(7, $r, 0).RowNameU; $ns = 0
      if ($s.CellExists("User.ns_$n", 0) -ne 0) { $ns = [int]($s.CellsU("User.ns_$n").ResultIU -ne 0) }
      "{0} {1} {2} {3}" -f $n, $s.CellsSRC(7, $r, 0).ResultIU.ToString('R', [Globalization.CultureInfo]::InvariantCulture), $s.CellsSRC(7, $r, 1).ResultIU.ToString('R', [Globalization.CultureInfo]::InvariantCulture), $ns
    }
  }
  'subtext' {  # displayed text (field results resolved) of sub-shape -Row (1-based) of shape -ShapeId
    $d = Bound $Path; $s = $d.Pages(1).Shapes.ItemFromID($ShapeId)
    $s.Shapes.Item([int]$Row).Characters.TextAsString
  }
  'cell' {     # ResultStr of cell -Cell of shape -ShapeId (or of its sub-shape -Row, 1-based, when given)
    $d = Bound $Path; $s = $d.Pages(1).Shapes.ItemFromID($ShapeId)
    if ($Row) { $s = $s.Shapes.Item([int]$Row) }
    $s.CellsU($Cell).ResultStr(0)
  }
  'geo' {      # NoShow result (0/1) of every geometry section of shape -ShapeId, in order, plus its Height
    $d = Bound $Path; $s = $d.Pages(1).Shapes.ItemFromID($ShapeId)
    $o = @(); $i = 1; while ($s.CellExists("Geometry$i.NoShow", 0) -ne 0) { $o += [int]($s.CellsU("Geometry$i.NoShow").ResultIU -ne 0); $i++ }
    "NOSHOW " + ($o -join ' ')
    "H " + $s.Cells('Height').ResultIU.ToString('R', [Globalization.CultureInfo]::InvariantCulture)
    "ACTIONS " + $s.RowCount(240)
    "SUBSHAPES " + $s.Shapes.Count
  }
  'setcell' {  # a COM "move": set the formula of cell -Cell of shape -ShapeId to -Row (e.g. PinY = 4.5 in)
    $d = Bound $Path; $s = $d.Pages(1).Shapes.ItemFromID($ShapeId); $s.CellsU($Cell).FormulaU = $Row; "OK"
  }
  'geoxy' {    # rows of geometry section -Row (1-based) of shape -ShapeId: X Y A B results per row
    $d = Bound $Path; $s = $d.Pages(1).Shapes.ItemFromID($ShapeId); $sec = 9 + [int]$Row; $inv = [Globalization.CultureInfo]::InvariantCulture
    for ($r = 1; $r -lt $s.RowCount($sec); $r++) {
      (@(0, 1, 2, 3) | ForEach-Object { try { $s.CellsSRC($sec, $r, $_).ResultIU.ToString('R', $inv) } catch { '0' } }) -join ' '
    }
  }
  'trigger' {  # run the right-click action row -Row of shape -ShapeId (same formula Visio runs on the menu click)
    $d = Bound $Path; $s = $d.Pages(1).Shapes.ItemFromID($ShapeId)
    # DOCMD actions (list insert) act on the selection, like the right-click menu does: select the shape first
    try { $w = $d.Application.ActiveWindow; $w.DeselectAll(); $w.Select($s, 2) } catch {}
    $s.CellsU("Actions.$Row.Action").Trigger()
    "OK"
  }
  'second' {   # a second saved doc (-Row path) in the SAME instance as the doc at -Path; it becomes the active window. prints its name
    $d = Bound $Path; $v = $d.Application; $d2 = $v.Documents.Add(''); $d2.SaveAs($Row); $d2.Name
  }
  'activedoc' { $d = Bound $Path; $d.Application.ActiveWindow.Document.Name }
  'adopt' {    # prove ownership of the instance showing doc -Path (pid -ProcId: VISIO, /Invisible, started < 10 min ago) and write the quit sidecar
    $d = Bound $Path; $p = Get-Process -Id $ProcId -ErrorAction Stop
    $cl = (Get-CimInstance Win32_Process -Filter "ProcessId=$ProcId").CommandLine
    if ($p.ProcessName -ne 'VISIO' -or $cl -notmatch '/Invisible' -or $p.StartTime -lt (Get-Date).AddMinutes(-10)) { throw "pid $ProcId is not provably ours" }
    [IO.File]::WriteAllText("$Path.pid", "$ProcId,$($p.StartTime.ToUniversalTime().Ticks)"); "ADOPTED $ProcId"
  }
  'mklayers' { # second rect "B" (id 2) far right of A, plus a page 2 named "Detail"; saved
    $d = Bound $Path; $pg = $d.Pages(1)
    $b = $pg.DrawRectangle(7, 1, 8, 2); $b.NameU = 'B'; $b.Text = 'b'
    [void]($d.Pages.Add()); $d.Pages(2).Name = 'Detail'
    $d.Save()
    "B $($b.ID)"
  }
  'layervis' { # set layer -Row Visible to -Cell (0 / 1) on page 1 of the open doc (no save)
    $d = Bound $Path; $l = $d.Pages(1).Layers.Item($Row); $l.CellsC(4).FormulaForceU = $Cell
    "Visible $($l.CellsC(4).ResultIU)"
  }
  'export1' {  # export page 1 of the open doc to -Row (png), from this process
    $d = Bound $Path; $d.Pages(1).Export($Row); "Exported"
  }
  'reopen' {   # SaveAs to -Path, close the document, open it again from disk in the same (our) instance: what a saved + reopened file shows
    $d = Bound $Path; $v = $d.Application
    $d.Save(); $d.Close()
    $n = $v.Documents.Open($Path)
    "Reopened $($n.FullName) Saved $($n.Saved)"
  }
  'pids' { (Pids) -join ',' }
  'kill' {     # only pids that are VISIO, started in the last 10 min, carry /Invisible (every InvisibleApp does) and have no visible main window: never a user-launched GUI Visio
    foreach ($i in ($Path -split ',' | Where-Object { $_ })) {
      $p = Get-Process -Id ([int]$i) -ErrorAction SilentlyContinue
      $cl = (Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$i)" -ErrorAction SilentlyContinue).CommandLine
      if ($p -and $p.ProcessName -eq 'VISIO' -and $p.StartTime -gt (Get-Date).AddMinutes(-10) -and ($cl -match '/Invisible') -and $p.MainWindowHandle -eq 0) { Stop-Process -Id ([int]$i) -Force -ErrorAction SilentlyContinue }
    }
  }
}
