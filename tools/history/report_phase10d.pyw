"""Summarize recorded executions, reporting isolation and bounded display mechanics."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import random
import re
import statistics
import sys
import time
import types

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))


def main():
    from live_progress import StageConsole
    from optimizer_progress import StageProgress
    folder=ROOT/'outputs/phase10d'
    entries=[]
    for marker in sorted(folder.glob('*_identity.json')):
        entry=json.loads(marker.read_text());path=folder/entry['folder']
        if not (path/'metrics.json').exists():continue
        metric=json.loads((path/'metrics.json').read_text())
        entry.update(wall_seconds=metric['total_wall_seconds'],service_seconds=metric['worker_service_seconds'],
                     new_evaluations=metric['new_evaluations_executed'],hashes=metric['hashes'],
                     recorded_code_fingerprint=metric['recorded_code_fingerprints'].get('code_sha256'),
                     console_path=str(path/'console.log'))
        entries.append(entry)
    medians={mode:statistics.median(row['wall_seconds'] for row in entries if row['mode']==mode and row['workers']==1)
             for mode in ('minimal','normal','verbose','debug')}
    overhead={mode:100*(value/medians['minimal']-1) for mode,value in medians.items() if mode!='minimal'}
    fixture=random.Random(42)
    scores=[fixture.random() for _ in range(2000)]
    mechanics={}
    for mode in ('minimal','normal','verbose','debug'):
        measurements=[]
        for repetition in range(5):
            now=[0.];args=types.SimpleNamespace(log_every=0 if mode=='minimal' else 10,
                verbose_optimize=mode=='verbose',debug_optimize=mode=='debug')
            logger=StageConsole(args,'Discovery',2000,0,4,clock=lambda:now[0])
            out=io.StringIO();logger.live.stream=out;evidence=StageProgress(0,None)
            rng_before=random.getstate();best=None;started=time.perf_counter()
            for count,score in enumerate(scores,1):
                record=dict(candidate_id=f'c{count}',objective_score=score,
                    result=dict(score=score,total_profit_percent=score,maximum_drawdown=-1.,closed_trades=100))
                evidence.observe(record);now[0]=count*.01
                improved=best is None or score>best
                if improved:best=score
                logger.completed(record,count,evidence,improved,score)
            logger.finish(2000)
            measurements.append(time.perf_counter()-started)
            assert random.getstate()==rng_before
        mechanics[mode]=dict(median_observation_seconds=statistics.median(measurements),
            lines=len(out.getvalue().splitlines()),samples=out.getvalue().count('SAMPLE'),
            new_best_events=out.getvalue().count('NEW BEST'),production_rng_unchanged=True)
        (folder/f'simulation_{mode}.txt').write_text(out.getvalue(),encoding='utf-8')
    resume_path=next(folder.glob('normal_workers2_*/resume_metrics.json'))
    resume=json.loads(resume_path.read_text())
    log=(ROOT/'outputs/phase10d_full_tests_final.log').read_text(errors='replace')
    match=re.search(r'Ran (\d+) tests in ([\d.]+)s\s+OK',log)
    baseline=json.loads((ROOT/'outputs/phase10d_final_source_identity.json').read_text())
    stable=all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest for name,digest in baseline.items())
    result=dict(schema_version=1,decision='PARTIAL',economic_behavior_changed=False,search_behavior_changed=False,
        benchmark_protocol=dict(strategy='MA',discovery_candidates=32,seed=42,profile='full',
            equal_logical_evaluations=47,one_worker_repetitions=3,
            window_protocol='Discovery 2025-12-01 to 2026-09-01; Validation 2025-09-01 to 2025-12-01; Stress 2025-06-01 to 2025-09-01; Final full fixed protocol',
            caveat='Concurrent regression/system activity and reporting/legacy-display repairs during the initial batch. Timings are observational, not a statistically isolated <2% overhead proof.'),
        runs=entries,wall_medians_seconds=medians,observed_wall_change_percent=overhead,
        semantic_parity_all_runs=len({json.dumps(row['hashes'],sort_keys=True) for row in entries})==1,
        new_evaluations=sum(row['new_evaluations'] for row in entries),
        simulation=mechanics,resume=dict(new_evaluations=resume['new_evaluations_executed'],
            wall_seconds=resume['total_wall_seconds'],hashes=resume['hashes'],
            parity=resume['hashes']==entries[0]['hashes']),
        regression=dict(passed=int(match.group(1)) if match else None,seconds=float(match.group(2)) if match else None,
            source_files_unchanged_during_final_run=stable,initial_failures=3,
            initial_failure_resolution='Retain explicit log-every 1–5 legacy blocks; update shutdown mock for additive progress callback.'),
        telemetry=dict(optional_path='--runtime-events JSONL',types=['NEW_BEST','PROGRESS','SAMPLE','HEARTBEAT','STAGE_COMPLETED'],
            scope='parent-only; stage-local elapsed/evaluation indices; never read by optimizer',
            worker_state='configured process count only; active utilization unavailable',
            errors='stderr retained; counts in progress; retries unavailable'),
        classification=dict(P0=[],P1=[],P2=['silent expensive analytics phases','default repeated multiline candidate blocks'],
            P3=['central duration formatting','non-TTY carriage-return cleanup','additive event stream']),
        limitations=['No statistically isolated <2% NORMAL overhead proof.',
            'Real optimizer benchmark is bounded MA (47 evaluations), not a new 2000-candidate campaign.',
            'Periodic compact evaluator integration targets Auto; legacy generic/research evaluator logging remains.',
            'No fabricated worker liveness/retry/cache-miss reasons.',
            'Analytics sheet names and elapsed heartbeat used; no invented total save percentage.',
            'Code fingerprint policy unchanged: old-code resumes may still be refused.'])
    result['analytics_isolation']=json.loads((folder/'analytics_isolation.json').read_text())
    result['standalone_analytics_capture']=dict(path='outputs/phase10d_analytics.txt',observations=274,
        sheets=26,charts=7,wall_seconds_displayed=13.7,
        artifact_scope='completed Phase 10C fixture; no new backtests')
    result['report_regeneration_new_evaluations']=0
    (ROOT/'docs/history/phase_10d_measurements.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(dict(medians=medians,overhead=overhead,parity=result['semantic_parity_all_runs'],
                         regression=result['regression'],simulation=mechanics),indent=2))


if __name__=='__main__':main()
