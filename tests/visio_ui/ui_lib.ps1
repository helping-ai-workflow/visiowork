# real-UI harness library (dot-source). Own Visio only: started as Visio.InvisibleApp (own PID proven: new process, /Invisible,
# started after t0), then made visible WITHOUT activation and pushed to the bottom of the z-order. Every UI operation that needs the
# keyboard focus saves the user's foreground window and restores it afterwards (counted in $script:FocusLog).
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes; Add-Type -AssemblyName System.Drawing
if (-not ('Q10W' -as [type])) {
Add-Type @"
using System; using System.Text; using System.Runtime.InteropServices; using System.Collections.Generic;
public class Q10W {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint f);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr h, ref POINT p);
  [DllImport("user32.dll")] public static extern bool ScreenToClient(IntPtr h, ref POINT p);
  [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT p);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
  [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
  [DllImport("user32.dll")] public static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(int a, int b, bool f);
  [DllImport("kernel32.dll")] public static extern int GetCurrentThreadId();
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, int dx, int dy, uint d, IntPtr e);
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint f, IntPtr e);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr SetFocus(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetFocus();
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetParent(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr h, uint f);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint f);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr p, EnumProc f, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc f, IntPtr l);
  [StructLayout(LayoutKind.Sequential)] public struct KEYBDINPUT { public ushort wVk; public ushort wScan; public uint dwFlags; public uint time; public IntPtr extra; }
  [StructLayout(LayoutKind.Sequential)] public struct MOUSEINPUT { public int dx; public int dy; public uint data; public uint dwFlags; public uint time; public IntPtr extra; }
  [StructLayout(LayoutKind.Explicit)] public struct INPUTU { [FieldOffset(0)] public MOUSEINPUT mi; [FieldOffset(0)] public KEYBDINPUT ki; }
  [StructLayout(LayoutKind.Sequential)] public struct INPUT { public uint type; public INPUTU u; }
  [DllImport("user32.dll", SetLastError = true)] public static extern uint SendInput(uint n, INPUT[] i, int sz);
  public static uint Key(ushort vk, ushort scan, uint flags) { INPUT[] a = new INPUT[1]; a[0].type = 1; a[0].u.ki.wVk = vk; a[0].u.ki.wScan = scan; a[0].u.ki.dwFlags = flags; return SendInput(1, a, Marshal.SizeOf(typeof(INPUT))); }
  public static uint MouseAbs(int x, int y, uint flags) { int vl = GetSystemMetrics(76), vt = GetSystemMetrics(77), vw = GetSystemMetrics(78), vh = GetSystemMetrics(79); INPUT[] a = new INPUT[1]; a[0].type = 0; a[0].u.mi.dx = (int)((x - vl) * 65535.0 / (vw - 1)); a[0].u.mi.dy = (int)((y - vt) * 65535.0 / (vh - 1)); a[0].u.mi.dwFlags = flags | 0x8000 | 0x4000 | 0x0001; return SendInput(1, a, Marshal.SizeOf(typeof(INPUT))); }
  [DllImport("user32.dll")] public static extern int GetSystemMetrics(int i);
  public static uint Mouse(uint flags) { INPUT[] a = new INPUT[1]; a[0].type = 0; a[0].u.mi.dwFlags = flags; return SendInput(1, a, Marshal.SizeOf(typeof(INPUT))); }
  public static List<IntPtr> Children(IntPtr p) { var l = new List<IntPtr>(); EnumChildWindows(p, (h, x) => { l.Add(h); return true; }, IntPtr.Zero); return l; }
  public static List<IntPtr> TopForPid(int pid) { var l = new List<IntPtr>(); EnumWindows((h, x) => { int p; GetWindowThreadProcessId(h, out p); if (p == pid) l.Add(h); return true; }, IntPtr.Zero); return l; }
  public static string Cls(IntPtr h) { var s = new StringBuilder(256); GetClassName(h, s, 256); return s.ToString(); }
  public static string Txt(IntPtr h) { var s = new StringBuilder(256); GetWindowText(h, s, 256); return s.ToString(); }
}
"@
}
[void][Q10W]::SetProcessDPIAware()
$TMP = (Join-Path $env:TEMP 'visiowork\visio_ui') + '\'
$null = New-Item -ItemType Directory -Force -Path $TMP
$script:FocusLog = New-Object System.Collections.ArrayList
$script:Log = New-Object System.Collections.ArrayList
function L($m) { $s = "[$((Get-Date).ToString('HH:mm:ss.fff'))] $m"; [void]$script:Log.Add($s); Write-Host $s }
function Pids { @(Get-CimInstance Win32_Process -Filter "Name='VISIO.EXE'" -ErrorAction SilentlyContinue | ForEach-Object { [int]$_.ProcessId }) }
function FgInfo($h) { $p = 0; [void][Q10W]::GetWindowThreadProcessId($h, [ref]$p); "$h pid=$p '$([Q10W]::Txt($h))'" }
function OwnFg { $h = [Q10W]::GetForegroundWindow(); $p = 0; [void][Q10W]::GetWindowThreadProcessId($h, [ref]$p); $p -eq $script:own }

