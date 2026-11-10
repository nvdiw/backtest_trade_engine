# دفترچهٔ راهنمای Backtest Trade Engine

این پروژه استراتژی شما را روی کندل‌های گذشته اجرا می‌کند و با Optimize پارامترهای همان استراتژی را جست‌وجو می‌کند. قوانین سیگنال از اجرای سفارش و حسابداری جدا هستند؛ برای استراتژی جدید نیازی به نوشتن دوبارهٔ موتور مالی نیست.

**شروع پیشنهادی: [راهنمای ساخت استراتژی Example](STRATEGY_AUTHORING.md).** نصب، دادهٔ 1m و 15m، کد اجرایی، گزارش، grid، validation و ساخت استراتژی جدید در یک مسیر آموزش داده شده‌اند.

## نقشهٔ یادگیری

| مرحله | هدف | راهنما |
|---|---|---|
| ۱ | نصب و اولین بک‌تست | [آموزش Example](STRATEGY_AUTHORING.md) |
| ۲ | هزینه و تفسیر نتیجه | [خروجی‌ها](UNIFIED_OUTPUTS_FA.md)، [دقت گزارش](REPORTING_ACCURACY_FA.md) |
| ۳ | Optimize و بازپخش پارامتر | [آموزش عملی](STRATEGY_AUTHORING.md) |
| ۴ | ساخت پلاگین شخصی | [قرارداد](STRATEGY_PLUGIN_GUIDE_FA.md)، [معماری](BACKTEST_ENGINE_ARCHITECTURE.md) |
| ۵ | پژوهش و کمپین طولانی | [Research](RESEARCH_GUIDE_FA.md)، [کمپین‌ها](EVOLVING_OPTIMIZER_FA.md) |

## نصب و داده

Python 3.12+ و وابستگی‌های [requirements.txt](../requirements.txt) لازم‌اند. از ریشهٔ مخزن اجرا کنید:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

در Linux/macOS فعال‌سازی با `source .venv/bin/activate` است. CSV شامل `Open time,Close time,Open,High,Low,Close,Volume` است. فایل بازار ممکن است در clone تازه نباشد؛ آن را تهیه و مسیرش را با `--data-file` مشخص کنید. تایم‌فریم فاصلهٔ واقعی کندل‌ها را بررسی می‌کند و فایل را resample نمی‌کند. [قرارداد داده](TIMEFRAME_ACCURACY_FA.md) و [تنظیمات runtime](RUNTIME_FOCUS_GUIDE_FA.md).

## انتخاب استراتژی

| انتخاب | کاربرد | مرجع |
|---|---|---|
| Example | آزمون قرارداد با تصمیم در شمارهٔ کندل ثابت؛ بدون اندیکاتور | [قرارداد پلاگین](STRATEGY_PLUGIN_GUIDE_FA.md) |
| MA | استراتژی موجود با فیلترها و تنظیم مستقل دو جهت | [تنظیمات جهت‌ها](DIRECTIONAL_MA_FA.md) |
| Pulse | استراتژی با قرارداد ورود و پژوهش اختصاصی | [راهنمای Pulse](PULSE_GUIDE_FA.md) |


## اجرای MA و Pulse

```powershell
python ma_strategy.py --help
python ma_strategy.py --list-params
python ma_strategy.py --start 2025-01-01 --end 2025-04-01 --no-chart --output-dir outputs/ma/manual
python pulse_strategy.py --help
python pulse_strategy.py --start 2025-01-01 --end 2025-02-01 --no-chart --output-dir outputs/pulse/manual
```

تاریخ باید داخل پوشش دادهٔ هر استراتژی باشد. گزینه‌های همهٔ پلاگین‌ها یکسان نیستند؛ نمونهٔ Example رابط نمودار تعاملی MA را ندارد. help همان اسکریپت مرجع گزینه‌هاست. config پیش‌فرض، JSON تنظیمات یک اجرا و grid فضای جست‌وجو نقش‌های جدا دارند: [پارامتر ثابت](FIXED_PARAMS_GUIDE_FA.md)، [پروفایل‌ها](parameter_profiles.md).

جدول مبلغ و درصد سود هر ماه، همراه با نمودار سود/زیان ماهانه و تغییر سرمایه، در داشبورد گزارش همهٔ استراتژی‌ها موجود است: [راهنمای CSV، XLSX و HTML ماهانه](MONTHLY_CAPITAL_REPORT_FA.md).

برای بررسی شارپ‌بودن حرکت‌ها و عملکرد معاملات در نیمه‌های ماه، روزهای هفته،
ساعت‌ها و پنجره‌های ۱۵ دقیقه، [اطلس زمانی بازار و استراتژی](TEMPORAL_ATLAS_FA.md)
به‌طور خودکار کنار گزارش بک‌تست ساخته می‌شود؛ تحلیل مستقل بازار و بازسازی از
دفتر معاملات قبلی هم پشتیبانی می‌شود.

## انتخاب مسیر Optimize

معیار مشترک انتخاب Smart و Auto بر مبنای ماه محاسبه می‌شود، به ماه‌های مثبت پاداش
می‌دهد و ماه‌های زیان‌ده و تمرکز سود را جریمه می‌کند:
[جزئیات امتیاز پایداری ماهانه](OPTIMIZER_MONTHLY_OBJECTIVE_FA.md).

