"""Generic candle orchestration; strategies cannot mutate the execution ledger."""
from dataclasses import dataclass
from types import MappingProxyType
from inspect import isgeneratorfunction

from strategy_contract import StrategyContext, ExecutionReceipt, StrategyDecision, read_only, execution_observation
from evaluation_termination import current_policy, EvaluationTerminationState, EvaluationStopped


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

    def run(self, strategy, *, publish_report=True):
        from run_reporting import metadata_session
        with metadata_session():
            result = self.runner.run(strategy, features=self.features, finalize=self.finalize)
        if self.runner.market.get('market_identity'):
            result['market_identity'] = dict(self.runner.market['market_identity'])
        if self.runner.trace is not None:
            result['decision_trace'] = [dict(candle_index=index, timestamp=timestamp,
                action=decision.action, side=decision.side, reason=decision.reason,
                position_id=decision.position_id) for index, timestamp, decision in self.runner.trace]
        if publish_report:
            self.publish_report(strategy, result)
        return result

    def publish_report(self, strategy, result):
        engine = self.runner.engine
        if getattr(engine, 'write_trades', False):
            # Publication happens after finalizers/charts have attached all
            # outputs. Optimizer workers remain result-only, without disk I/O.
            from strategy_adapter import _plain_config_values
            from reporting_job import ReportJob
            config = getattr(strategy, 'config', None)
            if config is not None:
                parameters = _plain_config_values(config)
            else:
                from pathlib import Path
                import json
                path = Path(engine.output_dir) / 'params.json'
                parameters = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
            from strategy_console import report_phase
            report_phase(engine.output_dir)
            ReportJob(engine.output_dir).publish_result(result, parameters,
                excel=getattr(engine, 'write_excel', True),
                trade_rows=getattr(getattr(engine, 'csv_logger', None), 'rows', None),
                market=self.runner.market)


