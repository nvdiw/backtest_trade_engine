"""Minimal native plugin: open at candle 5, close after `period` candles."""
from pathlib import Path
from dataclasses import asdict
import json

from backtest_execution import BacktestExecution
from backtest_runner import BacktestJob, BacktestRunner
from market_data import MarketDataSource
from runtime_settings import market_selection
from strategy_contract import HOLD, StrategyDecision
from chart_contract import execution_details
from strategy_workspace import claim_output, output_session
from strategies.example.config import (
    build_strategy_config, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PROFILE_SOURCES,
)

IDENTIFIER = 'example_strategy:run'
OUTPUT_SLUG = 'example'
DISPLAY_NAME = 'Example Strategy'
DATA_FILE = Path(__file__).resolve().parents[2] / 'data_candle/btc_1m_data_2025_to_2026.csv'
TIMEFRAME = '1m'


class ExampleStrategy:
    def __init__(self, config):
        self.config = config

    def on_start(self, features):
        self.chart = features.get('chart_state')
        self.events = []

    def record(self, action, context, receipt, position):
        if self.chart is None or receipt.result is None:
            return
        bar = context.index + 1
        result = execution_details(receipt.result)
        price = position.entry_price if action == 'open' else result['close_price']
        timestamp = position.open_time_value if action == 'open' else result['close_time_value']
        tooltip = json.dumps(dict(position=position.to_dict(), execution=result), indent=2, default=str)
        self.events.append(dict(kind=action, side=position.side, bar=bar, price=price,
            execution_time=str(timestamp), reason='example_' + action + '_long',
            signal_bar=context.index, result=result, tooltip=tooltip))
        prefix = position.side + '_' + action
        self.chart[prefix + '_points'].append((bar, price))
        self.chart[prefix + '_reasons'][bar] = tooltip

    def on_candle(self, context):
        # Snapshots are read-only; decisions ask the engine to execute next open.
        if not context.positions and context.index == 5:
            return self.execute(context, StrategyDecision('open', side='long', allocation=.1,
                                                          reason='example_open_long'))
        if context.positions and context.index == 5 + self.config.period:
            position = context.positions[0]
            return self.execute(context, StrategyDecision('close', side='long',
                position_id=position.trade_id, reason='example_close_long'), position)
        return HOLD

    def execute(self, context, decision, position=None):
        receipt = yield decision
        if decision.action == 'open':
            position = receipt.position
        if position is not None:
            self.record(decision.action, context, receipt, position)

    def on_finish(self):
        return {}


create_strategy = ExampleStrategy


def prepare_backtest(config, start=0, end='latest', *, data_file=None,
        timeframe=None, optimize=None, output_dir=None, trace=False,
        use_indicator_warmup=True, indicator_warmup_candles=None, research=False,
        write_excel=False, write_chart=True, show_chart=False, chart_file=None,
        plot_max_candles=500, verbose=False, write_trades=True):
    data_file, timeframe = market_selection(data_file or DATA_FILE, timeframe or TIMEFRAME)
    if end == 'latest':
        end = MarketDataSource(data_file, timeframe).coverage()['end_exclusive']
    market = BacktestExecution.load_market_data(start=start, end=end,
        warmup_candles=0, data_file=data_file, timeframe=timeframe)
    optimizing = config.optimize if optimize is None else optimize
    from strategy_adapter import resolve_strategy
    from strategy_workspace import output_path
    identifier = resolve_strategy(__name__ + ':run').identifier
    output_dir = output_dir or output_path(identifier, 'backtest')
    if not optimizing:
        claim_output(output_dir, identifier, 'backtest')
    engine = BacktestExecution(first_balance=1000, leverage=1, optimize=optimizing,
        verbose=verbose and not optimizing, write_trades=write_trades and not optimizing, write_excel=write_excel,
        output_dir=output_dir, market=market, strategy_name=DISPLAY_NAME)
    engine.start_account(1000)
    render = not optimizing and (write_chart or show_chart or chart_file is not None)
    chart = engine.create_chart_state(optimize=optimizing, enabled=render) if render else None
    runner = BacktestRunner(engine, market, trace=trace)
    runner.chart_data = chart['chart_data'] if render else None

    def finalize(runner, metadata):
        previous, returns = engine.first_balance, []
        for equity in runner.month_end_equity.values():
            returns.append(equity / previous - 1 if previous > 0 else 0)
            previous = equity
        result = engine.finalize_account(engine.account, first_balance=engine.first_balance,
            open_positions=engine.positions, ending_mark_price=market['close_prices'][-1],
            start_time=market['open_times'][0], end_time=market['close_times'][-1],
            monthly_returns=returns, monthly_return_months=list(runner.month_end_equity),
            accrue_open_costs=True, extra_metrics=metadata or {})
        if render:
            from chart_contract import ChartSpec
            from chart_renderer import render_chart
            paths = render_chart(market, ChartSpec(), chart, runner.strategy.events, result, asdict(config),
                chart_file or Path(output_dir) / 'chart.png', plot_max_candles, show_chart)
            result.update(paths)
        return result

    return BacktestJob(runner, {'chart_state': chart}, finalize)


@output_session
def run(tune=None, start=0, end='latest', *, output_dir=None, **options):
    config = build_strategy_config(tune)
    return prepare_backtest(config, start=start, end=end, output_dir=output_dir, **options).run(create_strategy(config))


def main(argv=None):
    from strategies._shared.cli import main as shared_main
    return shared_main(__name__, argv)


if __name__ == '__main__':
    main()
