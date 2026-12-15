# Builds the blank template document: a new .vsdx (one empty page) whose DOCUMENT STENCIL holds every visiowork master.
# Own Visio.InvisibleApp only (never Visio.Application: it would attach to a user's Visio); the instance's OS pid + creation time are
# proven before use and it is reaped by that proof at the end. Masters enter a document's stencil when they are dropped, so every
# master of the stencil is dropped once on page 1 and the shape is deleted again (the master stays).
param([Parameter(Mandatory)][string]$Stencil, [Parameter(Mandatory)][string]$Out)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -Namespace TplU -Name U -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);'
function LogPid($v) {   # pytest leak guard registry (VISIOWORK_PID_LOG): only pids a session's own scripts created are ever reaped. Application.ProcessID is NOT the OS pid: the owner of the app's main window is
  try {
    if (-not $env:VISIOWORK_PID_LOG) { return }
    if (-not ('VwLog.U' -as [type])) { Add-Type -Namespace VwLog -Name U -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);' }
    $p = [uint32]0; [void][VwLog.U]::GetWindowThreadProcessId([IntPtr]$v.WindowHandle32, [ref]$p)
    if ($p -gt 0) { Add-Content -Path $env:VISIOWORK_PID_LOG -Value ([string][int]$p) -Encoding ASCII }
  } catch {}
}
function ProcInfo([int]$id) { Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue }
$v = $null; $id = 0; $ct = 0
foreach ($t in 1..5) { try { $v = New-Object -ComObject Visio.InvisibleApp; break } catch { if ($t -eq 5) { throw }; Start-Sleep -Milliseconds (1000 * $t) } }
LogPid $v
try {
  $v.AlertResponse = 1
  $p = [uint32]0; [void][TplU.U]::GetWindowThreadProcessId([IntPtr]$v.WindowHandle32, [ref]$p); $id = [int]$p
  $pi = if ($id) { ProcInfo $id } else { $null }
  if (-not $pi -or [string]$pi.CommandLine -notmatch '/Invisible') { throw "own instance pid $id is not an /Invisible Visio" }
  $ct = $pi.CreationDate.ToUniversalTime().Ticks
  "PID $id CREATED $($pi.CreationDate.ToUniversalTime().ToString('o'))"
  $sten = $v.Documents.OpenEx($Stencil, 2 + 64)   # visOpenRO + visOpenHidden
  $doc = $v.Documents.Add('')
  $pg = $doc.Pages.Item(1)
  $scratch = $doc.Pages.Add()   # the drops go to a scratch page that is deleted as a whole (a composite such as WaveDiagram leaves lanes that refuse a per-shape Delete)
  $names = @()
  foreach ($m in @($sten.Masters)) {
    $nm = [string]$m.NameU
    try { [void]$scratch.Drop($m, 5, 5) } catch { throw "drop of master '$nm' failed: $_" }
    $names += $nm
    "DROPPED $nm"
  }
  $scratch.Delete(0)
  if ([int]$doc.Pages.Count -ne 1 -or [int]$pg.Shapes.Count -ne 0) { throw "expected one empty page after the scratch page is deleted (pages $($doc.Pages.Count), shapes on page 1: $($pg.Shapes.Count))" }
  $have = @($doc.Masters | ForEach-Object { [string]$_.NameU })
  $miss = @($names | Where-Object { $have -notcontains $_ })
  if ($miss.Count -gt 0) { throw "masters missing from the document stencil: $($miss -join ', ')" }
  $doc.SaveAs($Out)
  "MASTERS $($have.Count): $($have -join ',')"
} finally {
  try { foreach ($x in @($v.Documents)) { try { $x.Saved = $true } catch {} }; $v.Quit() } catch {}
  if ($id -gt 0) {
    foreach ($w in 1..20) { $q = ProcInfo $id; if (-not $q -or $q.CreationDate.ToUniversalTime().Ticks -ne $ct) { break }; Start-Sleep -Milliseconds 250 }
    $q = ProcInfo $id; if ($q -and $q.CreationDate.ToUniversalTime().Ticks -eq $ct) { Stop-Process -Id $id -Force; "FORCE-STOPPED $id" } else { "QUIT $id" }
  }
}
