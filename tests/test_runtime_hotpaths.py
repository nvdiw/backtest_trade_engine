"""Real native evaluations across kernel replacement and stage interruption."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from indicators import Indicator
from tests.test_indicators import reference_atr_ma


class RuntimeHotPathTests(unittest.TestCase):
    def test_native_ma_pulse_checkpoint_resume_and_promotion_exact(self):
        import optimize
        from evaluation_termination import set_policy, reset_policy
        from runtime_settings import configure_runtime, _clear_market_caches
        from strategy_adapter import resolve_strategy
        from tests.ma_parity_support import write_candles as ma_candles
        from tests.pulse_parity_support import write_candles as pulse_candles
        import ma_strategy
        import pulse_strategy

        original = Indicator.get_ATR_MA
        token = set_policy()
        try:
            for name,write,timeframe,profile in (
                    ('ma',ma_candles,'15m','focused'),
                    ('pulse',pulse_candles,'1m','quality')):
                with self.subTest(strategy=name),tempfile.TemporaryDirectory() as temp, \
                        patch.dict(os.environ),contextlib.redirect_stdout(io.StringIO()):
                    root=Path(temp); data=root/'candles.csv'; write(data)
                    argv=['--strategy',name,'--workers','1','--log-every','0',
                          '--data-file',str(data),'--timeframe',timeframe,'--min-trades','0']
                    args=optimize.build_parser().parse_args(argv)
                    configure_runtime(args,argv)
                    adapter=resolve_strategy(name)
                    grid=adapter.discovered_profiles(timeframe)[profile]
                    key=next(k for k,v in grid.items() if len(v)>=3)
                    candidates=[dict(candidate_id=str(i),params={key:v})
                                for i,v in enumerate(grid[key][:3])]
                    state=dict(cycle=1,total_evaluations=0,
                        config=dict(strategy=adapter.identifier,parameter_grid={key:grid[key][:3]},
                                    indicator_warmup=True,ranges={'discovery':(0,1200),
                                    'validation':(0,1200),'final':(0,1200)}),optimizer_features={})
                    warmup=max(adapter.warmup_candles(c['params']) for c in candidates)

                    def stage(folder,saved):
                        folder.mkdir(exist_ok=True)
                        return optimize._run_auto_stage(args,1,'discovery',candidates,0,1200,
                            {},folder,saved,folder/'state.json',fixed_warmup_override=warmup)

                    def clear():
                        _clear_market_caches()
                        for cache in ma_strategy._INDICATOR_CACHE.values(): cache.clear()
                        pulse_strategy._FEATURE_CACHE.clear()

                    clear()
                    with patch.object(Indicator,'get_ATR_MA',
                                      lambda self,atr,period=20: reference_atr_ma(atr,period)):
                        baseline,interrupted=stage(root/'baseline',copy.deepcopy(state))
                    self.assertFalse(interrupted)
                    clear()
                    count=0; evaluate=optimize._evaluate_candidate
                    def interrupt(*args,**kwargs):
                        nonlocal count
                        count+=1
                        if count==3: raise KeyboardInterrupt()
                        return evaluate(*args,**kwargs)
                    with patch.object(optimize,'_evaluate_candidate',side_effect=interrupt):
                        partial,interrupted=stage(root/'resumed',copy.deepcopy(state))
                    self.assertTrue(interrupted)
                    self.assertEqual(len(partial),2)
                    clear()  # Resume must not depend on a surviving feature cache.
                    saved=json.loads((root/'resumed/state.json').read_text())
                    with patch.object(optimize,'_evaluate_candidate',wraps=evaluate) as evaluations:
                        resumed,interrupted=stage(root/'resumed',saved)
                    self.assertEqual(evaluations.call_count,1)
                    self.assertFalse(interrupted)
                    fields=('candidate_id','params','result','objective_score','sample_quality','candidate_evidence')
                    from strategy_output import portable
                    # Compare the established portable result contract, including
                    # nonfinite tokens and numpy/tuple normalization.
                    semantic=lambda rows:portable([{k:r.get(k) for k in fields} for r in rows])
                    self.assertEqual(semantic(baseline),semantic(resumed))
                    self.assertTrue(all(r.get('result') is not None and not r.get('error') for r in resumed))
                    self.assertEqual(optimize._promote_candidates(baseline,2),
                                     optimize._promote_candidates(resumed,2))
                    best=lambda rows: optimize._auto_stage_best(rows)
                    self.assertEqual(best(baseline).get('candidate_id') if best(baseline) else None,
                                     best(resumed).get('candidate_id') if best(resumed) else None)
                    self.assertIs(Indicator.get_ATR_MA,original)
        finally:
            reset_policy(token)


if __name__=='__main__':
    unittest.main()
