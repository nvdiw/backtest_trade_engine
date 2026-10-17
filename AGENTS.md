# Workspace instructions

## Test and research output locations

- Save every generated backtest, optimization, research comparison, report,
  chart, checkpoint and run log beneath this repository's `outputs/` directory.
  This applies to ad hoc agent experiments as well as normal CLI runs.
- Use `outputs/<strategy>/<campaign>/` for strategy studies. The existing MA
  final studies are in `outputs/ma/final test/`; important studies are in
  `outputs/ma/important/`. Do not recreate `final test/` at the repository root.
- Redirect development test logs to `outputs/verification/` and benchmarks or
  audits to their corresponding subdirectories under `outputs/`.
- For local Windows test runs, set process-local `TEMP` and `TMP` to the absolute
  path of a short directory such as `outputs/_tmp/` before launching Python.
  Deep temporary roots can break Windows cleanup of hashed audit paths. Keep
  run logs in `outputs/verification/`; do not change system-wide settings.
- `best/` contains parameter exports, not experiment runs or report bundles.
  Source code, test fixtures, documentation and input market data retain their
  normal locations; they are not generated run output.
- Preserve frozen protocols, parameter files, result evidence and source hashes
  when organizing completed studies. Record relocations separately rather than
  rewriting historical provenance. Check old runners' path assumptions before
  using a relocated study again; all new writes must use its current location
  under `outputs/`.
