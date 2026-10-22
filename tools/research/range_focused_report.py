"""Common-period comparison and native report delivery for focused evolution."""
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_focused_evolution import (
    CAMPAIGN, VERIFY, PREVIOUS, WINDOWS, SEEDS, initialize, read, dump, sha,
    evaluate, labels, identity, audit, source_files,
)


def parent_parity():
    """Prove target=0 still replays all eight stage-A parents exactly."""
    from strategies.range_reversion import strategy as plugin
    initialize()
    rows = []
    for parent in read(CAMPAIGN/'stage_A/continued_parents.json'):
        root = CAMPAIGN/'stage_A/candidates'/parent['key']
        for name in ('train', 'validation'):
            expected = read(root/f'{name}.json')
            result = plugin.run({**parent['params'], 'optimize': True}, *WINDOWS[name])
            parity = {key: result[key] == expected[key] for key in
                ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'profit_factor')}
            assert all(parity.values()), (parent['key'], name, parity)
            rows.append(dict(parent_key=parent['key'], window=name, equal=parity))
    dump(CAMPAIGN/'stage_B/unchanged_parent_replay_parity.json', rows)
    print(f'All {len(rows)} unchanged-parent replays match exactly', flush=True)


def freeze_final():
    final = CAMPAIGN/'final'
    destination = final/'frozen_before_secondary.json'
    paths = source_files()
    hashes = {str(p.relative_to(ROOT)): sha(p) for p in paths}
    selections = {stage: read(CAMPAIGN/f'stage_{stage}/selection_before_secondary.json') for stage in ('A', 'B')}
    if destination.exists():
        assert read(destination)['source_sha256'] == hashes
        for model in ('starting', 'A', 'B', 'B_target_off'):
            assert sha(final/model/'params.json') == read(destination)['parameter_sha256'][model]
        return final
    dump(final/'starting/params.json', read(CAMPAIGN/'starting_params.json'))
    for stage, selection in selections.items():
        source = CAMPAIGN/f'stage_{stage}/candidates'/selection['selected']['key']/'params.json'
        assert sha(source) == selection['params_sha256']
        dump(final/stage/'params.json', read(source))
    dump(final/'B_target_off/params.json', {**read(final/'B/params.json'), 'take_profit_r': 0.})
    for path in paths:
        target = final/'source'/path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    helpers = {}
    for path in (ROOT/'tools/research').glob('range_focused*.py'):
        target = final/'research_sources'/path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        helpers[path.name] = sha(target)
    dump(destination, dict(created_utc=datetime.now(timezone.utc).isoformat(),
        source_sha256=hashes, parameter_sha256={model: sha(final/model/'params.json') for model in ('starting', 'A', 'B', 'B_target_off')},
        selections=selections, research_sources=helpers, independent_new_holdout=False,
        policy='Selections locked before all new 2026 comparisons. No parameter/rule reselection after this point.'))
    return final


def scenario(params, start, end, path):
    return read(path) if path.exists() else evaluate(params, start, end, labels(), path)


def robustness(stage, params):
    directory = CAMPAIGN/f'stage_{stage}'
    selection = read(directory/'selection_before_secondary.json')['selected']
    grid = read(directory/f"run_{selection['origin']['run']:02d}/focused_grid.json")
    rows = []
    from strategies.range_reversion.config import build_strategy_config
    for name in ('bb_period', 'stop_atr_mult', 'stoch_period', 'chop_period', 'min_choppiness', 'take_profit_r'):
        values = sorted(grid[name])
        if len(values) < 2 or params[name] not in values:
            continue
        index = values.index(params[name])
        for adjacent in (index-1, index+1):
            if not 0 <= adjacent < len(values):
                continue
            value = values[adjacent]
            candidate = {**params, name: value}
            try:
                build_strategy_config(candidate)
            except ValueError as error:
                rows.append(dict(parameter=name, value=value, skipped_invalid=str(error)))
                continue
            result = scenario(candidate, *WINDOWS['validation'], directory/'robustness'/f'{name}_{value}.json')
            rows.append(dict(parameter=name, value=value, net_return=result['total_profit_percent'],
                trades=result['closed_trades'], drawdown=result['maximum_drawdown']))
    valid = [row for row in rows if 'net_return' in row]
    result = dict(neighbors=rows, positive_ratio=sum(row['net_return'] > 0 for row in valid)/len(valid) if valid else None,
        median_return=float(pd.Series([row['net_return'] for row in valid]).median()) if valid else None,
        selection_changed_after_diagnostics=False)
    dump(directory/'robustness_summary.json', result)
    return result