| نیاز | فرمان یا حالت |
|---|---|
| اولین جست‌وجوی پلاگین شخصی | `--strategy module:function --mode grid --profile focused` |
| بودجهٔ محدود برای فضای بزرگ | `--mode smart --tests N` |
| کمپین MA | `python optimize.py ma --cycles 10` |
| کمپین Pulse | `python optimize.py pulse --cycles 10` |
| وضعیت کمپین | `python optimize.py status CAMPAIGN_FOLDER` |
| بازسازی گزارش | `python optimize.py report CAMPAIGN_FOLDER` |
| ادامهٔ کمپین | `python optimize.py resume CAMPAIGN_FOLDER --cycles 20` |

فرم کوتاه `ma` و `pulse` مسیر کمپین است. برای نمونهٔ چهار مقداری، [فرمان grid آموزش](STRATEGY_AUTHORING.md) را اجرا کنید. در resume کمپین، `--cycles` سقف کل سیکل‌هاست، نه تعداد اضافه. [فرمان‌های Optimize](OPTIMIZE_COMMANDS_FA.md)، [شروع سریع](OPTIMIZE_QUICKSTART_FA.md)، [Pulse Optimize](PULSE_OPTIMIZE_FA.md).

واکنش خودکار به رکود جست‌وجو: پس از ۵۰ سیکل بدون بهبود معنادار، ۳۰ سیکل اکتشاف
تقویت‌شده اجرا می‌شود. در این دوره پیشنهادهای تصادفی و جهش‌های چندپارامتری بیشتر
می‌شوند، تمرکز محلی موقتاً کنار می‌رود و سابقه و بهترین‌ها حفظ می‌شوند. پس از آن
جست‌وجو دوباره با تنظیمات عادی و افزایش تدریجی اکتشاف ارزیابی می‌شود.
پیش‌فرض توقف ۱۰۰ سیکل بدون بهبود معنادار است؛ در حالت مرحله‌ای توقف فقط پس از
تمام‌شدن دور کامل گروه‌های پارامتر و ذخیره snapshot انجام می‌شود.
بهبود معنادار یعنی افزایش سود Final بیش از ۰٫۱ واحد درصد، یا کاهش افت سرمایه
بیش از ۰٫۵ واحد درصد با سود حداکثر ۰٫۱ واحد درصد کمتر از مرجع معنادار.
این معیار فقط برای کنترل جست‌وجو است و قوانین رتبه‌بندی و پذیرش را عوض نمی‌کند.
وضعیت در `search_progress.json` ذخیره می‌شود و با resume ادامه پیدا می‌کند.
برای تغییر حد توقف از `--stagnation-stop-cycles N` و برای تغییر حد افزایش سود از
`--stagnation-min-improvement PP` استفاده کنید. مقدار `--stagnation-stop-cycles 0`
توقف بر اثر رکود را غیرفعال می‌کند؛ از جمله هنگام resume پس از توقف.

پروفایل‌های جاری و پیش‌فرض‌ها را از کد اجراشده ببینید:

```powershell
python optimize.py --help
python optimize.py --strategy ma --list-profiles
python optimize.py --strategy pulse --list-profiles
```

## مدل اجرا و تفسیر نتیجه

- سیگنال با Close کندل `i` ساخته و در Open کندل `i+1` اجرا می‌شود؛ protective و phased قرارداد جدا دارند: [معماری](BACKTEST_ENGINE_ARCHITECTURE.md).
- شروع بازه شامل و انتها خارج است. warmup فقط اندیکاتور را آماده می‌کند.
- پوزیشن باز در پایان با قیمت آخر ارزش‌گذاری می‌شود؛ خروج مصنوعی فرض نکنید.
- هزینه، سود بسته‌شده، سود باز، افت سرمایه و تعداد معامله را کنار هم ببینید: [دقت گزارش](REPORTING_ACCURACY_FA.md).
- validation در انتخاب دخالت دارد؛ آزمون نهایی باید جدا بماند: [پروتکل پژوهش](RESEARCH_GUIDE_FA.md).
- `best_params.json` به‌تنهایی نشانهٔ تأیید نیست؛ manifest و وضعیت انتخاب را بخوانید.

## خروجی و توسعه

داده در `data_candle/`، grid در `param_grids/` و نتیجه در `outputs/` است. برای هر آزمایش پوشهٔ جدا بدهید؛ مسیر پیش‌فرض رایج `outputs/<strategy>/...` است. [مالکیت و قفل workspace](STRATEGY_WORKSPACES_FA.md)، [خروجی مشترک](UNIFIED_OUTPUTS_FA.md)، [گزارش ماهانه](MONTHLY_REPORTS_FA.md) و [قرارداد خروجی](STRATEGY_OUTPUTS.md).

```powershell
python -m unittest tests.test_example_strategy tests.test_strategy_plugins -v
python -m unittest discover -s tests -t . -v
```

قبل از تغییر موتور، [نقشهٔ کد](CODE_MAP.md) را بخوانید. برای قوانین جدید معمولاً تغییر پلاگین کافی است. برای اجرای آنلاین به لایهٔ مستقل صرافی، مدیریت سفارش و بازیابی وضعیت نیاز دارید؛ نمونهٔ این دفترچه سفارش واقعی ارسال نمی‌کند.

[فهرست تمام راهنماها و سوابق](README.md) · [English overview](../README.md)
