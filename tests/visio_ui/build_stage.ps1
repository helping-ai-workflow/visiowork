# Stage pair for the real-UI harness (tests/visio_ui): the PRODUCT stencil (copied as q5_blocks.vssx) + a test document that docks it.
# Headless: own Visio.InvisibleApp only. Usage (via run.sh): build_stage.ps1 -Stencil <win path of stencil/visiowork.vssx> [-Stage stage]
param([Parameter(Mandatory=$true)][string]$Stencil, [string]$Stage = 'stage')
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$TMP = (Join-Path $env:TEMP 'visiowork\visio_ui') + '\'
function F($s, $n, $f) { try { $s.Cells($n).FormulaForceU = $f } catch { throw "F failed: $n = $f ($_)" } }
function Pids { @(Get-CimInstance Win32_Process -Filter "Name='VISIO.EXE'" -ErrorAction SilentlyContinue | ForEach-Object { [int]$_.ProcessId }) }
$ST = $TMP + $Stage + '\'
if (Test-Path $ST) { Remove-Item $ST -Recurse -Force }; $null = New-Item -ItemType Directory -Force -Path $ST
Copy-Item $Stencil ($ST + 'q5_blocks.vssx')
$before = Pids
$v = New-Object -ComObject Visio.InvisibleApp; $v.AlertResponse = 1
try {
  $doc = $v.Documents.Add(''); $pg = $doc.Pages(1); F $pg.PageSheet 'PageWidth' '9 in'; F $pg.PageSheet 'PageHeight' '5 in'
  $t = $pg.DrawRectangle(0.4, 4.5, 8.6, 4.9); $t.Text = 'visiowork 波形測試：從左側 q5_blocks 拖一個 WaveDiagram 到這頁（照 Q5-UI-CHECKLIST.md 操作）'
  $t.Cells('FillPattern').FormulaU = '0'; $t.Cells('LinePattern').FormulaU = '0'; $t.Cells('Char.Size').FormulaU = '12 pt'
  try { $doc.Windows.Item(1).Activate() } catch {}
  $dock = $v.Documents.OpenEx($ST + 'q5_blocks.vssx', 4)      # docked stencil (the relative path is patched in by build.sh)
  $doc.SaveAs($ST + 'q5_ui_test.vsdx')
  "saved stage pair $ST"
  $doc.Close(); try { $dock.Close() } catch {}
} finally {
  try { foreach ($d in @($v.Documents)) { try { $d.Saved = $true } catch {} }; $v.Quit() } catch {}
  Start-Sleep -Milliseconds 1500
  foreach ($p in (Pids | Where-Object { $before -notcontains $_ })) { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue }
}
