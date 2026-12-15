# Spike S1 — direct .vsdx generation (reference only, not product code)

Question: can pages be written as .vsdx XML by Python and Visio used only once per document, instead of building every shape through COM
round trips? Branch of origin: `spike/vsdx-direct`. The code in this folder is the spike as it was run; it is kept as a reference for the
real generator (v0.3.0) and is not imported by the product. Paths that were hard-coded to one machine now come from
`visiowork.com.win_tmp()` (`<Windows Temp>\visiowork\spike-s1`).

## Verdict
Partly works — recommended, with the conditions under *Risks*.

## Files
| file | what it is |
|---|---|
| `gen.py` | the generator: clones a template's wave prototypes / writes schematic shapes as page XML, renumbers ids, rewrites `Sheet.<id>!` references, sets only state cells; `docProps/custom.xml` gets `RecalcDocument` |
| `vsdxlib.py`, `bbox.py`, `sub.py`, `probe.py` | XML / cell helpers and small probes |
| `own.ps1` | an own `Visio.InvisibleApp` (pid proven from the main window owner + creation time) with `launch / settle / heal / save / saveas / quit / kill / opencheck / formulas` |
| `vw_spike.ps1`, `harness.py` | the COM layer routed to the spike's own instance; `Own` context manager |
| `ref_build.py` | the reference document through the CURRENT COM path |
| `run_gen.py`, `big_check.py` | generate offline → open → settle / heal → read back → PNG |
| `compare.py` | cell-level comparison of the COM-built and the generated document |
| `live_check.py` | live edits on generated lanes (insert next / previous, set value, delete last, add / delete lane, sweep) |
| `open_read.py` | open an existing .vsdx in an own headless Visio, read it, PNG per page |
| `test_gen.py` | offline checks of the generator (needs the spike template; skipped without it) |

## Timings
| case | COM path | generator | Visio after the generator |
|---|---|---|---|
| small: 1 diagram × 3 lanes × 40 cells + the sync2 schematic | 47.6 s + 11.3 s | 0.45 s | open ≈ 3 s + heal ≈ 7 s |
| large: 2 diagrams × 8 lanes × 150 cells | 3360 s (56 min) | 2.6 s | open / recalc 19.7 s, heal 33 s, SaveAs 4.1 s → ≈ 60 s end to end |

Verification through `com.read` costs ≈ 0.08 s per shape (670–950 s on the large page): read the saved XML instead.

## Equivalence (after one Visio open)
* Small document: three build-history cells differ on page 1 (`SpNeed`, `SpPos`, `SpRow`), none on page 2; the PNG is pixel-identical; the
  read-back model is identical.
* Large document: both diagrams read back equal to the source model. 5721 cell differences, all explained: 0.0001 in of pin drift per
  insert-below in the COM reference, the reference's own stale lane slots (68 of 2400) and the caches derived from them, and build history.
  The generated document has 0 stale slots.
* Live edit on generated lanes (insert next / previous, set value, delete last, add lane, delete lane + sweep): all as expected, no gaps;
  the same check passes on the reference.
* No repair dialog was seen. `AlertResponse = 1` auto-dismisses dialogs, so this is only indirect proof (v0.3.0 opens with the alert
  response unset in a test that fails on any modal).

## Risks
1. Open-time recalculation order is not deterministic: a `SETF` can read a stale cache. The lane's `User.PubPos` depended on
   `LISTMEMBERCOUNT()`, which is briefly 0 while Visio rebuilds its lists, so about half of the opens misplaced a lane. Without that
   dependency 9 of 9 opens were correct (`PATCH = "pubpos"` in `gen.py`; the stencil formula is fixed in v0.3.0).
2. Nested-shape `RecalcDocument` bug: `PinX = Width*0.5` keeps the value of the default 1 in width. Heal after the open (33 s on the large
   page; `own.ps1 heal` re-assigns the xform formulas of every nested shape) or write correct values.
3. Behaviour Visio does outside formulas has to be emulated: container auto-grow, and the page size (without `DrawingSizeType = 3`
   `RecalcDocument` resets the page to printer paper).
4. Undocumented XML / recalculation behaviour may change with a Visio version.
5. Parallel pytest sessions' leak guards killed the spike's instances about six times (fixed in v0.3.0: a session reaps only its own pids).

## Recommended architecture
Python generates offline (stdlib `zipfile` + `ElementTree`) → one headless Visio open (`RecalcDocument`) → heal → audit by reading the XML →
PNG → Visio `SaveAs` (the native file is what is delivered). `wave import`, `schem build`, page add / size move to the generator; COM stays
for opening / saving and for interactive edits of a user's open document. Estimate 4–6 days (edges, spans, groups, title, note, period /
phase; a template .vsdx produced at stencil build; an XML-reading audit; a determinism soak test; the stencil formula change).
