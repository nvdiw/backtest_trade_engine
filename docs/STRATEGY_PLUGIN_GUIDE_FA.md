# راهنمای ساخت استراتژی با قرارداد عمومی

برای حداقل فایل‌ها و تفکیک قابلیت‌های ضروری از اختیاری، [راهنمای نویسندگی استراتژی](STRATEGY_AUTHORING.md) را ببینید؛ نمونهٔ تست‌شده مسیر Auto، خروجی، resume و evolve را بدون تغییر فایل‌های عمومی اجرا می‌کند.

> برای اولین استراتژی قابل استفاده با اندیکاتور و Optimize، از [دفترچهٔ EMA 14 / SMA 50](EMA_CROSS_TUTORIAL_FA.md) شروع کنید. این صفحه مرجع قرارداد سطح پایین و نمونهٔ زمان‌بندی‌شدهٔ `example_strategy.py` است؛ نمونهٔ EMA در فایل مستقل `ema_cross_strategy.py` قرار دارد.

مرجع قابل کپی [example_strategy.py](../example_strategy.py) است. این نمونه اندیکاتور ندارد؛ فقط از شمارهٔ کندل و `PositionSnapshot` تصمیم می‌گیرد. داده، اجرای سفارش، مقدار پوزیشن، مارجین، کارمزد، سود و زیان، لیکوییدیشن، drawdown و امتیاز خروجی در لایه‌های مشترک مدیریت می‌شوند.

## رفتار نمونه

| کندل تصمیم | تصمیم | کندل اجرا در open |
|---|---|---|
| ۵ | OPEN LONG | ۶ |
| ۸ | CLOSE LONG | ۹ |
| ۱۲ | OPEN SHORT | ۱۳ |
| ۱۵ | CLOSE SHORT | ۱۶ |

شماره‌ها از صفر و نسبت به شروع بازهٔ انتخاب‌شده‌اند. سایر کندل‌های قابل تصمیم `HOLD` می‌دهند. Runner روی آخرین کندل تصمیم قابل اجرا نمی‌گیرد، چون open بعدی موجود نیست. برای مشاهدهٔ چهار عمل و HOLD بعدی، حداقل ۱۹ کندل بدهید. بازهٔ کوتاه ممکن است معاملهٔ باز داشته باشد؛ موتور آن را در پایان با قیمت بازار ارزش‌گذاری می‌کند و خروج مصنوعی نمی‌سازد.

استراتژی تنها وقتی پوزیشن ندارد ورود می‌دهد. خروج فقط برای سمت موجود و با `trade_id` همان snapshot درخواست می‌شود. ورود هم‌زمان، scale، trailing و pyramiding وجود ندارند. اگر موتور ورودی را رد کند یا خروج حفاظتی رخ دهد، چهار عمل تضمین‌شده نیستند؛ چهار عمل دقیق در fixture کنترل‌شدهٔ تست اثبات می‌شوند.

قرارداد فعلی پروفایل‌ها و فایل JSON: [parameter_profiles.md](parameter_profiles.md). دامنهٔ مجاز در config است و مقادیر جست‌وجو فقط در JSON هستند.

## هفت مرحلهٔ ساخت پلاگین

۱. فایل‌های `example_strategy.py`، `example_strategy_config.py` و `example_backtest.py` را کپی کنید. نام کلاس، ماژول‌ها، entry point، شناسهٔ workspace و پوشهٔ خروجی را تغییر دهید. [قواعد مالکیت و قفل workspace](STRATEGY_WORKSPACES_FA.md) را رعایت کنید.

۲. config ثابت و اعتبارسنجی را تعریف کنید. شش پارامتر سیگنال این نمونه `open_long_candle=5`، `close_long_candle=8`، `open_short_candle=12`، `close_short_candle=15`، `allocation=0.10` و `leverage=1.0` هستند. چهار شماره باید صحیح، نامنفی و صعودی باشند. تنظیمات اجرا مانند `balance` و `fee_rate` هم در config قرار دارند، ولی کلاس استراتژی آن‌ها را مصرف نمی‌کند. `allocation` به سیاست اندازه‌گذاری موتور اعمال می‌شود؛ سرمایهٔ تاکتیکی ثابت است و سود معاملهٔ قبلی خودبه‌خود اندازهٔ بعدی را افزایش نمی‌دهد.

۳. دامنه‌ها را کنار config قرار دهید و در ماژول پلاگین export کنید:

```python
from pathlib import Path
CANONICAL_PARAMETER_DOMAINS = {'allocation': [0.10, 0.20], 'leverage': [1.0, 2.0]}
OPTIMIZER_PROFILE_SOURCES = {
    'focused': Path(__file__).parent / 'param_grids/example_focused.json',
    'full': Path(__file__).parent / 'param_grids/example_focused.json',
}
```

فقط چهار ترکیب وجود دارد. پروفایل‌های `focused`، `full` و `risk` همین دامنه را دارند. نمونه یک مرحلهٔ اختیاری `STAGED_PHASES = (('risk', 'risk'),)` دارد. پارامترهای crossover نسخهٔ قدیمی مثل `fast_period` حذف شده‌اند؛ فایل best_params قدیمی را برای این نسخه استفاده نکنید.

