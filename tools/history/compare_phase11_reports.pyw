"""Matched pre-extension/current analytics, fixed real source data, zero backtests."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import statistics
import sys
import time
from unittest.mock import patch
import inspect

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))

def main():
    import optimization_analytics as analytics
    from backtest_runner import BacktestRunner
    from live_progress import LiveProgress
    import pandas as pd
    current=analytics.parameter_analysis
    source=inspect.getsource(current)
    start=source.index('            if not is_numeric:\n')
    end=source.index('            numbers = pd.to_numeric',start)
    source=source[:start]+'''            if not is_numeric or observed.nunique() < 2:
                parameter_cache[identity] = (importance[importance_start:], [])
                continue
'''+source[end:]
    suffix=" +\n                         (['parameter_value'] if any('parameter_value' in row for row in regions) else [])"
    assert source.count(suffix)==1
    source=source.replace(suffix,'')
    namespace=dict(analytics.__dict__);exec(compile(source,'pre_phase11_parameter_analysis','exec'),namespace)
    baseline=namespace['parameter_analysis']
    archive_only='--archive' in sys.argv
    output=json.loads((ROOT/'outputs/phase11/report_comparison.json').read_text()) if archive_only else []
    for strategy in (('archive',) if archive_only else ('ma','pulse')):
        directory=(ROOT/'outputs/phase10c/archive' if strategy=='archive' else
                   ROOT/'outputs/phase10e'/f'phase11_before_{strategy}_report')
        repetitions=1 if strategy=='archive' else 3
        rows=[]
        with patch.object(BacktestRunner,'run',side_effect=AssertionError('analytics executed backtest')):
            for repetition in range(repetitions):
                for arm,function in [('before',baseline),('after',current)]:
                    analytics.parameter_analysis=function
                    stream=io.StringIO();started=time.perf_counter()
                    report=analytics.build_report(directory,excel=True,progress=LiveProgress(stream=stream))
                    rows.append(dict(arm=arm,repetition=repetition,wall_seconds=time.perf_counter()-started,
                                     report=str(report),console_lines=len(stream.getvalue().splitlines())))
        analytics.parameter_analysis=current
        checks=[]
        for repetition in range(repetitions):
            before=Path(rows[repetition*2]['report']);after=Path(rows[repetition*2+1]['report'])
            for path in (before/'analysis').glob('*.csv'):
                target=after/'analysis'/path.name
                a,b=pd.read_csv(path),pd.read_csv(target)
                if 'evidence_scope' in b and 'parameter_value' in b:
                    b=b[b.evidence_scope.ne('categorical_descriptive_not_joint_or_oos')].drop(columns='parameter_value').reset_index(drop=True)
                pd.testing.assert_frame_equal(a.reset_index(drop=True),b,check_dtype=False,check_exact=True)
                checks.append(dict(file=path.name,existing_values_equal=True,
                    bytes_equal=path.read_bytes()==target.read_bytes()))
        a=statistics.median(row['wall_seconds'] for row in rows if row['arm']=='before')
        b=statistics.median(row['wall_seconds'] for row in rows if row['arm']=='after')
        output.append(dict(strategy=strategy,before_median=a,after_median=b,
            regression_percent=(b/a-1)*100,scope='same current exporter; exact pre-Phase11 parameter-analysis function vs categorical extension',
            repetitions=repetitions,backtests=0,rows=rows,parity=checks))
        print(strategy,a,b,flush=True)
    (ROOT/'outputs/phase11/report_comparison.json').write_text(json.dumps(output,indent=2),encoding='utf-8')

if __name__=='__main__':main()
