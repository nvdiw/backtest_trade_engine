# MA directional state correction (2026-10-17)

These frozen regression captures cover ordinary, scale, monthly RSI, liquidation,
and asymmetric-direction scenarios after removing two reproduced state leaks:

- Equal Long/Short parameter values no longer alias cross/RSI/cooldown state.
- Only a close receipt with `cooldown_triggered` updates its own side's cooldown.
  Opening or liquidating another direction cannot inherit a stale account value.

The original `../ma_architecture` captures are preserved as historical evidence.
They intentionally encode the old shared-state behavior and are no longer the
expected signal sequence for symmetric configurations. The corrected captures
also include the already-tested marked-equity accounting correction.

Fixtures are never regenerated during tests. Independent behavioral regressions
in `test_ma_directional_state.py` reproduce the original failures without using
these captures. Hand-derived ledger tests remain the financial-arithmetic oracle.

Financial inputs and their SHA are unchanged. `baseline.json.gz` preserves the
original financial-result field scope; additional optimizer/report diagnostics
are tested separately. All execution event fields, including cooldown receipts,
and all detailed chart/annotation events are captured.
