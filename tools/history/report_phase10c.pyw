"""Publish measured reporting parity and performance; no benchmark invention."""
import hashlib
import json
from pathlib import Path
import statistics
import sys
import re
import subprocess
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'outputs/phase10c'

def main():
    measurements=dict(schema_version=1, decision='PARTIAL', economic_behavior_changed=False, search_behavior_changed=False,
        protocol='Sequential interleaved before/after; medians; old analytics frozen before edits; same real source rows',
        workloads={}, parity={}, full_runs=[], classification={'P0':[], 'P1':[],
        'P2':['Repeated cohort/bin normalization was a confirmed reporting performance defect'],
        'P3':['Additive dashboard, structured snapshot and reporting phase timers',
              'Frozen MA fixture now pins its capture-time tactical-growth input',
              'Tactical-growth tests respect declared defaults and editable JSON ranges']})
    for workload in ('ma','pulse','archive'):
        arms={variant:[json.loads(path.read_text()) for path in sorted(OUT.glob(f'matched_{workload}_{variant}_*.json'))]
              for variant in ('before','after')}
        for before,after in zip(arms['before'],arms['after']):
            if before['experiment_fingerprint'] != after['experiment_fingerprint']:
                raise ValueError('Unmatched reporting experiment identity')
        metrics={variant:{key:statistics.median(row[key] for row in rows)
                          for key in ('total','xlsx_build','xlsx_save','xlsx_bytes','parameter_analysis','load_candidates','export_candidates')}
                 for variant,rows in arms.items()}
        for arm in metrics.values(): arm['analytics_and_export']=arm['total']-arm['xlsx_build']-arm['xlsx_save']
        improvement=100*(1-metrics['after']['total']/metrics['before']['total'])
        measurements['workloads'][workload]=dict(metrics=metrics,improvement_percent=improvement,
            repetitions=len(arms['before']), rows=arms['after'][0]['evaluation_rows'],
            sheets=arms['after'][0]['sheets'],charts=arms['after'][0]['charts'],tables=arms['after'][0]['tables'],
            observations_reused=arms['after'][0]['evaluation_rows'],new_evaluations=0,raw_runs=arms,
            scope='First 3 completed archived cycles, not entire campaign' if workload=='archive' else 'One real completed Auto cycle')
        old,new=Path(arms['before'][-1]['output']),Path(arms['after'][-1]['output'])
        checked=[]
        bytes_exact=True
        for source in sorted((old/'analysis').glob('*.csv')):
            pd.testing.assert_frame_equal(pd.read_csv(source),pd.read_csv(new/'analysis'/source.name),check_exact=True)
            bytes_exact=bytes_exact and source.read_bytes()==(new/'analysis'/source.name).read_bytes()
            checked.append(source.name)
        for name in ('best_candidates.json','optimizer_finalists.json'):
            if json.loads((old/name).read_text()) != json.loads((new/name).read_text()):
                raise AssertionError(f'{workload}: {name} differs')
        measurements['parity'][workload]=dict(exact_tables=checked,csv_bytes_exact=bytes_exact,research_selections_exact=True,
            optimizer_finalists_exact=True,production_hashes_unchanged=all(row['production_hashes_unchanged'] for rows in arms.values() for row in rows))
    for path in sorted(OUT.glob('execution_snapshot_v2/outputs/phase10c/full_runs/*/*metrics.json')):
        row=json.loads(path.read_text())
        measurements['full_runs'].append(dict(name=('resume_' if row['resume'] else '')+path.parent.name,source=str(path.relative_to(ROOT)),
            **{key:row.get(key) for key in ('total_wall_seconds','evaluations','new_evaluations_executed',
                'worker_service_seconds','evaluations_per_second','hashes','resume','xlsx_files','stage_times','components',
                'recorded_code_fingerprints')}))
    if measurements['full_runs']:
        before=[row for row in measurements['full_runs'] if row['name'].startswith('before')]
        after=[row for row in measurements['full_runs'] if row['name'].startswith('after')]
        if before and after:
            baseline=statistics.median(row['total_wall_seconds'] for row in before)
            current=statistics.median(row['total_wall_seconds'] for row in after)
            measurements['full_run_comparison']=dict(before=baseline,after=current,improvement_percent=100*(1-current/baseline),
                candidate_results_equal=all(row['hashes']==before[0]['hashes'] for row in before+after),
                phase10b_reference_seconds=98.330,pre_phase10b_reference_seconds=106.321,
                historical_reference_caveat='Frozen current execution/profile: 277 evaluations; historical Phase 10B: 274. Historical values are context, not a matched cumulative speedup.')
    log=OUT/'full_tests_final.log'
    if log.exists():
        text=log.read_text(errors='replace')
        count=re.findall(r'Ran (\d+) tests in ([\d.]+)s',text)
        measurements['regression']=dict(tests=int(count[-1][0]) if count else None,
            seconds=float(count[-1][1]) if count else None,passed=bool(count and text.rstrip().endswith('OK')),log=str(log.relative_to(ROOT)))
    measurements['evaluations']=dict(report_replays_new=0,
        full_benchmarks_new=sum(row['new_evaluations_executed'] or 0 for row in measurements['full_runs']),
        distinct_source_observations_reused=sum(row['rows'] for row in measurements['workloads'].values()))
    measurements['resume_checks']=[row for row in measurements['full_runs'] if row['resume']]
    measurements['profiling']=dict(before='outputs/phase10c/ma_before_profile.txt',
        after='outputs/phase10c/ma_after_profile.txt',
        timing_caveat='Profiler overhead; after-profile concurrent with regression; excluded from benchmark medians')
    measurements['fingerprint_policy_changed']=False
    measurements['resume_scope']='Same frozen code/data/profile; existing old-code mismatch guards remain enforced'
    measurements['git_diff_check_passed']=subprocess.run(
        ['git','diff','--check'],cwd=ROOT,capture_output=True).returncode==0
    measurements['test_contract_repairs']=dict(
        frozen_oracle='Explicit capture-time tactical_balance_auto_growth_filter=True in fixture; archived oracle unchanged',
        declared_default='Builder default and execution propagation tested without prescribing True',
        profile_authority='Loaded ranges equal editable JSON; both legal values tested in an explicit generator domain',
        production_defaults_or_ranges_changed=False,
        previous_completed_run=dict(tests=785,passed=783,failures=[
            'tests.test_tactical_balance_growth.TacticalBalanceGrowthTests.test_config_reaches_ma_execution',
            'tests.test_tactical_balance_growth.TacticalBalanceGrowthTests.test_optimizer_searches_both_values']))
    protected=json.loads((ROOT/'outputs/phase10b/protected_phase9_hashes.json').read_text())
    measurements['phase9_frozen_artifacts_unchanged']=all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==value for name,value in protected.items())
    identity=OUT/'final_test_identity.json'
    if identity.exists():measurements['test_source_identity']=json.loads(identity.read_text())
    freeze=OUT/'execution_snapshot_v2/freeze_manifest.json'
    if freeze.exists():measurements['full_benchmark_source_freeze']=json.loads(freeze.read_text())
    for name in ('reverification','workbook_validation','parity_failure_diagnosis'):
        path=OUT/(name+'.json')
        if path.exists():measurements[name]=json.loads(path.read_text())
    (ROOT/'docs/history/phase_10c_measurements.json').write_text(json.dumps(measurements,indent=2,allow_nan=False)+'\n')
    publish_tables(measurements)
    print(json.dumps({name:row['improvement_percent'] for name,row in measurements['workloads'].items()}))

