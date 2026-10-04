import json
import tempfile
import unittest
from pathlib import Path

from backtest_execution import BacktestExecution
from ma_backtest import prepare_ma_backtest
from ma_strategy_config import (
    MAStrategyConfig, CANONICAL_PARAMETER_DOMAINS, OPTIMIZER_PARAMETER_GROUPS,
    build_validated_ma_strategy_config,
)
from optimizer_candidates import SmartCandidateGenerator
from strategy_adapter import resolve_strategy
from trade_engine import AccountState
from tests.ma_parity_support import write_candles


KEY = 'tactical_balance_auto_growth_filter'


class TacticalBalanceGrowthTests(unittest.TestCase):
    def test_growth_switch_and_eight_percent_boundary(self):
        for enabled in (False, True):
            for balance in (1079., 1080., 1200.):
                with self.subTest(enabled=enabled, balance=balance):
                    engine = BacktestExecution(optimize=True, verbose=False,
                        monthly_profit_close_filter=False, monthly_loss_close_filter=False,
                        tactical_balance_auto_growth_filter=enabled)
                    account = AccountState(balance, tactical_balance=1000.)
                    engine.apply_capital_policy(account, 0., 10)
                    expected = balance if enabled and balance >= 1080. else 1000.
                    self.assertEqual(account.tactical_balance, expected)
                    self.assertEqual(account.balance, balance)

    def test_monthly_stop_filters_keep_auto_growth_inactive(self):
        for profit, loss in ((True, False), (False, True), (True, True)):
            engine = BacktestExecution(optimize=True, verbose=False,
                monthly_profit_close_filter=profit, monthly_loss_close_filter=loss)
            account = AccountState(1200., tactical_balance=1000.)
            engine.apply_capital_policy(account, 0., 10)
            self.assertEqual(account.tactical_balance, 1000.)

    def test_config_reaches_ma_execution(self):
        # The declared default is editable; both explicit values must still
        # reach execution. Do not prescribe a different production default.
        default = getattr(MAStrategyConfig(), KEY)
        self.assertIsInstance(default, bool)
        self.assertEqual(getattr(build_validated_ma_strategy_config({}), KEY), default)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'candles.csv'
            write_candles(path)
            for enabled in (False, True):
                cfg = build_validated_ma_strategy_config({KEY: enabled})
                job = prepare_ma_backtest(cfg, start=300, end=350, data_file=path,
                    optimize=True, verbose=False, show_chart=False, write_trades=False)
                self.assertEqual(getattr(job.runner.engine, KEY), enabled)

    def test_disabled_auto_growth_preserves_monthly_compound(self):
        engine = BacktestExecution(optimize=True, verbose=False,
            monthly_profit_close_filter=True, monthly_compound=3.,
            tactical_balance_auto_growth_filter=False)
        account = AccountState(1200., tactical_balance=1000., profit_percent_per_month=20.)
        reason, _ = engine.apply_capital_policy(account, 0., 10)
        self.assertEqual(reason, 'profit')
        self.assertEqual(account.tactical_balance, 1030.)
        self.assertFalse(account.trade_power)

    def test_optimizer_searches_both_values(self):
        self.assertEqual(CANONICAL_PARAMETER_DOMAINS[KEY], [False, True])
        self.assertIn(KEY, OPTIMIZER_PARAMETER_GROUPS['risk'])
        adapter = resolve_strategy('ma')
        profiles = adapter.discovered_profiles()
        for profile in ('risk', 'risk_core', 'portfolio', 'directional', 'full'):
            # JSON ranges are authoritative optimizer ranges, not a copy of
            # the entire canonical legal domain.
            source = Path(__file__).resolve().parents[1] / 'param_grids' / f'ma_{profile}.json'
            declared = json.loads(source.read_text(encoding='utf-8'))[KEY]
            self.assertEqual(profiles[profile][KEY], declared)
            self.assertTrue(declared)
            self.assertTrue(all(value in CANONICAL_PARAMETER_DOMAINS[KEY] for value in declared))
            adapter.module.validate_parameter_grid(profiles[profile])
        generator = SmartCandidateGenerator({KEY: [False, True]}, strategy_adapter=adapter)
        self.assertEqual({row[KEY] for row in generator.generate(10)}, {False, True})


if __name__ == '__main__':
    unittest.main()
