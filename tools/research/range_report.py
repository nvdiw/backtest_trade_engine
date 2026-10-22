"""Build a comparison from recorded engine results; never recompute PnL."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research.range_campaign import CAMPAIGN, dump


def build_report():
    import pandas as pd
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    parts = [pd.read_csv(path) for path in sorted(CAMPAIGN.glob('stage_*/comparison.csv'))]
    frame = pd.concat(parts, ignore_index=True)
    frame.to_csv(CAMPAIGN/'all_stage_comparisons.csv', index=False)
    rows = []
    for (stage, window), group in frame.groupby(['stage', 'window']):
        frozen = json.loads((CAMPAIGN/f'stage_{stage:02d}'/'frozen.json').read_text(encoding='utf-8'))
        dates = frozen.get('search_windows', dict(train_start='2020-01-01', train_end='2024-01-01',
                                                  validation_start='2024-01-01', validation_end='2025-01-01'))
        sample_start, sample_end = (('2024-01-01', '2025-01-01') if window == 'validation'
                                    else ('2025-01-01', '2026-01-01'))
        role = ('in_training' if dates['train_start'] <= sample_start and dates['train_end'] >= sample_end
                else 'inner_selection' if dates['validation_start'] == sample_start and dates['validation_end'] == sample_end
                else 'development')
        rows.append(dict(stage=int(stage), window=window, runs=len(group),
            sample_role=role, train_start=dates['train_start'], train_end=dates['train_end'],
            median_profit=float(group.profit_percent.median()), worst_profit=float(group.profit_percent.min()),
            best_profit=float(group.profit_percent.max()), positive_runs=int((group.profit_percent > 0).sum()),
            median_drawdown=float(group.max_dd.abs().median()), median_trades=float(group.trades.median()),
            median_range_profit_factor=float(group.range_profit_factor.median()),
            median_range_trades=float(group.range_trades.median())))
    summary = pd.DataFrame(rows)
    summary.to_csv(CAMPAIGN/'stage_summary.csv', index=False)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), constrained_layout=True)
    for window, color, shift in [('validation', '#2563eb', -.15), ('development', '#f97316', .15)]:
        data = summary[summary.window == window]
        label = '2024 evaluation' if window == 'validation' else '2025 evaluation'
        axes[0].bar(data.stage + shift, data.median_profit, width=.28, label=label, color=color)
        axes[1].bar(data.stage + shift, data.median_drawdown, width=.28, label=label, color=color)
    for ax in axes:
        ax.set_xticks(sorted(frame.stage.unique()))
        ax.set_xlabel('Research stage (five seeds; see report for sample roles)')
        ax.grid(axis='y', alpha=.2)
        ax.axhline(0, color='#334155', linewidth=.8)
    axes[0].set_ylabel('Median net return (%)')
    axes[1].set_ylabel('Median maximum drawdown magnitude (%)')
    axes[0].set_title('Net performance including execution costs')
    axes[1].set_title('Risk at fixed 0.5% risk/trade and 5x leverage')
    axes[0].legend()
    fig.savefig(CAMPAIGN/'stage_comparison.png', dpi=160)
    plt.close(fig)

    architecture_path = CAMPAIGN/'architecture_after.json'
    architecture = json.loads(architecture_path.read_text(encoding='utf-8')) if architecture_path.exists() else {}
    lines = ['# گزارش توسعهٔ Range Reversion', '',
        'نماد: BTC؛ تایم‌فریم: ۱۵ دقیقه؛ اهرم: دقیقاً ۵؛ ریسک هر معامله: ۰٫۵٪؛ سرمایهٔ اولیه: ۱۰۰۰.', '',
        '## معماری', '',
        f"طبق مقایسهٔ SHA-256، تعداد {architecture.get('checked_existing_production_files', '?')} فایل موجود تولیدی بدون تغییر مانده‌اند. "
        f"فایل‌های تغییرکرده در engine: {architecture.get('changed', '?')}.",
        'استراتژی فقط در بستهٔ خودش اضافه شده است. ثبت نام کوتاه با strategy.json انجام می‌شود. '
        'محاسبات مالی، sizing، هزینه‌ها، اجرای سفارش، chart، CSV، XLSX و log از مسیر مشترک می‌آیند.', '',
        '## پروتکل', '',
        'آموزش: ۲۰۲۰ تا پایان ۲۰۲۳؛ validation برای انتخاب: ۲۰۲۴؛ دادهٔ تشخیص و توسعه: ۲۰۲۵. '
        'این دو بخش آخر با توجه به استفاده در انتخاب و توسعه، آزمون مستقل نهایی نیستند.',
        'مراحل ۶ و ۷ با همان کد مرحلهٔ ۵ روی ۲۰۲۲–۲۰۲۴ آموزش و روی ۲۰۲۵ انتخاب می‌کنند. '
        'مرحلهٔ ۸ با گسترش دامنهٔ دوره‌های بولینگر، روی ۲۰۱۸–۲۰۲۴ آموزش و روی ۲۰۲۵ انتخاب می‌کند. '
        'بنابراین نتیجهٔ ۲۰۲۴ این مراحل داخل آموزش و نتیجهٔ ۲۰۲۵ انتخابی است. '
        'نمونه‌های کم‌معامله در یک بررسی جداگانه ارزیابی شده‌اند؛ این‌ها برندگان اولیه را بازنویسی نمی‌کنند. '
        'دادهٔ ۲۰۲۶ در هیچ آموزش یا انتخابی وارد نشده است.',
        'در هر مرحله پنج seed اجرا شده است. پنج seed به معنی پنج بازار مستقل نیست. '
        'نسخهٔ کد، تنظیمات، grid، بودجه، فرمان‌ها و hash منبع در پوشهٔ هر مرحله حفظ شده‌اند.',
        'کارمزد هر fill برابر ۰٫۰۵٪، slippage هر fill برابر ۰٫۰۱٪، funding فرضی هر ۸ ساعت برابر ۰٫۰۰۵٪ است. '
        'funding دادهٔ تاریخی واقعی صرافی نیست؛ یک proxy ثابت است.', '',
        '## مقایسهٔ پنج اجرای هر مرحله', '',
        '|مرحله|بخش|میانهٔ سود خالص|بدترین تا بهترین سود|اجراهای مثبت|میانهٔ افت سرمایه|میانهٔ معاملات|PF رنج|',
        '|---|---|---:|---:|---:|---:|---:|---:|']
    for row in rows:
        year = '۲۰۲۴' if row['window'] == 'validation' else '۲۰۲۵'
        label = {'in_training': 'داخل آموزش ', 'inner_selection': 'انتخاب ', 'development': 'توسعه '}[row['sample_role']]+year
        lines.append(f"|{row['stage']}|{label}|{row['median_profit']:.2f}%|{row['worst_profit']:.2f}% تا {row['best_profit']:.2f}%|"
                     f"{row['positive_runs']}/5|{row['median_drawdown']:.2f}%|{row['median_trades']:.0f}|{row['median_range_profit_factor']:.2f}|")
    lines += ['', '![مقایسهٔ مراحل](stage_comparison.png)', '', '## معنی بخش رنج', '',
        'روز رنج از ADX روزانهٔ ۱۴ و efficiency روزانهٔ ۲۰، فقط با دادهٔ روزهای قبلی، برچسب می‌گیرد. '
        'شرط ثابت: ADX ≤ 25 و efficiency ≤ 0.25. trend با ADX ≥ 30 یا efficiency ≥ 0.40 مشخص می‌شود. '
        'سایر روزها transition هستند. این تعریف برای همهٔ نسخه‌ها یکسان است و بهینه نشده است. '
        'عبارت Monthly در توضیح کوتاه protocol.json دقیق نیست؛ پیاده‌سازی و فایل causal_daily_regimes.csv روزانه‌اند.',
        'معاملات بر اساس رژیم هنگام ورود گروه‌بندی می‌شوند. سود گروه، جمع PnL تسویه‌شدهٔ engine است، '
        'بازده فرضی یک حساب مستقل در آن رژیم نیست. gross_pnl تنها کارمزد و funding را برمی‌گرداند؛ slippage در قیمت اجرا باقی می‌ماند.', '',
        '## شواهد', '',
        '- `stage_*/source/`: نسخهٔ ثابت منطق و پروفایل همان مرحله.',
        '- `stage_*/seed_*/optimization_results.xlsx`: نتیجهٔ optimizer با گزارش مشترک.',
        '- `stage_*/seed_*/evaluate_*.json`: نتیجه و تفکیک رژیم از engine.',
        '- `stage_*/seed_*/evaluate_*.trades.csv`: معاملات با اهرم و برچسب رنج/روند.',
        '- `architecture_before.json` و `architecture_after.json`: اثبات عدم تغییر فایل‌های موجود.',
        '- لاگ آزمون‌های نرم‌افزاری: `outputs/verification/range_reversion_20261021/`.', '']
    audit_path = CAMPAIGN/'campaign_audit.json'
    if audit_path.exists():
        audit = json.loads(audit_path.read_text(encoding='utf-8'))
        lines += ['## ممیزی اجراها', '',
            f"{audit['completed_optimizer_runs']} اجرای کامل optimizer با {audit['training_evaluations']} ارزیابی آموزشی ثبت شده است. "
            f"خطای optimizer: {audit['optimizer_errors']}؛ مغایرت اهرم: {len(audit['leverage_mismatches'])}؛ "
            f"مغایرت نسخه‌های منجمد: {len(audit['source_snapshot_mismatches'])}.",
            'ارزیابی‌های validation، هزینه، حساسیت و بازپخش در این عدد آموزشی شمرده نشده‌اند. '
            'یکسان‌بودن فایل‌های موجود نسبت به ابتدای همین کار سنجیده شده؛ تغییرهای قبلی workspace حفظ شده‌اند.',
            '۱۵ آزمون اختصاصی استراتژی و ۳۸ آزمون مسیر مشترک/قرارداد/حسابداری پاس شده‌اند؛ '
            'آزمون ۱۹تایی نهایی شامل ۱۵ آزمون اختصاصی و ۴ آزمون package است و نباید دوباره جمع زده شود.', '']
    choice_path = CAMPAIGN/'candidate_reviews/final_development_selection.json'
    if choice_path.exists():
        choice = json.loads(choice_path.read_text(encoding='utf-8')).get('chosen')
        if choice:
            lines += ['## کاندیدای انتخاب‌شده پیش از ۲۰۲۶', '',
                f"مرحلهٔ {choice['stage']}، seed {choice['seed']}، رتبهٔ {choice['rank']} در فهرست آموزشی جداگانه. "
                'این انتخاب پژوهشی، برنده‌ها یا امتیازهای عمومی optimizer را بازنویسی نمی‌کند.',
                f"آموزش ۲۰۱۸–۲۰۲۴: سود {choice['training_profit']:.2f}% با {choice['training_trades']} معامله. "
                f"انتخاب ۲۰۲۵: سود {choice['development_profit']:.2f}%، افت {abs(choice['development_drawdown']):.2f}%، "
                f"{choice['development_trades']} معامله و PF رنج {choice['range_profit_factor']:.2f}.",
                f"دوبرابر هزینه روی ۲۰۲۵: {choice['doubled_cost_profit']:.2f}%؛ "
                f"سهم همسایه‌های مثبت: {choice['neighbor_positive_fraction']*100:.1f}%. "
                'این داده‌ها در طراحی و انتخاب مصرف شده‌اند و آزمون مستقل نیستند.',
                'قاعدهٔ انتخاب و کل فهرست‌ها در `shortlist_protocol.md`، `development_selection_pool.csv` '
                'و `candidate_reviews/` ثبت شده‌اند. کاندیدای اولیهٔ کم‌معامله، مقایسه‌ای جداگانه بود و کاندیدای نهایی نیست.', '']
    final_path = CAMPAIGN/'final_evaluation.json'
    if final_path.exists():
        final = json.loads(final_path.read_text(encoding='utf-8'))
        lines += ['## ارزیابی نهایی', '', final['conclusion_fa'], '',
                  f"پارامتر انتخاب‌شده پیش از بازکردن holdout: مرحلهٔ {final['stage']}، seed {final['seed']}.", '',
                  '|سناریو|سود خالص|افت سرمایه|معاملات|Profit factor|', '|---|---:|---:|---:|---:|']
        for name, result in final['scenarios'].items():
            pf = float(result['profit_factor']) if result.get('profit_factor') is not None else float('nan')
            lines.append(f"|{name}|{result['total_profit_percent']:.2f}%|{result['maximum_drawdown']:.2f}%|{result['closed_trades']}|{pf:.2f}|")
        lines += ['', 'دورهٔ نهایی: ۲۰۲۶-۰۱-۰۱ تا ۲۰۲۶-۱۰-۰۱، انتهای بازه انحصاری. '
            'پارامتر و hash کد پیش از این اجرا در `final/selection_before_holdout.json` ثبت شده‌اند؛ '
            'هیچ پارامتر یا قاعدهٔ سیگنال پس از مشاهدهٔ این آزمون تغییر نکرده است.',
            'نتیجهٔ نهاییِ حالت عادی همراه با چارت، CSV، log و XLSX با حالت optimizer دقیقاً برابر بوده است؛ '
            '`final/normal_optimizer_parity.json` شواهد آن است.',
            'کم‌بودن معاملات و شکست آزمون هزینه، مانع ادعای استراتژی خیلی قوی است. '
            'این دوره از این پس یک آزمون دیده‌شده است و نباید در مطالعهٔ بعدی دوباره مستقل معرفی شود.', '',
            '## اجرای همین پارامترهای ثابت', '', '```powershell',
            'python -m strategies.range_reversion --params-file outputs/range_reversion/campaign_20261021/final/selected_params.json --start 2026-01-01 --end 2026-10-01 --no-show-chart --output-dir outputs/range_reversion/replay_final',
            '```', '', 'پیش‌فرض‌های config برای حفظ بازپخش نسخهٔ ساده نگه داشته شده‌اند؛ '
            'برای بازپخش کاندیدای نهایی، فایل پارامتر بالا را صریحاً بدهید.']
    else:
        lines += ['## وضعیت ارزیابی نهایی', '', 'دادهٔ ۲۰۲۶ هنوز برای طراحی یا تنظیم پارامترها استفاده نشده است. '
                  'تا ثبت نتیجهٔ ارزیابی نهایی، ادعای سوددهی مستقل قابل طرح نیست.']
    (CAMPAIGN/'REPORT_FA.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    print(summary.to_string(index=False))


if __name__ == '__main__':
    build_report()
