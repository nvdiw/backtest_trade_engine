"""Independently audit a saved MA run (no strategy evaluation or retuning)."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd


def audit(directory):
    directory = Path(directory)
    result = json.loads((directory / 'result.json').read_text(encoding='utf-8'))
    params = json.loads((directory / 'params.json').read_text(encoding='utf-8'))
    chart = json.loads((directory / 'chart.data.json').read_text(encoding='utf-8'))
    orders = pd.read_csv(directory / 'trades/data_orders.csv')
    orders = orders[orders['type'] != 'SUMMARY'].copy()
    monthly = pd.read_csv(directory / 'monthly/monthly_equity.csv')
    assert not params['scale_enabled'] and not params['rsi_enabled'], 'Audit scope: main MA positions only'
    assert not result['liquidations'], 'Liquidation-wipe accounting requires its separate audit'
    market = pd.read_csv(result['data_file'])
    market['Open time'] = pd.to_datetime(market['Open time'])
    market['Close time'] = pd.to_datetime(market['Close time'])
    market = market[(market['Open time'] >= result['backtest_start']) &
                    (market['Open time'] < result['backtest_end_exclusive'])].reset_index(drop=True)
    assert len(market) == len(chart['times'])
    assert not market['Open time'].duplicated().any()
    assert (market['Open time'].diff().dropna() == pd.Timedelta(minutes=15)).all()
    assert np.isfinite(market[['Open', 'High', 'Low', 'Close', 'Volume']]).all().all()
    assert (market[['Open', 'High', 'Low', 'Close']] > 0).all().all()
    assert list(pd.to_datetime(chart['times'])) == list(market['Open time'])
    assert len(orders) == orders['trade_id'].nunique() == result['closed_trades']
    assert int((orders['profit'] > 0).sum()) == result['wins']
    assert int((orders['profit'] < 0).sum()) == result['losses']
    assert int((orders['side'] == 'LONG').sum()) == result['long_trades']
    assert int((orders['side'] == 'SHORT').sum()) == result['short_trades']
    assert math.isclose(float(orders['profit'].sum()) + result['unrealized_profit'], result['total_profit'], abs_tol=2e-6)
    events = chart['events']
    trace = result.get('decision_trace')
    assert trace is not None, 'Enable native --trace for next-open decision verification'
    assert len(events) == len(trace)
    opened = {event['trade_id']: event for event in events if event['kind'] == 'open'}
    closed = {event['trade_id']: event for event in events if event['kind'] == 'close'}
    assert len(opened) + len(closed) == len(events)
    assert set(closed) == set(orders['trade_id']) and set(closed) <= set(opened)
    assert len(opened) - len(closed) == result['open_positions']
    slip, fee_rate, funding_rate = (params[k] for k in ('slippage_rate', 'fee_rate', 'funding_rate_per_8h'))
    for event, decision in zip(events, trace):
        assert event['reason'] == 'ma_strategy'
        assert (event['kind'], event['side']) == (decision['action'], decision['side'])
        assert event['bar'] == decision['candle_index'] + 1
        row = market.iloc[event['bar']]
        assert pd.Timestamp(event['execution_time']) == row['Open time']
        increase = (event['side'] == 'long') == (event['kind'] == 'open')
        assert math.isclose(event['price'], row['Open'] * (1 + slip if increase else 1 - slip), rel_tol=1e-12)
    indicator_checks = {}
    for name, values in {**chart['overlays'], **chart['indicators']}.items():
        array = np.array(values, dtype=float)
        assert len(array) == len(market) and np.isfinite(array).all(), name
        if any(key in name for key in ('EMA', 'MA', 'atr')):
            assert (array > 0).all(), name
        indicator_checks[name] = dict(nonfinite=int((~np.isfinite(array)).sum()),
                                     zeros=int((array == 0).sum()), distinct=len(np.unique(array)))
    equity = np.full(len(market), float(result['initial_balance']))
    static = equity.copy()
    raw_close = market['Close'].to_numpy()
    close_ns = market['Close time'].astype('int64').to_numpy()
    settled_orders = orders.set_index('trade_id').to_dict('index')
    totals = dict(entry_fees=0., exit_fees=0., funding_fixed_proxy=0., gross_closed_profit=0.)
    for identity, entry in opened.items():
        start = entry['bar']
        end = closed[identity]['bar'] if identity in closed else len(market)
        position = entry['position']
        size = position['position_size']
        entry_price = entry['price']
        sign = 1 if entry['side'] == 'long' else -1
        entry_notional = size * entry_price
        entry_fee = entry_notional * fee_rate
        age_hours = (close_ns[start:end] - pd.Timestamp(entry['execution_time']).value) / 3.6e12
        accrued_funding = entry_notional * funding_rate * np.maximum(0, np.ceil(age_hours / 8 - 1e-12))
        equity[start:end] += sign * size * (raw_close[start:end] - entry_price) - entry_fee - accrued_funding
        if identity not in closed:
            continue
        exit = closed[identity]
        order = settled_orders[identity]
        hours = (pd.Timestamp(exit['execution_time']) - pd.Timestamp(entry['execution_time'])).total_seconds() / 3600
        funding = entry_notional * funding_rate * max(0, math.ceil(hours / 8 - 1e-12))
        exit_fee = size * exit['price'] * fee_rate
        fees = entry_fee + exit_fee + funding
        gross = sign * size * (exit['price'] - entry_price)
        assert math.isclose(fees, order['fee_paid'], rel_tol=1e-10, abs_tol=1e-8)
        assert math.isclose(gross - fees, order['profit'], rel_tol=1e-10, abs_tol=1e-8)
        equity[end:] += gross - fees
        static[end:] += gross - fees
        totals['entry_fees'] += entry_fee
        totals['exit_fees'] += exit_fee
        totals['funding_fixed_proxy'] += funding
        totals['gross_closed_profit'] += gross
    saved = np.array(chart['equity'], float)
    np.testing.assert_allclose(equity, saved[:, 2], rtol=1e-11, atol=2e-8)
    np.testing.assert_allclose(static, saved[:, 1], rtol=1e-11, atol=2e-8)
    assert math.isclose(equity[-1], result['final_balance'], abs_tol=1e-6)
    dd = float(np.min((equity / np.maximum.accumulate(equity) - 1) * 100))
    assert math.isclose(dd, result['maximum_drawdown'], abs_tol=1e-6)
    month_ends = pd.Series(equity).groupby(market['Open time'].dt.to_period('M')).last()
    np.testing.assert_allclose(month_ends.to_numpy(), monthly['closing_equity'], rtol=1e-11)
    np.testing.assert_allclose(monthly['net_return_percent'].to_numpy() / 100, result['monthly_returns'], rtol=1e-11)
    assert math.isclose(result['initial_balance'] * np.prod(1 + monthly['net_return_percent'].to_numpy() / 100),
                        result['final_balance'], abs_tol=1e-6)
    return dict(status='passed', strategy_evaluations_in_audit=0, run=str(directory),
                data_sha256=hashlib.sha256(Path(result['data_file']).read_bytes()).hexdigest(),
                candles=len(market), trades=len(orders), fills=len(events), open_positions=result['open_positions'],
                max_equity_error=float(np.max(np.abs(equity - saved[:, 2]))),
                reconstructed_drawdown=dd, indicator_checks=indicator_checks, **totals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if not args.output.resolve().is_relative_to((root / 'outputs').resolve()):
        parser.error('Audit output must be beneath this repository outputs directory')
    result = audit(args.run)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k != 'indicator_checks'}, indent=2))


if __name__ == '__main__':
    main()