class BacktestRunner:
    def __init__(self, engine, market, *, policy=ExecutionPolicy(), trace=False, termination_policy=None):
        self.engine, self.market, self.policy = engine, market, policy
        engine.bind_market_clock(market)
        self.trace = [] if trace else None
        self.month_end_equity = {}
        self.chart_data = None
        self.termination_policy = termination_policy
        self.termination = None

    def context(self, index):
        return StrategyContext(index, self.market['close_times'][index],
                               self.engine.account_snapshot, self.engine.position_snapshots)

    def record_month(self, index):
        market = self.market
        self.month_end_equity[str(market['open_times'][index])[:7]] = self.engine.marked_equity(
            market['close_prices'][index], market['close_times'][index])

    def run(self, strategy, *, features=None, finalize=None):
        policy = self.termination_policy or current_policy()
        self.termination = EvaluationTerminationState(policy) if policy is not None else None
        try:
            result = self._run(strategy, features=features, finalize=finalize)
        except EvaluationStopped:
            return self._finalize_terminated()
        if self.termination is not None and self.termination.termination_bar is not None:
            result.update(self.termination.metadata(len(self.market['close_prices']),
                len(self.market['close_prices']), censored=False))
        return result

    def _check_termination(self, index, price, timestamp):
        if self.termination is not None and self.termination.observe(
                self.engine.account.max_drawdown, index, timestamp):
            self._termination_mark = index, price, timestamp
            raise EvaluationStopped()

    def _finalize_terminated(self):
        index, price, timestamp = self._termination_mark
        engine = self.engine
        if self.policy.phased_execution:
            returns = [*self.monthly_returns, engine.marked_equity(price, timestamp)/self._month_equity-1
                       if self._month_equity > 0 else 0]
            labels = self.monthly_return_months
        else:
            equity = dict(self.month_end_equity)
            month = str(self.market['open_times'][index])[:7]
            equity[month] = engine.marked_equity(price, timestamp)
            previous, returns = engine.initial_equity, []
            for value in equity.values():
                returns.append(value/previous-1 if previous > 0 else 0)
                previous = value
            labels = list(equity)
        return engine.finalize_account(engine.account, first_balance=engine.initial_equity,
            open_positions=engine.positions, ending_mark_price=price,
            start_time=self.market['open_times'][0], end_time=timestamp,
            monthly_returns=returns, monthly_return_months=labels, accrue_open_costs=True,
            extra_metrics=self.termination.metadata(index+1,len(self.market['close_prices']),censored=True))

    def _run(self, strategy, *, features=None, finalize=None):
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
            context = self.context(i)
            skip_signal = before is not None and before(context) is False
            events = engine.protective_exits(i, market,
                legacy_liquidation=self.policy.legacy_liquidation, tracking=tracking) if engine.positions else ()
            static, dynamic = engine.mark_account(close_prices[i], close_times[i])
            self.last_static, self.last_dynamic = static, dynamic
            if self.chart_data is not None:
                self.chart_data.append([i, static, dynamic])
            if month_end:
                self.record_month(i)
            if self.termination is not None:
                self._check_termination(i, close_prices[i], close_times[i])
            for position, result in events:
                if protective_hook:
                    protective_hook(self.context(i), ExecutionReceipt(self.context(i),
                        read_only(result), position))
            if skip_signal or (events and self.policy.skip_signals_after_protective_exit):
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
                if self.termination is not None:
                    self._check_termination(i+1, market['open_prices'][i+1], open_times[i+1])
                receipt = ExecutionReceipt(self.context(i),
                    read_only(result) if result is not None else None, position,
                    engine.pending_monthly_stop_reason, engine.pending_monthly_stop_value)
        self.record_month(count-1)
        metadata = strategy.on_finish()
        if finalize is not None:
            return finalize(self, metadata)
        previous = engine.initial_equity
        returns = []
        for equity in self.month_end_equity.values():
            returns.append(equity / previous - 1 if previous > 0 else 0)
            previous = equity
        return engine.finalize_account(engine.account, first_balance=engine.initial_equity,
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
        needs_close = getattr(strategy, 'needs_closed_candle', None)
        opening_hook = getattr(strategy, 'on_open', None)
        exit_hook = getattr(strategy, 'on_protective_exit', None)
        ns = market['open_time_ns']
        open_times, close_times = market['open_times'], market['close_times']
        close_prices = market['close_prices']
        self.last_dynamic = engine.initial_equity
        self.monthly_returns, self.monthly_return_months = [], []
        month, month_equity = None, engine.initial_equity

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
                if self.termination is not None:
                    self._check_termination(i, market['open_prices'][i] if at_open else close_prices[i],
                                            open_times[i] if at_open else close_times[i])
                receipt = ExecutionReceipt(observe(i, gap, at_open),
                    execution_observation(result), position,
                    engine.pending_monthly_stop_reason, engine.pending_monthly_stop_value)

        self.last_static = engine.initial_equity
        for i in range(count):
            gap = i > 0 and ns[i] - ns[i-1] != self.policy.interval_ns
            current_month = str(open_times[i])[:7]
            if current_month != month:
                if month is not None:
                    self.monthly_returns.append(self.last_dynamic / month_equity - 1 if month_equity > 0 else 0)
                month, month_equity = current_month, self.last_dynamic
                self.monthly_return_months.append(month)
                self._month_equity = month_equity
            if begin:
                begin(observe(i, gap, True))
            if engine.positions:
                events = engine.phase_exits(i, market, phase='open',
                        gap=gap and self.policy.exit_on_data_gap)
                if self.termination is not None and events:
                    self._check_termination(i, market['open_prices'][i], open_times[i])
                for position, result, details in events:
                    if exit_hook:
                        context = observe(i, gap, True)
                        exit_hook(context, ExecutionReceipt(context, execution_observation(result), position,
                                                           event=read_only(details)))
            if opening_hook and (gap or getattr(strategy, 'opening_work_pending', True)):
                decisions = opening_hook(observe(i, gap, True))
                if decisions is not None:
                    execute(decisions, i, gap, True)
            if engine.positions:
                events = engine.phase_exits(i, market, phase='intrabar')
                if self.termination is not None and events:
                    # phase_exits settles the complete batch before returning.
                    details = events[-1][2]
                    at_open = details.get('execution_phase') == 'open'
                    price = market['open_prices'][i] if at_open else details['reference']
                    self._check_termination(i, price, open_times[i] if at_open else close_times[i])
                for position, result, details in events:
                    if exit_hook:
                        context = observe(i, gap)
                        exit_hook(context, ExecutionReceipt(context, execution_observation(result), position,
                                                           event=read_only(details)))
            self.last_static, self.last_dynamic = engine.mark_account(
                close_prices[i], close_times[i])
            if self.termination is not None:
                self._check_termination(i,close_prices[i],close_times[i])
            if needs_close is not None and not needs_close(i):
                continue
            decisions = strategy.on_candle(StrategyContext(i, close_times[i],
                engine.account_snapshot, engine.position_snapshots,
                None, self.last_dynamic, self.last_static, gap))
            if decisions is not None:
                execute(decisions, i, gap, False)
        self.monthly_returns.append(self.last_dynamic / month_equity - 1 if month_equity > 0 else 0)
        metadata = strategy.on_finish()
        if finalize is not None:
            return finalize(self, metadata)
        return engine.finalize_account(engine.account, first_balance=engine.initial_equity,
            open_positions=engine.positions, ending_mark_price=market['close_prices'][-1],
            start_time=market['open_times'][0], end_time=market['close_times'][-1],
            monthly_returns=self.monthly_returns, monthly_return_months=self.monthly_return_months,
            accrue_open_costs=True, extra_metrics=metadata or {})