# ---------- own instance ----------
function Start-OwnVisible {
  $script:before = Pids; $script:own = 0; $script:ownStart = 0
  if ($script:before -contains 0) { throw 'bad pid list' }
  $fg0 = [Q10W]::GetForegroundWindow()
  $script:v = New-Object -ComObject Visio.InvisibleApp; $script:v.AlertResponse = 1
  $new = @(Get-CimInstance Win32_Process -Filter "Name='VISIO.EXE'" -ErrorAction SilentlyContinue | Where-Object { $script:before -notcontains [int]$_.ProcessId -and [string]$_.CommandLine -match '/Invisible' })
  if ($new.Count -ne 1) { throw "cannot prove own PID (new=$($new.Count))" }
  $script:own = [int]$new[0].ProcessId; $script:ownStart = (Get-Process -Id $script:own).StartTime.ToUniversalTime().Ticks
  L "VISIO before=[$($script:before -join ',')] own=$($script:own)"
}
function Show-Own {
  # visible, not activated, bottom of the z-order (behind the user's windows), fixed place on the primary display
  $fg0 = [Q10W]::GetForegroundWindow()
  $script:v.Visible = $true
  $script:hMain = [IntPtr]$script:v.WindowHandle32
  [void][Q10W]::ShowWindow($script:hMain, 4)    # SW_SHOWNOACTIVATE
  [void][Q10W]::SetWindowPos($script:hMain, [IntPtr]1, 60, 60, 1800, 1300, 0x0010)   # HWND_BOTTOM, SWP_NOACTIVATE
  Start-Sleep -Milliseconds 400
  $fg1 = [Q10W]::GetForegroundWindow()
  if ($fg1 -ne $fg0) { [void]$script:FocusLog.Add("Show-Own changed fg $(FgInfo $fg0) -> $(FgInfo $fg1)"); Restore-Fg $fg0 }
  L "own main hwnd=$($script:hMain)"
}
function Stop-Own {
  try { foreach ($d in @($script:v.Documents)) { try { $d.Saved = $true } catch {} }; $script:v.Quit() } catch { L "quit error $_" }
  Start-Sleep -Milliseconds 1000
  if ($script:own -gt 0) { $p = Get-Process -Id $script:own -ErrorAction SilentlyContinue; if ($p -and $p.ProcessName -eq 'VISIO' -and $p.StartTime.ToUniversalTime().Ticks -eq $script:ownStart) { Stop-Process -Id $script:own -Force -ErrorAction SilentlyContinue; L "force-stopped own $($script:own)" } }
  L "VISIO after=[$((Pids) -join ',')] (before=[$($script:before -join ',')])"
  L "focus incidents: $($script:FocusLog.Count)"; foreach ($f in $script:FocusLog) { L "  focus: $f" }
}

