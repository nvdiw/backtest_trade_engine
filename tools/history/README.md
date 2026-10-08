# Historical phase tools

These scripts supported the original phase-specific audits and measurements.
They are retained for reference and reproducibility, separate from reusable tools.
They are not part of normal backtests, optimizer execution or the default test suite.

Run a script from the repository root, for example:

```sh
python tools/history/research_phase9.pyw --help
```

Old local benchmark snapshots, test logs and generated phase outputs have been
removed. Scripts that consume those artifacts require a newly supplied/generated
baseline or dataset. Their source and documented methodology remain available;
checked-in regression fixtures remain in `tests/fixtures/`.

Phase 9/10 research helpers live in `tools/research/`. Historical reports and
measurement records live in `docs/history/`.
