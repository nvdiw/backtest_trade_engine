"""Prepare, verify and activate optional strategy-only staged mechanisms.

Draft sources live under outputs until the four unchanged-model runs complete.
No source replacement occurs while an optimizer from this campaign is running.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import dump, sha

CAMPAIGN = ROOT/'outputs/range_reversion/staged_evolution_20261024'
DRAFT = CAMPAIGN/'prepared_revision'
VERIFY = ROOT/'outputs/verification/range_staged_evolution_20261024'
FILES = ('config.py', 'strategy.py')


def replace_once(text, old, new):
    assert text.count(old) == 1, (text.count(old), old[:100])
    return text.replace(old, new)


def prepare():
    DRAFT.mkdir(parents=True, exist_ok=True)
    if (DRAFT/'manifest.json').exists():
        return
    paths = {name: ROOT/'strategies/range_reversion'/name for name in FILES}
    before = {name: sha(path) for name, path in paths.items()}
    cfg = paths['config.py'].read_text(encoding='utf-8')
    cfg = replace_once(cfg, '    rejection_reward_floor_atr: float = 0.0\n',
        '    rejection_reward_floor_atr: float = 0.0\n'
        '    rejection_followthrough_fraction: float = 1.0\n'
        '    rejection_followthrough_atr: float = 0.0\n'
        '    rejection_profit_lock: bool = False\n'
        '    rejection_profit_activation: float = 0.75\n'
        '    rejection_profit_giveback: float = 0.5\n')
    cfg = replace_once(cfg, "    'rejection_reward_floor_atr': [0.0, 1.0, 1.5, 2.0, 3.0],\n",
        "    'rejection_reward_floor_atr': [0.0, 1.0, 1.5, 2.0, 3.0],\n"
        "    'rejection_followthrough_fraction': [0.25, 0.5, 0.75, 1.0],\n"
        "    'rejection_followthrough_atr': [0.0, 0.05, 0.1, 0.2],\n"
        "    'rejection_profit_lock': [False, True],\n"
        "    'rejection_profit_activation': [0.5, 0.75, 1.0],\n"
        "    'rejection_profit_giveback': [0.25, 0.5, 0.75],\n")
    cfg = replace_once(cfg, '    return cfg\n',
        "    if not 0 < cfg.rejection_followthrough_fraction <= 1 or cfg.rejection_followthrough_atr < 0:\n"
        "        raise ValueError('Invalid closed-candle confirmation level')\n"
        "    if not 0 < cfg.rejection_profit_activation <= 1 or not 0 < cfg.rejection_profit_giveback < 1:\n"
        "        raise ValueError('Invalid reversion profit protection fractions')\n"
        "    if cfg.rejection_profit_lock and not cfg.use_rejection_entry:\n"
        "        raise ValueError('Reversion profit protection requires rejection entries')\n"
        '    return cfg\n')
    source = paths['strategy.py'].read_text(encoding='utf-8')
    source = replace_once(source, '        self.entry_midpoint = None\n',
        '        self.entry_midpoint = None\n'
        '        self.reversion_peak = 0.0\n'
        '        self.reversion_peak_entry = None\n')
    source = replace_once(source,
        '            self.mean_target_line = np.full(len(change), np.nan) if self.record else None\n',
        '            self.mean_target_line = np.full(len(change), np.nan) if self.record else None\n'
        '            self.profit_lock_line = np.full(len(change), np.nan) if self.record else None\n')
    source = replace_once(source,
        "            long = np.roll(ready & long, 1) & (close > np.roll(high, 1)) & (close > opening)\n"
        "            short = np.roll(ready & short, 1) & (close < np.roll(low, 1)) & (close < opening)\n",
        "            fraction = cfg.rejection_followthrough_fraction\n"
        "            prior_high, prior_low = np.roll(high, 1), np.roll(low, 1)\n"
        "            long_level = prior_high if fraction == 1. else previous+fraction*(prior_high-previous)\n"
        "            short_level = prior_low if fraction == 1. else previous+fraction*(prior_low-previous)\n"
        "            buffer = cfg.rejection_followthrough_atr*np.roll(f['atr'], 1)\n"
        "            self.followthrough_levels = dict(long=long_level+buffer, short=short_level-buffer)\n"
        "            long = np.roll(ready & long, 1) & (close > self.followthrough_levels['long']) & (close > opening)\n"
        "            short = np.roll(ready & short, 1) & (close < self.followthrough_levels['short']) & (close < opening)\n")
    source = replace_once(source,
        '            checks.update(followthrough_confirmed=True, setup_bar=i-1)\n',
        '            checks.update(followthrough_confirmed=True, setup_bar=i-1,\n'
        '                          followthrough_level=self.followthrough_level(i, side))\n')
    source = replace_once(source, '    def rejection_followthrough(self, i, side):\n',
        '    def followthrough_level(self, i, side):\n'
        '        """Known previous completed candle; no current-bar extrema."""\n'
        "        j, direction = i-1, 1 if side == 'long' else -1\n"
        "        extreme = self.market['high_prices' if side == 'long' else 'low_prices'][j]\n"
        "        previous = self.market['close_prices'][j]\n"
        '        fraction = self.cfg.rejection_followthrough_fraction\n'
        '        level = extreme if fraction == 1. else previous+fraction*(extreme-previous)\n'
        "        return level+direction*self.cfg.rejection_followthrough_atr*self.value('atr', j)\n\n"
        '    def rejection_followthrough(self, i, side):\n')
    source = replace_once(source, '            return touched,setup and now>high and now>now_open\n',
        "            return touched,setup and now>self.followthrough_level(i, side) and now>now_open\n")
    source = replace_once(source, '        return touched,setup and now<low and now<now_open\n',
        "        return touched,setup and now<self.followthrough_level(i, side) and now<now_open\n")
    source = replace_once(source, "            overlays['frozen_reversion_target'] = self.mean_target_line\n",
        "            overlays['frozen_reversion_target'] = self.mean_target_line\n"
        "            if self.cfg.rejection_profit_lock:\n"
        "                overlays['reversion_profit_lock_level'] = self.profit_lock_line\n"
        "            if self.cfg.rejection_require_followthrough:\n"
        "                for side, level in self.followthrough_levels.items():\n"
        "                    overlays['rejection_'+side+'_confirmation'] = np.where(self.rejection_masks[side], level, np.nan)\n")
    source = replace_once(source,
        "            losing = direction*(close-position.entry_price) < 0\n",
        "            if self.cfg.rejection_profit_lock:\n"
        "                entry_key = (position.entry_index, position.side, position.entry_price)\n"
        "                if self.reversion_peak_entry != entry_key:\n"
        "                    self.reversion_peak, self.reversion_peak_entry = 0., entry_key\n"
        "                gain = direction*(close-position.entry_price)\n"
        "                self.reversion_peak = max(self.reversion_peak, gain)\n"
        "                total_reward = direction*(self.entry_midpoint-position.entry_price) if self.entry_midpoint is not None else 0.\n"
        "                if total_reward > 0 and self.reversion_peak >= total_reward*self.cfg.rejection_profit_activation:\n"
        "                    locked = self.reversion_peak*(1-self.cfg.rejection_profit_giveback)\n"
        "                    held = i-position.entry_index+1\n"
        "                    cost = position.entry_price*(2*(self.cfg.fee_rate+self.cfg.slippage_rate)\n"
        "                        + self.cfg.funding_rate_per_8h*held/32)\n"
        "                    if self.record:\n"
        "                        self.profit_lock_line[i] = position.entry_price+direction*max(locked, cost)\n"
        "                    if cost < gain <= locked:\n"
        "                        return 'reversion_profit_lock_exit'\n"
        "            losing = direction*(close-position.entry_price) < 0\n")
    (DRAFT/'config.py').write_text(cfg, encoding='utf-8')
    (DRAFT/'strategy.py').write_text(source, encoding='utf-8')
    dump(DRAFT/'manifest.json', dict(before_sha256=before,
        after_sha256={name: sha(DRAFT/name) for name in FILES},
        activation_after_stage=1, financial_engine_changed=False,
        entry='Next closed candle must exceed a configurable fraction from setup close toward setup extreme, plus an optional prior-ATR buffer. 1/0 exactly preserves the old high/low break.',
        exit='Optional close-based peak progress toward the frozen mean. After activation, a configured giveback closes next open only while signal gain exceeds estimated holding costs. No intrabar peak or synthetic fill.',
        additional='Stage D activates the existing previous-completed-day ADX/efficiency filter. Existing indicators and chart panel are reused; no new indicator implementation.'))


def inject_draft():
    import strategies.range_reversion as package
    for name in FILES:
        stem = Path(name).stem
        module_name = 'strategies.range_reversion.'+stem
        spec = importlib.util.spec_from_file_location(module_name, DRAFT/name)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        setattr(package, stem, module)
        spec.loader.exec_module(module)
        if stem == 'config':
            module.OPTIMIZER_PROFILE_SOURCES = {name: ROOT/'strategies/range_reversion/profiles'/f'range_{name}.json'
                                               for name in ('focused', 'full')}
    package.strategy.DATA_FILE = ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'


def verify(draft=True):
    if draft:
        inject_draft()
    names = ('tests.test_range_rejection', 'tests.test_range_reversion',
             'tests.test_range_indicators', 'tests.test_range_protective_target')
    suite = unittest.TestLoader().loadTestsFromNames(names)
    testfile = DRAFT/'test_range_staged.py'
    spec = importlib.util.spec_from_file_location('range_staged_checks', testfile)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    suite.addTests(unittest.TestLoader().loadTestsFromModule(module))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    assert result.wasSuccessful()
    from strategies.range_reversion import strategy as plugin
    baseline = json.loads((CAMPAIGN/'starting_params.json').read_text(encoding='utf-8'))
    previous = json.loads((CAMPAIGN/'stage_01/baseline_parity.json').read_text(encoding='utf-8'))
    assert all(all(v.values()) for v in previous['equal'].values())
    expected = json.loads((ROOT/'outputs/range_reversion/followthrough_learning_5000_20261024/native_selector_control/evaluation.json').read_text(encoding='utf-8'))['scenarios']
    equal = {}
    for window, bounds in dict(train=('2018-01-01','2025-01-01'),
            validation=('2025-01-01','2026-01-01'), secondary=('2026-01-01','2026-10-01'),
            full=('2018-01-01','2026-10-01')).items():
        actual = plugin.run({**baseline, 'optimize': True}, *bounds)
        equal[window] = {k: actual[k] == expected[window][k] for k in (
            'total_profit_percent','closed_trades','maximum_drawdown','profit_factor','final_balance')}
        assert all(equal[window].values()), (window, equal[window])
    dump(DRAFT/('draft_validation.json' if draft else 'activated_validation.json'),
        dict(tests=result.testsRun, failures=len(result.failures), errors=len(result.errors),
             disabled_feature_parity=equal, test_sha256=sha(testfile),
             source_sha256={n:sha(DRAFT/n) for n in FILES}))


def activate():
    manifest = json.loads((DRAFT/'manifest.json').read_text(encoding='utf-8'))
    assert (CAMPAIGN/'stage_01/completed.json').exists()
    validation = json.loads((DRAFT/'draft_validation.json').read_text(encoding='utf-8'))
    assert validation['source_sha256'] == manifest['after_sha256']
    assert validation['test_sha256'] == sha(DRAFT/'test_range_staged.py')
    for name in FILES:
        path = ROOT/'strategies/range_reversion'/name
        assert sha(path) in (manifest['before_sha256'][name],manifest['after_sha256'][name]), name
        assert sha(DRAFT/name) == manifest['after_sha256'][name]
    docs = json.loads((DRAFT/'documentation_manifest.json').read_text(encoding='utf-8'))
    readme = ROOT/'strategies/range_reversion/README_FA.md'
    assert sha(readme) in (docs['before_sha256'],docs['after_sha256'])
    assert sha(DRAFT/'README_FA.md') == docs['after_sha256']
    test = ROOT/'tests/test_range_staged.py'
    assert not test.exists() or sha(test) == sha(DRAFT/'test_range_staged.py')
    for name in FILES:
        shutil.copyfile(DRAFT/name, ROOT/'strategies/range_reversion'/name)
    shutil.copyfile(DRAFT/'test_range_staged.py', test)
    shutil.copyfile(DRAFT/'README_FA.md', readme)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('phase', choices=('prepare','verify-draft','activate','verify-active'))
    args = parser.parse_args()
    for path in (DRAFT, VERIFY, ROOT/'outputs/_tmp'):
        path.mkdir(parents=True, exist_ok=True)
    os.environ.update(TEMP=str(ROOT/'outputs/_tmp'), TMP=str(ROOT/'outputs/_tmp'), PYTHONUTF8='1')
    if args.phase == 'prepare':
        prepare()
    elif args.phase.startswith('verify'):
        verify(args.phase=='verify-draft')
    else:
        activate()


if __name__ == '__main__':
    main()