# ---------- focus handling ----------
function Force-Fg($h) {
  $cur = [Q10W]::GetForegroundWindow(); $p = 0
  $ft = [Q10W]::GetWindowThreadProcessId($cur, [ref]$p); $me = [Q10W]::GetCurrentThreadId()
  $tt = [Q10W]::GetWindowThreadProcessId($h, [ref]$p)
  [void][Q10W]::AttachThreadInput($me, $ft, $true); [void][Q10W]::AttachThreadInput($tt, $ft, $true)
  [void][Q10W]::BringWindowToTop($h); $r = [Q10W]::SetForegroundWindow($h)
  [void][Q10W]::AttachThreadInput($tt, $ft, $false); [void][Q10W]::AttachThreadInput($me, $ft, $false)
  $r
}
function Restore-Fg($h) {
  if ($h -eq [IntPtr]::Zero) { return }
  for ($i = 0; $i -lt 5; $i++) { [void](Force-Fg $h); Start-Sleep -Milliseconds 60; if ([Q10W]::GetForegroundWindow() -eq $h) { break } }
  if ([Q10W]::GetForegroundWindow() -ne $h) { [void]$script:FocusLog.Add("could not restore fg to $(FgInfo $h); now $(FgInfo ([Q10W]::GetForegroundWindow()))") }
  # back to the bottom so the user does not see our window
  [void][Q10W]::SetWindowPos($script:hMain, [IntPtr]1, 0, 0, 0, 0, 0x0013)
}
# run a script block with our Visio in the foreground (needed for real keyboard / mouse input and menus), then give the focus back
function WithFocus([scriptblock]$sb, $tag) {
  $prev = [Q10W]::GetForegroundWindow(); $pp = 0; [void][Q10W]::GetWindowThreadProcessId($prev, [ref]$pp)
  $cur0 = New-Object Q10W+POINT; [void][Q10W]::GetCursorPos([ref]$cur0)
  if ($pp -ne $script:own) { $script:userFg = $prev }
  $t0 = Get-Date
  try {
    for ($i = 0; $i -lt 5; $i++) { [void](Force-Fg $script:hMain); Start-Sleep -Milliseconds 80; if (OwnFg) { break } }
    if (-not (OwnFg)) { throw "could not focus own Visio ($tag)" }
    # keyboard focus into the drawing canvas (else the first click only activates the MDI child and selects nothing)
    $hv = ViewHwnd; $pp2 = 0; $vt = [Q10W]::GetWindowThreadProcessId($hv, [ref]$pp2); $me = [Q10W]::GetCurrentThreadId()
    [void][Q10W]::AttachThreadInput($me, $vt, $true); [void][Q10W]::SetFocus($hv); $gf = [Q10W]::GetFocus(); [void][Q10W]::AttachThreadInput($me, $vt, $false)
    Start-Sleep -Milliseconds 150
    & $sb
  } finally {
    [void][Q10W]::SetCursorPos($cur0.X, $cur0.Y)
    if ($script:userFg) { Restore-Fg $script:userFg }
    [void]$script:FocusLog.Add("$tag : focus held $([int]((Get-Date) - $t0).TotalMilliseconds) ms (restored to $(FgInfo ([Q10W]::GetForegroundWindow())))")
  }
}

# ---------- geometry: page inches -> screen pixels ----------
function ViewHwnd {
  # the drawing canvas = the largest visible child of our main window whose class is the Visio drawing view
  $best = [IntPtr]::Zero; $ba = 0
  foreach ($c in [Q10W]::Children($script:hMain)) { $cl = [Q10W]::Cls($c); if ($cl -eq 'VISIOG' -and [Q10W]::IsWindowVisible($c)) { $r = New-Object Q10W+RECT; [void][Q10W]::GetClientRect($c, [ref]$r); $a = ($r.R - $r.L) * ($r.B - $r.T); if ($a -gt $ba) { $ba = $a; $best = $c } } }
  $best
}
function PageToScreen($x, $y) {
  $w = $script:v.ActiveWindow; [double]$l = 0; [double]$t = 0; [double]$wd = 0; [double]$h = 0
  $w.GetViewRect([ref]$l, [ref]$t, [ref]$wd, [ref]$h)
  $hv = ViewHwnd; $r = New-Object Q10W+RECT; [void][Q10W]::GetClientRect($hv, [ref]$r)
  $p = New-Object Q10W+POINT; $p.X = 0; $p.Y = 0; [void][Q10W]::ClientToScreen($hv, [ref]$p)
  $script:lastView = "view l=$l t=$t w=$wd h=$h client=$($r.R-$r.L)x$($r.B-$r.T) org=$($p.X),$($p.Y)"
  $sx = $p.X + ($x - $l) / $wd * ($r.R - $r.L); $sy = $p.Y + ($t - $y) / $h * ($r.B - $r.T)
  @([int][math]::Round($sx), [int][math]::Round($sy))
}
# wait until the view rectangle is stable (Visio zooms in to edit small text and zooms back after Esc)
function WaitView { $last = ''; for ($i = 0; $i -lt 30; $i++) { $w = $script:v.ActiveWindow; [double]$l = 0; [double]$t = 0; [double]$wd = 0; [double]$h = 0; $w.GetViewRect([ref]$l, [ref]$t, [ref]$wd, [ref]$h); $k = "$l/$t/$wd/$h"; if ($k -eq $last) { return }; $last = $k; Start-Sleep -Milliseconds 250 } }
function ShapeScreen($s, $fx = 0.5, $fy = 0.5) {
  # point inside the shape (fractions of its width from the left / of its height from the bottom), converted to page coordinates
  [double]$px = 0; [double]$py = 0; $s.XYToPage($s.Cells('Width').ResultIU * $fx, $s.Cells('Height').ResultIU * $fy, [ref]$px, [ref]$py)
  PageToScreen $px $py
}

