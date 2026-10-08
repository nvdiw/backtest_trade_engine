"""Real isolated before/after pipelines and canonical-result comparison."""
import contextlib
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import random
import sys
import time

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
OUT=ROOT/'outputs/phase11_1'

def load(name,path):
    loader=importlib.machinery.SourceFileLoader(name,str(path))
    spec=importlib.util.spec_from_loader(name,loader)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module;loader.exec_module(module)
    return module

def main():
    arm,strategy=sys.argv[1:3]
    fixture=load('contract_fixture',ROOT/'tests/test_phase11_contract.pyw')
    if arm=='before':
        for name in ('live_progress','analytics_dashboard','optimization_analytics','optimize_overview','optimize'):
            load(name,OUT/(name+'.py'))
    import optimize
    root=OUT/f'pipeline_{arm}_{strategy}'
    if root.exists(): root=OUT/f'pipeline_{arm}_{strategy}_retry'
    root.mkdir(exist_ok=False)
    if strategy in ('generic','example'):
        fixture.data(root)
        argv=fixture.args(root,fixture.SPEC if strategy=='generic' else 'example')
    else:
        argv=['--auto','--strategy',strategy,'--profile','full' if strategy=='ma' else 'quality',
            '--auto-cycles','1','--auto-tests','8','--workers','1','--seed','42',
            '--date-policy','fixed','--auto-discovery-start','2025-12-01',
            '--auto-validation-start','2025-09-01','--auto-stress-start','2025-06-01',
            '--auto-stress-end','2025-09-01','--auto-end','2026-09-01',
            '--auto-validation-top','4','--auto-stress-top','2','--auto-final-top','2',
            '--auto-walk-forward-top','2','--data-file',str(ROOT/'data_candle/btc_15m_data_2018_to_2026.csv'),
            '--timeframe','15m','--output-dir',str(root/'campaign'),'--log-every','10',
            '--runtime-events',str(root/'events.jsonl')]
    rng=random.getstate();began=time.perf_counter()
    with (root/'normal.txt').open('w',encoding='utf-8') as log,contextlib.redirect_stdout(log):
        optimize.main(argv)
    campaign=root/'campaign'
    results=fixture.hashes(campaign)
    def stable(value):
        if isinstance(value,dict):
            return {k:stable(v) for k,v in value.items() if k not in ('duration','duration_s','evaluation_timestamp','evaluation_started_at','evaluation_finished_at','data_file','updated_at','created_at','recorded_at')}
        if isinstance(value,list):return [stable(v) for v in value]
        return value
    payload=dict(seconds=time.perf_counter()-began,rng_unchanged=rng==random.getstate(),results=results)
    for name in ('hall_of_fame','best_params'):
        path=campaign/(name+'.json');payload[name]=stable(json.loads(path.read_text())) if path.exists() else None
    payload['promotion']={p.parent.name:stable(json.loads(p.read_text())) for p in campaign.glob('cycles/cycle_*/funnel_yield.json')}
    payload['normal_lines']=len((root/'normal.txt').read_text(encoding='utf-8').splitlines())
    (root/'parity.json').write_text(json.dumps(payload,indent=2),encoding='utf-8')
    print(arm,strategy,payload['seconds'],flush=True)

if __name__=='__main__':main()
