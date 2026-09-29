# از اولین استراتژی تا Optimize

**هدف:** یک استراتژی کوچک بنویسید؛ موتور داده، اجرای سفارش، حسابداری و گزارش را انجام دهد؛ همان استراتژی بدون تغییر وارد optimizer شود.

این دفترچه همراه کد اجرایی است: [قوانین](../ema_cross_strategy.py)، [تنظیمات](../ema_cross_strategy_config.py)، [اتصال به موتور](../ema_cross_backtest.py)، [grid](../param_grids/ema_cross_focused.json)، [تست‌ها](../tests/test_ema_cross_strategy.py).

## مسیر مطالعه

1. [نصب و داده](#نصب-و-داده)
2. [قانون استراتژی](#قانون-استراتژی)
3. [اولین اجرا](#اولین-اجرا)
4. [Optimize همان استراتژی](#optimize-همان-استراتژی)
5. [خواندن خروجی](#خواندن-خروجی)
6. [ساخت استراتژی خودتان](#ساخت-استراتژی-خودتان)
7. [رفع اشکال](#رفع-اشکال)

## نصب و داده

از ریشهٔ مخزن اجرا کنید. Python 3.12 یا جدیدتر لازم است؛ نسخه‌های وابستگی در [requirements.txt](../requirements.txt) ثبت شده‌اند.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

در Linux/macOS به‌جای خط فعال‌سازی بالا، `source .venv/bin/activate` بزنید. تمام فرمان‌های این راهنما تک‌خطی‌اند و به کاراکتر ادامهٔ خط PowerShell وابسته نیستند.

فایل کندل را خودتان در `data_candle/` قرار دهید؛ وجود فایل‌های بزرگ بازار در clone تازه تضمین‌شده نیست. CSV نمونه:

```csv
Open time,Close time,Open,High,Low,Close,Volume
2025-01-01 00:00:00,2025-01-01 00:00:59.999,100,102,99,101,10
2025-01-01 00:01:00,2025-01-01 00:01:59.999,101,103,100,102,12
```

این دو ردیف فقط قالب‌اند؛ برای EMA 14 / SMA 50 به تاریخچهٔ بلندتر نیاز دارید. زمان‌ها را یکدست و با مبنای UTC تهیه کنید. `High` و `Low` باید قیمت‌های همان کندل را پوشش دهند. جزئیات timestamp، فاصله و اعتبارسنجی: [قرارداد تایم‌فریم](TIMEFRAME_ACCURACY_FA.md).

| تایم‌فریم | فاصلهٔ کندل | فایل نمونهٔ محلی |
|---|---|---|
| `15m` | ۱۵ دقیقه | `data_candle/btc_15m_data_2018_to_2026.csv` |
| `1m` | ۱ دقیقه | `data_candle/btc_1m_data_2025_to_2026.csv` |

`--timeframe 15m` دادهٔ یک‌دقیقه‌ای را تبدیل نمی‌کند؛ فاصلهٔ داده را بررسی می‌کند. برای تغییر تایم‌فریم، فایل متناظر بدهید. `auto` فاصله را تشخیص می‌دهد. EMA 14 یعنی **۱۴ کندل**: در 1m و 15m افق زمانی یکسانی ندارد.

## قانون استراتژی

MA این مثال **SMA** یا میانگین ساده است. نمونه فقط Long دارد، حداکثر یک پوزیشن می‌گیرد و در کراس نزولی خارج می‌شود. شرط «بالا بودن» با «کراس کردن» فرق دارد؛ اگر از ابتدا EMA بالاتر باشد، تا کراس جدید ورودی نداریم.

| وضعیت در بسته‌شدن کندل `i` | تصمیم | اجرای موتور |
|---|---|---|
| قبلاً EMA ≤ SMA و اکنون EMA > SMA؛ بدون پوزیشن | ورود Long | Open کندل `i+1` |
| قبلاً EMA ≥ SMA و اکنون EMA < SMA؛ پوزیشن باز | بستن با شناسهٔ همان پوزیشن | Open کندل `i+1` |
| سایر حالت‌ها | HOLD | بدون سفارش |
| آخرین کندل داده | سفارش سیگنالی جدید اجرا نمی‌شود | پوزیشن باز با Close پایانی ارزش‌گذاری می‌شود |

```mermaid
flowchart LR
    A[CSV: 1m یا 15m] --> B[آماده‌سازی EMA و SMA]
    B --> C[قانون استراتژی]
    C --> D[StrategyDecision]
    D --> E[BacktestRunner]
    E --> F[BacktestExecution / TradeEngine]
    F --> G[حساب، معاملات، CSV و Excel]
    G --> H[امتیاز و Optimize]
    H -->|پارامتر بعدی| B
```

کد اصلی تصمیم‌گیری همین است؛ نسخهٔ کامل، کنترل warmup و HOLD را هم دارد:

```python
crossed_up = fast[i - 1] <= slow[i - 1] and fast[i] > slow[i]
crossed_down = fast[i - 1] >= slow[i - 1] and fast[i] < slow[i]
if not context.positions and crossed_up:
    yield StrategyDecision('open', side='long', reason='ema_cross_up',
        allocation=config.allocation, leverage=config.leverage)
elif context.positions and crossed_down:
    yield StrategyDecision('close', side='long',
        position_id=context.positions[0].trade_id, reason='ema_cross_down')
```

استراتژی quantity، کارمزد یا سود را محاسبه نمی‌کند. `allocation=0.10` درخواست تخصیص ۱۰٪ سرمایهٔ تاکتیکی است؛ مقدار نهایی تابع موجودی و محدودیت‌های موتور است. این عدد به معنی ریسک ۱۰٪ تا حد ضرر نیست. نمونه stop-loss سیگنالی، Short، scale-in و اتصال صرافی ندارد.

### اندیکاتورها و warmup

SMA با `rolling(slow_period).mean()` و EMA با `ewm(span=fast_period, adjust=False, min_periods=fast_period)` ساخته می‌شود. EMA بازگشتی است و مقدار اولیه را از اولین Close تاریخچه می‌گیرد. هیچ rolling مرکزی، shift منفی یا اطلاعات آینده استفاده نمی‌شود.

پیش از شروع بازه تا `max(5 × fast_period, slow_period) + 1` کندل درخواست می‌شود؛ برای پیش‌فرض ۷۱ کندل. این داده فقط برای اندیکاتور است و در آن معامله انجام نمی‌شود. اگر فایل تاریخچهٔ کافی نداشته باشد، بخش نامعتبر با HOLD طی می‌شود. warmup محدود تقریب اولیهٔ EMA است؛ برای بازتولید دقیق، داده، بازه و طول warmup را یکسان نگه دارید. optimizer می‌تواند warmup مشترک بزرگ‌تری به تمام نامزدها بدهد؛ Python API گزینهٔ `indicator_warmup_candles` را برای بازپخش مشابه دارد.

## اولین اجرا

بک‌تست ۱۵ دقیقه؛ پیش‌فرض سیگنال EMA 14 و SMA 50 است:

```powershell
python ema_cross_strategy.py --data-file data_candle/btc_15m_data_2018_to_2026.csv --timeframe 15m --start 2025-01-01 --end 2025-04-01 --output-dir outputs/ema_cross/demo_15m
```

همان قوانین روی دادهٔ یک‌دقیقه:

```powershell
python ema_cross_strategy.py --data-file data_candle/btc_1m_data_2025_to_2026.csv --timeframe 1m --start 2025-01-01 --end 2025-02-01 --output-dir outputs/ema_cross/demo_1m
```

تاریخ‌ها باید داخل پوشش CSV شما باشند. شروع شامل و پایان خارج از بازه است. برای آزمون سریع می‌توانید `--start 0 --end 2000` بدهید؛ اندیس‌ها صفرمبنا هستند. `--end latest` تا آخر داده می‌رود.

تغییر موقت بدون ویرایش فایل config:

```powershell
python ema_cross_strategy.py --start 2025-01-01 --end 2025-04-01 --set fast_period=9 --set slow_period=30 --set allocation=0.10 --set leverage=1 --no-excel --output-dir outputs/ema_cross/custom
```

| پارامتر | پیش‌فرض | معنی / محدودیت |
|---|---:|---|
| `fast_period` | 14 | عدد صحیح ۲ تا ۱۰۰ |
| `slow_period` | 50 | عدد صحیح ۳ تا ۳۰۰ و بزرگ‌تر از fast |
| `allocation` | 0.10 | سهم سرمایه؛ بیشتر از صفر و حداکثر یک |
| `leverage` | 1 | حداقل یک؛ باید با maintenance margin سازگار باشد |
| `balance` | 1000 | سرمایهٔ آغازین مثبت |
| `fee_rate` | 0.0005 | نرخ کارمزد؛ ۰٫۰۵٪، نه عدد درصدی ۰٫۰۵ |
| `slippage_rate` | 0 | فرض لغزش قیمت |
| `funding_rate_per_8h` | 0 | فرض هزینهٔ funding |
| `maintenance_margin_rate` | 0.005 | فرض مارجین نگهداری |
| `liquidation_fee_rate` | 0.002 | فرض هزینهٔ liquidation |
| `optimize` | false | اجرای بدون فایل معاملات برای جست‌وجو |

نرخ‌های هزینه در بازهٔ `[0,1)` هستند. پارامتر ناشناخته یا نامعتبر خطا می‌دهد. این فرض‌های اجرایی را برای بازار خود تنظیم کنید؛ جدول پیشنهاد معاملاتی نیست.

### استفاده در برنامهٔ Python

```python
from ema_cross_strategy import ema_cross_strategy

result = ema_cross_strategy(
    {'fast_period': 14, 'slow_period': 50},
    start='2025-01-01', end='2025-04-01',
    data_file='data_candle/btc_15m_data_2018_to_2026.csv', timeframe='15m',
    output_dir='outputs/ema_cross/python_run',
)
print(result['final_balance'], result['closed_trades'], result['score'])
```

wrapper نتیجه را برمی‌گرداند؛ CLI علاوه بر گزارش موتور، `result.json` می‌نویسد. برای اجرای بدون گزارش از `optimize=True` در options استفاده کنید. متغیرهای runtime مانند `BTE_DATA_FILE` و `BTE_TIMEFRAME` در یک فرایند نسبت به defaults اولویت دارند؛ در notebook با runtime باقی‌مانده از اجرای قبلی مراقب انتخاب داده باشید.

## Optimize همان استراتژی

هیچ شاخه یا alias جدیدی در `optimize.py` لازم نیست. شناسهٔ پلاگین `ema_cross_strategy:ema_cross_strategy` است: بخش اول نام ماژول، بخش دوم تابع عمومی.

### ۱. فضای جست‌وجو

[فایل grid](../param_grids/ema_cross_focused.json):

```json
{
  "fast_period": [9, 14, 21],
  "slow_period": [30, 50, 100]
}
```

۳ × ۳ = ۹ ترکیب معتبر. در این آموزش `focused` و `full` به همین فایل اشاره می‌کنند. پارامترهای خارج از grid از config یا baseline خوانده می‌شوند؛ اهرم و allocation این جست‌وجو ثابت‌اند. دامنهٔ قانونی در config است و **لیست مقادیر جست‌وجو** در JSON؛ این دو مفهوم را یکی نگیرید.

```powershell
python optimize.py --strategy ema_cross_strategy:ema_cross_strategy --list-profiles
python optimize.py --strategy ema_cross_strategy:ema_cross_strategy --mode grid --profile focused --dry-run
```

### ۲. اجرای هر ۹ ترکیب

```powershell
python optimize.py --strategy ema_cross_strategy:ema_cross_strategy --mode grid --profile focused --data-file data_candle/btc_15m_data_2018_to_2026.csv --timeframe 15m --date-policy fixed --start 2025-01-01 --end 2025-04-01 --workers 1 --output-dir outputs/ema_cross/grid_15m
```

برای 1m فقط مسیر فایل، `--timeframe 1m` و پوشهٔ خروجی را عوض کنید. ابتدا بازهٔ کوتاه و یک worker؛ پس از اطمینان از اجرا، تعداد worker و بازه را بزرگ‌تر کنید. سرعت به حجم داده و تعداد نامزدها وابسته است.

| حالت | کاربرد | کنترل حجم |
|---|---|---|
| `grid` | مثال کوچک؛ بررسی تمام ترکیب‌ها | حاصل‌ضرب تعداد مقادیر؛ `--tests` محدودش نمی‌کند |
| `smart` | فضای بزرگ‌تر | `--tests N` بودجهٔ نامزدها |
| Auto / staged | تحقیق طولانی و چندمرحله‌ای | [راهنمای پژوهش](RESEARCH_GUIDE_FA.md) و [کمپین](EVOLVING_OPTIMIZER_FA.md) |

با grid نه‌تایی نیازی به کمپین پیچیده نیست. قواعد پذیرش پژوهشی در Auto ممکن است نمونه‌ای را با تعداد معاملهٔ کم رد کنند؛ ساخته‌شدن فایل نتیجه به معنی پذیرش نیست.

### ۳. اعتبارسنجی بدون هم‌پوشانی

```powershell
python optimize.py --strategy ema_cross_strategy:ema_cross_strategy --mode grid --profile focused --data-file data_candle/btc_15m_data_2018_to_2026.csv --timeframe 15m --date-policy fixed --start 2025-01-01 --end 2025-04-01 --validation-start 2025-04-01 --validation-end 2025-05-01 --validation-top 9 --workers 1 --output-dir outputs/ema_cross/validated
```

```mermaid
flowchart LR
    A[ژانویه تا پایان مارس: جست‌وجو] --> B[آوریل: انتخاب با validation]
    B --> C[مه: آزمون نهایی دست‌نخورده]
```

validation در انتخاب دخالت دارد؛ آزمون نهایی نیست. اگر بعد از دیدن نتیجهٔ مه قوانین را عوض کنید، مه نیز دادهٔ توسعه محسوب می‌شود. تعداد معامله، افت سرمایه، هزینه‌ها و پایداری ماهانه را همراه سود ببینید. این مثال آموزشی اثبات سودآوری ندارد.

### ۴. اجرای پارامتر برنده

ابتدا وضعیت انتخاب را در `best_params_manifest.json` و `optimization_summary.json` بررسی کنید؛ وجود `best_params.json` به‌تنهایی تأیید کیفیت نیست.

```powershell
python ema_cross_strategy.py --params-file outputs/ema_cross/validated/best_params.json --data-file data_candle/btc_15m_data_2018_to_2026.csv --timeframe 15m --start 2025-05-01 --end 2025-06-01 --output-dir outputs/ema_cross/unseen
```

اول defaults، بعد JSON و در آخر `--set` اعمال می‌شود. برای ادامهٔ همان grid با مشخصات یکسان، فرمان قبلی را با `--resume` اجرا کنید. با تغییر فایل داده، grid یا بازه، پوشهٔ جدید انتخاب کنید؛ checkpoint ناسازگار را بازنویسی نکنید.

## خواندن خروجی

| خروجی | مصرف |
|---|---|
| `result.json` در پوشهٔ اجرای CLI نمونه | نتیجهٔ قابل خواندن توسط برنامه |
| `trades/data_orders.csv` | معاملات بسته‌شده و علت خروج |
| `trades/data_orders_summary.csv` | مقایسهٔ کل، Long و Short |
| `trades/data_orders.xlsx` | جدول‌ها و نمودارهای گزارش؛ با `--no-excel` غیرفعال می‌شود |
| `monthly/monthly_data_orders.csv` | گزارش ماهانهٔ موتور |
| `optimization_results.csv` | نامزدها و checkpoint جست‌وجو |
| `optimization_results.xlsx` | گزارش optimizer؛ `--excel-top 0` برای حذف آن |
| `best_params.json` | تنظیمات انتخاب‌شده برای بازپخش |
| `best_params_manifest.json` | نقش فایل و وضعیت انتخاب |
| `optimization_summary.json` | خلاصهٔ جست‌وجو |
| `top_results.json` | نامزدهای رتبه‌بندی‌شده |

گزارش‌های وابسته به معامله ممکن است در اجرای بدون معامله داده‌ای نداشته باشند. نمونهٔ جدید پنجرهٔ تعاملی نمودار قیمت ندارد؛ نمودارهای Excel از گزارش مشترک می‌آیند. MA و Pulse رابط نمودار خودشان را دارند.

`final_balance`، `closed_trades` و `score` برای اتصال برنامه مفیدند، ولی انتخاب را فقط با یک عدد انجام ندهید. سود بسته‌شده و سود پوزیشن باز را تفکیک کنید؛ پایان فایل خروج مصنوعی ایجاد نمی‌کند. [حسابداری و دقت گزارش](REPORTING_ACCURACY_FA.md) و [خروجی‌ها](UNIFIED_OUTPUTS_FA.md) جزئیات را توضیح می‌دهند.

## ساخت استراتژی خودتان

### تقسیم مسئولیت

| فایل / hook | چه چیزی بنویسید؟ | چه چیزی به موتور سپرده می‌شود؟ |
|---|---|---|
| `*_strategy_config.py` | dataclass، defaults، اعتبارسنجی و دامنه‌ها | — |
| `*_backtest.py` | داده، features و ساخت `BacktestJob` | بارگذاری و حسابداری مشترک |
| `on_start(features)` | دریافت آرایه‌های آماده | — |
| `on_candle(context)` | تصمیم بر اساس کندل فعلی و گذشته | زمان و قیمت اجرا، quantity و هزینه |
| `on_finish()` | metadata اضافی | محاسبهٔ نتیجه و امتیاز |
| `param_grids/*.json` | مقادیر جست‌وجو | تولید و ارزیابی نامزدها |

۱. سه فایل `ema_cross_strategy.py`، `ema_cross_strategy_config.py` و `ema_cross_backtest.py` را با نام خودتان کپی کنید؛ مثلاً `my_bot_strategy.py`، `my_bot_strategy_config.py` و `my_bot_backtest.py`.

۲. importها، نام کلاس و تابع، شناسهٔ `module:function` در `claim_output`، `strategy_name`، نام تابع prepare و پوشه‌های پیش‌فرض را هماهنگ تغییر دهید. grid را نیز با نام جدید کپی و مسیر `OPTIMIZER_PROFILE_SOURCES` را اصلاح کنید. پوشهٔ استراتژی‌های دیگر را قرض نگیرید.

۳. ابتدا فقط شرط‌های `crossed_up` و `crossed_down` را عوض کنید. `context.index` نسبت به بازهٔ قابل معامله است و features پس از بریدن warmup با آن هم‌تراز شده‌اند. به اندیس آینده دست نزنید. `context.positions` و `context.account` snapshot هستند؛ تغییر دفتر حساب از داخل سیگنال مجاز نیست.

۴. برای اندیکاتور جدید، پارامتر را به config، اعتبارسنجی، آماده‌سازی features و محاسبهٔ warmup اضافه کنید. اگر قابل بهینه‌سازی است دامنه و grid را نیز به‌روز کنید. پارامتر بی‌اثر را وارد grid نکنید.

۵. hookهای `build_strategy_config`، `build_runtime_config`، `create_strategy`، `prepare_backtest`، `required_indicator_warmup`، `maximum_optimizer_warmup` و تابع عمومی را نگه دارید. برای جزئیات قرارداد و receipt، [راهنمای پلاگین](STRATEGY_PLUGIN_GUIDE_FA.md) و [معماری](BACKTEST_ENGINE_ARCHITECTURE.md) را بخوانید.

۶. تستی با دادهٔ ساختگی بنویسید که محل کراس، قیمت Open بعدی، سود با هزینه و نبود دسترسی به آینده را کنترل کند. سپس:

```powershell
python optimize.py --strategy my_bot_strategy:my_bot_strategy --list-profiles
python optimize.py --strategy my_bot_strategy:my_bot_strategy --mode grid --profile focused --dry-run
```

۷. با دیتاست کوچک اجرا، بعد grid کوچک، بعد validation و در آخر آزمون نهایی انجام دهید. برای ربات آنلاین به لایهٔ جداگانهٔ دریافت کندل بسته‌شده، ارسال سفارش، دریافت fill، ذخیره و بازیابی وضعیت و تطبیق حساب صرافی نیاز دارید؛ این مخزن بک‌تست است و این نمونه سفارش واقعی ارسال نمی‌کند.

## رفع اشکال

| نشانه | بررسی / اقدام |
|---|---|
| فایل پیدا نشد | از ریشه اجرا کنید؛ `--data-file` را به فایل موجود بدهید |
| خطای timeframe | داده و فاصلهٔ زمانی باید با گزینهٔ CLI سازگار باشند |
| صفر معامله | بازه کوتاه، warmup ناکافی یا نبود کراس واقعی؛ شرط‌ها را بررسی کنید |
| سود صفر یا امتیاز ضعیف | نتیجهٔ ممکن است؛ برای مثبت‌کردن گزارش قاعدهٔ اجرا را تغییر ندهید |
| خروجی متعلق به استراتژی دیگر | مسیر جدید بدهید؛ [قرارداد workspace](STRATEGY_WORKSPACES_FA.md) |
| پارامتر ناشناخته | JSON قدیمی یا متعلق به MA/Pulse را به این نمونه ندهید |
| مقدار grid رد شد | نوع، دامنه و رابطهٔ `fast < slow` را بررسی کنید |
| اختلاف بازپخش و optimize | داده، هزینه، بازه، warmup و پارامترها را یکسان کنید |
| اجرای 1m کند است | ابتدا بازه کوچک؛ سپس worker مناسب و `--excel-top 0` برای جست‌وجوی سبک |

تست‌های مرتبط:

```powershell
python -m unittest tests.test_ema_cross_strategy tests.test_example_strategy tests.test_strategy_plugins -v
```

### نمونهٔ خروجی بررسی‌شده

در بررسی این نسخه با فایل‌های محلی نام‌برده در راهنما، سرمایهٔ اولیهٔ ۱۰۰۰ و تنظیمات پیش‌فرض، نتایج زیر ثبت شدند. این جدول فقط برای نشان‌دادن شکل خروجی است؛ با دادهٔ متفاوت یا اصلاح فایل، انتظار برابری اعداد را نداشته باشید.

| اجرا | بازهٔ پایان‌انحصاری | معاملات بسته | موجودی نهایی |
|---|---|---:|---:|
| EMA 14 / SMA 50، دادهٔ 15m | 2025-01-01 تا 2025-02-01 | 34 | 1001.435176 |
| EMA 14 / SMA 50، دادهٔ 1m | 2025-01-01 تا 2025-01-03 | 34 | 996.409338 |

جست‌وجوی ۹ ترکیب در بازهٔ ژانویه تا پایان مارس ۲۰۲۵ بدون نامزد خطادار اجرا شد. validation ماه آوریل با دو worker و بازپخش فایل برنده نیز اجرا شدند. این بررسی اجرای مسیر نرم‌افزاری را تأیید می‌کند؛ نتیجهٔ یک بازه معیار سودآوری آینده نیست.

[بازگشت به راهنمای پروژه](README_FA.md) · [فهرست تمام مستندات](README.md)
