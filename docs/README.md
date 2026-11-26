# فهرست مستندات

**مسیر شروع: [دفترچهٔ پروژه](README_FA.md) ← [ساخت استراتژی Example و Optimize](STRATEGY_AUTHORING.md).** نمونهٔ جدید فایل اجرایی و تست دارد و برای هر دو تایم‌فریم 1m و 15m قابل استفاده است.

همهٔ دستورهای ترمینال را از ریشهٔ پروژه اجرا کنید، نه از داخل `docs` یا `tests`.

## شروع و اجرای روزمره

- [میز بک‌تست محلی؛ داده، پارامتر و اجرا در رابط فارسی](TRADE_DESK_FA.md)
- [آموزش کامل استراتژی ساده، بک‌تست، grid و بازپخش برنده](STRATEGY_AUTHORING.md)
- [سه استراتژی ۱۵ دقیقه، چارت کامل و optimize](RESEARCH_STRATEGIES_15M_FA.md)
- [معماری پوشه‌ای شش استراتژی، اندیکاتورها و چارت مشترک](STRATEGY_ARCHITECTURE_FA.md)
- [کنترل پنل‌ها، تغییر اندازه، مقایسه و خروجی چارت تعاملی](CHART_WORKSPACE_FA.md)

- [دستورهای مستقیم ترمینال و انتقال کمپین](COMMANDS_FA.md)
- [راهنمای فارسی پروژه](README_FA.md)
- [راهنمای انگلیسی پروژه](../README.md)
- [شروع سریع Optimize](OPTIMIZE_QUICKSTART_FA.md)
- [انتخاب فایل پارامتر و ارزیابی ثابت](FIXED_PARAMS_GUIDE_FA.md)
- [منابع سیستم و انتخاب تایم‌فریم](RUNTIME_FOCUS_GUIDE_FA.md)

## Pulse

- [بازپخش دقیق و انتقال تجربه](PULSE_REPLAY_TRANSFER_FA.md)
- [پارامترهای مستقل دو جهت و قابلیت‌های تصمیم‌گیری](PULSE_UPGRADES_FA.md)
- [قواعد و ساختار استراتژی](PULSE_GUIDE_FA.md)
- [بازه‌های Optimize و پیشینهٔ Phase A](PULSE_OPTIMIZE_FA.md)

## گزارش‌ها، تحقیق و توسعه

- [مطالعهٔ مستقل خودِ کندل‌ها؛ نیمهٔ ماه، روز هفته، ساعت و ۱۵ دقیقه](CANDLE_STUDY_FA.md)
- [معماری موتور و قرارداد اجرا](BACKTEST_ENGINE_ARCHITECTURE.md)
- [نقشهٔ کد برای توسعه‌دهندگان](CODE_MAP.md)
- [دامنهٔ پارامتر و پروفایل JSON](parameter_profiles.md)
- [دقت تایم‌فریم و داده](TIMEFRAME_ACCURACY_FA.md)
- [دقت حسابداری گزارش](REPORTING_ACCURACY_FA.md)
- [اصلاح دقت MA، اعتبار مطالعات قبلی و روش بازپخش](MA_PRECISION_FIX_FA.md)

- [تنظیمات جهت‌دار MA](DIRECTIONAL_AUTO_GUIDE_FA.md)
- [گزارش‌های ماهانه](MONTHLY_REPORTS_FA.md)
- [اطلس زمانی حرکت بازار، نیمه‌های ماه، روز هفته و بازه‌های ۱۵ دقیقه](TEMPORAL_ATLAS_FA.md)
- [خروجی‌های مشترک](UNIFIED_OUTPUTS_FA.md)
- [پروتکل تحقیق و holdout](RESEARCH_GUIDE_FA.md)
- [ساخت استراتژی جدید](STRATEGY_PLUGIN_GUIDE_FA.md)
- [پوشه‌های خروجی و مالکیت کمپین](STRATEGY_WORKSPACES_FA.md)

## ساختار فایل‌ها

