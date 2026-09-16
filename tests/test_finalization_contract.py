from dataclasses import fields
import unittest

from trade_engine import AccountState, Position, TradeEngine


class FinalizationContractTests(unittest.TestCase):
    def test_legacy_and_generic_accounting_agree_with_saved_money_and_open_trade(self):
        engine = TradeEngine(optimize=True, verbose=False, fee_rate=.001,
                             funding_rate_per_8h=.0001)
        account = AccountState(balance=900, save_money=100)
        opened = engine.open_long(0, [100], ['2025-01-01 00:00:00'], account,
                                  trade_amount_percent=.1)
        position = Position.from_open_result(opened, trade_id='open', side='long',
                                            entry_index=0, high_price=100, low_price=100,
                                            reason='test')
        start, end = '2025-01-01 00:00:00', '2025-01-02 00:00:00'
        expected = engine.finalize_account(
            account, first_balance=1000, open_positions=[position], ending_mark_price=110,
            start_time=start, end_time=end, monthly_returns=[.009],
            monthly_return_months=['2025-01'], accrue_open_costs=True,
            monthly_profit_target_percent=engine.monthly_profit_percent_stop_trade,
        )
        state = {field.name: getattr(account, field.name) for field in fields(AccountState)}
        state.update(optimize=True, show_chart=False, first_balance=1000,
                     open_positions=[position], ending_mark_price=110,
                     first_open_time=start, last_close_time=end,
                     total_money_static=-999, total_money_dynamic=-999,
                     research_monthly_returns=[.009], reporting_month_labels=['2025-01'],
                     lst_profit_percent_per_month=[.9], monthly_stop_reasons=['loss'])
        for side in ('long', 'short'):
            for name in ('wins', 'losses', 'total_profit'):
                state[f'scale_ma_{side}_{name}'] = 0
            for name in ('total', 'wins', 'losses', 'total_profit'):
                state[f'rsi_{side}_{name}'] = 0
        actual = engine.finalize_backtest(**state)
        for key, value in expected.items():
            self.assertEqual(actual[key], value, key)
        self.assertEqual(actual['final_balance_static'], 1000)
        self.assertEqual(actual['final_balance_dynamic'], actual['final_balance'])
        self.assertEqual(actual['final_balance_without_fee'], 1009)
        self.assertLess(actual['final_balance'], 1009)
        self.assertEqual(actual['closed_trades'], 0)
        self.assertEqual(actual['open_positions'], 1)
        self.assertEqual(actual['trade_profits'], [])
        self.assertEqual(actual['profit_months'], 1)


if __name__ == '__main__':
    unittest.main()