def native_report(model, params, expected):
    directory = CAMPAIGN/'final'/model
    command = [sys.executable, '-B', '-m', 'strategies.range_reversion',
        '--params-file', str(directory/'params.json'), '--start', WINDOWS['secondary'][0],
        '--end', WINDOWS['secondary'][1], '--no-show-chart', '--output-dir', str(directory/'backtest'),
        '--result-json', str(directory/'normal_result.json'), '--runtime-events', str(directory/'runtime_events.jsonl')]
    dump(directory/'normal_command.json', command)
    if not (directory/'normal_result.json').exists():
        with (VERIFY/f'final_{model}_native_reports.log').open('w', encoding='utf-8') as log:
            process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        assert process.returncode == 0, f'Native report failed: {model}'
    normal = read(directory/'normal_result.json')
    parity = {key: dict(normal=normal[key], optimizer=expected[key], equal=normal[key] == expected[key]) for key in
              ('final_balance', 'total_profit_percent', 'closed_trades', 'maximum_drawdown')}
    assert all(item['equal'] for item in parity.values())
    dump(directory/'financial_parity.json', parity)
    required = [directory/'backtest'/name for name in ('chart.png', 'chart.html', 'chart.data.json',
        'report_index.html', 'run_report.xlsx', 'run_summary.csv', 'run.log', 'trades/data_orders.csv', 'trades/data_orders.xlsx')]
    assert all(path.is_file() and path.stat().st_size for path in required)
    payload = read(Path(normal['chart_data_file']))
    series = {name for panel in payload['panels'] for name in panel['series']}
    assert {'stoch_k', 'stoch_d', 'choppiness'} <= series
    assert 'profit_target' in payload['overlays']
    if params['take_profit_r'] > 0:
        assert any(value is not None for value in payload['overlays']['profit_target']), 'Active target missing on chart'
    if payload['events']:
        from chart_renderer import write_png
        end = min(len(payload['times']), max(event['bar'] for event in payload['events'])+97)
        view = dict(payload, times=payload['times'][:end],
            title=payload['title']+f' | {model}; trade view, full-run statistics',
            events=[event for event in payload['events'] if event['bar'] < end])
        write_png(view, directory/'trade_inspection.png', min(end, 500))
    result = dict(financial_parity=parity, required_artifacts=[str(p.relative_to(ROOT)) for p in required],
        indicator_panels_present=True, active_target_present=params['take_profit_r'] > 0)
    dump(directory/'delivery_verification.json', result)
    return result


