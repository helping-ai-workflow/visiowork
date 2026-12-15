# Spike S1 helper: a Visio.InvisibleApp that THIS spike owns (pid + creation date proven via Application.ProcessID + CIM),
# headless only. Never touches another VISIO.EXE.
param([string]$Cmd, [string]$Path = '', [string]$Out = '', [int]$Page = 1, [int]$Alert = 1, [string]$Png = '')
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.Runtime.InteropServices.ComTypes;
namespace S1 { public static class Rot {
  [DllImport("ole32.dll")] static extern int GetRunningObjectTable(int r, out IRunningObjectTable t);
  [DllImport("ole32.dll")] static extern int CreateBindCtx(int r, out IBindCtx c);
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
Add-Type -Namespace S1 -Name U -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);'
function Bound($p) { if (-not [S1.Rot]::IsOpen($p)) { throw "not open: $p" }; [Runtime.InteropServices.Marshal]::BindToMoniker($p) }
function ProcInfo([int]$id) { Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue }
function NewOwn {
  $v = $null
  foreach ($t in 1..5) { try { $v = New-Object -ComObject Visio.InvisibleApp; break } catch { if ($t -eq 5) { throw }; Start-Sleep -Milliseconds (1000 * $t) } }
  # Application.ProcessID is NOT the OS pid (seen: 36698 vs real 30880): the real pid is the owner of the app's main window
  $id = 0; try { $v.AlertResponse = $Alert; $p = [uint32]0; [void][S1.U]::GetWindowThreadProcessId([IntPtr]$v.WindowHandle32, [ref]$p); $id = [int]$p } catch {}
  $pi = if ($id) { ProcInfo $id } else { $null }
  if (-not $pi -or [string]$pi.CommandLine -notmatch '/Invisible') { try { $v.Quit() } catch {}; throw "own instance pid $id not /Invisible? (quit it)" }
  @{ app = $v; id = $id; ct = $pi.CreationDate.ToUniversalTime().Ticks }
}
function Reap($o) {
  try { foreach ($x in @($o.app.Documents)) { try { $x.Saved = $true } catch {} }; $o.app.Quit() } catch {}
  foreach ($w in 1..20) { $p = ProcInfo $o.id; if (-not $p -or $p.CreationDate.ToUniversalTime().Ticks -ne $o.ct) { return }; Start-Sleep -Milliseconds 250 }
  $p = ProcInfo $o.id; if ($p -and $p.CreationDate.ToUniversalTime().Ticks -eq $o.ct) { Stop-Process -Id $o.id -Force }
}
switch ($Cmd) {
  'launch' {   # new own instance; open -Path if it exists, else create + SaveAs; sidecar <Path>.own = pid,ctime
    $o = NewOwn
    [IO.File]::WriteAllText("$Path.own", "$($o.id),$($o.ct)")   # before the open: a hung open (modal dialog) can still be reaped by pid
    try {
      if (Test-Path -LiteralPath $Path) { $t = [Diagnostics.Stopwatch]::StartNew(); [void]$o.app.Documents.Open($Path); "OPEN_MS $($t.ElapsedMilliseconds)" }
      else { $d = $o.app.Documents.Add(''); $d.SaveAs($Path) }
    } catch { Reap $o; Remove-Item -LiteralPath "$Path.own" -Force -ErrorAction SilentlyContinue; throw }
    "PID $($o.id)"
  }
  'settle' {   # after a RecalcDocument open: re-evaluate every lane / diagram position trigger once, with the settled inputs
    $d = Bound $Path; $t = [Diagnostics.Stopwatch]::StartNew(); $n = 0; $moved = @()
    foreach ($pg in $d.Pages) { foreach ($s in $pg.Shapes) {
      if ($s.CellExists('User.Join', 0) -ne 0 -or $s.CellExists('User.IsWD', 0) -ne 0) {
        $y0 = $s.Cells('PinY').ResultIU; $x0 = $s.Cells('PinX').ResultIU
        foreach ($c in 'User.Fy', 'User.Fx') { if ($s.CellExists($c, 0) -ne 0) { $s.CellsU($c).Trigger(); $n++ } }
        if ([math]::Abs($s.Cells('PinY').ResultIU - $y0) + [math]::Abs($s.Cells('PinX').ResultIU - $x0) -gt 1e-6) { $moved += "$($pg.Index):$($s.ID)" }
      } } }
    "SETTLE triggers=$n moved=$($moved -join ',') ms=$($t.ElapsedMilliseconds)"
  }
  'probe' {    # lanes of every diagram on page 1: id, row, PinY, members; cells whose PinX is not at their slot
    $d = Bound $Path; $pg = $d.Pages(1); $o = @()
    foreach ($s in $pg.Shapes) {
      if ($s.CellExists('User.IsWD', 0) -ne 0) { $o += "D $($s.ID) NL=$($s.CellsU('User.NL').ResultIU) pin=$([math]::Round($s.Cells('PinX').ResultIU,4)),$([math]::Round($s.Cells('PinY').ResultIU,4))" }
      if ($s.CellExists('User.Join', 0) -ne 0) {
        $cp = $s.ContainerProperties
        if ($cp -eq $null) { $o += "L $($s.ID) row=$($s.CellsU('User.Row').ResultIU) pinY=$([math]::Round($s.Cells('PinY').ResultIU,4)) NOT-A-CONTAINER"; continue }
        $m = @($cp.GetMemberShapes(0)); $bad = 0
        foreach ($i in $m) { $c = $pg.Shapes.ItemFromID($i); if ($c.CellExists('User.Mat', 0) -ne 0) {
          $want = $s.CellsU('User.PX').ResultIU + 1e-5 + $s.CellsU('User.NC').ResultIU + ($c.CellsU('User.Idx').ResultIU - 1) * $c.Cells('Width').ResultIU
          if ([math]::Abs(($c.Cells('PinX').ResultIU - $c.Cells('LocPinX').ResultIU) - $want) -gt 0.001) { $bad++ } } }
        $o += "L $($s.ID) row=$($s.CellsU('User.Row').ResultIU) pinY=$([math]::Round($s.Cells('PinY').ResultIU,4)) members=$($m.Count) badcells=$bad"
      }
    }
    $o -join "`n"
  }
  'bbox' {     # every shape (nested too) of page -Page whose bounding box starts left of -Out (a number, inches)
    $d = Bound $Path; $pg = $d.Pages($Page); $lim = [double]$Out; $o = @()
    function Walk($shapes, $depth) { foreach ($s in $shapes) {
      $l = 0.0; $b = 0.0; $r = 0.0; $t = 0.0; $s.BoundingBox(1 + 4096, [ref]$l, [ref]$b, [ref]$r, [ref]$t)
      if ($l -lt $lim) { $script:o += ('{0}{1} {2} l={3:N4} b={4:N4} r={5:N4} t={6:N4}' -f ('  ' * $depth), $s.ID, $s.NameU, $l, $b, $r, $t) }
      if ($s.Type -eq 2) { Walk $s.Shapes ($depth + 1) } } }
    $script:o = @(); Walk $pg.Shapes 0; $script:o -join "`n"
  }
  'sub' {      # the top-level cells (FormulaU + result) of nested shape -Out (id) on page -Page
    $d = Bound $Path; $s = $d.Pages($Page).Shapes.ItemFromID([int]$Out); $o = @()
    foreach ($n in 'PinX','PinY','Width','Height','LocPinX','LocPinY') { $o += "$n F=$($s.CellsU($n).FormulaU) R=$($s.CellsU($n).ResultIU)" }
    $p = $s.Parent; try { $o += "parent $($p.ID) W=$($p.Cells('Width').ResultIU) LocPinX=$($p.Cells('LocPinX').ResultIU) F=$($p.CellsU('LocPinX').FormulaU)" } catch {}
    $o -join "`n"
  }
  'heal' {     # RecalcDocument glitch (seen): a nested shape's 'PinX = Width*0.5' result left at the 1-in default width. Re-evaluate
                # the xform formulas of every NESTED shape once (FormulaU re-assigned to itself); top-level shapes are left alone.
    $d = Bound $Path; $t = [Diagnostics.Stopwatch]::StartNew(); $n = 0; $fixed = 0
    function Heal($shapes) { foreach ($s in $shapes) {
      foreach ($c in 'Width', 'Height', 'LocPinX', 'LocPinY', 'PinX', 'PinY') {
        $x = $s.CellsU($c); $f = $x.FormulaU
        if ($f -and $f -notmatch '^GUARD' -and $f -ne 'Inh') { $r0 = $x.ResultIU; $x.FormulaForceU = "($f)"; $x.FormulaForceU = $f; $script:n++; if ([math]::Abs($x.ResultIU - $r0) -gt 1e-9) { $script:fixed++ } }
      }
      if ($s.Type -eq 2) { Heal $s.Shapes } } }
    $script:fixed = 0; $script:n = 0
    foreach ($pg in $d.Pages) { foreach ($s in $pg.Shapes) { if ($s.Type -eq 2) { Heal $s.Shapes } } }
    "HEAL cells=$($script:n) changed=$($script:fixed) ms=$($t.ElapsedMilliseconds)"
  }
  'save' { $d = Bound $Path; $d.Save(); "SAVED" }
  'saveas' { $d = Bound $Path; $d.SaveAs($Out); "SAVED $Out" }   # (the doc is then open under $Out)
  'kill' {     # reap the instance recorded in <Path>.own (pid + creation time must both match: never another process)
    $a = ([IO.File]::ReadAllText("$Path.own")).Trim() -split ','
    $p = ProcInfo ([int]$a[0])
    if ($p -and $p.CreationDate.ToUniversalTime().Ticks -eq [int64]$a[1]) { Stop-Process -Id ([int]$a[0]) -Force; "KILLED $($a[0])" } else { "GONE $($a[0])" }
    Remove-Item -LiteralPath "$Path.own" -Force -ErrorAction SilentlyContinue
  }
  'quit' {
    $side = "$Path.own"; $a = ([IO.File]::ReadAllText($side)).Trim() -split ','
    $o = @{ id = [int]$a[0]; ct = [int64]$a[1]; app = $null }
    try { $d = Bound $Path; $p = [uint32]0; [void][S1.U]::GetWindowThreadProcessId([IntPtr]$d.Application.WindowHandle32, [ref]$p); if ([int]$p -eq $o.id) { $o.app = $d.Application } } catch {}
    Reap $o
    Remove-Item -LiteralPath $side -Force -ErrorAction SilentlyContinue
    "QUIT $($o.id)"
  }
  'opencheck' {  # open -Path in a NEW own instance with AlertResponse=$Alert; report docs/pages/shape counts; export -Png dir; quit
    $o = NewOwn
    try {
      $t = [Diagnostics.Stopwatch]::StartNew()
      $d = $o.app.Documents.OpenEx($Path, 0)
      "OPEN_MS $($t.ElapsedMilliseconds)"
      "PAGES $($d.Pages.Count)"
      foreach ($pg in $d.Pages) { "PAGE $($pg.Index) $($pg.Name) shapes=$($pg.Shapes.Count) size=$($pg.PageSheet.CellsU('PageWidth').ResultIU)x$($pg.PageSheet.CellsU('PageHeight').ResultIU) dst=$($pg.PageSheet.CellsU('DrawingSizeType').ResultIU) drt=$($pg.PageSheet.CellsU('DrawingResizeType').ResultIU)" }
      "SAVED_FLAG $($d.Saved)"
      if ($Png) { New-Item -ItemType Directory -Force -Path $Png | Out-Null
        foreach ($pg in $d.Pages) { $pg.Export((Join-Path $Png ('p{0:D2}.png' -f $pg.Index))) }; "EXPORTED" }
    } finally { Reap $o }
  }
  'formulas' {  # every row formula of User/Prop/Actions/Connections/Geometry1 + key cells of every shape of page $Page: id \t cell \t FormulaU
    $d = Bound $Path; $o = New-Object System.Collections.Generic.List[string]
    foreach ($s in $d.Pages($Page).Shapes) {
      foreach ($sec in 242, 243, 240, 7) {
        if ($s.SectionExists($sec, 0)) { for ($r = 0; $r -lt $s.RowCount($sec); $r++) { $nm = $s.CellsSRC($sec, $r, 0).RowNameU
          for ($c = 0; $c -lt $s.RowsCellCount($sec, $r); $c++) { $x = $s.CellsSRC($sec, $r, $c); $o.Add("$($s.ID)`t$sec.$nm.$c`t$($x.FormulaU)") } } }
      }
      foreach ($n in 'PinX','PinY','Width','Height','LocPinX','LocPinY','BeginX','BeginY','EndX','EndY','LineColor','FillForegnd','LinePattern','Char.Size','Relationships') {
        if ($s.CellExists($n, 0) -ne 0) { $o.Add("$($s.ID)`t$n`t$($s.CellsU($n).FormulaU)") } }
    }
    [IO.File]::WriteAllText($Out, ($o -join "`n"), (New-Object System.Text.UTF8Encoding($false)))
    "N $($o.Count)"
  }
  default { throw "unknown $Cmd" }
}
