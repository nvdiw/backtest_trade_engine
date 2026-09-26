"""Generic candle orchestration; strategies cannot mutate the execution ledger."""
from dataclasses import dataclass
from types import MappingProxyType
from inspect import isgeneratorfunction

from strategy_contract import StrategyContext, ExecutionReceipt, StrategyDecision, read_only, execution_observation


@dataclass(frozen=True, slots=True)
class ExecutionPolicy:
    legacy_liquidation: bool = False
    skip_signals_after_protective_exit: bool = True
    phased_execution: bool = False
    exit_on_data_gap: bool = False
    interval_ns: int = 0


@dataclass(slots=True)
class BacktestJob:
    runner: 'BacktestRunner'
    features: dict | None = None
    finalize: object = None

    def run(self, strategy):
        return self.runner.run(strategy, features=self.features, finalize=self.finalize)


class BacktestRunner:
    def __init__(self, engine, market, *, policy=ExecutionPolicy(), trace=False):
        self.engine, self.market, self.policy = engine, market, policy
        engine.bind_market_clock(market)
        self.trace = [] if trace else None
        self.month_end_equity = {}
        self.chart_data = None

    def context(self, index):
        return StrategyContext(index, self.market['close_times'][index],
                               self.engine.account_snapshot, self.engine.position_snapshots)

    def record_month(self, index):
        market = self.market
        self.month_end_equity[str(market['open_times'][index])[:7]] = self.engine.marked_equity(
            market['close_prices'][index], market['close_times'][index])

    def run(self, strategy, *, features=None, finalize=None):
        self.strategy = strategy
        if self.policy.phased_execution:
            return self._run_phased(strategy, features=features, finalize=finalize)
        engine, market = self.engine, self.market
        strategy.on_start(MappingProxyType(features or {}))
        before = getattr(strategy, 'before_candle', None)
        protective_hook = getattr(strategy, 'on_protective_exit', None)
        tracking = getattr(strategy, 'position_metadata', None)
        streams_decisions = isgeneratorfunction(strategy.on_candle)
        count = len(market['close_prices'])
        open_times, close_times = market['open_times'], market['close_times']
        close_prices = market['close_prices']
        if count == 0:
            raise ValueError('backtest requires at least one candle')
        for i in range(count):
            month_end = i == count-1 or str(open_times[i])[:7] != str(open_times[i+1])[:7]
            if month_end:
                self.record_month(i)
            static, dynamic = engine.mark_account(close_prices[i], close_times[i])
            self.last_static, self.last_dynamic = static, dynamic
            if self.chart_data is not None:
                self.chart_data.append([i, static, dynamic])
            context = StrategyContext(i, close_times[i], engine.account_snapshot, engine.position_snapshots)
            if before is not None and before(context) is False:
                continue
            events = engine.protective_exits(i, market,
                legacy_liquidation=self.policy.legacy_liquidation, tracking=tracking) if engine.positions else ()
            for position, result in events:
                if protective_hook:
                    protective_hook(self.context(i), ExecutionReceipt(self.context(i),
                        read_only(result), position))
            if events and self.policy.skip_signals_after_protective_exit:
                if month_end:
                    self.record_month(i)
                continue
            if i + 1 >= count:
                continue
            decisions = strategy.on_candle(self.context(i) if events else context)
            if decisions is None:
                continue
            if not streams_decisions:
                if isinstance(decisions, StrategyDecision):
                    decisions = iter((decisions,))
                elif not hasattr(decisions, 'send'):
                    decisions = iter(decisions)
            receipt = None
            while True:
                try:
                    decision = decisions.send(receipt) if streams_decisions or hasattr(decisions, 'send') else next(decisions)
                except StopIteration:
                    break
                if self.trace is not None:
                    self.trace.append((i, str(market['close_times'][i]), decision))
                result, position = engine.execute_decision(decision, i, market)
                receipt = ExecutionReceipt(self.context(i),
                    read_only(result) if result is not None else None, position,
                    engine.pending_monthly_stop_reason, engine.pending_monthly_stop_value)
        self.record_month(count-1)
        metadata = strategy.on_finish()
        if finalize is not None:
            return finalize(self, metadata)
        previous = engine.first_balance
        returns = []
        for equity in self.month_end_equity.values():
            returns.append(equity / previous - 1 if previous > 0 else 0)
            previous = equity
        return engine.finalize_account(engine.account, first_balance=engine.first_balance,
            open_positions=engine.positions, ending_mark_price=market['close_prices'][-1],
            start_time=market['open_times'][0], end_time=market['close_times'][-1],
            monthly_returns=returns, monthly_return_months=list(self.month_end_equity),
            accrue_open_costs=True, extra_metrics=metadata or {})

    def _run_phased(self, strategy, *, features=None, finalize=None):
        """Explicit opening/closed-candle clock for queued, revalidated orders.

        on_bar_start observes the previous close's equity. on_open sees only
        opening observations; on_candle sees the completed bar, including the
        final bar. Stop updates from on_candle are effective on the next bar.
        """
        engine, market = self.engine, dict(self.market)
        # NumPy-backed input stays zero-copy while scalar execution avoids
        # repeatedly allocating NumPy scalar objects in the candle hot loop.
        # Preserve the input opening scalar type in ledger calculations: Python
        # and NumPy sums have different floating-point accumulation semantics.
        for key in ('high_prices', 'low_prices', 'close_prices', 'open_time_ns'):
            try:
                market[key] = memoryview(market[key]).toreadonly()
            except TypeError:  # Public callers can also supply Python sequences.
                pass
        count = len(market['close_prices'])
        if count == 0:
            raise ValueError('backtest requires at least one candle')
        strategy.on_start(MappingProxyType(features or {}))
        begin = getattr(strategy, 'on_bar_start', None)
        opening_hook = getattr(strategy, 'on_open', None)
        exit_hook = getattr(strategy, 'on_protective_exit', None)
        ns = market['open_time_ns']
        open_times, close_times = market['open_times'], market['close_times']
        close_prices = market['close_prices']
        self.last_dynamic = engine.first_balance
        self.monthly_returns, self.monthly_return_months = [], []
        month, month_equity = None, engine.first_balance

        def observe(i, gap, at_open=False):
            return StrategyContext(i, market['open_times' if at_open else 'close_times'][i],
                engine.account_snapshot, engine.position_snapshots,
                None, self.last_dynamic, self.last_static, gap)

        def execute(decisions, i, gap, at_open):
            if decisions is None:
                return
            stream = hasattr(decisions, 'send')
            if isinstance(decisions, StrategyDecision):
                decisions = iter((decisions,))
            elif not stream:
                decisions = iter(decisions)
            receipt = None
            while True:
                try:
                    decision = decisions.send(receipt) if stream else next(decisions)
                except StopIteration:
                    break
                if not at_open and decision.action in ('open', 'close', 'scale'):
                    raise ValueError('phased strategies queue orders for on_open; on_candle may update stops')
                if self.trace is not None:
                    self.trace.append((i, str(observe(i, gap, at_open).timestamp), decision))
                result, position = engine.execute_decision(decision, i, market, at_open=at_open)
                receipt = ExecutionReceipt(observe(i, gap, at_open),
                    execution_observation(result), position)

        self.last_static = engine.first_balance
        for i in range(count):
            gap = i > 0 and ns[i] - ns[i-1] != self.policy.interval_ns
            current_month = str(open_times[i])[:7]
            if current_month != month:
                if month is not None:
                    self.monthly_returns.append(self.last_dynamic / month_equity - 1 if month_equity > 0 else 0)
                month, month_equity = current_month, self.last_dynamic
                self.monthly_return_months.append(month)
            if begin:
                begin(observe(i, gap, True))
            if engine.positions:
                for position, result, details in engine.phase_exits(i, market, phase='open',
                        gap=gap and self.policy.exit_on_data_gap):
                    if exit_hook:
                        context = observe(i, gap, True)
                        exit_hook(context, ExecutionReceipt(context, execution_observation(result), position,
                                                           event=read_only(details)))
            if opening_hook and (gap or getattr(strategy, 'opening_work_pending', True)):
                decisions = opening_hook(observe(i, gap, True))
                if decisions is not None:
                    execute(decisions, i, gap, True)
            if engine.positions:
                for position, result, details in engine.phase_exits(i, market, phase='intrabar'):
                    if exit_hook:
                        context = observe(i, gap)
                        exit_hook(context, ExecutionReceipt(context, execution_observation(result), position,
                                                           event=read_only(details)))
            self.last_static, self.last_dynamic = engine.mark_account(
                close_prices[i], close_times[i])
            decisions = strategy.on_candle(StrategyContext(i, close_times[i],
                engine.account_snapshot, engine.position_snapshots,
                None, self.last_dynamic, self.last_static, gap))
            if decisions is not None:
                execute(decisions, i, gap, False)
        self.monthly_returns.append(self.last_dynamic / month_equity - 1 if month_equity > 0 else 0)
        metadata = strategy.on_finish()
        if finalize is not None:
            return finalize(self, metadata)
        return engine.finalize_account(engine.account, first_balance=engine.first_balance,
            open_positions=engine.positions, ending_mark_price=market['close_prices'][-1],
            start_time=market['open_times'][0], end_time=market['close_times'][-1],
            monthly_returns=self.monthly_returns, monthly_return_months=self.monthly_return_months,
            accrue_open_costs=True, extra_metrics=metadata or {})
