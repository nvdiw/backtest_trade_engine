# Development tools

Reusable audit, benchmark, chart refresh and strategy verification commands live
directly in this directory. Run them from the repository root.

- [Historical phase tools](history/README.md): retained measurement and report scripts.
- [Research-only libraries](research/README.md): optional evidence and parameter-region analysis.

Store new temporary results under `outputs/audits/`, `outputs/benchmarks/` or
`outputs/verification/`. These directories are ignored by Git. Production strategy
code lives in `strategies/`; strategy CLI and reports use shared platform modules.
