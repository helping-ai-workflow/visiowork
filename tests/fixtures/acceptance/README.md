# Acceptance materials (toggle pulse synchronizer example)

Everything here is written from scratch for this repository (generic textbook circuit, no third-party code).

| file | role |
|---|---|
| `rtl/` | the example RTL: `pulse_sync_example` (top) = `pulse_sync_tx` (toggle FF in clk_a) + `pulse_sync_rx` (`pulse_sync_chain` synchronizer, previous-value FF, XOR edge detect in clk_b); parameters `SYNC_STAGES=2`, `RESET_VALUE=1` |
| `tb.sv` | testbench: clk_a 10 ns, clk_b half period `+HB`, `+Tn` = pulse times, power-on reset 0.5-22 ns, counts `pulse_b` |
| `gen_vcd.py` | Verilator build + P1-P2 runs -> VCD (the VCD itself is the product); `T_START_PS=500` |
| `model.py`, `gen_wavedrom.py` | ideal event model of the circuit + conversion of W1-W7 to WaveDrom through visiowork's own quantizer (reset windows snapped to the clock grids) |
| `schem.yaml` | schematic spec (u_tx / u_rx containers; two discrete SyncStage FFs = the RTL `u_sync` chain) |
| `style.py` | look of the W / P pages: lane colours, groups, title, note |
| `proof.py`, `deliver.py` | the shared 8-page build; `deliver.py` builds it in an own headless instance and `SaveAs`es the new `pulse_sync_example_proof.vsdx` once |
| `plain_pages.py` | page 2 (toggle state diagram) and page 3 (reset table), plain shapes |
| `schem_only.py` | dev tool: builds and lints only page 1, exports the PNG |
| `MANUAL-CHECK.md` | user-driven checklist (results blank) |

Yosys elaboration: ints via `--param SYNC_STAGES=2 --param RESET_VALUE=1`, top `pulse_sync_example`.
