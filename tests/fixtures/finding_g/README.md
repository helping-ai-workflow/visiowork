# Finding G comparison set (PR #10)

Same generic WaveDrom input (3 lanes + span), only the build path differs:

| file | built with |
|---|---|
| `com.vsdx` | page 12 x 5 in + the `wave_ops` of `wave import` applied through the COM backend (own headless instance; same ops as `--via com`, unit 0.3, origin 1.0,3.6) |
| `gen.vsdx` | `page add --name timing --width 12 --height 5` + `wave import` (default `--via vsdx`, finalized) |
| `com_ins.vsdx`, `gen_ins.vsdx` | a copy of each after the real-UI harness `h.ps1 -DocPath <copy> -Steps "ins:1:above;save"` (fails=0 on both) |

Finding G shows on the generated document only at the click AFTER the insert (`ins:1:above;del:3`): a click on the name of a lane
that moved down selects the lane below. `python3 -m visiowork.vsdx.compare com_ins.vsdx gen_ins.vsdx` gives the same 12 cell
differences as `com.vsdx` vs `gen.vsdx` (page name / size, lane #19 SpNeed/SpPos/SpRow build history, spawner copies #42/#43
formula sheet references) and none on the lane bodies, blocks or edges — so the difference is not in the cell table.
