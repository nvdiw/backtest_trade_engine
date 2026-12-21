"""Replay a sealed schedule on a single native Pressure ledger, including pending work."""
from collections import defaultdict
from dataclasses import replace
import hashlib
import math

import numpy as np

from optimizer_monthly import digest
from strategies.pressure import strategy as engine
from strategies.pressure.features import prepare_pressure


class ScheduledPressure(engine.PressureStrategy):
    """Apply a new model only at a flat bar start without any unfinished setup."""

    def __init__(self, initial, schedule):
        super().__init__(initial)
        self.schedule = schedule
        self.switches = {}
        self.boundaries = {}
        self.deferred = None

    def state(self):
        return dict(active=bool(self.active), waiting=bool(self.waiting),
                    pending=bool(self.pending), pending_exit=bool(self.pending_exit),
                    underwater=dict(self.side_underwater))

    def on_start(self, features):
        super().on_start(features)
        self.marks = np.empty(len(self.market['close_prices']))
        self.current_month = None

    def on_bar_start(self, context):
        month = str(context.timestamp)[:7]
        if context.index:
            self.marks[context.index - 1] = context.equity
        if month != self.current_month:
            if self.current_month:
                self.boundaries[self.current_month] = self.state()
            self.current_month = month
            self.deferred = self.schedule[month]
        cfg = self.deferred
        if cfg is None or context.positions or self.active or self.waiting or self.opening_work_pending:
            return
        if cfg != self.config:
            indicators = prepare_pressure(self.market, cfg, engine.CANDLE_INTERVAL_NS)
            self.configure_rules(cfg)
            self.f = indicators
            self.candidate_mask = np.logical_or.reduce(
                [self.f[f'{side}_entry_candidate'] for side in self.sides])
        self.switches[month] = str(context.timestamp)
        self.deferred = None

    def on_finish(self):
        self.boundaries[self.current_month] = self.state()
        return super().on_finish()


def replay(data, start, end, schedule):
    """Reconstruct the ledger from inception. Never synthesize month-end fills."""
    configs = {month: replace(engine.build_strategy_config(params), optimize=True)
               for month, params in schedule.items()}
    initial = next(iter(configs.values()))
    fixed = ('balance', 'trade_amount_percent', 'leverage', 'position_notional', 'size_from_equity',
             'fee_rate', 'slippage_rate', 'funding_rate_per_8h', 'enable_long', 'enable_short',
             'execution_model', 'volume_filter', 'side_drawdown_trigger_pct', 'side_drawdown_size_factor')
    if any(getattr(c, k) != getattr(initial, k) for c in configs.values() for k in fixed):
        raise ValueError('A schedule cannot alter account settings or direction switches')
    job = engine.prepare_backtest(initial, start, end, timeframe='15m', data_file=data,
                                  trace=True, write_chart=False, write_excel=False, write_trades=False)
    strategy = ScheduledPressure(initial, configs)
    result = job.run(strategy, publish_report=False)
    if list(result['monthly_return_months']) != list(schedule):
        raise ValueError('Missing or out-of-order calendar month')
    strategy.marks[-1] = job.runner.last_dynamic
    trades = defaultdict(list)
    times = job.runner.market['open_times']
    for event in result['events']:
        # A fill reported at 00:00 can belong to the preceding intrabar close.
        month = str(times[event['bar']])[:7]
        trades[month].append(dict(kind=event['kind'], side=event['side'], id=event['trade_id'],
                                  time=event['execution_time'], price=event['price'], bar=event['bar'],
                                  reason=event['reason'], profit=(event.get('result') or {}).get('profit')))
    groups = defaultdict(list)
    for i, t in enumerate(times):
        groups[str(t)[:7]].append(i)
    opening = initial.balance
    rows = []
    for (month, indexes), change in zip(groups.items(), result['monthly_returns'], strict=True):
        marks = strategy.marks[indexes]
        ending = float(marks[-1])
        if not math.isclose(opening * (1 + change), ending, abs_tol=1e-6):
            raise ValueError(f'Equity mismatch in {month}')
        closed = [t for t in trades[month] if t['kind'] == 'close']
        rows.append(dict(month=month, start_equity=opening, end_equity=ending, percent=change*100,
                         trades=len(closed), events=trades[month], params_hash=digest(schedule[month]),
                         activated=strategy.switches.get(month), state=strategy.boundaries[month],
                         marks_sha256=hashlib.sha256(marks.tobytes()).hexdigest()))
        opening = ending
    if not math.isclose(opening, result['final_balance'], abs_tol=1e-6) or (
            sum(row['trades'] for row in rows) != result['closed_trades']):
        raise ValueError('Continuous ledger failed to reconcile')
    metrics = {k: result[k] for k in ('total_profit_percent','total_profit','maximum_drawdown',
        'closed_trades','long_profit','short_profit','long_trades','short_trades','open_positions',
        'total_fees','monthly_full_observed_months','monthly_full_positive_months','final_balance')}
    return dict(rows=rows, metrics=metrics)