| مسیر | کاربرد |
|---|---|
| ریشهٔ پروژه | موتور، استراتژی‌ها و ورودی‌های اصلی اجرا |
| `docs/` | راهنماها |
| `docs/history/` | گزارش‌ها و اندازه‌گیری‌های تاریخی فازهای قبلی |
| `docs/measurements/` | خلاصه‌های ماشینی audit و benchmark |
| `tests/` | تست‌های واحد و یکپارچه |
| `strategies/*/profiles/` | پروفایل‌های پارامتر هر استراتژی |
| `tools/` | ابزارهای قابل استفادهٔ مجدد |
| `tools/history/` و `tools/research/` | ابزارها و کتابخانه‌های تحقیق تاریخی |
| `data_candle/` | داده‌های بازار محلی |
| `outputs/` | نتایج، گزارش‌ها و checkpointها |
| `local_notes/` | یادداشت‌ها و نسخه‌های پشتیبان شخصی؛ خارج از Git |

اجرای همهٔ تست‌ها از ریشه:

```powershell
python -m unittest discover -s tests -t . -v
```

اجرای یک گروه مشخص:

```powershell
python -m unittest tests.test_pulse_strategy -v
```

## Specialist references

- [ADAPTIVE DIRECTION FOCUS FA](ADAPTIVE_DIRECTION_FOCUS_FA.md)
- [DIRECTIONAL MA FA](DIRECTIONAL_MA_FA.md)
- [EVOLVING OPTIMIZER FA](EVOLVING_OPTIMIZER_FA.md)
- [OPTIMIZE COMMANDS FA](OPTIMIZE_COMMANDS_FA.md)
- [OPTIMIZER ANALYTICS FA](OPTIMIZER_ANALYTICS_FA.md)
- [OPTIMIZER EXPERIMENTS FA](OPTIMIZER_EXPERIMENTS_FA.md)
- [optimizer sample gate map](optimizer_sample_gate_map.md)
- [OPTIMIZER SPEED FA](OPTIMIZER_SPEED_FA.md)
- [PARAMETER DOMAINS](PARAMETER_DOMAINS.md)
- [PULSE CONTRACT](PULSE_CONTRACT.md)
- [PULSE ENTRY EXECUTION FA](PULSE_ENTRY_EXECUTION_FA.md)
- [PULSE INTRADAY V2 FA](PULSE_INTRADAY_V2_FA.md)
- [PULSE MULTIFRAME RESEARCH FA](PULSE_MULTIFRAME_RESEARCH_FA.md)
- [STRATEGY OUTPUTS](STRATEGY_OUTPUTS.md)
- [SURROGATE DIAGNOSTICS FA](SURROGATE_DIAGNOSTICS_FA.md)

## Historical audits and migration records

These files describe completed audits or migrations, not current setup instructions. Use the manuals above and current CLI help for commands and defaults. They are retained as implementation evidence.

- [Historical phase reports](history/README.md)
- [Audit and benchmark measurement records](measurements/README.md)
- [FINANCIAL ACCOUNTING AUDIT](FINANCIAL_ACCOUNTING_AUDIT.md)
- [MA ARCHITECTURE REFACTOR REPORT](MA_ARCHITECTURE_REFACTOR_REPORT.md)
- [OPTIMIZER ANALYTICS PROGRESS](OPTIMIZER_ANALYTICS_PROGRESS.md)
- [OPTIMIZER PERFORMANCE AUDIT](OPTIMIZER_PERFORMANCE_AUDIT.md)
- [PULSE MIGRATION REPORT FA](PULSE_MIGRATION_REPORT_FA.md)
- [optimizer adaptive evidence report](optimizer_adaptive_evidence_report.md)
- [optimizer intelligence audit](optimizer_intelligence_audit.md)
- [optimizer intelligence report](optimizer_intelligence_report.md)
- [parameter profiles audit](parameter_profiles_audit.md)
- [parameter profiles report](parameter_profiles_report.md)
- [parameter profiles stale audit](parameter_profiles_stale_audit.md)
