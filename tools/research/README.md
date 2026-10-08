# Research-only libraries

The phase-specific evidence, region, accumulation and independent OOS libraries
are retained here because historical research commands and their explicit `.pyw`
tests still depend on them. They are separate from production strategy execution.

Their historical module identities are loaded explicitly by
`phase9_research/bootstrap.pyw`. Run the public research commands from the
repository root through `tools/history/`; do not import these libraries as native
strategy plugins.
