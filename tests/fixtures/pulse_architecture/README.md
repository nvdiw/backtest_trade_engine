Frozen before editing Pulse execution or its sizing/search contracts.

`baseline.json.gz` contains all original result fields and event traces for the
14 deterministic scenarios in `tests/pulse_parity_support.py`. Its input SHA-256
is stored in the payload. Tests generate the input, never the expected results.

Cases cover both directions, targets, trailing/breakeven stops, failed breakouts,
stagnation, trend exits, confirmation/retests, daily controls, margin/risk sizing,
funding, gaps/liquidation and the existing higher-timeframe signal mode. They
span a month boundary. High-leverage cases already use 0.20, so this oracle
isolates architectural parity from the intentional allocation change.

Additional existing Pulse tests cover exact opening versus intrabar ordering,
next-open revalidation and future-data mutation. The local pre-edit source and
real-market baselines are archived under `outputs/pulse/contract_migration`.

`protection.json.gz` adds six scenarios captured from that archived old source:
long and short gap liquidation, gap stop, and entry-bar stop. The two liquidation
cases each realize one liquidation; the initial 14 scenarios realized none.
Together the two fixtures verify exact parity across 20 deterministic scenarios.
