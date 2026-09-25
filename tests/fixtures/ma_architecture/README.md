# Frozen MA architecture oracle

`baseline.json.gz` was captured **before implementation changes**, using
`tools/freeze_ma_baseline.py`. It stores the pre-migration MA source SHA-256,
deterministic CSV SHA-256, all recorded open/close/liquidation events (including
full financial results and closed-position state), and complete result mappings.
The JSON was compressed losslessly afterward; no expected numerical value was
changed. The test excludes only the temporary data directory from equality.

Five cases exercise ordinary execution, scale entries, monthly controls,
liquidation and independent directional settings. They span three months,
contain long and short trades, and include fees, slippage and funding.

`annotations.json.gz` adds detailed entry/exit/scale/liquidation reason text,
chart event coordinates and equity series. It was captured from the archived
pre-migration source after verifying its bytes against `source_sha256` in the
original oracle. Rendering and trade-file output are disabled during capture.
This supplementary oracle verifies descriptive signal reasons as well as
canonical financial events.

Tests read these artifacts; they never regenerate them. The capture utility
refuses to overwrite an existing baseline. Deliberate future strategy behavior
changes require an explicit oracle review, not weaker assertions.
