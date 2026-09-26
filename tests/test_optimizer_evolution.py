import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import optimize
from campaign_evolution import evolution_command
from campaign_transfer import prepare_transfer
from directional_focus import generate_focused
from optimizer_blocks import parameter_blocks, plan_block, scope_search, update_block
from optimizer_candidates import SmartCandidateGenerator
from strategy_adapter import resolve_strategy


class EvolutionTests(unittest.TestCase):
    def test_ma_block_resume_does_not_fork_into_legacy_direction_focus(self):
        from directional_focus_campaign import automatic_continuation
        args = SimpleNamespace(_resume_state={'optimizer_features': {'block_search': True}}, auto=True)
        self.assertIsNone(automatic_continuation(args, [], optimize.build_parser()))

    def test_new_dimensions_are_explored_without_reusing_changed_scores(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = dict(strategy='example', timeframe='1m', data_file=str(root/'data.csv'),
                          base_tune={}, parameter_grid={'x': [1, 2]})
            (root/'auto_state.json').write_text(json.dumps({'config': config}))
            (root/'hall_of_fame.json').write_text(json.dumps([{'params': {'x': 2}}]))
            grid = {'x': [1, 2], 'new': [10, 20, 30], 'switch': [False, True]}
            adapter = SimpleNamespace(identifier='example', validate_candidate=lambda p: True)
            result = prepare_transfer(root, config, {}, grid, adapter, {})
            self.assertEqual(result['history'], [])
            self.assertEqual({p['new'] for p in result['proposals']}, {10, 20, 30})
            self.assertEqual({p['switch'] for p in result['proposals']}, {False, True})
            self.assertTrue(all(p['x'] == 2 for p in result['proposals']))

    def test_groups_cover_new_plugin_parameters_and_rotate_on_failure(self):
        grid = {f'p{i}': [1, 2] for i in range(19)} | {'fixed': [3]}
        adapter = SimpleNamespace(identifier='new:strategy', module=SimpleNamespace(), discovered_profiles=lambda: {})
        groups = parameter_blocks(adapter, grid)
        self.assertEqual({k for keys in groups.values() for k in keys}, set(grid)-{'fixed'})
        plan = plan_block(groups)
        for cycle in (1, 2):
            plan = update_block(plan, [], cycle)
            self.assertEqual(update_block(plan, [], cycle), plan)
        self.assertNotEqual(plan_block(groups, plan)['group'], plan['group'])

    def test_short_trading_and_short_only_mutation_are_distinct(self):
        for spec in ('ma', 'pulse'):
            adapter = resolve_strategy(spec)
            grid = adapter.discovered_profiles()['full']
            trading, base = scope_search(grid, {}, adapter, trade_side='short')
            long_switch = 'enable_long' if spec == 'pulse' else 'long_enabled'
            short_switch = 'enable_short' if spec == 'pulse' else 'short_enabled'
            self.assertEqual(trading[long_switch], [False])
            self.assertEqual(trading[short_switch], [True])
            self.assertTrue(all(len(v) == 1 for k, v in trading.items() if k.startswith('long_')))
            scoped, base = scope_search(grid, {}, adapter, optimize_side='short')
            self.assertTrue(base[long_switch])
            self.assertTrue(base[short_switch])
            self.assertTrue(all(k.startswith(('short_', 'rsi_short_')) for k, v in scoped.items() if len(v)>1))

    def test_pulse_group_mutations_change_sizing_and_keep_signal_fixed(self):
        adapter = resolve_strategy('pulse')
        grid, base = scope_search(adapter.discovered_profiles()['full'], {}, adapter, trade_side='short')
        groups = parameter_blocks(adapter, grid)
        self.assertIn('short_leverage', groups['sizing'])
        generator = SmartCandidateGenerator(grid, strategy_adapter=adapter, baseline_params=base, seed=17)
        anchor = {**base, **generator.baseline}
        samples = generate_focused(generator, 100, {'mutable_parameters': groups['sizing']}, anchor)
        self.assertEqual(len(samples), 71)  # 3 risk x 4 exposure x 6 leverage, minus anchor
        self.assertTrue(any(p['short_leverage'] > 1 for p in samples))
        self.assertTrue(any(sum(p[k] != anchor[k] for k in groups['sizing']) > 1 for p in samples))
        self.assertTrue(all(p[k] == anchor[k] for p in samples for k in grid if k not in groups['sizing']))

    def test_pulse_reports_executed_leverage_and_directional_stage_overrides(self):
        from tests.test_pulse_strategy import candles
        import pulse_strategy as pulse
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'data.csv'
            candles().to_csv(path, index=False)
            result = pulse.pulse_strategy(dict(optimize=True, long_leverage=3., enable_short=False,
                                              breakout_lookback_bars=20, max_hold_bars=3),
                                          start=0, end=100, data_file=path, trace=True)
            self.assertEqual(result['long_average_entry_leverage'], 3.)
            self.assertEqual(result['long_maximum_entry_leverage'], 3.)
            self.assertIsNone(result['short_average_entry_leverage'])
        adapter = resolve_strategy('pulse')
        sizing = adapter.discovered_profiles()['sizing']
        self.assertIn('short_leverage', sizing)
        self.assertNotIn('leverage', sizing)
        base = adapter.default_values({'short_leverage': 1.})
        changed = adapter.default_values({**base, 'short_leverage': sizing['short_leverage'][-1], 'short_trade_amount_percent': .2})
        self.assertGreater(changed['short_leverage'], base['short_leverage'])

    def test_evolution_preserves_source_uses_current_full_and_retests(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = root/'source'; source.mkdir()
            config = dict(strategy='pulse_strategy:pulse_strategy', profile='focused',
                          data_file=str(root/'data.csv'), timeframe='1m', base_tune={},
                          parameter_grid={'breakout_lookback_bars': [10, 20]},
                          ranges={'discovery':[600,1000], 'validation':[400,600], 'stress':[200,400], 'final':[400,1000]})
            state = {'config': config, 'cycles_completed': 7, 'optimizer_features': {}}
            (source/'auto_state.json').write_text(json.dumps(state))
            (source/'hall_of_fame.json').write_text(json.dumps([{'params': {'breakout_lookback_bars':20}}]))
            before = {p.name: p.read_bytes() for p in source.iterdir()}
            command = evolution_command([str(source), '--output-dir', str(root/'next'), '--cycles','2',
                                         '--trade-side', 'short'], optimize.build_parser())
            args = optimize.build_parser().parse_args(command)
            self.assertEqual(args.profile, 'full')
            self.assertFalse(args.resume)
            self.assertTrue(args.auto_block_search)
            self.assertEqual(args.auto_cycles, 2)
            self.assertEqual(args.trade_side, 'short')
            self.assertEqual(args.seed_campaign, str(source.resolve()))
            self.assertEqual(before, {p.name:p.read_bytes() for p in source.iterdir()})

    def test_auto_blocks_short_mode_and_resume_end_to_end(self):
        import numpy as np
        from tests.test_pulse_strategy import candles
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); data=root/'data.csv'; grid=root/'grid.json'; output=root/'auto'
            frame=candles(1100)
            wave=100+np.sin(np.arange(1100)/30)*8
            frame['Open']=wave; frame['Close']=wave+.1
            frame['High']=wave+.2; frame['Low']=wave-.2
            frame.to_csv(data,index=False)
            grid.write_text(json.dumps({'breakout_lookback_bars':[5,10,20], 'stop_atr_mult':[1.,2.,3.],
                                        'max_hold_bars':[5,10,20], 'leverage':[3.,5.,10.]}))
            base = root/'base.json'
            base.write_text(json.dumps({'leverage':5., 'trade_amount_percent':.2}))
            arguments=['pulse','--param-grid',str(grid),'--data-file',str(data),'--output-dir',str(output),
                '--params-file',str(base),
                '--date-policy','fixed','--auto-stress-start','200','--auto-validation-start','400',
                '--auto-discovery-start','600','--auto-end','1000','--auto-tests','6',
                '--auto-validation-top','4','--auto-stress-top','3','--auto-final-top','2',
                '--auto-walk-forward-folds','0','--auto-min-trades-per-day','0','--min-trades','0',
                '--snapshot-cycles','10','--excel-top','0','-w','1',
                '--auto-block-search','--trade-side','short','--cycles','1']
            with contextlib.redirect_stdout(io.StringIO()):
                optimize.main(arguments)
                optimize.main(['resume',str(output),'--cycles','2','-w','1'])
            state=json.loads((output/'auto_state.json').read_text())
            self.assertEqual(state['cycles_completed'], 2)
            self.assertEqual(state['block_search']['completed_cycle'], 2)
            self.assertEqual(state['config']['parameter_grid']['enable_long'], [False])
            self.assertTrue((output/'cycles/cycle_000002/block_search.json').exists())
            with contextlib.redirect_stdout(io.StringIO()):
                optimize.main(['evolve', str(output), '--output-dir', str(root/'evolved'),
                               '--profile','full','--cycles','1','-w','1'])
            evolved=json.loads((root/'evolved/auto_state.json').read_text())
            self.assertEqual(evolved['config']['profile'], 'full')
            self.assertGreater(len(evolved['config']['parameter_grid']), len(state['config']['parameter_grid']))
            self.assertEqual(evolved['config']['parameter_grid']['enable_long'], [False])
            self.assertEqual(evolved['campaign_transfer']['mode'], 'retest_proposals')


if __name__ == '__main__':
    unittest.main()
