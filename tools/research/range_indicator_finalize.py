"""Replay the frozen active candidate, render native reports and explain limits."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import shutil

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_indicator_campaign import CAMPAIGN, VERIFY, initialize, audit
from tools.research.range_campaign import dump, sha, SEEDS
from tools.research.range_indicator_review import labels, identity
from tools.research.range_evaluate import evaluate


def finalize():
    initialize()
    selected = json.loads((CAMPAIGN/'selection_before_secondary_check.json').read_text(encoding='utf-8'))
    source = CAMPAIGN/'candidates'/selected['selected']['key']/'params.json'
    assert sha(source) == selected['params_sha256']
    final = CAMPAIGN/'final'
    final.mkdir(parents=True, exist_ok=True)
    params = json.loads(source.read_text(encoding='utf-8'))
    paths = [ROOT/'indicators.py', ROOT/'strategies/_shared/presentation.py']
    paths += list((ROOT/'strategies/range_reversion').glob('*.py'))
    hashes = {str(p.relative_to(ROOT)): sha(p) for p in paths}
    frozen = final/'frozen_before_secondary.json'
    if frozen.exists():
        assert json.loads(frozen.read_text(encoding='utf-8'))['source_sha256'] == hashes
    else:
        research_hashes = {}
        for path in (ROOT/'tools/research').glob('range_indicator*.py'):
            target = final/'research_sources'/path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            research_hashes[path.name] = sha(target)
        dump(final/'research_params.json', params)
        dump(frozen, dict(created_utc=datetime.now(timezone.utc).isoformat(),
            source_sha256=hashes, params_sha256=sha(final/'research_params.json'),
            research_source_sha256=research_hashes,
            secondary_period=['2026-01-01', '2026-10-01'],
            independent_new_oos=False, no_further_tuning_after_this_replay=True))
    assert json.loads(frozen.read_text(encoding='utf-8'))['params_sha256'] == sha(final/'research_params.json')
    old = json.loads((ROOT/'outputs/range_reversion/campaign_20261021/final/selected_params.json').read_text(encoding='utf-8'))
    regimes, comparison, scenarios = labels(), [], {}
    for name, tune, start, end in (
        ('selected_validation_2025', params, '2025-01-01', '2026-01-01'),
        ('selected_secondary_2026', params, '2026-01-01', '2026-10-01'),
        ('selected_secondary_2026_double_cost', {**params, **{k: params[k]*2 for k in
            ('fee_rate', 'slippage_rate', 'funding_rate_per_8h')}}, '2026-01-01', '2026-10-01'),
        ('previous_sparse_validation_2025', old, '2025-01-01', '2026-01-01'),
        ('previous_sparse_secondary_2026', old, '2026-01-01', '2026-10-01'),
        ('selected_retrospective_2018_2022', params, '2018-01-01', '2022-01-01'),
    ):
        path = final/f'{name}.json'
        result = json.loads(path.read_text(encoding='utf-8')) if path.exists() else evaluate(tune, start, end, regimes, path)
        scenarios[name] = result
        group = result['regime_groups'].get('range', {})
        comparison.append(dict(scenario=name, net_return=result['total_profit_percent'],
            trades=result['closed_trades'], drawdown=result['maximum_drawdown'],
            profit_factor=result['profit_factor'], range_trades=group.get('trades', 0),
            range_pnl=group.get('net_pnl', 0), range_profit_factor=group.get('profit_factor'),
            explicit_fees_funding=result['regime_groups'].get('all', {}).get('fees_and_funding', 0)))
        print(json.dumps(comparison[-1]), flush=True)
    pd.DataFrame(comparison).to_csv(final/'comparison.csv', index=False)
    command = [sys.executable, '-B', '-m', 'strategies.range_reversion',
        '--params-file', str(final/'research_params.json'), '--start', '2026-01-01',
        '--end', '2026-10-01', '--no-show-chart', '--output-dir', str(final/'backtest'),
        '--result-json', str(final/'normal_result.json'), '--runtime-events', str(final/'runtime_events.jsonl')]
    dump(final/'normal_command.json', command)
    if not (final/'normal_result.json').exists():
        with (VERIFY/'final_native_reports.log').open('w', encoding='utf-8') as log:
            result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        assert result.returncode == 0, 'Native report failed: see final_native_reports.log'
    normal = json.loads((final/'normal_result.json').read_text(encoding='utf-8'))
    base = scenarios['selected_secondary_2026']
    parity = {k: dict(normal=normal[k], optimizer=base[k], equal=normal[k] == base[k]) for k in
              ('total_profit_percent', 'final_balance', 'closed_trades', 'maximum_drawdown')}
    dump(final/'financial_parity.json', parity)
    assert all(item['equal'] for item in parity.values())
    payload = json.loads(Path(normal['chart_data_file']).read_text(encoding='utf-8'))
    panel_series = {name for panel in payload['panels'] for name in panel['series']}
    assert {'stoch_k', 'stoch_d', 'choppiness', 'oversold', 'overbought', 'chop_floor'} <= panel_series
    assert {'entry_lower', 'entry_upper'} <= payload['overlays'].keys()
    for name in ('stoch_k', 'stoch_d', 'choppiness'):
        assert len(payload['indicators'][name]) == len(payload['times'])
        assert any(v is not None for v in payload['indicators'][name])
    if payload['events']:
        # Reuse the engine renderer for a view containing actual executions;
        # the full chart/equity/JSON remains untouched and stats are full-run.
        from chart_renderer import write_png
        end = min(len(payload['times']), max(e['bar'] for e in payload['events'])+97)
        view = dict(payload, times=payload['times'][:end],
            title=payload['title']+' | Trade inspection; full-run statistics',
            events=[e for e in payload['events'] if e['bar'] < end])
        write_png(view, final/'trade_inspection.png', min(500, end))
        dump(final/'trade_inspection_manifest.json', dict(source_chart_sha256=sha(Path(normal['chart_data_file'])),
            start_bar=max(0, end-500), end_bar_exclusive=end,
            financial_summary='Full-run statistics; view only changes the displayed candle window'))
    files = list((final/'backtest').rglob('*'))
    required = [final/'backtest'/name for name in (
        'chart.png', 'chart.html', 'chart.data.json', 'report_index.html', 'run_report.xlsx',
        'run_summary.csv', 'run.log', 'trades/data_orders.csv', 'trades/data_orders.xlsx')]
    assert all(path.is_file() and path.stat().st_size for path in required)
    counts = []
    for directory in sorted(CAMPAIGN.glob('stage_*')):
        rows, seed_results = [], []
        for seed in SEEDS:
            out = directory/f'seed_{seed}'
            assert (out/'completed.json').exists()
            frame = pd.read_csv(out/'optimization_results.csv', usecols=['parameters_json', 'error'])
            assert frame.error.isna().all()
            assert frame.parameters_json.map(lambda x: json.loads(x)['leverage'] == 5).all()
            rows.append(len(frame))
            winner_params = json.loads((out/'best_params.json').read_text(encoding='utf-8'))
            winner_key, _ = identity(winner_params)
            winner_path = CAMPAIGN/'candidates'/winner_key/'validation_2025.json'
            winner_result = (json.loads(winner_path.read_text(encoding='utf-8')) if winner_path.exists() else
                evaluate(winner_params, '2025-01-01', '2026-01-01', regimes, winner_path))
            seed_results.append(dict(seed=seed, net_return=winner_result['total_profit_percent'],
                trades=winner_result['closed_trades'], drawdown=winner_result['maximum_drawdown'],
                parameter_file=str((out/'best_params.json').relative_to(ROOT))))
        counts.append(dict(stage=directory.name, optimizer_runs=len(rows), training_evaluations=sum(rows),
            native_validation_winners=seed_results,
            native_validation_median_return=float(pd.Series([r['net_return'] for r in seed_results]).median())))
    cost = scenarios['selected_secondary_2026_double_cost']
    group = base['regime_groups'].get('range', {})
    checks = dict(validation_robust=selected['selected']['robust_validation_pass'],
        secondary_net_positive=base['total_profit_percent'] > 0,
        secondary_at_least_75_trades=base['closed_trades'] >= 75,
        secondary_drawdown_at_most_15=base['maximum_drawdown'] >= -15,
        secondary_range_pf_at_least_1_2=(group.get('profit_factor') or 0) >= 1.2,
        secondary_double_cost_positive=cost['total_profit_percent'] > 0)
    result = dict(selection=selected, scenarios=scenarios, checks=checks,
        strong_target_met=all(checks.values()), stages=counts,
        chart_panels=[panel['title'] for panel in payload['panels']],
        required_artifacts=[str(p.relative_to(ROOT)) for p in required], architecture=audit())
    dump(CAMPAIGN/'final_evaluation.json', result)
    dump(final/'delivery_verification.json', dict(financial_parity=parity,
        chart_series_present=True, artifact_count=len([p for p in files if p.is_file()]),
        required_files=[str(p.relative_to(ROOT)) for p in required]))
    write_report(result, comparison)


def write_report(result, comparison):
    selected = result['selection']['selected']
    training = selected.get('training_evidence')
    lines = ['# دور دوم استراتژی رنج: اندیکاتور و تعداد معامله', '',
        'نتیجهٔ این دور: ' + ('معیارهای عددی تعیین‌شده عبور کردند.' if result['strong_target_met'] else
            '**هنوز معیارهای سوددهی قوی عبور نکرده‌اند؛ این نسخه کاندیدای پژوهشی است.**'), '',
        '## تغییر استراتژی و معماری', '',
        '- Stochastic K/D و Choppiness در `indicators.py` پیاده شدند؛ فرمول‌ها در تست عددی مستقل بررسی شدند.',
        '- ورود: تقاطع برگشتی K/D در ناحیهٔ افراطی، دور از میانگین بولینگر، با فضای کافی تا هدف نسبت به ATR و هزینه. خروج در برگشت به میانگین یا استاپ/سقف زمان.',
        '- Choppiness در نسخهٔ دوم ورودهای رونددار را فیلتر می‌کند؛ در نسخهٔ اول فقط برای تشخیص روی چارت نمایش داده می‌شود.',
        '- پنل K/D با خطوط اشباع، پنل Choppiness با آستانه، و مرزهای مجاز ورود روی چارت واقعی PNG/HTML/JSON حضور دارند.',
        '- یک hook عمومی نمایش (`customize_chart_spec`) به سازندهٔ مشترک چارت اضافه شد؛ نام اندیکاتور و پنل داخل استراتژی می‌ماند.',
        '- از ۱۶۲ فایل تولیدی موجود، فقط `indicators.py` و `strategies/_shared/presentation.py` تغییر کرده‌اند. حسابداری، اجرا، سایزینگ، هزینه و تولید گزارش تغییر نکردند؛ فایل‌های تغییرکردهٔ قبلی کاربر حفظ شدند.',
        '- اهرم تمام کاندیداها و معاملات ۵، ریسک ثابت هر معامله ۰٫۵٪ و سقف exposure برابر ۲ مانده است.', '',
        '## آزمایش و انتخاب', '',
        '- آموزش: ۲۰۲۲ تا پایان ۲۰۲۴؛ انتخاب تطبیقی: ۲۰۲۵. دورهٔ ژانویه تا سپتامبر ۲۰۲۶ در پژوهش قبلی دیده شده و آزمون مستقل تازه محسوب نمی‌شود.',
        '- هر مرحله پنج seed مستقلِ تصادفی داشت (استقلال نمونهٔ بازار یا آزمون آماری مستقل ایجاد نمی‌کند). جدول زیر همهٔ اجراها را پوشش می‌دهد.', '',
        '| مرحله | توضیح | اجرا | ارزیابی آموزشی | میانهٔ سود ۲۰۲۵ برای best_params خروجی موتور٪ |', '|---|---|---:|---:|---:|']
    descriptions = ['استوکاستیک بدون فیلتر رنج', 'افزودن فیلتر Choppiness', 'جستجوی طولانی و متمرکز همان قواعد']
    for i, row in enumerate(result['stages']):
        lines.append(f"| {row['stage']} | {descriptions[i]} | {row['optimizer_runs']} | {row['training_evaluations']} | {row['native_validation_median_return']:.3f} |")
    lines += ['', '- قبل از بازپخش ثانویه، ترتیب انتخاب و پارامترها فریز شد. حداقل ۲۵۰ معامله برای shortlist آموزش و ۱۰۰ معامله برای صلاحیت فعالیتِ ۲۰۲۵ اعمال شد؛ خروجی خام و امتیاز موتور دستکاری نشده است.',
        '- از هر seed دوازده کاندیدای برتر بازده آموزشی با سقف افت ۲۵٪ و برگزیده‌های validation موتور بررسی شدند. نتیجهٔ این انتخاب تطبیقی، آزمون مستقل نیست.',
        f"- کاندیدای پژوهشی: `{selected['key']}`؛ سود ۲۰۲۵: {selected['net_return']:.3f}٪؛ معامله: {selected['trades']}؛ دوبرابر هزینه: {selected['double_cost_return']:.3f}٪.",
        f"- نسبت همسایه‌های سودده در ۲۰۲۵: {selected['positive_neighbor_ratio']:.1%}؛ میانهٔ بازده همسایه‌ها: {selected['median_neighbor_return']:.3f}٪.", '',
        '## مقایسهٔ واقعی با هزینه', '',
        '| سناریو | سود خالص٪ | معامله | افت سرمایه٪ | PF | معاملهٔ رنج | سود بسته‌شده در رنج، واحد حساب |',
        '|---|---:|---:|---:|---:|---:|---:|']
    if training:
        location = lines.index('## مقایسهٔ واقعی با هزینه')
        lines[location:location] = [f"آموزش ۲۰۲۲–۲۰۲۴ همین کاندیدا: {training['net_return']:.3f}٪، {training['trades']} معامله، افت {training['drawdown']:.3f}٪. انتخاب شدن با سود validation، زیان آموزش را پنهان نمی‌کند.", '']
    for row in comparison:
        lines.append(f"| {row['scenario']} | {row['net_return']:.3f} | {row['trades']} | {row['drawdown']:.3f} | {row['profit_factor']:.3f} | {row['range_trades']} | {row['range_pnl']:.2f} |")
    lines += ['', 'برچسب رنج برای مقایسه از روز کامل قبلی و معیار ثابت ADX/efficiency می‌آید؛ با فیلتر ورود Choppiness یکی نیست. سود گروه‌ها از تسویهٔ واقعی موتور است؛ نتیجهٔ کل، mark-to-market پوزیشن باز نهایی را نیز دربرمی‌گیرد.',
        'کارمزد هر سمت ۰٫۰۵٪، لغزش هر سمت ۰٫۰۱٪ و funding ثابت ۰٫۰۰۵٪ در هشت ساعت است؛ funding تاریخی صرافی استفاده نشده. در فشار هزینه هر سه دوبرابر شدند.', '',
        '## معیارها', '']
    lines += [f"- `{key}`: {'عبور' if value else 'عدم عبور'}" for key, value in result['checks'].items()]
    lines += ['', '## شواهد و بازپخش', '',
        '- [چارت تعاملی](final/backtest/chart.html)', '- [داشبورد گزارش موتور](final/backtest/report_index.html)',
        '- [نمای نزدیک از معاملات واقعی و اندیکاتورها](final/trade_inspection.png)',
        '- [پارامتر پژوهشی](final/research_params.json)', '- [مقایسه CSV](final/comparison.csv)',
        '- [پاریتی مالی](final/financial_parity.json)', '- [ممیزی معماری](architecture_after.json)',
        '- تست‌های عددی، عدم نگاه به آینده، شکاف داده، نمودار، مسیر مالی مشترک، قرارداد CLI و حسابداری در `outputs/verification/range_indicators_20261021/` ذخیره‌اند.', '',
        '```powershell', 'python -m strategies.range_reversion --params-file outputs/range_reversion/indicators_20261021/final/research_params.json --start 2026-01-01 --end 2026-10-01 --no-show-chart --output-dir outputs/range_reversion/indicator_replay', '```', '',
        'اسنپ‌شات منابع، grid، فرمان‌ها، همهٔ کاندیداها و نتیجه‌های زیان‌ده حفظ شده‌اند. پژوهش دور اول بازنویسی نشده است.']
    (CAMPAIGN/'REPORT_FA.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')


if __name__ == '__main__':
    finalize()