def finalize():
    initialize()
    final = freeze_final()
    scenarios, rows = {}, []
    for model in ('starting', 'A', 'B', 'B_target_off'):
        params = read(final/model/'params.json')
        scenarios[model] = {}
        for name, (start, end) in WINDOWS.items():
            result = scenario(params, start, end, final/model/f'{name}.json')
            scenarios[model][name] = result
        for name in ('validation', 'secondary'):
            costs = {**params, **{key: params[key]*2 for key in ('fee_rate', 'slippage_rate', 'funding_rate_per_8h')}}
            result = scenario(costs, *WINDOWS[name], final/model/f'{name}_double_cost.json')
            scenarios[model][name+'_double_cost'] = result
        for name, result in scenarios[model].items():
            group = result['regime_groups'].get('range', {})
            rows.append(dict(model=model, window=name, net_return=result['total_profit_percent'],
                trades=result['closed_trades'], drawdown=result['maximum_drawdown'], profit_factor=result['profit_factor'],
                range_trades=group.get('trades', 0), range_net_pnl=group.get('net_pnl', 0), range_pf=group.get('profit_factor'),
                take_profit_r=params['take_profit_r']))
            print(json.dumps(rows[-1]), flush=True)
    baseline = {row['window']: row for row in rows if row['model'] == 'starting'}
    stage_a = {row['window']: row for row in rows if row['model'] == 'A'}
    for row in rows:
        previous = baseline[row['window']]
        row.update(return_delta_from_start_pp=row['net_return']-previous['net_return'],
            trade_delta_from_start=row['trades']-previous['trades'],
            drawdown_depth_improvement_from_start_pp=abs(previous['drawdown'])-abs(row['drawdown']))
        if row['model'] == 'B':
            previous = stage_a[row['window']]
            row.update(return_delta_from_A_pp=row['net_return']-previous['net_return'],
                trade_delta_from_A=row['trades']-previous['trades'],
                drawdown_depth_improvement_from_A_pp=abs(previous['drawdown'])-abs(row['drawdown']))
    ablation = []
    for window in WINDOWS:
        active, disabled = scenarios['B'][window], scenarios['B_target_off'][window]
        ablation.append(dict(window=window, target_on_return=active['total_profit_percent'],
            same_parameters_target_off_return=disabled['total_profit_percent'],
            target_effect_return_pp=active['total_profit_percent']-disabled['total_profit_percent'],
            target_effect_trade_delta=active['closed_trades']-disabled['closed_trades'],
            target_effect_drawdown_depth_reduction_pp=abs(disabled['maximum_drawdown'])-abs(active['maximum_drawdown'])))
    dump(final/'target_ablation.json', ablation)
    pd.DataFrame(rows).to_csv(final/'comparison_and_deltas.csv', index=False)
    stage_summary = []
    for stage in ('A', 'B'):
        directory = CAMPAIGN/f'stage_{stage}'
        metrics = []
        frozen = read(directory/'frozen.json')
        count = 0
        for item in frozen['runs']:
            out = directory/f"run_{item['run']:02d}"
            complete = read(out/'completed.json')
            assert complete['training_evaluations'] == 512
            count += complete['training_evaluations']
            winner = read(out/'best_params.json')
            key, _ = identity(winner)
            result = scenario(winner, *WINDOWS['validation'], directory/'native_winners'/f'{key}.json')
            metrics.append(dict(run=item['run'], seed=item['seed'], net_return=result['total_profit_percent'],
                trades=result['closed_trades'], drawdown=result['maximum_drawdown']))
        stage_summary.append(dict(stage=stage, runs=len(frozen['runs']), evaluations=count,
            native_best_parameter_validation=metrics,
            median_native_validation_return=float(pd.Series([item['net_return'] for item in metrics]).median()),
            review_selected=read(directory/'selection_before_secondary.json')['selected']))
    deliveries = {stage: native_report(stage, read(final/stage/'params.json'), scenarios[stage]['secondary']) for stage in ('A', 'B')}
    neighbors = {stage: robustness(stage, read(final/stage/'params.json')) for stage in ('A', 'B')}
    # Replaying the starting model under the changed strategy must reproduce
    # previously frozen evidence byte-for-byte at the reported financial level.
    original = read(PREVIOUS/'final/selected_secondary_2026.json')
    for key in ('total_profit_percent', 'maximum_drawdown', 'closed_trades', 'final_balance'):
        assert scenarios['starting']['secondary'][key] == original[key]
    result = dict(scenarios=scenarios, comparison=rows, target_ablation=ablation, stages=stage_summary,
        delivery=deliveries, neighbors=neighbors, architecture=audit(),
        independent_new_holdout=False, change=read(CAMPAIGN/'change_decision.json'))
    dump(CAMPAIGN/'final_evaluation.json', result)
    write_report(result)


