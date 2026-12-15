# Own headless Visio for building reference documents (scripts/make_vsdx_ref.py): one Visio.InvisibleApp that THIS script owns.
# Never Visio.Application (it would attach to a user's Visio), never visible. The OS pid (owner of the app's main window; Application.ProcessID
# is NOT the OS pid) and creation time are proven before use, written to the sidecar "<Path>.own", and a reap needs BOTH to match.
#   launch -Path P   new own instance; creates the document P (Add + SaveAs) and keeps it open; prints PID / CREATED
#   save   -Path P   Document.Save of the open P
#   quit   -Path P   quit the instance recorded in the sidecar (then proof-based force stop if it lingers); removes the sidecar
#   kill   -Path P   force-stop the recorded instance (after a hung call)
param([Parameter(Mandatory)][string]$Cmd, [Parameter(Mandatory)][string]$Path)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.Runtime.InteropServices.ComTypes;
namespace Own { public static class Rot {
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
Add-Type -Namespace Own -Name U -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);'
function LogPid($v) {   # pytest leak guard registry (VISIOWORK_PID_LOG): only pids a session's own scripts created are ever reaped. Application.ProcessID is NOT the OS pid: the owner of the app's main window is
  try {
    if (-not $env:VISIOWORK_PID_LOG) { return }
    if (-not ('VwLog.U' -as [type])) { Add-Type -Namespace VwLog -Name U -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint pid);' }
    $p = [uint32]0; [void][VwLog.U]::GetWindowThreadProcessId([IntPtr]$v.WindowHandle32, [ref]$p)
    if ($p -gt 0) { Add-Content -Path $env:VISIOWORK_PID_LOG -Value ([string][int]$p) -Encoding ASCII }
  } catch {}
}
function Bound($p) { if (-not [Own.Rot]::IsOpen($p)) { throw "not open: $p" }; [Runtime.InteropServices.Marshal]::BindToMoniker($p) }
function ProcInfo([int]$id) { Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue }
function Reap([int]$id, [int64]$ct, $app) {
  try { if ($app) { foreach ($x in @($app.Documents)) { try { $x.Saved = $true } catch {} }; $app.Quit() } } catch {}
  foreach ($w in 1..20) { $p = ProcInfo $id; if (-not $p -or $p.CreationDate.ToUniversalTime().Ticks -ne $ct) { return "QUIT $id" }; Start-Sleep -Milliseconds 250 }
  $p = ProcInfo $id; if ($p -and $p.CreationDate.ToUniversalTime().Ticks -eq $ct) { Stop-Process -Id $id -Force; return "FORCE-STOPPED $id" }
  "QUIT $id"
}
switch ($Cmd) {
  'launch' {
    $v = $null
    foreach ($t in 1..5) { try { $v = New-Object -ComObject Visio.InvisibleApp; break } catch { if ($t -eq 5) { throw }; Start-Sleep -Milliseconds (1000 * $t) } }
    LogPid $v
    $id = 0; $ct = 0
    try {
      $v.AlertResponse = 1
      $p = [uint32]0; [void][Own.U]::GetWindowThreadProcessId([IntPtr]$v.WindowHandle32, [ref]$p); $id = [int]$p
      $pi = if ($id) { ProcInfo $id } else { $null }
      if (-not $pi -or [string]$pi.CommandLine -notmatch '/Invisible') { throw "own instance pid $id is not an /Invisible Visio" }
      $ct = $pi.CreationDate.ToUniversalTime().Ticks
      [IO.File]::WriteAllText("$Path.own", "$id,$ct")   # before any document work: a hung call can still be reaped by proof
      $d = $v.Documents.Add(''); $d.SaveAs($Path)
      "PID $id CREATED $($pi.CreationDate.ToUniversalTime().ToString('o'))"
    } catch { if ($id) { [void](Reap $id $ct $v) } else { try { $v.Quit() } catch {} }; Remove-Item -LiteralPath "$Path.own" -Force -ErrorAction SilentlyContinue; throw }
  }
  'save' { $d = Bound $Path; $d.Save(); "SAVED" }
  'quit' {
    $a = ([IO.File]::ReadAllText("$Path.own")).Trim() -split ','
    $app = $null
    try { $d = Bound $Path; $p = [uint32]0; [void][Own.U]::GetWindowThreadProcessId([IntPtr]$d.Application.WindowHandle32, [ref]$p); if ([int]$p -eq [int]$a[0]) { $app = $d.Application } } catch {}
    Reap ([int]$a[0]) ([int64]$a[1]) $app
    Remove-Item -LiteralPath "$Path.own" -Force -ErrorAction SilentlyContinue
  }
  'kill' {
    $a = ([IO.File]::ReadAllText("$Path.own")).Trim() -split ','
    Reap ([int]$a[0]) ([int64]$a[1]) $null
    Remove-Item -LiteralPath "$Path.own" -Force -ErrorAction SilentlyContinue
  }
  default { throw "unknown command $Cmd" }
}