def publish_tables(data):
    lines=['| Workload | Rows | Analytics/export before → after | XLSX build before → after | Save before → after | Total before → after | Improvement |',
           '|---|---:|---:|---:|---:|---:|---:|']
    for name,row in data['workloads'].items():
        a,b=row['metrics']['before'],row['metrics']['after']
        cells=[f'{a[key]:.2f} → {b[key]:.2f} s' for key in ('analytics_and_export','xlsx_build','xlsx_save','total')]
        lines.append(f'| {name.upper()} | {row["rows"]:,} | '+' | '.join(cells)+f' | {row["improvement_percent"]:.1f}% |')
    lines += ['', '| Workbook | Before sheets/charts | After sheets/charts/tables | Before size | After size |',
              '|---|---:|---:|---:|---:|']
    for name,row in data['workloads'].items():
        old=row['raw_runs']['before'][0]
        lines.append(f'| {name.upper()} | {old["sheets"]}/{old["charts"]} | {row["sheets"]}/{row["charts"]}/{row["tables"]} | '
                     f'{row["metrics"]["before"]["xlsx_bytes"]/1024:.0f} KiB | {row["metrics"]["after"]["xlsx_bytes"]/1024:.0f} KiB |')
    lines += ['', '| MA component | Before seconds | After seconds | Before share |','|---|---:|---:|---:|']
    workload=data['workloads']['ma']
    keys=('load_candidates','export_candidates','parameter_analysis','direction_leaders','pareto_frontier','rejection_funnel','xlsx_build','xlsx_save')
    times={arm:{key:statistics.median(run.get(key,0) for run in workload['raw_runs'][arm]) for key in keys} for arm in ('before','after')}
    for arm in times:times[arm]['other']=workload['metrics'][arm]['total']-sum(times[arm].values())
    for key in sorted(times['before'],key=times['before'].get,reverse=True):
        lines.append(f'| {key} | {times["before"][key]:.3f} | {times["after"][key]:.3f} | '
                     f'{100*times["before"][key]/workload["metrics"]["before"]["total"]:.1f}% |')
    validation=[]
    comparison=data.get('full_run_comparison',{})
    if comparison:
        validation.append(f'Matched full MA median: **{comparison["before"]:.2f} → {comparison["after"]:.2f} seconds**, '
                          f'**{comparison["improvement_percent"]:.1f}% faster**. All five semantic hashes equal across repetitions: '
                          f'**{comparison["candidate_results_equal"]}**.')
    validation += ['',f'Phase 9 frozen artifacts unchanged: **{data["phase9_frozen_artifacts_unchanged"]}**.',
                   f'Distinct reporting observations reused: **{data["evaluations"]["distinct_source_observations_reused"]:,}**; '
                   f'new report evaluations: **0**; controlled full-run evaluations: **{data["evaluations"]["full_benchmarks_new"]:,}**.']
    for row in data['resume_checks']:
        validation.append(f'Resume {row["name"]}: **{row["new_evaluations_executed"]}** new evaluations; '
                          f'{row["total_wall_seconds"]:.2f}s including regenerated reporting.')
    regression=data.get('regression',{})
    validation.append(f'Full regression: **{regression.get("tests","NA")} tests**, passed: **{regression.get("passed",False)}**.')
    validation.append(f'Source files unchanged during the completed final suite: **{data.get("test_source_identity",{}).get("unchanged","NA")}**.')
    validation.append(f'Reverification: **{data.get("reverification",{}).get("completed_runs_reused","NA")}** compatible report runs reused; **0** new report builds/evaluations.')
    representative=next((row for row in data['full_runs'] if row['name']=='after_2'),None)
    if representative:
        artifact=next(item for item in representative['xlsx_files'] if 'optimization_report.xlsx' in item['path'])
        target=Path(representative['source']).parent/Path(artifact['path'])
        validation += ['',f'Representative workbook: [optimization_report.xlsx](../{target.as_posix()}).']
    path=ROOT/'docs/history/PHASE_10C_ANALYTICS_XLSX.md'
    text=path.read_text(encoding='utf-8')
    # Stable markers allow deterministic regeneration without duplicating tables.
    for marker, content in (('MEASURED_TABLES','\n'.join(lines)),('VALIDATION_RESULTS','\n\n'.join(validation))):
        start=f'<!-- {marker} -->'; end=f'<!-- END_{marker} -->'
        if end in text:
            begin=text.index(start)+len(start); stop=text.index(end,begin)
            text=text[:begin]+'\n\n'+content+'\n\n'+text[stop:]
        else:text=text.replace(start,start+'\n\n'+content+'\n\n'+end)
    path.write_text(text,encoding='utf-8')

if __name__=='__main__':main()
