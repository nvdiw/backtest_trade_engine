"""Archive range-focused research controls from existing engine receipts.

This is an observational companion to the frozen staged experiment. It never
changes its optimizer objective, shortlist, primary selection, parents or budget.
Only training/2025 engine summaries are read; 2026 is not used for this archive.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from tools.research.range_campaign import dump, sha

P = ROOT/'outputs/range_reversion/staged_evolution_20261024'
PREVIOUS = ROOT/'outputs/range_reversion/followthrough_learning_5000_20261024'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def describe(key, params, train, validation):
    groups = [r.get('regime_groups',{}).get('range',{}) for r in (train,validation)]
    balance = float(params['balance'])
    assert balance>0 and params['leverage']==5
    amounts = [float(g.get('net_pnl',0.)) for g in groups]
    trades = [int(g.get('trades',0)) for g in groups]
    # These are settled PnL contributions to a multi-regime account, NOT the
    # return of an independently traded range-only portfolio or a range CAGR.
    contributions = [amounts[0]/balance/7*100,amounts[1]/balance*100]
    support = min(1.,trades[0]/100,trades[1]/30)
    positive = (train['total_profit_percent']>0 and validation['total_profit_percent']>0
        and train['maximum_drawdown']>=-25 and validation['maximum_drawdown']>=-15
        and all(v>0 for v in amounts))
    return dict(key=key,params=params,global_and_range_positive=positive,
        training_return=train['total_profit_percent'],validation_return=validation['total_profit_percent'],
        training_trades=train['closed_trades'],validation_trades=validation['closed_trades'],
        range_training_net_pnl=amounts[0],range_validation_net_pnl=amounts[1],
        range_training_trades=trades[0],range_validation_trades=trades[1],
        range_training_profit_factor=groups[0].get('profit_factor'),
        range_validation_profit_factor=groups[1].get('profit_factor'),
        range_training_costs=groups[0].get('fees_and_funding',0.),
        range_validation_costs=groups[1].get('fees_and_funding',0.),
        sample_support=support,range_observation_score=min(contributions)*support,
        ranking=[int(positive),min(contributions)*support,min(contributions),trades[1],trades[0]],
        pareto_axes=[contributions[0],contributions[1],trades[0],trades[1]])


def analyze(stage_number):
    stage = P/f'stage_{stage_number:02d}'
    target = stage/'range_watchlist_v2'
    target.mkdir(parents=True,exist_ok=True)
    protocol = target/'protocol.json'
    if not protocol.exists():
        shutil.copyfile(Path(__file__),target/'analyzer_source.py')
        dump(protocol,dict(created_utc=datetime.now(timezone.utc).isoformat(),
            source_sha256=sha(Path(__file__)),stage=stage_number,
            purpose='Keep financially distinct range-focused alternatives visible alongside the frozen global research leader. Observational archive only; primary selection and optimizer budget unchanged.',
            data='Existing shared-engine training 2018-2024 and adaptive 2025 summaries only; no 2026 input.',
            ranking='Positive global and settled-range PnL on both periods with DD<=25/15 first. Then min(training range PnL / initial balance / 7, validation range PnL / initial balance) * 100 * min(1, training range trades/100, validation range trades/30). Sample-support thresholds are descriptive weights, not adoption gates.',
            deduplication='Top-eight exports use distinct train/validation total-return/trade-count and range-PnL/trade-count signatures, rounded to six decimals only for equality grouping. All original engine values remain unchanged. The preceding non-deduplicated pilot archive is preserved in range_watchlist/.',
            warning='Regime PnL is an attribution of settled engine receipts within a multi-regime account, not a separately executed range-only strategy return. No independent holdout or promotion claim.'))
    else:
        assert read(protocol)['source_sha256']==sha(Path(__file__))
    rows = []
    for folder in sorted((stage/'candidates').glob('*')):
        if not all((folder/name).exists() for name in ('params.json','train.json','validation.json')):
            continue
        rows.append(describe(folder.name,read(folder/'params.json'),
                             read(folder/'train.json'),read(folder/'validation.json')))
    assert rows
    ordered = sorted(rows,key=lambda r:(r['ranking'],r['key']),reverse=True)
    frontier = []
    positive = [r for r in ordered if r['global_and_range_positive']]
    distinct, signatures = [],set()
    for row in positive:
        fields = ('training_return','validation_return','training_trades','validation_trades',
                  'range_training_net_pnl','range_validation_net_pnl',
                  'range_training_trades','range_validation_trades')
        signature = tuple(round(float(row[k]),6) for k in fields)
        if signature not in signatures:
            distinct.append(row)
            signatures.add(signature)
    for row in distinct:
        axes = row['pareto_axes']
        dominated = any(other['key']!=row['key']
            and all(a>=b for a,b in zip(other['pareto_axes'],axes))
            and any(a>b for a,b in zip(other['pareto_axes'],axes)) for other in distinct)
        if not dominated:
            frontier.append(row)
    old = read(PREVIOUS/'native_selector_control/evaluation.json')['scenarios']
    baseline = describe('starting_control',read(P/'starting_params.json'),old['train'],old['validation'])
    primary = None
    pool = read(stage/'pool.json')
    if pool:
        selected = sorted(pool,key=lambda r:(r['rank'],r['key']),reverse=True)[0]
        primary = next((r for r in rows if r['key']==selected['key']),None)
    # Preserve the primary evidence around this purely observational report.
    preserved = [stage/'pool.json',P/'protocol.json',P/'starting_params.json']
    if (stage/'selection_before_secondary.json').exists():
        preserved.append(stage/'selection_before_secondary.json')
    before = {str(path):sha(path) for path in preserved}
    export = dict(updated_utc=datetime.now(timezone.utc).isoformat(),
        stage=stage_number,observed_candidates=len(rows),positive_on_global_and_range=len(positive),
        distinct_positive_financial_outcomes=len(distinct),
        baseline=baseline,primary=primary,top_eight=distinct[:8],pareto_frontier=frontier,
        primary_reselected=False,optimizer_reconfigured=False,promoted=False,
        primary_evidence_sha256=before)
    dump(target/'watchlist.json',export)
    for row in distinct[:8]:
        file = target/'parameter_controls'/(row['key']+'.json')
        if file.exists():
            assert read(file)==row['params']
        else:
            dump(file,row['params'])
    lines = ['# کنترل‌های پژوهشی مخصوص بازار رنج', '',
        'این گزارش، انتخاب اصلی آزمایش را عوض نمی‌کند. کاندیدهای دارای عملکرد متفاوت رنج را برای پژوهش بعدی نگه می‌دارد؛ هیچ کاندیدی لزوماً در همهٔ دوره‌ها بهتر نیست. از نتیجهٔ ۲۰۲۶ برای رتبه‌بندی آن‌ها استفاده نشده است.', '',
        'سود رنج زیر، جمع سود تسویه‌شدهٔ معاملات با برچسب رنج در حساب مشترک است؛ بازده یک استراتژی جداگانه که فقط رنج معامله کند نیست.', '',
        '| کاندید | سود کل ۲۰۲۵٪ | معاملات کل ۲۰۲۵ | سود خالص معاملات رنج ۲۰۲۵ | معاملات رنج ۲۰۲۵ | سود خالص رنج آموزش | معاملات رنج آموزش |',
        '|---|---:|---:|---:|---:|---:|---:|']
    display = [('شروع',baseline)]
    if primary:
        display.append(('پیشروی اصلی',primary))
    display += [(row['key'],row) for row in distinct[:8]]
    for name,row in display:
        lines.append(f'| {name} | {row["validation_return"]:.4f} | {row["validation_trades"]} | '
            f'{row["range_validation_net_pnl"]:.4f} | {row["range_validation_trades"]} | '
            f'{row["range_training_net_pnl"]:.4f} | {row["range_training_trades"]} |')
    lines += ['', 'کم بودن تعداد معاملات رنج، اطمینان نتیجه را محدود می‌کند. این فایل مجوز استفادهٔ واقعی یا انتقال به best نیست. شروط فعالیت و آزمون هزینهٔ اصلی حفظ می‌شوند.', '']
    (target/'REPORT_FA.md').write_text('\n'.join(lines),encoding='utf-8')
    assert before=={str(path):sha(path) for path in preserved}
    print(json.dumps(dict(stage=stage_number,candidates=len(rows),positive=len(positive),
        primary_range_validation_pnl=primary['range_validation_net_pnl'] if primary else None,
        original_range_validation_pnl=baseline['range_validation_net_pnl'],
        distinct_positive_outcomes=len(distinct),
        archive_leader_range_validation_pnl=distinct[0]['range_validation_net_pnl'] if distinct else None,
        primary_selection_unchanged=True)),flush=True)
    return export


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage',type=int,choices=(1,2,3,4),required=True)
    args=parser.parse_args()
    analyze(args.stage)