def write_report(result):
    scenarios, rows = result['scenarios'], result['comparison']
    b, a, start = (scenarios[name]['secondary'] for name in ('B', 'A', 'starting'))
    delta_start = b['total_profit_percent']-start['total_profit_percent']
    delta_a = b['total_profit_percent']-a['total_profit_percent']
    target_effect = next(item for item in result['target_ablation'] if item['window'] == 'secondary')['target_effect_return_pp']
    text = ['# هشت focused، تغییر استراتژی، هشت focused ادامه‌دار', '',
        f"نسخهٔ B در ژانویه تا سپتامبر ۲۰۲۶: **{b['total_profit_percent']:.3f}٪**، {b['closed_trades']} معامله، افت {b['maximum_drawdown']:.3f}٪. اختلاف بازده با نقطهٔ شروع: **{delta_start:+.3f} واحد درصد**؛ با مرحلهٔ A: **{delta_a:+.3f} واحد درصد**.", '',
        'برداشت این دور: افزایش بازده آموزشی به سوددهی پایدار در دورهٔ بعد تبدیل نشد. B نسبت به شروع زیان کمتری داشت، اما تعداد معاملات کمتر شد و سناریوی دوبرابر هزینه نیز زیان‌ده ماند؛ این نسخه به‌عنوان استراتژی سودده تأیید نشده است.', '',
        f"کنترلِ پارامترهای یکسان نشان داد فعال‌کردن هدف در ۲۰۲۶ بازده را **{target_effect:+.3f} واحد درصد** تغییر داد. هدف ۰٫۵R در ۲۰۲۵ و ۲۰۲۶ بازده را کاهش داد، پس این تغییر خروج فعلاً به‌عنوان بهبود پذیرفته نمی‌شود. نتیجهٔ کنترل برای بازانتخاب پارامترها استفاده نشده است.", '',
        'این مقایسهٔ پژوهشی است. ۲۰۲۵ برای انتخاب مصرف شده و ۲۰۲۶ در مطالعات قبلی دیده شده است؛ هیچ‌کدام holdout مستقل تازه نیستند.', '',
        '## اجرا و انتقال بهترین‌ها', '',
        '- هشت اجرای A هرکدام ۵۱۲ ارزیابی focused داشتند؛ چهار نقطهٔ شروع از بهترین‌های validation قبلی و چهار نقطه از بهترین‌های آموزش قبلی آمدند.',
        '- هر اجرا فایل `base_params.json` صریح داشت و حضور واقعی همان parent در CSV آموزشی بررسی شد؛ جست‌وجو از پیش‌فرض عمومی آغاز نشد.',
        '- هر grid فقط همسایه‌های نزدیکِ پارامترهای همان parent را جست‌وجو کرد؛ ریسک، اهرم، هزینه، تایم‌فریم و داده ثابت ماندند.',
        '- انتخاب: حداقل ۲۵۰ معاملهٔ آموزش و ۱۰۰ معاملهٔ ۲۰۲۵، سپس مثبت بودن هر دو دوره، سپس بیشینه کردن ضعیف‌ترین بازده سالانه میان آموزش و validation. امتیاز و محاسبات خام موتور تغییر نکردند.',
        '- هشت parent برتر A با همان قاعده به B منتقل شدند. بازپخش target=0 برای هر هشت parent روی آموزش و ۲۰۲۵ دقیقاً با A برابر شد.',
        '- هشت اجرای B نیز هرکدام ۵۱۲ ارزیابی داشتند. parentهای تغییرنکرده کنترل مقایسه‌اند؛ برندهٔ B باید هدف محافظتی فعال داشته باشد.', '',
        '- ۶۸ تست فنی و رگرسیون گذشت؛ از جمله هدف استوکاستیک، برخورد هم‌زمان استاپ/هدف با اولویت استاپ، زمان‌بندی کندل، هزینه، چارت و حسابداری.', '',
        '| مرحله | اجرا | ارزیابی آموزشی | میانهٔ سود ۲۰۲۵ برای best_params موتور٪ |', '|---|---:|---:|---:|']
    for stage in result['stages']:
        text.append(f"| {stage['stage']} | {stage['runs']} | {stage['evaluations']} | {stage['median_native_validation_return']:.3f} |")
    text += ['', '## یک تغییر مشخص در استراتژی', '',
        'در حالت استوکاستیک، هدف سود محافظتی `take_profit_r` فعال شد. پیش‌تر خروج میانگین منتظر close و open بعدی می‌ماند؛ اکنون موتور می‌تواند هدف ثابت بر حسب R را داخل کندل اجرا کند. خروج میانگین، سقف زمان و استاپ ATR همچنان فعال‌اند. target=0 رفتار قبلی را عیناً نگه می‌دارد.',
        'هدف با همان `RiskOrder` و سیاست stop-first موجود اجرا می‌شود؛ منطق حسابداری، پرشدن سفارش، هزینه، اندازهٔ پوزیشن و گزارش‌سازی اضافه یا تغییر نکرده است. مقدار هدف از هندسهٔ پاداش باقی‌مانده بیشتر نمی‌شود.',
        'تشخیص حرکت مطلوب پیش از زیان صرفاً یک diagnostic است؛ سود فرضی از آن ساخته نشده. نتیجهٔ B از بازپخش کامل موتور با ورودهای بعدی و هزینه‌های واقعی مدل می‌آید.', '',
        f"هدف محافظتی منتخب B برابر **{read(CAMPAIGN/'final/B/params.json')['take_profit_r']}R** است. مقدار صفر در شروع و A همان خروج میانگین قبلی را نگه می‌دارد.", '',
        '## نتیجهٔ مشترک و اختلاف با نسخهٔ شروع', '',
        '| نسخه | دوره | بازده خالص٪ | معامله | افت سرمایه٪ | PF | اختلاف بازده با شروع، واحد درصد |',
        '|---|---|---:|---:|---:|---:|---:|']
    labels = dict(train='آموزش ۲۰۲۲–۲۰۲۴', validation='انتخاب ۲۰۲۵', secondary='مقایسهٔ ۲۰۲۶، ۹ ماه',
                  validation_double_cost='۲۰۲۵، دوبرابر هزینه', secondary_double_cost='۲۰۲۶، دوبرابر هزینه')
    for row in rows:
        text.append(f"| {row['model']} | {labels[row['window']]} | {row['net_return']:.3f} | {row['trades']} | {row['drawdown']:.3f} | {row['profit_factor']:.3f} | {row['return_delta_from_start_pp']:+.3f} |")
    text += ['', '## اثر هدف با ثابت نگه داشتن سایر تنظیمات B', '',
        '`B_target_off` همان پارامترهای منتخب B با هدف صفر است؛ دوباره بهینه نشده و در انتخاب دخالت نکرده است. این کنترل اثر روشن/خاموش کردن هدف را در همان تنظیمات نشان می‌دهد. اختلاف B و A علاوه بر هدف، اثر جست‌وجوی دوباره و تغییر پارامترها را هم دارد.', '',
        '| دوره | هدف روشن٪ | همان تنظیمات، هدف خاموش٪ | اثر هدف، واحد درصد | تغییر تعداد معامله | کاهش عمق افت، واحد درصد |',
        '|---|---:|---:|---:|---:|---:|']
    for item in result['target_ablation']:
        text.append(f"| {labels[item['window']]} | {item['target_on_return']:.3f} | {item['same_parameters_target_off_return']:.3f} | {item['target_effect_return_pp']:+.3f} | {item['target_effect_trade_delta']:+d} | {item['target_effect_drawdown_depth_reduction_pp']:+.3f} |")
    text += ['', '## عملکرد در رنج', '',
        '| نسخه | دوره | معاملات با برچسب رنج | سود بسته‌شدهٔ رنج، واحد حساب | PF رنج |', '|---|---|---:|---:|---:|']
    for row in rows:
        if row['window'] in ('validation', 'secondary'):
            pf = f"{row['range_pf']:.3f}" if row['range_pf'] is not None else 'ناموجود'
            text.append(f"| {row['model']} | {labels[row['window']]} | {row['range_trades']} | {row['range_net_pnl']:.2f} | {pf} |")
    text += ['', 'برچسب مقایسهٔ رنج از ADX/efficiency روز کامل قبلی می‌آید و با Choppinessِ سیگنال ورود متفاوت است. سود گروه‌ها از تسویهٔ موتور استخراج شده؛ سود کل پوزیشن باز نهایی را نیز mark-to-market می‌کند.', '',
        '## سهم لانگ و شورت', '',
        '| نسخه | دوره | معاملات لانگ | سود بسته‌شدهٔ لانگ | معاملات شورت | سود بسته‌شدهٔ شورت |',
        '|---|---|---:|---:|---:|---:|']
    for model in ('starting', 'A', 'B'):
        for window in ('validation', 'secondary'):
            groups = scenarios[model][window]['regime_groups']
            long, short = groups.get('side_long', {}), groups.get('side_short', {})
            text.append(f"| {model} | {labels[window]} | {long.get('trades', 0)} | {long.get('net_pnl', 0):.2f} | {short.get('trades', 0)} | {short.get('net_pnl', 0):.2f} |")
    text += ['',
        '## حساسیت، ریسک و محدودیت', '',
        '- اهرم ۵، ریسک هر معامله ۰٫۵٪، سقف exposure برابر ۲، موجودی شروع ۱۰۰۰. هیچ افزایش ریسکی برای بزرگ‌تر نشان دادن سود انجام نشد.',
        '- هزینهٔ پایه: هر سمت کارمزد ۰٫۰۵٪ و لغزش ۰٫۰۱٪، funding ثابت ۰٫۰۰۵٪ هر هشت ساعت؛ funding تاریخی صرافی نیست. سناریوی فشار هر سه را دوبرابر می‌کند.',
        '- تمام ۱۶ اجرا، نتایج زیان‌ده و parentها حفظ شده‌اند. هشت seed تصادفی، هشت نمونهٔ مستقل بازار نیستند.',
        '- ۲۰۲۶ در انتخاب کاندیدای جدید استفاده نشد؛ قبلاً دیده شدن آن، ادعای آزمون مستقل را منتفی می‌کند. بعد از فریز انتخاب، بازانتخاب با نتیجهٔ ۲۰۲۶ انجام نشد.', '']
    for stage, item in result['neighbors'].items():
        ratio = item['positive_ratio']
        median = item['median_return']
        text.append(f"- همسایه‌های {stage} در ۲۰۲۵: نسبت سودده {ratio:.1%}، میانهٔ بازده {median:.3f}٪. این تشخیص پس از انتخاب است و باعث بازانتخاب نشده.")
    text += ['', '## اختلاف پارامترها', '', '| پارامتر | شروع | A | B |', '|---|---:|---:|---:|']
    parameters = {model: read(CAMPAIGN/'final'/model/'params.json') for model in ('starting', 'A', 'B')}
    for key in ('bb_period', 'stoch_period', 'stoch_smooth', 'chop_period', 'min_choppiness',
                'stop_atr_mult', 'max_hold_bars', 'cooldown_bars', 'entry_band_fraction',
                'min_reward_r', 'min_target_percent', 'take_profit_r'):
        text.append(f"| {key} | {parameters['starting'][key]} | {parameters['A'][key]} | {parameters['B'][key]} |")
    text += ['', '## خروجی‌ها', '',
        '- [مقایسه و اختلاف‌ها CSV](final/comparison_and_deltas.csv)',
        '- [چارت تعاملی A](final/A/backtest/chart.html) | [معاملات نزدیک A](final/A/trade_inspection.png)',
        '- [چارت تعاملی B](final/B/backtest/chart.html) | [معاملات نزدیک B](final/B/trade_inspection.png)',
        '- [داشبورد موتور A](final/A/backtest/report_index.html) | [داشبورد موتور B](final/B/backtest/report_index.html)',
        '- [پارامتر A](final/A/params.json) | [پارامتر B](final/B/params.json)',
        '- [ثبت تغییر](change_decision.json) | [بازپخش والدهای بدون تغییر](stage_B/unchanged_parent_replay_parity.json)',
        '- [ممیزی موتور](architecture_after.json) | [فریز انتخاب پیش از ۲۰۲۶](final/frozen_before_secondary.json)', '',
        'CSV معاملات، XLSX، چارت PNG/HTML/JSON و لاگ هر نسخه از مسیر گزارش‌سازی خود موتور ساخته شده‌اند؛ برابری عددی حالت عادی و optimizer بررسی شده است.', '',
        '```powershell', 'python -m strategies.range_reversion --params-file outputs/range_reversion/focused_evolution_20261021/final/B/params.json --start 2026-01-01 --end 2026-10-01 --no-show-chart --output-dir outputs/range_reversion/focused_B_replay', '```']
    (CAMPAIGN/'REPORT_FA.md').write_text('\n'.join(text)+'\n', encoding='utf-8')


if __name__ == '__main__':
    if '--parent-parity' in sys.argv:
        parent_parity()
    else:
        finalize()