۴. قرارداد `on_start(features)`، `on_candle(context)` و `on_finish()` را پیاده کنید. `context` شماره و زمان کندل و snapshotهای فقط‌خواندنی حساب و پوزیشن‌ها را می‌دهد. features آماده در `on_start` دریافت می‌شوند. در نمونه، `on_candle` یک generator است که دقیقاً یک تصمیم yield می‌کند؛ دریافت receipt برای این منطق ساده لازم نیست. `on_finish` فقط نام استراتژی را به‌عنوان metadata برمی‌گرداند.

```python
yield StrategyDecision('open', side='long', reason='example_open_long',
                       allocation=config.allocation, leverage=config.leverage)
yield StrategyDecision('close', side='long', position_id=position.trade_id,
                       reason='example_close_long')
# برای short همین ساختار با side='short' و reason متناسب استفاده می‌شود.
# در کندل بدون اقدام:
yield HOLD
```

این‌ها مثال‌های جداگانهٔ ساخت تصمیم‌اند، نه چهار دستور متوالی در یک کندل. هیچ quantity یا مقدار مالی محاسبه‌شده‌ای داخل تصمیم نگذارید.

۵. hookهای عمومی را expose کنید: `build_strategy_config`، `build_runtime_config`، `create_strategy`، `prepare_backtest` و callable عمومی `example_strategy`. Adapter با شناسهٔ `example_strategy:example_strategy` ماژول را import می‌کند، دامنه و config را می‌خواند، سپس `prepare_backtest(...).run(create_strategy(config))` را اجرا می‌کند. نیازی به alias یا شرط جدید در optimizer نیست. آماده‌سازی بک‌تست فقط داده را بار می‌کند و `BacktestExecution` و `BacktestRunner` موجود را در یک `BacktestJob` می‌گذارد. warmup نمونه صفر است.

۶. بک‌تست را اجرا کنید:

```python
from example_strategy import example_strategy
result = example_strategy({'allocation': .1, 'leverage': 1.0},
    start=0, end=20, data_file='data_candle/my_candles.csv', timeframe='auto',
    output_dir='outputs/example/backtest_demo')
print(result['closed_trades'], result['final_balance'])
```

CSV باید ستون‌های `Open time,Close time,Open,High,Low,Close,Volume` را داشته باشد. `Close time` قبل از مرز کندل بعد باشد؛ قالب استاندارد یک میلی‌ثانیه قبل از آن است. مسیر و تایم‌فریم پیش‌فرض پلاگین فقط انتخاب داده‌اند و در قوانین سیگنال نقشی ندارند. برای job مستقیم و بدون فایل خروجی، `prepare_backtest(config, optimize=True, ...)` را صدا بزنید؛ اجرای معمولی و قفل خروجی از wrapper عمومی عبور می‌کند.

۷. optimizer را از همان مسیر عمومی اجرا کنید:

```powershell
python optimize.py --strategy example_strategy:example_strategy --list-profiles
python optimize.py --strategy example_strategy:example_strategy --mode grid `
  --profile focused --data-file data_candle/my_candles.csv --timeframe auto `
  --date-policy fixed --start 0 --end 20 --workers 1 --excel-top 0 `
  --output-dir outputs/example/optimize_demo
```

برای بازیابی نتیجهٔ exportشده:

```python
from strategy_adapter import resolve_strategy
adapter = resolve_strategy('example_strategy:example_strategy')
params = adapter.load_tune('outputs/example/optimize_demo/best_params.json')
assert adapter.validate_candidate(params)
strategy = adapter.create(adapter.build_config(params))
result = adapter.evaluate(tune=params, start=0, end=20)
```

در اجرای آخر، دادهٔ پیش‌فرض پلاگین یا تنظیمات runtime استفاده می‌شود؛ برای دادهٔ دیگر از wrapper با `data_file` یا CLI استفاده کنید. این نمونه در هر بازه حداکثر دو معامله دارد و برای آموزش معماری است؛ قوانین حداقل تعداد معاملات optimizer ممکن است آن را برای تحقیق واقعی واجد شرایط ندانند.

## تست مرجع

`python -m unittest tests.test_example_strategy tests.test_strategy_plugins`

fixture بیست‌کندلی ورود long را در ۱۰۰ و خروج را در ۱۱۰، سپس ورود short را در ۱۰۰ و خروج را در ۹۰ اجرا می‌کند. با سرمایهٔ ۱۰۰۰، allocation برابر ۰٫۱، اهرم ۱ و fee برابر ۰٫۰۰۱، هر پوزیشن quantity برابر ۱ و مارجین ۱۰۰ دارد. سود ناخالص هر معامله ۱۰، مجموع هزینه‌ها ۰٫۴ و موجودی نهایی ۱۰۱۹٫۶ است. تست‌ها ترتیب، قیمت و زمان اجرا، reasonهای ژورنال، پوزیشن نهایی صفر، اعتبارسنجی، roundtrip، اجرای grid/auto/staged و جدایی workspace را بررسی می‌کنند.
