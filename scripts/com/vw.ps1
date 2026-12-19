# visiowork COM layer: the only code that talks to Visio.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File vw.ps1 -Cmd attach|read|apply|export|finalize|build-stencil -Path <win path>
#        [-Out <json>] [-Ops <json>] [-Page n] [-Png <path>] [-Src <stencil json>]
# Never saves the user's documents (the one exception: `attach` creating a brand-new document at a path that does not exist yet;
# read/export/apply on a missing path is an error).
# finalize opens a package the vsdx backend generated in an own headless instance and saves it as -Out (refused when either is open).
# build-stencil (scripts/com/stencil.ps1) saves only the plugin's own .vssx, in a Visio instance it creates and quits.
# Never closes the user's document or Visio window.
param(
  [Parameter(Mandatory=$true)][string]$Cmd,
  [string]$Path = '',
  [string]$Out = '',
  [string]$Ops = '',
  [int]$Page = 1,
  [int]$OnlyPage = 0,
  [string]$Png = '',
  [string]$Src = ''
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Web.Extensions
$script:Json = New-Object System.Web.Script.Serialization.JavaScriptSerializer
$script:Json.MaxJsonLength = [int]::MaxValue
$script:Json.RecursionLimit = 200
$script:Inv = [Globalization.CultureInfo]::InvariantCulture
$script:App = $null
$script:Cmd = $Cmd
$script:Doc = $null
$script:Own = $null   # the Visio instance WE started (tracked right after creation, so an error before the doc is open still reaps it)
$script:Transient = $false   # read/export/attach: close + quit $script:Own when the command ends; apply leaves it open on success

# ---- helpers (formula writes always FormulaForceU; AddNamedRow needs [int16] + existing section) ----
function F($s, $n, $f) { try { $s.Cells($n).FormulaForceU = $f } catch { throw "set cell failed: $n = $f ($_)" } }
function Q([string]$v) { '"' + $v.Replace('"', '""') + '"' }
function IsNum([string]$v) { $d = 0.0; [double]::TryParse($v, [Globalization.NumberStyles]::Float, $script:Inv, [ref]$d) }
function R6($x) { [math]::Round([double]$x, 6) }
function AddRowU($s, $sec, $name) {
  if (-not $s.SectionExists([int16]$sec, 0)) { [void]$s.AddSection([int16]$sec) }
  [void]$s.AddNamedRow([int16]$sec, $name, [int16]0)
}
function Left($s) { [double]($s.Cells('PinX').ResultIU - $s.Cells('LocPinX').ResultIU) }
function Top($s) { [double]($s.Cells('PinY').ResultIU - $s.Cells('LocPinY').ResultIU + $s.Cells('Height').ResultIU) }
function JStr([string]$x) {
  $sb = New-Object System.Text.StringBuilder
  [void]$sb.Append('"')
  foreach ($ch in $x.ToCharArray()) {
    $c = [int]$ch
    if ($ch -eq '"') { [void]$sb.Append('\"') } elseif ($ch -eq '\') { [void]$sb.Append('\\') }
    elseif ($c -lt 32) { [void]$sb.Append(('\u{0:x4}' -f $c)) } else { [void]$sb.Append($ch) }
  }
  [void]$sb.Append('"'); $sb.ToString()
}
function ToJson($o) {
  # hand-rolled: JavaScriptSerializer chokes on PowerShell-wrapped values
  if ([object]::ReferenceEquals($o, $null)) { return 'null' }
  $o = $o.psobject.BaseObject
  if ($o -is [string]) { return (JStr $o) }
  if ($o -is [bool]) { if ($o) { return 'true' } else { return 'false' } }
  if ($o -is [double] -or $o -is [single] -or $o -is [decimal]) { return ([double]$o).ToString('R', $script:Inv) }
  if ($o -is [int] -or $o -is [int16] -or $o -is [int64] -or $o -is [byte]) { return ([int64]$o).ToString($script:Inv) }
  if ($o -is [System.Collections.IDictionary]) {
    $parts = @(foreach ($k in @($o.Keys)) { (JStr ([string]$k)) + ':' + (ToJson $o[$k]) })
    return '{' + ($parts -join ',') + '}'
  }
  if ($o -is [System.Collections.IEnumerable]) {
    $parts = @(foreach ($e in $o) { ToJson $e })
    return '[' + ($parts -join ',') + ']'
  }
  throw ('cannot serialize ' + $o.GetType().FullName)
}
function WriteJson($obj, $file) {
  if (-not $file) { throw 'missing -Out' }
  [IO.File]::WriteAllText($file, (ToJson $obj), (New-Object System.Text.UTF8Encoding($true)))
}
function RowNameOf($s, $sec, $row) {
  $n = $s.CellsSRC($sec, $row, 0).RowNameU
  if ([string]::IsNullOrEmpty($n)) { 'Row_' + ($row + 1) } else { $n }
}

# ---- attach ----
function Same($a, $b) { [string]::Equals($a, $b, [StringComparison]::OrdinalIgnoreCase) }
Add-Type -Namespace W -Name FG -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern System.IntPtr GetForegroundWindow(); [System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool ShowWindow(System.IntPtr h, int c); [System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool SetForegroundWindow(System.IntPtr h);'
function ShowNoSteal($v, $fg) {   # VISIOWORK_SHOW=1: show the instance without taking focus (SW_SHOWNOACTIVATE; re-foreground the previous window if it still moved)
  $v.Visible = $true
  try { $h = [IntPtr]$v.WindowHandle32; if ($h -ne [IntPtr]::Zero) { [void][W.FG]::ShowWindow($h, 4) } } catch {}
  if ($fg -ne [IntPtr]::Zero -and [W.FG]::GetForegroundWindow() -ne $fg) { [void][W.FG]::SetForegroundWindow($fg) }
}
function LogPid($v) {   # pytest leak guard registry (VISIOWORK_PID_LOG): only pids a session's own scripts created are ever reaped. Application.ProcessID is NOT the OS pid: the owner of the app's main window is
  try {
    if (-not $env:VISIOWORK_PID_LOG) { return }
    if (-not ('VwLog.U' -as [type])) { Add-Type -Namespace VwLog -Name U -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);' }
    $p = [uint32]0; [void][VwLog.U]::GetWindowThreadProcessId([IntPtr]$v.WindowHandle32, [ref]$p)
    if ($p -gt 0) { Add-Content -Path $env:VISIOWORK_PID_LOG -Value ([string][int]$p) -Encoding ASCII }
  } catch {}
}
function NewInstance($show, $fg) {
  # an instance WE create is headless by default (Visio.InvisibleApp, never on screen); VISIOWORK_SHOW=1 opts into a visible, non-activating window
  # never CoCreate Visio.Application: it connects to a RUNNING (user's) Visio. InvisibleApp is always a new, own process.
  # Activation can fail transiently while a Visio we quit a moment ago is still shutting down (seen right after a stencil rebuild,
  # which quits its own instance): a failed New-Object creates nothing, so retry a few times before giving up.
  $a = $null
  foreach ($try in 1..5) {
    try { $a = New-Object -ComObject Visio.InvisibleApp; break } catch { if ($try -eq 5) { throw }; Start-Sleep -Milliseconds (1000 * $try) }
  }
  LogPid $a
  $script:Own = $a            # owned from the very first moment: any later failure (ShowNoSteal included) still reaps it
  $a.AlertResponse = 1        # never block on a modal dialog in our own instance (IDOK)
  if ($show) { ShowNoSteal $a $fg }
  $a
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
function BindIfOpen([string]$path) {   # attach to a doc only when it is already open somewhere (ROT lookup); BindToMoniker on a closed file would open it in the user's Visio
  if (-not [W.Rot]::IsOpen($path)) { return $null }
  try { $d = [Runtime.InteropServices.Marshal]::BindToMoniker($path); [void]$d.FullName; $d } catch { $null }
}
function Attach([string]$path, [bool]$create = $false) {
  # only an explicit `attach` (-Cmd attach) may create a missing document; read/export/apply on a missing path is an error
  $path = [IO.Path]::GetFullPath($path)      # the ROT holds full paths: compare normalised
  $doc = $null; $app = $null
  $forceNew = [bool]$env:VISIOWORK_FORCE_NEW_INSTANCE   # tests: never reuse (or touch) a running user instance
  $show = ($env:VISIOWORK_SHOW -eq '1')
  $fg = [W.FG]::GetForegroundWindow()
  # a document already open in a running instance (user's or ours) is attached as-is: its app's visibility / window is never changed
  if (Test-Path -LiteralPath $path) {
    $doc = BindIfOpen $path
    if ($doc -eq $null -and -not $forceNew) {
      try {
        $app = [Runtime.InteropServices.Marshal]::GetActiveObject('Visio.Application')
        foreach ($d in @($app.Documents)) { if (Same $d.FullName $path) { $doc = $d; break } }
      } catch { $app = $null }
    }
    if ($doc -eq $null) { $app = $null }   # not open anywhere we can see: always our own new headless instance, never the user's
    if ($doc -eq $null) {
      # a Visio lock file next to the document means someone has it open (the ROT may have missed it): never open a second copy
      $lock = Join-Path (Split-Path $path) ('~$$' + [IO.Path]::GetFileNameWithoutExtension($path) + '.~vsdx')
      if (Test-Path -LiteralPath $lock) { throw "document appears open elsewhere (lock file $lock); open it in Visio or close it" }
      # closed file, own NEW instance. read/export: headless and transient (closed + quit at the end, nothing left running).
      # apply: visible without activation and left open + unsaved for the user (unsaved edits must never hide headless).
      $showIt = $show -or ($script:Cmd -eq 'apply')
      $app = NewInstance $showIt $fg
      $script:Transient = ($script:Cmd -in 'read', 'export', 'attach', 'pages')
      $doc = $app.Documents.Open($path)
    }
  } else {
    if (-not $create) { throw "document not found: $path (only `attach` creates a missing document)" }
    # a new document always goes into our own new instance (never into a running user Visio)
    $app = NewInstance ($show -or ($script:Cmd -eq 'apply')) $fg
    $script:Transient = ($script:Cmd -in 'read', 'export', 'attach', 'pages')
    $doc = $app.Documents.Add('')
    $doc.SaveAs($path)   # the only save vw.ps1 ever performs
  }
  $script:App = $doc.Application; $script:Doc = $doc
}

# ---- list ordering / relayout ----
function IsList($s) {
  try { if ($s.CellExists('User.msvStructureType', 0) -eq 0) { return $false }; return ($s.ContainerProperties.ContainerType -eq 1) } catch { return $false }
}
function OrderedBlocks($pg, $L) {
  # non-1-D members in visual list order (GetMemberShapes order is not positional)
  $cp = $L.ContainerProperties
  $dir = [int]$cp.ListDirection
  $items = @(); $i = 0
  foreach ($id in $cp.GetMemberShapes(0)) {
    $x = $pg.Shapes.ItemFromID($id)
    if (-not $x.OneD) {
      $key = switch ($dir) { 0 { Left $x } 1 { -(Left $x) - $x.Cells('Width').ResultIU } 2 { -(Top $x) } default { Top $x - $x.Cells('Height').ResultIU } }
      $items += [pscustomobject]@{ k = [math]::Round($key, 4); w = [math]::Round($x.Cells('Width').ResultIU, 4); i = $i; s = $x }
    }
    $i++
  }
  @($items | Sort-Object k, w, i | ForEach-Object { $_.s })
}
function IndexOfShape($order, $shape) {
  for ($k = 0; $k -lt $order.Count; $k++) { if ($order[$k].ID -eq $shape.ID) { return $k } }
  -1
}
function SeatAt($pg, $L, $shape, [int]$idx, [int]$n) {
  # put $shape at 0-based visual index $idx among $n+1 blocks. ReorderListMember/InsertListMember positions count
  # from the END (1-based) per the spike, so try that first; verify by position and search if the guess missed.
  $cp = $L.ContainerProperties
  foreach ($p in @(($n - $idx + 1), ($idx + 1)) + (1..($n + 1))) {
    $cp.ReorderListMember($shape, [int16]$p)
    if ((IndexOfShape @(OrderedBlocks $pg $L) $shape) -eq $idx) { return }
  }
  throw "could not seat shape $($shape.ID) at list index $idx"
}
function Relayout($pg, $L) {
  # COM delete leaves a gap: nudge the first member out and back, then verify the order is unchanged
  $blocks = @(OrderedBlocks $pg $L)
  if ($blocks.Count -lt 2) { return }
  $want = @($blocks | ForEach-Object { $_.ID })
  $cp = $L.ContainerProperties
  $f = $blocks[0]
  $cp.ReorderListMember($f, [int16]$blocks.Count)
  SeatAt $pg $L $f 0 ($blocks.Count - 1)
  $got = @(OrderedBlocks $pg $L | ForEach-Object { $_.ID })
  if (($got -join ',') -ne ($want -join ',')) { throw "relayout changed list order: want $($want -join ',') got $($got -join ',')" }
}
function ListInsert($pg, $L, [int]$index, $shape) {
  $cp = $L.ContainerProperties
  $others = @(OrderedBlocks $pg $L | Where-Object { $_.ID -ne $shape.ID })
  $n = $others.Count
  $idx = [math]::Min($index, $n)
  # first attach it to the list (position is verified/corrected by SeatAt)
  $cp.InsertListMember($shape, [int16]($n - $idx + 1))
  if ((IndexOfShape @(OrderedBlocks $pg $L) $shape) -ne $idx) { SeatAt $pg $L $shape $idx $n }
}

function ListSetData($pg, $L, $data) {
  # a live width edit of a list ejects its members under COM: remember the visual order, apply, re-seat the ejected ones
  $order = @(OrderedBlocks $pg $L | ForEach-Object { $_.ID })
  ApplyData $L $data
  $now = @($L.ContainerProperties.GetMemberShapes(0))
  for ($k = 0; $k -lt $order.Count; $k++) {
    if ($now -notcontains $order[$k]) { ListInsert $pg $L $k ($pg.Shapes.ItemFromID($order[$k])) }
  }
  $got = @(OrderedBlocks $pg $L | ForEach-Object { $_.ID })
  if (($got -join ',') -ne ($order -join ',')) { throw "list_set_data changed list order: want $($order -join ',') got $($got -join ',')" }
}

# ---- read ----
function ReadShapeData($s) {
  $d = [ordered]@{}
  if ($s.SectionExists(243, 0)) {
    for ($r = 0; $r -lt $s.RowCount(243); $r++) {
      $c = $s.CellsSRC(243, $r, 0)   # Value column
      $name = RowNameOf $s 243 $r
      $type = 0; try { $type = [int]$s.CellsSRC(243, $r, 5).ResultIU } catch {}
      if ($type -eq 2) { $d[$name] = [string]([double]$c.ResultIU).ToString('R', $script:Inv) }
      else { $d[$name] = [string]$c.ResultStr(0) }
    }
  }
  $d
}
function ReadUser($s) {
  $d = [ordered]@{}
  if ($s.SectionExists(242, 0)) {
    for ($r = 0; $r -lt $s.RowCount(242); $r++) {
      $d[(RowNameOf $s 242 $r)] = [string]$s.CellsSRC(242, $r, 0).ResultStr(0)
    }
  }
  $d
}
# "Invisible on the page" = nothing drawn: every geometry section is NoShow, or has neither a visible fill nor a visible line
# (NoFill/FillPattern=0 and NoLine/LinePattern=0), AND there is no visible text (text empty or HideText). Groups are never hidden.
function IsHidden($s) {
  try {
    if ($s.Type -eq 2) { return $false }
    $txt = ([string]$s.Characters.Text).Length -gt 0
    if ($txt -and $s.CellExists('HideText', 0) -ne 0 -and [int]$s.Cells('HideText').ResultIU -ne 0) { $txt = $false }
    if ($txt) { return $false }
    $fillOn = [int]$s.Cells('FillPattern').ResultIU -ne 0
    $lineOn = [int]$s.Cells('LinePattern').ResultIU -ne 0
    $n = [int]$s.GeometryCount
    for ($g = 1; $g -le $n; $g++) {
      if ($s.CellExists("Geometry$g.NoShow", 0) -eq 0) { continue }
      if ([int]$s.Cells("Geometry$g.NoShow").ResultIU -ne 0) { continue }
      $f = $fillOn -and ([int]$s.Cells("Geometry$g.NoFill").ResultIU -eq 0)
      $l = $lineOn -and ([int]$s.Cells("Geometry$g.NoLine").ResultIU -eq 0)
      if ($f -or $l) { return $false }
    }
  } catch { return $false }
  $true
}
function ReadStyle($s) {   # the cells the reference look is made of, as Visio prints them (e.g. "RGB(200, 30, 30)", "1.0000 pt")
  $d = [ordered]@{}
  foreach ($c in 'LineColor', 'LineWeight', 'LinePattern', 'FillForegnd', 'FillPattern') { try { $d[$c] = [string]$s.CellsU($c).ResultStr(0) } catch {} }
  $d
}
function ReadLine($s) {   # connector line look: weight in points, pattern, "#rrggbb", EndArrow
  $d = [ordered]@{}
  try { $d['weight_pt'] = [math]::Round([double]$s.CellsU('LineWeight').ResultIU * 72, 4) } catch {}
  try { $d['pattern'] = [int]$s.CellsU('LinePattern').ResultIU } catch {}
  try {
    $c = [string]$s.CellsU('LineColor').ResultStr(0)
    if ($c -match '^RGB\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)$') { $d['color'] = ('#{0:x2}{1:x2}{2:x2}' -f [int]$matches[1], [int]$matches[2], [int]$matches[3]) }
    else { $i = [int]$s.CellsU('LineColor').ResultIU; $k = $script:Doc.Colors.Item($i); $d['color'] = ('#{0:x2}{1:x2}{2:x2}' -f [int]$k.Red, [int]$k.Green, [int]$k.Blue) }
  } catch {}
  try { $d['end_arrow'] = [int]$s.CellsU('EndArrow').ResultIU } catch {}
  $d
}
function ReadLayers($pg) {   # layer name -> {visible, printable} (Layer cells: Layers.Visible = CellsC 4, Layers.Print = CellsC 5)
  $d = [ordered]@{}
  for ($i = 1; $i -le [int]$pg.Layers.Count; $i++) {
    $l = $pg.Layers.Item($i)
    $d[[string]$l.Name] = [ordered]@{ visible = ([int]$l.CellsC(4).ResultIU -ne 0); printable = ([int]$l.CellsC(5).ResultIU -ne 0) }
  }
  $d
}
# local frame of a 1-D shape: page = Pin + Rot(Angle) * (local - LocPin)  (a glued line is rotated along begin -> end)
function Frame($s) {
  $a = $s.Cells('Angle').ResultIU
  @{ px = $s.Cells('PinX').ResultIU; py = $s.Cells('PinY').ResultIU; lx = $s.Cells('LocPinX').ResultIU; ly = $s.Cells('LocPinY').ResultIU; c = [math]::Cos($a); s = [math]::Sin($a) }
}
function ToPage($f, $x, $y) { $dx = $x - $f.lx; $dy = $y - $f.ly; @(($f.px + $f.c * $dx - $f.s * $dy), ($f.py + $f.s * $dx + $f.c * $dy)) }
function ReadVerts($s) {   # route of a connector as page points: Geometry1 rows 1.. (MoveTo / LineTo)
  $f = Frame $s
  $v = New-Object System.Collections.ArrayList
  try { for ($r = 1; $r -lt $s.RowCount(10); $r++) { $t = $s.RowType(10, $r); if ($t -ne 138 -and $t -ne 139) { continue }
    $p = ToPage $f $s.CellsSRC(10, $r, 0).ResultIU $s.CellsSRC(10, $r, 1).ResultIU
    [void]$v.Add(@((R6 $p[0]), (R6 $p[1]))) } } catch {}
  , @($v)
}
function ReadPage($pg) {
  $shapes = New-Object System.Collections.ArrayList
  $containers = New-Object System.Collections.ArrayList
  $layers = ReadLayers $pg
  # layers / hyperlinks / connector line look are only read where something uses them (block pages carry the data / control / review layers):
  # a page with no layer other than Visio's own Connector layer skips these per-shape COM calls
  $rich = (@($layers.Keys | Where-Object { $_ -ne 'Connector' }).Count -gt 0)
  foreach ($s in $pg.Shapes) {
    $m = $null; try { if ($s.Master -ne $null) { $m = [string]$s.Master.NameU } } catch {}
    [void]$shapes.Add([ordered]@{
      id = [int]$s.ID; name = [string]$s.NameU; master = $m; text = [string]$s.Characters.Text   # fields expanded (Shape.Text shows U+FFFC)
      data = (ReadShapeData $s); user = (ReadUser $s); style = (ReadStyle $s)
      hidden = (IsHidden $s)
      pin = @((R6 ($s.Cells('PinX').ResultIU)), (R6 ($s.Cells('PinY').ResultIU)))
      size = @((R6 ($s.Cells('Width').ResultIU)), (R6 ($s.Cells('Height').ResultIU)))
      loc = @((R6 ($s.Cells('LocPinX').ResultIU)), (R6 ($s.Cells('LocPinY').ResultIU)))
      one_d = [bool]$s.OneD; page = [int]$pg.Index })
    $o = $shapes[$shapes.Count - 1]
    if ($s.OneD) { $o['verts'] = (ReadVerts $s); $o['dynamic'] = [bool]($s.CellExists('ConFixedCode', 0) -ne 0); if ($rich) { $o['line'] = (ReadLine $s) } }
    if ($rich -and [int]$s.LayerCount -gt 0) { $o['layers'] = @(for ($i = 1; $i -le [int]$s.LayerCount; $i++) { [string]$s.Layer($i).Name }) }
    if ($rich -and [int]$s.Hyperlinks.Count -gt 0) { foreach ($h in @($s.Hyperlinks)) { $o['link'] = [string]$h.SubAddress; break } }
    $isC = $false
    try { if ($s.CellExists('User.msvStructureType', 0) -ne 0) { $ct = $s.ContainerProperties.ContainerType; $isC = $true } } catch { $isC = $false }
    if ($isC) {
      $cp = $s.ContainerProperties
      if ($ct -eq 1) {
        $ord = @(OrderedBlocks $pg $s | ForEach-Object { [int]$_.ID })
        $oned = @($cp.GetMemberShapes(0) | Where-Object { $pg.Shapes.ItemFromID($_).OneD } | ForEach-Object { [int]$_ } | Sort-Object)
        [void]$containers.Add([ordered]@{ id = [int]$s.ID; kind = 'list'; members = @($ord + $oned); direction = [int]$cp.ListDirection })
      } else {
        [void]$containers.Add([ordered]@{ id = [int]$s.ID; kind = 'plain'; members = @($cp.GetMemberShapes(0) | ForEach-Object { [int]$_ } | Sort-Object); direction = $null })
      }
    }
  }
  $connects = New-Object System.Collections.ArrayList
  foreach ($c in $pg.Connects) {
    $part = [int]$c.FromPart
    $end = if ($part -eq 9) { 'begin' } elseif ($part -eq 12) { 'end' } else { $null }
    if ($end -eq $null) { continue }
    $cpName = $null; $ns = $false
    if ($c.ToCell.Section -eq 7) {
      $cpName = RowNameOf $c.ToSheet 7 $c.ToCell.Row
      # visiowork masters flag an unused (parked) connection point in User.ns_<cp>
      if ($c.ToSheet.CellExists("User.ns_$cpName", 0) -ne 0) { $ns = [bool]($c.ToSheet.CellsU("User.ns_$cpName").ResultIU -ne 0) }
    }
    $ex = if ($end -eq 'begin') { 'BeginX' } else { 'EndX' }; $ey = if ($end -eq 'begin') { 'BeginY' } else { 'EndY' }   # page position of the glued end
    [void]$connects.Add([ordered]@{ connector_id = [int]$c.FromSheet.ID; end = $end; to_id = [int]$c.ToSheet.ID; to_cp = $cpName; to_cp_noshow = $ns
      x = (R6 ($c.FromSheet.Cells($ex).ResultIU)); y = (R6 ($c.FromSheet.Cells($ey).ResultIU)) })
  }
  [ordered]@{ index = [int]$pg.Index; name = [string]$pg.Name
    width = (R6 ($pg.PageSheet.Cells('PageWidth').ResultIU)); height = (R6 ($pg.PageSheet.Cells('PageHeight').ResultIU))
    shapes = $shapes; connects = $connects; containers = $containers; layers = $layers }
}
function Do-Read {
  $pages = New-Object System.Collections.ArrayList
  foreach ($pg in $script:Doc.Pages) { if ($OnlyPage -gt 0 -and [int]$pg.Index -ne $OnlyPage) { continue }; [void]$pages.Add((ReadPage $pg)) }
  WriteJson ([ordered]@{ path = [string]$script:Doc.FullName; pages = $pages }) $Out
}

# ---- apply ----
$script:Refs = @{}   # ref -> @{id; page}
function ResolveShape($v, $defaultPage) {
  if ($v -is [string]) {
    if (-not $script:Refs.ContainsKey($v)) { throw "undefined ref $v" }
    $r = $script:Refs[$v]; return $script:Doc.Pages.Item($r.page).Shapes.ItemFromID($r.id)
  }
  $script:Doc.Pages.Item($defaultPage).Shapes.ItemFromID([int]$v)
}
function FindMaster([string]$name) {
  $stencilName = $null; $mn = $name
  if ($name.Contains('!')) { $stencilName, $mn = $name.Split([char[]]'!', 2) }
  if (-not $stencilName) {
    try { return $script:Doc.Masters.ItemU($mn) } catch {}
  }
  foreach ($d in @($script:App.Documents)) {
    if ($d.Type -ne 2) { continue }
    $named = $stencilName -and ((Same $d.Name $stencilName) -or (Same $d.FullName $stencilName))
    if ($stencilName -and -not $named) { continue }
    $tries = if ($named) { 12 } else { 1 }   # a stencil that was just opened can lag (masters not enumerable yet): ~10 s of patience
    foreach ($try in 1..$tries) { try { return $d.Masters.ItemU($mn) } catch { if ($try -lt $tries) { Start-Sleep -Milliseconds 800 } } }
  }
  if ($stencilName) {
    $cand = @($stencilName, (Join-Path (Split-Path $script:Doc.FullName) $stencilName)) | Where-Object { Test-Path -LiteralPath $_ }
    if ($cand) {
      $st = $script:App.Documents.OpenEx(@($cand)[0], 2 + 64)
      foreach ($try in 1..12) { try { return $st.Masters.ItemU($mn) } catch { Start-Sleep -Milliseconds 800 } }   # a freshly opened stencil can lag (seen headless)
    }
  }
  $dl = '?'
  try { $dl = (@($script:App.Documents) | ForEach-Object { $c = -1; try { $c = [int]$_.Masters.Count } catch {}; "$($_.Name)[type=$($_.Type) masters=$c]" }) -join '; ' } catch { $dl = "enumeration failed: $($_.Exception.Message)" }
  throw "master not found: $name (open documents: $dl)"
}
function SetDataCell($s, [string]$key, [string]$val) {
  $row = if ($key.StartsWith('Prop.')) { $key.Substring(5) } else { $key }
  $exists = $false
  if ($s.SectionExists(243, 0)) { try { $exists = ($s.CellExists("Prop.$row", 0) -ne 0) } catch { $exists = $false } }
  if (-not $exists) { AddRowU $s 243 $row; F $s "Prop.$row.Type" '0' }
  $type = [int]$s.Cells("Prop.$row.Type").ResultIU
  if (($type -eq 2 -or $type -eq 6) -and (IsNum $val)) { F $s "Prop.$row" $val } else { F $s "Prop.$row" (Q $val) }
}
function SetUserCell($s, [string]$key, [string]$val) {
  $row = if ($key.StartsWith('User.')) { $key.Substring(5) } else { $key }
  $exists = $false
  if ($s.SectionExists(242, 0)) { try { $exists = ($s.CellExists("User.$row", 0) -ne 0) } catch { $exists = $false } }
  if (-not $exists) { AddRowU $s 242 $row }
  if (IsNum $val) { F $s "User.$row" $val } else { F $s "User.$row" (Q $val) }
}
function ApplyCells($s, $cells) { if ($cells) { foreach ($k in @($cells.Keys)) { F $s ([string]$k) ([string]$cells[$k]) } } }   # ShapeSheet cell -> formula (line colour / weight, font size ...)
function ApplyData($s, $data) { if ($data) { foreach ($k in @($data.Keys)) { SetDataCell $s $k ([string]$data[$k]) } } }
function FindCpCell($s, $cp) {
  # connection-point row by row name ("Row_<n>" for unnamed rows), "Connections.<name>" also accepted; null cp = whole shape (dynamic glue)
  if ($cp -eq $null -or $cp -eq '') { return $s.CellsU('PinX') }
  $want = ([string]$cp) -replace '^Connections\.', ''
  if ($s.SectionExists(7, 0)) {
    for ($r = 0; $r -lt $s.RowCount(7); $r++) { if (Same (RowNameOf $s 7 $r) $want) { return $s.CellsSRC(7, $r, 0) } }
  }
  throw "connection point not found: $cp on shape $($s.ID)"
}
function ApplyLine($c, $op) {   # connect's optional look: points / 1 solid 2 dashed / "#rrggbb" / EndArrow
  if ($op.ContainsKey('line_weight_pt')) { F $c 'LineWeight' ("{0} pt" -f ([double]$op['line_weight_pt']).ToString('R', $script:Inv)) }
  if ($op.ContainsKey('line_pattern')) { F $c 'LinePattern' ([string][int]$op['line_pattern']) }
  if ($op.ContainsKey('line_color')) {
    $h = ([string]$op['line_color']).TrimStart('#')
    F $c 'LineColor' ("RGB({0},{1},{2})" -f [Convert]::ToInt32($h.Substring(0, 2), 16), [Convert]::ToInt32($h.Substring(2, 2), 16), [Convert]::ToInt32($h.Substring(4, 2), 16))
  }
  if ($op.ContainsKey('end_arrow')) { F $c 'EndArrow' ([string][int]$op['end_arrow']) }
}
function FindLayer($pg, [string]$name) {
  for ($i = 1; $i -le [int]$pg.Layers.Count; $i++) { $l = $pg.Layers.Item($i); if ((Same ([string]$l.Name) $name)) { return $l } }
  $null
}
function GlueEnd($conn, [string]$end, $shape, $cp) {
  $cell = if ($end -eq 'begin') { $conn.CellsU('BeginX') } else { $conn.CellsU('EndX') }
  $cell.GlueTo((FindCpCell $shape $cp))
}
# Dropping a list/container master builds its default members through the ACTIVE page: after Pages.Add the last page is active, so
# a drop onto an earlier page came out empty. Make the page we are about to draw on the window's page (best effort: no window, no-op).
function Find-DocWindow {   # the drawing window showing OUR document (never assume ActiveWindow is it: the user may have focused another doc)
  foreach ($x in @($script:App.Windows)) { try { if ($x.Type -eq 1 -and (Same $x.Document.FullName $script:Doc.FullName)) { return $x } } catch {} }
  $null
}
function Activate-Page($pg) {
  if ([int]$script:App.Windows.Count -eq 0) { return }     # no window at all (headless without windows): nothing to activate
  $w = Find-DocWindow
  if ($w -eq $null) { throw "no drawing window shows $($script:Doc.FullName): cannot make page $($pg.Index) the active page" }
  # Visio answers a transient "invalid argument" to the Page setter when it is busy (transient, cause unknown): retry, then verify.
  $retried = 0
  for ($try = 0; $try -lt 5 -and [int]$w.Page.Index -ne [int]$pg.Index; $try++) {
    try { $w.Page = $pg } catch { $retried++; [Console]::Error.WriteLine("vw.ps1: warning: Page setter failed (try $($try + 1)/5): $($_.Exception.Message)"); Start-Sleep -Milliseconds 500 }
  }
  if ([int]$w.Page.Index -ne [int]$pg.Index) { throw "could not make page $($pg.Index) the active page (active: $($w.Page.Index)) after $retried failed attempts" }
  if ($retried -gt 0) { [Console]::Error.WriteLine("vw.ps1: warning: activating page $($pg.Index) needed $retried retries") }
  try { $w.Activate() } catch {}
}
function SelectOnly($s, $pg = $null) {   # select exactly this shape in our document's window (what a click does); shape actions / EventDblClick fire on the selection
  $w = Find-DocWindow
  if ($w -eq $null) { throw "no drawing window shows $($script:Doc.FullName): cannot select shape $($s.ID)" }
  # the caller's page is authoritative: ContainingPage was seen empty once under load (acceptance W4/W6/W7/P1, Page setter got $null)
  if ($pg -eq $null) { $pg = $s.ContainingPage }
  Activate-Page $pg
  $w.DeselectAll(); $w.Select($s, 2)
}
# ---- wave (list-based wave structure): D = the shape with User.IsWD, a lane = the shape with User.Join, a cell = a lane member with User.Mat.
# Ungrouped instances have no Master: everything is found by these cells. A lane is ONE list [tail, pad, phase, cells...].
function HasU($s, [string]$c) { try { return ($s.CellExists($c, 0) -ne 0) } catch { return $false } }
function IsLaneS($s) { HasU $s 'User.Join' }
function UStr($s, [string]$c) { if (-not (HasU $s $c)) { return '' }; [string]$s.Cells($c).ResultStr(0) }
function UNum($s, [string]$c) { if (-not (HasU $s $c)) { return 0.0 }; [double]$s.Cells($c).ResultIU }
function LaneCells($pg, $L) {   # the cells of a lane, left to right (User.Ord = list order; the tail / pad / phase spacer have no User.Mat)
  $o = @()
  foreach ($i in $L.ContainerProperties.GetMemberShapes(0)) { $x = $pg.Shapes.ItemFromID($i); if (-not $x.OneD -and (HasU $x 'User.Mat')) { $o += $x } }
  , @($o | Sort-Object @{ Expression = { UNum $_ 'User.Ord' } })
}
function BlockCells($pg, $L) { LaneCells $pg $L }
function LaneIds($pg) { $h = @{}; foreach ($s in $pg.Shapes) { if (IsLaneS $s) { $h[[int]$s.ID] = 1 } }; $h }
function NewLane($pg, $before) {
  $new = @(); foreach ($s in $pg.Shapes) { if ((IsLaneS $s) -and -not $before.ContainsKey([int]$s.ID)) { $new += $s } }
  if ($new.Count -ne 1) { throw "expected exactly one new lane, found $($new.Count)" }
  $new[0]
}
function LaneRow($s) { if ((UNum $s 'User.Del') -eq 0) { [int](UNum $s 'User.Row') } else { 0 } }
function Sweep-Dead($pg, $D) {   # soft-deleted lanes (User.Del=1) of D and the members the headless list engine ejected from them
  $dead = @(); foreach ($s in $pg.Shapes) { if ((IsLaneS $s) -and (UNum $s 'User.Del') -eq 1 -and [int](UNum $s 'User.DID') -eq [int]$D.ID) { $dead += [int]$s.ID } }
  if ($dead.Count -eq 0) { return }
  $ids = @()
  foreach ($d in $dead) {
    $L = $pg.Shapes.ItemFromID($d)
    foreach ($i in @($L.ContainerProperties.GetMemberShapes(0))) { $ids += [int]$i }
    # ejected members (no container any more) that sit in THIS dead lane's row, right of its left edge; never another diagram's / a live lane's shapes
    $top = Top $L; $left = Left $L
    foreach ($s in $pg.Shapes) {
      if ((HasU $s 'User.Ord') -and -not (IsLaneS $s) -and @($s.MemberOfContainers).Count -eq 0) {
        $cy = (Top $s) - [double]$s.Cells('Height').ResultIU / 2; $cx = (Left $s)
        if ($cy -le $top + 0.01 -and $cy -ge $top - 0.41 -and $cx -ge $left - 0.01) { $ids += [int]$s.ID }
      }
    }
  }
  foreach ($i in ($ids | Select-Object -Unique)) { try { $pg.Shapes.ItemFromID($i).Delete() } catch {} }
  foreach ($d in $dead) { $L = $pg.Shapes.ItemFromID($d); F $L 'LockDelete' '0'; $L.Delete() }
}
function Heal-Lane($pg, $L) {
  # The clicked lane of an "insert signal" keeps a hole in its list orders (1,3,4,...: the transient spawner copy's slot): its next
  # InsNext / InsPrev then lands one cell too far. Relayout (nudge the first member out and back) renumbers them 1..n.
  $o = @(); foreach ($i in $L.ContainerProperties.GetMemberShapes(0)) { $x = $pg.Shapes.ItemFromID($i); if (-not $x.OneD -and (HasU $x 'User.Ord')) { $o += [int](UNum $x 'User.Ord') } }
  $o = @($o | Sort-Object)
  for ($k = 0; $k -lt $o.Count; $k++) { if ($o[$k] -ne $k + 1) { Relayout $pg $L; return } }
}
function SetCellData($c, $v) {
  SetDataCell $c 'Value' ([string]$v[0]); SetDataCell $c 'Label' ([string]$v[1]); SetDataCell $c 'Node' ([string]$v[2])
}
function Do-Apply {
  if (-not $Ops) { throw 'missing -Ops' }
  $ops = $script:Json.DeserializeObject([IO.File]::ReadAllText($Ops, [Text.Encoding]::UTF8))
  $result = [ordered]@{}
  $app = $script:App
  $scope = $app.BeginUndoScope('visiowork apply'); $ok = $false
  $prevWin = $null; $prevPage = $null; try { $prevWin = $app.ActiveWindow; $prevPage = $prevWin.Page } catch {}
  $docWin = $null; $docPage = $null; try { $docWin = Find-DocWindow; $docPage = $docWin.Page } catch {}
  try {
    foreach ($op in $ops['ops']) {
      $kind = $op['kind']; $ref = $op['ref']
      switch ($kind) {
        'drop' {
          $pg = $script:Doc.Pages.Item([int]$op['page']); Activate-Page $pg
          $m = FindMaster ([string]$op['master'])
          $s = $pg.Drop($m, [double]$op['x'], [double]$op['y'])
          if ($op.ContainsKey('w')) { F $s 'Width' ("{0} in" -f ([double]$op['w']).ToString('R', $script:Inv)) }
          if ($op.ContainsKey('h')) { F $s 'Height' ("{0} in" -f ([double]$op['h']).ToString('R', $script:Inv)) }
          if ($op.ContainsKey('data')) { ApplyData $s $op['data'] }
          if ($op.ContainsKey('cells')) { ApplyCells $s $op['cells'] }
          $script:Refs[$ref] = @{ id = [int]$s.ID; page = [int]$pg.Index }; $result[$ref] = [int]$s.ID
        }
        'set_data' { ApplyData (ResolveShape $op['shape'] $Page) $op['data'] }
        'set_user' { $s = ResolveShape $op['shape'] $Page; foreach ($k in @($op['user'].Keys)) { SetUserCell $s $k ([string]$op['user'][$k]) } }
        'set_text' { (ResolveShape $op['shape'] $Page).Text = [string]$op['text'] }
        'glue' {
          GlueEnd (ResolveShape $op['connector'] $Page) $op['end'] (ResolveShape $op['shape'] $Page) $op['cp']
        }
        'connect' {
          $a = ResolveShape $op['from_shape'] $Page; $b = ResolveShape $op['to_shape'] $Page
          $pg = $a.ContainingPage
          $c = $pg.Drop($app.ConnectorToolDataObject, 0, 0)   # a DYNAMIC connector: Visio's router re-routes it when a glued shape moves
          # Visio files every dropped dynamic connector under an auto "Connector" layer; a shape is visible when ANY of its layers is, so that
          # layer would defeat hiding the connector's own layer. Take the new connector off it (and drop the layer once empty).
          for ($i = [int]$c.LayerCount; $i -ge 1; $i--) {
            $al = $c.Layer($i); $al.Remove($c, 0)
            try { if ([int]$al.Count -eq 0) { $al.Delete(0) } } catch {}
          }
          GlueEnd $c 'begin' $a $op['from_cp']
          GlueEnd $c 'end' $b $op['to_cp']
          if ($op.ContainsKey('data')) { ApplyData $c $op['data'] }
          ApplyLine $c $op
          if ($op.ContainsKey('cells')) { ApplyCells $c $op['cells'] }
          $script:Refs[$ref] = @{ id = [int]$c.ID; page = [int]$pg.Index }; $result[$ref] = [int]$c.ID
        }
        'layer_add' {
          $pg = $script:Doc.Pages.Item([int]$op['page'])
          $dup = $false; for ($i = 1; $i -le [int]$pg.Layers.Count; $i++) { if (Same ([string]$pg.Layers.Item($i).Name) ([string]$op['name'])) { $dup = $true } }
          if ($dup) { throw "layer_add: layer '$($op['name'])' already exists on page $($pg.Index)" }
          $l = $pg.Layers.Add([string]$op['name'])
          $l.CellsC(4).FormulaForceU = $(if ([bool]$op['visible']) { '1' } else { '0' })
          $l.CellsC(5).FormulaForceU = $(if (-not $op.ContainsKey('printable') -or [bool]$op['printable']) { '1' } else { '0' })
        }
        'layer_assign' {
          $s = ResolveShape $op['shape'] $Page; $pg = $s.ContainingPage
          $l = FindLayer $pg ([string]$op['layer'])
          if ($l -eq $null) { throw "layer_assign: no layer '$($op['layer'])' on page $($pg.Index)" }
          $member = $false
          for ($i = 1; $i -le [int]$s.LayerCount; $i++) { if (Same ([string]$s.Layer($i).Name) ([string]$l.Name)) { $member = $true } }
          if (-not $member) { $l.Add($s, 1) }
        }
        'cp_add' {
          $s = ResolveShape $op['shape'] $Page; $n = [string]$op['name']; $have = $false
          if ($s.SectionExists(7, 0)) { for ($r = 0; $r -lt $s.RowCount(7); $r++) { if (Same (RowNameOf $s 7 $r) $n) { $have = $true } } }
          if (-not $have) { AddRowU $s 7 $n }
          F $s "Connections.$n.X" ("Width*{0}" -f ([double]$op['fx']).ToString('R', $script:Inv))
          F $s "Connections.$n.Y" ("Height*{0}" -f ([double]$op['fy']).ToString('R', $script:Inv))
          # the op's dx / dy is the OUTWARD normal; Visio's DirX / DirY of a connection point is the inward one (verified: outward values
          # made the router run the wires through the shape; same finding as stencil/src/junction.yaml), so write them negated
          if ($op.ContainsKey('dx')) { F $s "Connections.$n.DirX" ([string](-[int]$op['dx'])) }
          if ($op.ContainsKey('dy')) { F $s "Connections.$n.DirY" ([string](-[int]$op['dy'])) }
        }
        'hyperlink' {
          $s = ResolveShape $op['shape'] $Page; $pn = [string]$op['page_name']; $found = $false
          # address = another .vsdx (relative to the document): a link to its page $pn, which is not checked here
          $addr = if ($op.ContainsKey('address')) { [string]$op['address'] } else { '' }
          foreach ($x in @($script:Doc.Pages)) { if ([string]$x.Name -ceq $pn) { $found = $true } }
          if (-not $found -and $addr -eq '') { throw "hyperlink: no page named '$pn'" }
          foreach ($old in @($s.Hyperlinks)) { $old.Delete() }   # one link per shape: replace
          $h = $s.Hyperlinks.Add(); $h.Address = $addr; $h.SubAddress = $pn
          $h.Description = if ($addr -ne '') { "$addr#$pn" } else { $pn }
        }
        'list_insert' {
          $L = ResolveShape $op['list'] $Page; $s = ResolveShape $op['shape'] $Page
          ListInsert $L.ContainingPage $L ([int]$op['index']) $s
        }
        'wave_diagram' {
          # drop WaveDiagram: a group [D + clk + rst_n] that ungroups itself (EventDrop); the ref is D (User.IsWD)
          $pg = $script:Doc.Pages.Item([int]$op['page']); Activate-Page $pg
          $m = FindMaster ([string]$op['master'])
          $ids = @{}; foreach ($x in $pg.Shapes) { $ids[[int]$x.ID] = 1 }
          [void]$pg.Drop($m, [double]$op['x'], [double]$op['y'])
          $D = $null; foreach ($x in $pg.Shapes) { if (-not $ids.ContainsKey([int]$x.ID) -and (HasU $x 'User.IsWD')) { $D = $x } }
          if ($D -eq $null) { throw 'the dropped WaveDiagram did not produce a diagram (D)' }
          try { $w = Find-DocWindow; if ($w -ne $null) { $w.DeselectAll() } } catch {}
          if ($op.ContainsKey('data')) { $app.DeferRecalc = 1; try { ApplyData $D $op['data'] } finally { $app.DeferRecalc = 0 } }
          $script:Refs[$ref] = @{ id = [int]$D.ID; page = [int]$pg.Index }; $result[$ref] = [int]$D.ID
        }
        'wave_lane' {
          # the live lane at 1-based row of diagram D (D publishes it: User.Row of the lane)
          $D = ResolveShape $op['diagram'] $Page; $pg = $D.ContainingPage; $row = [int]$op['row']; $hit = $null
          foreach ($x in $pg.Shapes) { if ((IsLaneS $x) -and (LaneRow $x) -eq $row -and (UNum $x 'User.DID') -eq [double]$D.ID) { $hit = $x } }
          if ($hit -eq $null) { throw "wave_lane: diagram $($D.ID) has no live lane in row $row" }
          $script:Refs[$ref] = @{ id = [int]$hit.ID; page = [int]$pg.Index }; $result[$ref] = [int]$hit.ID
        }
        'wave_lane_add' {
          # the lane's own menu action (InsBelow / InsAbove) fired on a click-like selection: a new lane of the longest length, all 0
          $R = ResolveShape $op['lane'] $Page; $pg = $R.ContainingPage; $before = LaneIds $pg
          $row = if ([string]$op['where'] -eq 'above') { 'InsAbove' } else { 'InsBelow' }
          SelectOnly $R
          $R.Cells("Actions.$row.Action").Trigger()
          Heal-Lane $pg $R
          $n = NewLane $pg $before
          $script:Refs[$ref] = @{ id = [int]$n.ID; page = [int]$pg.Index }; $result[$ref] = [int]$n.ID
        }
        'wave_lane_delete' {
          $L = ResolveShape $op['lane'] $Page
          if ((UNum $L 'User.NL') -le 1) { throw "wave_lane_delete: lane $($L.ID) is the only lane of its diagram" }
          SelectOnly $L
          $L.Cells('Actions.DelSig.Action').Trigger()
          if ((UNum $L 'User.Del') -ne 1) { throw "wave_lane_delete: lane $($L.ID) was not soft-deleted" }
        }
        'wave_sweep' {
          $D = ResolveShape $op['diagram'] $Page; Sweep-Dead $D.ContainingPage $D
        }
        'wave_cell' {
          $L = ResolveShape $op['lane'] $Page; $pg = $L.ContainingPage
          $cs = (LaneCells $pg $L); $i = [int]$op['index']
          if ($i -ge $cs.Count) { throw "wave_cell: index $i out of range ($($cs.Count) cells)" }
          $script:Refs[$ref] = @{ id = [int]$cs[$i].ID; page = [int]$pg.Index }; $result[$ref] = [int]$cs[$i].ID
        }
        'wave_lane_fill' {
          # name, lane Shape Data (under DeferRecalc), then exactly len(cells) cells: grow with the last cell's own InsNext, shrink by
          # deleting the last cell (the only single-cell delete that keeps the lane in place), then every cell's Value / Label / Node
          $L = ResolveShape $op['lane'] $Page; $pg = $L.ContainingPage
          if ($op.ContainsKey('data')) { $app.DeferRecalc = 1; try { ApplyData $L $op['data'] } finally { $app.DeferRecalc = 0 } }
          if ($op.ContainsKey('name')) { $L.Text = [string]$op['name'] }
          $want = @($op['cells']); $n = (LaneCells $pg $L).Count
          if ($want.Count -lt 1) { throw 'wave_lane_fill: a lane needs at least one cell' }
          while ($n -lt $want.Count) {
            $cs = (LaneCells $pg $L); SelectOnly $cs[$n - 1] $pg; $cs[$n - 1].Cells('Actions.InsNext.Action').Trigger()
            $k = (LaneCells $pg $L).Count; if ($k -ne $n + 1) { throw "wave_lane_fill: lane $($L.ID) did not grow ($n -> $k)" }; $n = $k
          }
          while ($n -gt $want.Count) {
            $cs = (LaneCells $pg $L); $cs[$n - 1].Delete()
            $k = (LaneCells $pg $L).Count; if ($k -ne $n - 1) { throw "wave_lane_fill: lane $($L.ID) did not shrink ($n -> $k)" }; $n = $k
          }
          $cs = (LaneCells $pg $L)
          for ($k = 0; $k -lt $want.Count; $k++) { SetCellData $cs[$k] @($want[$k]) }
        }
        'set_data_deferred' {
          # Unit / NameCol / Period / Phase: a plain Shape Data edit ejects the cells from their lists; under DeferRecalc they stay put
          $s = ResolveShape $op['shape'] $Page
          $app.DeferRecalc = 1
          try { ApplyData $s $op['data'] } finally { $app.DeferRecalc = 0 }
        }
        'insert_cycle' {
          $L = ResolveShape $op['lane'] $Page; $pg = $L.ContainingPage
          Heal-Lane $pg $L
          $bl = BlockCells $pg $L; $n = $bl.Count; $k = [int]$op['index']
          if ($n -eq 0 -or $k -lt 0 -or $k -gt $n) { throw "insert_cycle: column $k out of range ($n cycles)" }
          # the new cell copies the previous one (the first one for column 0): the block's own InsNext / InsPrev action, with that block selected
          if ($k -ge 1) { $src = $bl[$k - 1]; $row = 'InsNext' } else { $src = $bl[0]; $row = 'InsPrev' }
          SelectOnly $src $pg
          $src.Cells("Actions.$row.Action").Trigger()
          if ((BlockCells $pg $L).Count -ne $n + 1) { throw "insert_cycle: lane $($L.ID) did not grow ($n -> $((BlockCells $pg $L).Count))" }
        }
        'send_to_back' { (ResolveShape $op['shape'] $Page).SendToBack() }
        'geometry' {
          # the shape's own path: Geometry1 rows replaced by the op's [T, X, Y] rows (T M = MoveTo, L = LineTo; X / Y inches or formula)
          $s = ResolveShape $op['shape'] $Page
          while ($s.SectionExists(10, 0) -and $s.GeometryCount -gt 1) { $s.DeleteSection(10 + $s.GeometryCount - 1) }
          if (-not $s.SectionExists(10, 0)) { [void]$s.AddSection(10) ; [void]$s.AddRow(10, 0, 137) }
          $rows = @($op['rows'])
          while ($s.RowCount(10) -gt 1) { $s.DeleteRow(10, 1) }
          for ($i = 0; $i -lt $rows.Count; $i++) {
            $tag = if ([string]$rows[$i][0] -eq 'M') { 138 } else { 139 }       # visTagMoveTo / visTagLineTo
            [void]$s.AddRow(10, $i + 1, $tag)
            foreach ($k in 1, 2) {
              $v = $rows[$i][$k]
              $f = if ($v -is [string]) { $v } else { "{0} in" -f ([double]$v).ToString('R', $script:Inv) }
              $s.CellsSRC(10, $i + 1, $k - 1).FormulaForceU = $f
            }
          }
          $s.CellsSRC(10, 0, 0).FormulaForceU = '1'                              # NoFill
        }
        'move' {
          $s = ResolveShape $op['shape'] $Page
          if ($op.ContainsKey('w')) { F $s 'Width' ("{0} in" -f ([double]$op['w']).ToString('R', $script:Inv)) }
          if ($op.ContainsKey('h')) { F $s 'Height' ("{0} in" -f ([double]$op['h']).ToString('R', $script:Inv)) }
          F $s 'PinX' ("{0} in" -f ([double]$op['x']).ToString('R', $script:Inv))
          F $s 'PinY' ("{0} in" -f ([double]$op['y']).ToString('R', $script:Inv))
        }
        'set_cells' { ApplyCells (ResolveShape $op['shape'] $Page) $op['cells'] }
        'set_line' { ApplyLine (ResolveShape $op['shape'] $Page) $op }
        'unlink' { $s = ResolveShape $op['shape'] $Page; foreach ($old in @($s.Hyperlinks)) { $old.Delete() } }
        'layer_set' {
          $s = ResolveShape $op['shape'] $Page; $pg = $s.ContainingPage
          $l = FindLayer $pg ([string]$op['layer'])
          if ($l -eq $null) { throw "layer_set: no layer '$($op['layer'])' on page $($pg.Index)" }
          # only visiowork's own layers (data / control / review) and Visio's auto connector layer are taken off: the user's own layers stay.
          # The auto layer is matched by its universal name (Layer.NameU is "Connector" in every UI language; Layer.Name is localised).
          $own = @('data', 'control', 'review', 'Connector')
          for ($i = [int]$s.LayerCount; $i -ge 1; $i--) {
            $al = $s.Layer($i)
            $nu = ''; try { $nu = [string]$al.NameU } catch { $nu = [string]$al.Name }
            if ((-not (Same ([string]$al.Name) ([string]$l.Name))) -and (@($own | Where-Object { (Same $nu $_) -or (Same ([string]$al.Name) $_) }).Count -gt 0)) { $al.Remove($s, 0) }
          }
          $member = $false
          for ($i = 1; $i -le [int]$s.LayerCount; $i++) { if (Same ([string]$s.Layer($i).Name) ([string]$l.Name)) { $member = $true } }
          if (-not $member) { $l.Add($s, 1) }
        }
        'relayout' { $L = ResolveShape $op['list'] $Page; Relayout $L.ContainingPage $L }
        'container_add' {
          $C = ResolveShape $op['container'] $Page; $s = ResolveShape $op['shape'] $Page
          $C.ContainerProperties.AddMember($s, 1)
        }
        'delete' {
          $s = ResolveShape $op['shape'] $Page; $pg = $s.ContainingPage
          $lists = @()
          foreach ($cid in @($s.MemberOfContainers)) { $c = $pg.Shapes.ItemFromID($cid); if (IsList $c) { $lists += [int]$cid } }
          foreach ($cid in $lists) { $L = $pg.Shapes.ItemFromID($cid); if (IsLaneS $L) { Heal-Lane $pg $L } }   # a lane with a hole in its orders loses its cells on a delete
          $s = ResolveShape $op['shape'] $Page
          $s.Delete()
          foreach ($cid in $lists) { $L = $pg.Shapes.ItemFromID($cid); if (-not (IsLaneS $L)) { Relayout $pg $L } }
        }
        'add_page' {
          $pg = $script:Doc.Pages.Add(); if ([string]$op['name']) { $pg.Name = [string]$op['name'] }
          F $pg.PageSheet 'PageWidth' ("{0} in" -f ([double]$op['width']).ToString('R', $script:Inv))
          F $pg.PageSheet 'PageHeight' ("{0} in" -f ([double]$op['height']).ToString('R', $script:Inv))
        }
        'set_page_size' {
          $pg = $script:Doc.Pages.Item([int]$op['page'])
          F $pg.PageSheet 'PageWidth' ("{0} in" -f ([double]$op['width']).ToString('R', $script:Inv))
          F $pg.PageSheet 'PageHeight' ("{0} in" -f ([double]$op['height']).ToString('R', $script:Inv))
        }
        'set_page_cells' {
          # cells of the page's own sheet (name -> number): the line-jump cells of the Page Layout section
          $pg = $script:Doc.Pages.Item([int]$op['page'])
          foreach ($k in @($op['cells'].Keys)) { F $pg.PageSheet ([string]$k) (([double]$op['cells'][$k]).ToString('R', $script:Inv)) }
        }
        default { throw "unknown op kind: $kind" }
      }
    }
    $ok = $true
  } finally {
    $app.EndUndoScope($scope, $ok)
    try { if ($docWin -ne $null) { $docWin.DeselectAll() } } catch {}   # SelectOnly left a selection on a shape: drop it
    # leave the user's windows as they were: our document's window on its page, then the previously active window active on its page
    try { if ($docWin -ne $null -and $docPage -ne $null) { $docWin.Page = $docPage } } catch {}
    try { if ($prevWin -ne $null -and $prevPage -ne $null) { $prevWin.Page = $prevPage; $prevWin.Activate() } } catch {}
  }
  WriteJson $result $Out
}

# ---- finalize (v0.3.0): a package the vsdx backend generated -> one headless Visio open (RecalcDocument) -> heal -> SaveAs -> PNG
function Assert-Closed([string]$p) {
  if ([W.Rot]::IsOpen($p)) { throw "document is open in Visio: $p (close it, or draw into it with --via com)" }
  $lock = Join-Path (Split-Path $p) ('~$$' + [IO.Path]::GetFileNameWithoutExtension($p) + '.~vsdx')
  if (Test-Path -LiteralPath $lock) { throw "document appears open elsewhere (lock file $lock); close it, or draw into it with --via com" }
}
function Heal-Nested($shapes) {   # RecalcDocument leaves a nested shape's 'PinX = Width*0.5' at the 1-in default width: re-assign its xform formulas
  foreach ($s in $shapes) {
    foreach ($c in 'Width', 'Height', 'LocPinX', 'LocPinY', 'PinX', 'PinY') {
      $x = $s.CellsU($c); $f = $x.FormulaU
      # only local cells: FormulaForceU on an inherited cell (a master instance's sub-shape) would make it a local override
      if ($f -and -not $x.IsInherited -and $f -notmatch '^GUARD' -and $f -ne 'Inh') { $x.FormulaForceU = "($f)"; $x.FormulaForceU = $f; $script:Healed++ }
    }
    if ($s.Type -eq 2) { Heal-Nested $s.Shapes }
  }
}
function Do-Finalize {
  if (-not $Out) { throw 'missing -Out' }
  $src = [IO.Path]::GetFullPath($Path); $dst = [IO.Path]::GetFullPath($Out)
  Assert-Closed $src; Assert-Closed $dst
  $script:Transient = $true                       # our own headless instance, closed and quit when the command ends
  $app = NewInstance $false ([W.FG]::GetForegroundWindow())
  $script:Doc = $app.Documents.Open($src)         # docProps RecalcDocument: every formula is recalculated on this open
  $script:Healed = 0
  foreach ($pg in $script:Doc.Pages) { foreach ($s in $pg.Shapes) { if ($s.Type -eq 2) { Heal-Nested $s.Shapes } } }
  # container growth (msvSDContainerResize) is already in the package: visiowork.vsdx.containers writes the grown rectangles
  $script:Doc.SaveAs($dst)
  if ($Png) { $script:Doc.Pages.Item($Page).Export($Png) }
  Write-Output "finalized: $dst (healed $($script:Healed) cells)"
}

function Close-Own([bool]$onError) {   # our own instance: always on error; on success only for read/export/attach (apply leaves it open, unsaved)
  if ($script:Own -eq $null) { return }
  if (-not ($onError -or $script:Transient)) { return }
  try { if ($script:Doc -ne $null) { $script:Doc.Saved = $true; $script:Doc.Close() } } catch {}
  try { foreach ($x in @($script:Own.Documents)) { try { $x.Saved = $true } catch {} } } catch {}   # graceful: nothing left 'unsaved' -> no Document Recovery entry
  try { $script:Own.Quit() } catch {}
  $script:Own = $null
}
# ---- main ----
try {
  switch ($Cmd) {
    'build-stencil' { . (Join-Path $PSScriptRoot 'stencil.ps1'); Do-BuildStencil }
    'attach' { Attach $Path $true; if ($Out) { WriteJson ([ordered]@{ path = [string]$script:Doc.FullName }) $Out } else { Write-Output $script:Doc.FullName } }
    'read' { Attach $Path; Do-Read }
    'pages' { Attach $Path; WriteJson ([ordered]@{ names = @($script:Doc.Pages | ForEach-Object { [string]$_.Name }) }) $Out }
    'apply' { Attach $Path; Do-Apply }
    'finalize' { Do-Finalize }
    'export' {
      Attach $Path
      if (-not $Png) { throw 'missing -Png' }
      $script:Doc.Pages.Item($Page).Export($Png)
    }
    default { throw "unknown -Cmd: $Cmd" }
  }
} catch {
  Close-Own $true
  [Console]::Error.WriteLine("vw.ps1 $Cmd failed: $($_.Exception.Message) at $($_.InvocationInfo.PositionMessage)`n$($_.ScriptStackTrace)")
  exit 1
}
Close-Own $false
