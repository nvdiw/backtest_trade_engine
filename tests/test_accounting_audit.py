"""Independent counterexamples found while auditing shared strategy reports."""
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from backtest_execution import BacktestExecution
from backtest_runner import BacktestRunner, ExecutionPolicy
from monthly_reporting import monthly_report
from strategy_contract import StrategyDecision
from trade_csv_logger import TradeCSVLogger
from trade_engine import AccountState, Position, TradeEngine


def candles(prices):
    times = [f'2025-01-01 0{i}:00:00' for i in range(len(prices))]
    return dict(open_prices=prices, close_prices=prices, high_prices=prices,
                low_prices=prices, open_times=times, close_times=times,
                open_time_ns=[1735689600000000000 + i * 3600000000000 for i in range(len(prices))])


class FlatStrategy:
    def on_start(self, features):
        pass

    def on_candle(self, context):
        return None

    def on_finish(self):
        return {}


class AccountingAuditTests(unittest.TestCase):
    def test_monthly_account_profit_does_not_depend_on_exit_reason(self):
        for side, close in [('long', 110.), ('short', 90.)]:
            values = []
            for reason in ['custom_plugin_exit', 'rsi_ma_strategy']:
                logger = TradeCSVLogger(write_excel=False)
                engine = TradeEngine(optimize=True, verbose=False, fee_rate=.001, csv_logger=logger)
                account = AccountState(1000.)
                method = engine.open_long if side == 'long' else engine.open_short
                opened = method(0, [100.], ['2025-01-01'], account, trade_amount_percent=.1, leverage=2)
                position = Position.from_open_result(opened, trade_id='opaque', side=side,
                    entry_index=0, high_price=100., low_price=100., reason='custom_plugin_entry')
                engine.close_at_reference(position, account, close, '2025-01-02', reason=reason)
                values.append((account.balance, account.profit_percent_per_month,
                               logger.rows[0]['profit_percent_per_month']))
            self.assertEqual(values[0], values[1], side)
            self.assertAlmostEqual(values[1][1], 1.958 if side == 'long' else 1.962)

    def test_closing_one_tranche_keeps_the_other_tranches_marked_profit(self):
        for side, mark in [('long', 110.), ('short', 90.)]:
            logger = TradeCSVLogger(write_excel=False)
            engine = BacktestExecution(optimize=True, verbose=False, csv_logger=logger)
            engine.start_account(1000.)
            market = candles([100., 100., mark, mark])
            for _ in range(2):
                engine.execute_decision(StrategyDecision('open', side=side, allocation=.1), 0, market)
            engine.mark_account(mark, market['open_times'][2])
            engine.execute_decision(StrategyDecision('close', position_id=engine.positions[0].trade_id), 1, market)
            # Two quantities of 1; each gains 10, whether one is still open or both settle.
            self.assertEqual(logger.rows[0]['total_assets'], 1020.)
            self.assertAlmostEqual(engine.account.profit_percent_per_month, 2.)
            self.assertEqual(engine.account.max_drawdown, 0.)

    def test_other_open_entry_fees_are_included_in_settlement_equity(self):
        logger = TradeCSVLogger(write_excel=False)
        engine = BacktestExecution(optimize=True, verbose=False, fee_rate=.001, csv_logger=logger)
        engine.start_account(1000.)
        market = candles([100., 100., 110., 110.])
        for _ in range(2):
            engine.execute_decision(StrategyDecision('open', side='long', allocation=.1, leverage=2), 0, market)
        engine.mark_account(110., market['open_times'][2])
        engine.execute_decision(StrategyDecision('close', position_id=engine.positions[0].trade_id), 1, market)
        # Gross 40, settled fees .42, open entry liability .20; no synthetic exit fee.
        self.assertAlmostEqual(logger.rows[0]['total_assets'], 1039.38)
        self.assertAlmostEqual(engine.marked_equity(110., market['open_times'][2]), 1039.38)

    def test_initial_savings_are_capital_and_not_profit_in_both_runners(self):
        for phased in [False, True]:
            engine = BacktestExecution(optimize=True, verbose=False)
            engine.start_account(1000., saved=200.)
            result = BacktestRunner(engine, candles([100.] * 4),
                policy=ExecutionPolicy(phased_execution=phased, interval_ns=3600000000000)).run(FlatStrategy())
            self.assertEqual(result['initial_balance'], 1200.)
            self.assertEqual(result['final_balance'], 1200.)
            self.assertEqual(result['total_profit'], 0.)
            self.assertEqual(result['total_profit_percent'], 0.)
            self.assertEqual(result['monthly_returns'], [0.])
            self.assertEqual(result['underwater_time_ratio'], 0.)

    def test_strategy_extensions_cannot_replace_calculated_financial_metrics(self):
        for key, value in [('final_balance', 999999), ('total_profit_percent', 999),
                           ('score', 999), ('monthly_returns', [99.])]:
            with self.subTest(key=key):
                engine = TradeEngine(optimize=True, verbose=False)
                with self.assertRaisesRegex(ValueError, 'reserved|calculated'):
                    engine.finalize_account(AccountState(1000.), first_balance=1000.,
                        ending_mark_price=100., start_time='2025-01-01', end_time='2025-02-01',
                        monthly_returns=[0.], extra_metrics={key: value})

    def test_duplicate_month_labels_do_not_silently_overwrite_evidence(self):
        with self.assertRaisesRegex(ValueError, 'duplicate|unique'):
            monthly_report('2025-01-01', '2025-03-01', [.1, -.5], month_labels=['2025-01', '2025-01'])

    def test_repeated_finalization_does_not_add_equity_observations(self):
        engine = TradeEngine(optimize=True, verbose=False)
        account = AccountState(1000.)
        arguments = dict(first_balance=1000., ending_mark_price=100., start_time='2025-01-01',
                         end_time='2025-02-01', monthly_returns=[0.])
        self.assertEqual(engine.finalize_account(account, **arguments),
                         engine.finalize_account(account, **arguments))

    def test_mismatched_month_labels_do_not_silently_drop_returns(self):
        with self.assertRaisesRegex(ValueError, 'length|align|number'):
            monthly_report('2025-01-01', '2025-03-01', [.1, -.5], month_labels=['2025-01'])

    def test_excel_monthly_analysis_handles_mixed_timestamp_precision(self):
        logger = TradeCSVLogger()
        logger.rows = [dict(trade_id='opaque1', type='LONG', profit=10., fee_paid=1.,
                            open_time='2025-01-01', close_time='2025-01-02 00:00:00'),
                       dict(trade_id='opaque2', type='SHORT', profit=-2., fee_paid=.5,
                            open_time='2025-01-01', close_time='2025-01-02 00:01:00.000000')]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'trades.csv'
            logger.save_csv(first_balance=1000., final_balance=1008., total_profit=8.,
                total_profit_percent=.8, total_fee=1.5, start_time='2025-01-01', end_time='2025-02-01',
                days=31, hours=0, minutes=0, file_name=str(path))
            book = load_workbook(path.with_suffix('.xlsx'))
            try:
                sheet = book['Monthly Analysis']
                rows = list(sheet.values)
                records = [dict(zip(rows[0], row)) for row in rows[1:]]
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]['month'], '2025-01')
                self.assertEqual(records[0]['total_trades'], 2)
                self.assertEqual(records[0]['total_net_profit'], 8.)
            finally:
                book.close()


if __name__ == '__main__':
    unittest.main()