# ---------- real input (SendInput; our window must be in the foreground) ----------
# safety: a real click / key is only sent while OUR process owns the foreground window and the window under the cursor
function PidAt($x, $y) { $p = New-Object Q10W+POINT; $p.X = $x; $p.Y = $y; $h = [Q10W]::WindowFromPoint($p); $pid2 = 0; [void][Q10W]::GetWindowThreadProcessId($h, [ref]$pid2); $pid2 }
function AssertOwn($x, $y) {
  if (-not (OwnFg)) { throw "SAFETY: foreground is not our Visio ($(FgInfo ([Q10W]::GetForegroundWindow())))" }
  if ($null -ne $x) { $q = PidAt $x $y; if ($q -ne $script:own) { throw "SAFETY: window under ($x,$y) belongs to pid $q, not our $($script:own)" } }
}
function MoveTo($x, $y) { AssertOwn $x $y; [void][Q10W]::SetCursorPos($x, $y); Start-Sleep -Milliseconds 40 }
function LClick($x, $y) { MoveTo $x $y; [void][Q10W]::Mouse(0x0002); Start-Sleep -Milliseconds 40; [void][Q10W]::Mouse(0x0004); Start-Sleep -Milliseconds 250 }
function RClick($x, $y) { MoveTo $x $y; [void][Q10W]::Mouse(0x0008); Start-Sleep -Milliseconds 40; [void][Q10W]::Mouse(0x0010); Start-Sleep -Milliseconds 400 }
function LDrag($x1, $y1, $x2, $y2, $steps = 20) {
  AssertOwn $x2 $y2; MoveTo $x1 $y1; [void][Q10W]::Mouse(0x0002); Start-Sleep -Milliseconds 150
  for ($i = 1; $i -le $steps; $i++) { [void][Q10W]::SetCursorPos([int]($x1 + ($x2 - $x1) * $i / $steps), [int]($y1 + ($y2 - $y1) * $i / $steps)); Start-Sleep -Milliseconds 30 }
  Start-Sleep -Milliseconds 300; [void][Q10W]::Mouse(0x0004); Start-Sleep -Milliseconds 500
}
# drag with real SendInput mouse-move events (absolute, virtual desktop) while the left button is held
function LDrag2($x1, $y1, $x2, $y2, $steps = 30) {
  AssertOwn $x2 $y2; MoveTo $x1 $y1; [void][Q10W]::MouseAbs($x1, $y1, 0); Start-Sleep -Milliseconds 100
  [void][Q10W]::Mouse(0x0002); Start-Sleep -Milliseconds 250
  for ($i = 1; $i -le $steps; $i++) { [void][Q10W]::MouseAbs([int]($x1 + ($x2 - $x1) * $i / $steps), [int]($y1 + ($y2 - $y1) * $i / $steps), 0); Start-Sleep -Milliseconds 40 }
  Start-Sleep -Milliseconds 400; [void][Q10W]::Mouse(0x0004); Start-Sleep -Milliseconds 700
}
function KeyDown($vk) { AssertOwn; [void][Q10W]::Key($vk, 0, 0) }
function KeyUp($vk) { [void][Q10W]::Key($vk, 0, 2) }
function Press($vk) { KeyDown $vk; Start-Sleep -Milliseconds 30; KeyUp $vk; Start-Sleep -Milliseconds 60 }
function CtrlKey($vk) { KeyDown 0x11; Start-Sleep -Milliseconds 30; Press $vk; KeyUp 0x11; Start-Sleep -Milliseconds 100 }
function TypeText($s) { AssertOwn; foreach ($ch in $s.ToCharArray()) { [void][Q10W]::Key(0, [uint16][char]$ch, 4); Start-Sleep -Milliseconds 20; [void][Q10W]::Key(0, [uint16][char]$ch, 6); Start-Sleep -Milliseconds 40 } }

