# visiowork — agent notes

## Privacy: the repo never carries a consumer's design (mandatory)

This repository is public. Its first incarnation was private and grew while drawing one consumer's IP: tests, the CHANGELOG,
skill docs and fixture drawings named that consumer's in-house IP blocks and copied block names from its design. It was
rebuilt from one clean, de-identified commit (2026-12-15). A block name, a module name or a port list says what a team is
building -- treat everything from a consumer repository as private.

- **Never commit anything from a consumer** (its RTL, specs, VCDs, drawings, `out/`, review findings, plan ledgers). Defect
  reports stay in the consumer; a PR describes the defect in general terms ("a comparison page with two IP blocks").
- **Examples, fixtures and test data are made up.** Use neutral names (`pulse_a` / `pulse_b`, `xfer_a`, `pipe_core`,
  `check_unit`, `alarm_hub`, `chip_top`, `PART_A`) or plain signal names (`clk`, `rst_n`, `data`, `s0..`). Never copy a module,
  instance, block or port name from a consumer into the repo, not even "temporarily", and not inside a `.vsdx` / `.vssx`.
- **Mechanical guard:** `tests/unit/test_privacy.py`. Everywhere (CI too): no tracked path under `docs/superpowers/`,
  `.superpowers/`, `out/`, `work/`, `.worktrees/`; images only under `stencil/` and `tests/fixtures/`; no e-mail address but
  placeholders; no `R?_`-prefixed in-house IP name in any tracked text or in the XML inside a drawing. Where a consumer checkout
  exists (`VISIOWORK_CONSUMERS`, ':'-separated, default `../rt-ip-verify`): every module name of its `rtl/*.sv` and every IP
  of its `docs/ip_class.yaml` is derived from the consumer and must appear in no tracked file. The list is never written into
  the repo. Without a consumer that test reports `skipped`, not passed -- run the full `pytest` on a machine that has one before
  every PR.
- Before trusting a change to the guard, plant a consumer name in an untracked file and confirm both layers go red.
- `git add -A` / `git add .` can sweep a consumer file into a commit: stage paths by name.