# ---------- UIA: context menus of our own process ----------
$UIA = [System.Windows.Automation.AutomationElement]
function OwnTopUIA { $c = New-Object System.Windows.Automation.PropertyCondition($UIA::ProcessIdProperty, $script:own); @($UIA::RootElement.FindAll([System.Windows.Automation.TreeScope]::Children, $c)) }
function FindMenuItem($name, $timeoutMs = 3000) {
  $t0 = Get-Date
  $cn = New-Object System.Windows.Automation.PropertyCondition($UIA::NameProperty, $name)
  while (((Get-Date) - $t0).TotalMilliseconds -lt $timeoutMs) {
    foreach ($top in (OwnTopUIA)) {
      try { $e = $top.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cn); if ($e -and $e.Current.ControlType.ProgrammaticName -match 'MenuItem') { return $e } } catch {}
    }
    Start-Sleep -Milliseconds 100
  }
  $null
}
function MenuItemsDump {
  $o = @(); $mc = New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::MenuItem)
  foreach ($top in (OwnTopUIA)) { try { foreach ($e in $top.FindAll([System.Windows.Automation.TreeScope]::Descendants, $mc)) { $o += $e.Current.Name } } catch {} }
  $o -join ' | '
}
function InvokeEl($e) {
  $pat = $null
  if ($e.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pat)) { $pat.Invoke(); return 'invoke' }
  if ($e.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$pat)) { $pat.Expand(); return 'expand' }
  throw "element $($e.Current.Name) has no Invoke/ExpandCollapse"
}
function ExpandEl($e) {
  $pat = $null
  if ($e.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$pat)) { $pat.Expand(); return 'expand' }
  if ($e.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pat)) { $pat.Invoke(); return 'invoke' }
  throw "element $($e.Current.Name) cannot expand"
}

# ---------- window screenshot (what is really on our window, even when it is behind other windows) ----------
function ShotWin($path) {
  $r = New-Object Q10W+RECT; [void][Q10W]::GetWindowRect($script:hMain, [ref]$r)
  $bmp = New-Object System.Drawing.Bitmap ($r.R - $r.L), ($r.B - $r.T); $g = [System.Drawing.Graphics]::FromImage($bmp); $hdc = $g.GetHdc()
  [void][Q10W]::PrintWindow($script:hMain, $hdc, 2); $g.ReleaseHdc($hdc); $g.Dispose(); $bmp.Save($path); $bmp.Dispose()
}
# wait until Visio is idle (no pending commands): poll IsInScope / a cheap COM call until it answers twice in a row
function WaitIdle($ms = 600) { Start-Sleep -Milliseconds $ms; for ($i = 0; $i -lt 50; $i++) { try { [void]$script:v.ActiveWindow.Selection.Count; break } catch { Start-Sleep -Milliseconds 200 } } }

# ---------- higher-level user actions ----------
function ElCenter($e) { $r = $e.Current.BoundingRectangle; @([int]($r.X + $r.Width / 2), [int]($r.Y + $r.Height / 2)) }
function ScrollIn($e) { $pat = $null; if ($e.TryGetCurrentPattern([System.Windows.Automation.ScrollItemPattern]::Pattern, [ref]$pat)) { $pat.ScrollIntoView(); Start-Sleep -Milliseconds 300 } }
# stencil master tile in the Shapes pane (UIA, class VisioMaster)
function StencilTile($name) {
  # the tile's UIA name is the master's name plus its localized name, e.g. 'WaveDiagram (波形圖)': match the universal name as a prefix
  $c = New-Object System.Windows.Automation.PropertyCondition($UIA::ClassNameProperty, 'VisioMaster')
  $e = $null
  foreach ($x in ($UIA::FromHandle($script:hMain)).FindAll([System.Windows.Automation.TreeScope]::Descendants, $c)) { $n = $x.Current.Name; if ($n -eq $name -or $n.StartsWith($name + ' (')) { $e = $x; break } }
  if (-not $e) { throw "stencil tile $name not found" }; ScrollIn $e; $e
}
# a menu item click: real left click at the UIA element's centre (falls back to UIA Invoke/Expand when the rect is empty)
function ClickMenu($name, $timeoutMs = 3000) {
  $e = FindMenuItem $name $timeoutMs; if (-not $e) { throw "menu item '$name' not found; visible: $(MenuItemsDump)" }
  $r = $e.Current.BoundingRectangle
  if ($r.Width -gt 2 -and $r.Height -gt 2) { $c = ElCenter $e; LClick $c[0] $c[1]; return "click@$($c -join ',')" }
  InvokeEl $e
}
# right-click a point on the page, then walk the menu path by real clicks
function ContextPath($pt, [string[]]$path) {
  RClick $pt[0] $pt[1]; Start-Sleep -Milliseconds 500
  try { $m = $script:v.ActiveWindow.Selection; $m.IterationMode = 0; L "  selection with the menu open: [$(@($m | % { "$($_.NameU)#$($_.ID)" }) -join ',')]" } catch { L "  (selection unreadable while the menu is open: $_)" }
  $how = @(); foreach ($n in $path) { $how += (ClickMenu $n); Start-Sleep -Milliseconds 500 }
  $how -join ' > '
}
