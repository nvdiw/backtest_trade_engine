# راهنمای روزمره optimize

همه فرمان‌ها را از پوشه پروژه اجرا کنید. مسیرهایی مثل `outputs/pulse/run1` مثال هستند؛
پوشه واقعی کمپین خودتان را جایگزین کنید. هر فرمان زیر در یک خط قابل کپی است.

## سریع انتخاب کن

| کاری که می‌خواهی انجام دهی | فرمان / گزینه |
| --- | --- |
| دیدن راهنما و گزینه‌های مهم | `python optimize.py --help` |
| دیدن پروفایل‌های Pulse | `python optimize.py pulse --list-profiles` |
| شروع بهینه‌سازی | `python optimize.py pulse ...` یا `python optimize.py ma ...` |
| ادامه همان آزمایش | `python optimize.py resume FOLDER --cycles 24` |
| استفاده از تجربه قبلی با کد جدید یا فضای full | `python optimize.py evolve OLD --output-dir NEW --profile full --cycles 12` |
| تست یک تنظیم ثابت در بازه‌های زمانی مختلف | `python optimize.py audit FOLDER ...` |
| مشاهده وضعیت بدون بک‌تست | `python optimize.py status FOLDER` |
| بازسازی گزارش از نتایج ذخیره‌شده | `python optimize.py report FOLDER` |

## شروع با گزینه‌های مهم

```powershell
python optimize.py pulse --profile full --auto-block-search --cycles 12 --output-dir outputs/pulse/run1 --dry-run
```

با حذف `--dry-run` اجرا شروع می‌شود. برای MA به جای `pulse` بنویسید `ma`.
برای استراتژی سفارشی می‌توانید `module:function` بدهید.

| گزینه | کاربرد |
| --- | --- |
| `--profile focused` | جست‌وجو در مجموعه متمرکز پارامترهای استراتژی |
| `--profile full` | استفاده از فضای کامل پارامترهای تعریف‌شده |
| `--auto-block-search` | نوبت دادن خودکار به گروه‌های پارامتری، همراه با سهم جست‌وجوی عمومی |
| `--cycles 12` | توقف پس از مجموع ۱۲ cycle تکمیل‌شده؛ شامل دورهای قبلی در resume |
| `--cycles 0` | ادامه تا Ctrl+C |
| `--auto-tests 256` | تعداد کاندیدای جدید در هر cycle؛ مراحل بعدی بک‌تست اضافه دارند |
| `--output-dir PATH` | پوشه مخصوص این آزمایش |
| `-w 4` | چهار worker؛ اگر ندهید بر اساس `--performance` تنظیم می‌شود |
| `--performance power_saving` | مصرف منابع کمتر، بدون کاهش تعداد تست‌های درخواست‌شده |
| `--params-file winner.json` | شروع از یک فایل پارامتر مشخص |
| `--data-file candles.csv --timeframe 15m` | انتخاب داده و فاصله زمانی کندل‌ها |
| `--list-params` | فقط نمایش پارامترها و مقادیر پروفایل انتخابی |

`full/focused` دامنه پارامترها را تعیین می‌کنند. `smart/grid/auto` روش جست‌وجو را تعیین می‌کنند.
نام استراتژی به صورت `python optimize.py pulse` حالت Auto را فعال می‌کند.
Pulse در Auto بدون `--profile` از پروفایل `quality` استفاده می‌کند.

برای smart با بودجه محدود:

```powershell
python optimize.py --strategy ma --mode smart --profile focused --tests 500 --output-dir outputs/ma/smart1
```

## ادامه و انتقال تجربه

اگر run1 قبلاً ۱۲ cycle انجام داده، فرمان زیر آن را تا مجموع ۲۴ ادامه می‌دهد:

```powershell
python optimize.py resume outputs/pulse/run1 --cycles 24
```

برای انتقال به فضای full یا کد جدید، پوشه مقصد تازه بدهید:

```powershell
python optimize.py evolve outputs/pulse/run1 --output-dir outputs/pulse/full_v2 --profile full --cycles 12
```

`evolve` تنظیمات قبلی را به عنوان پیشنهاد منتقل و با کد جدید دوباره ارزیابی می‌کند.
جست‌وجوی گروهی در آن فعال است. `resume` فضای همان آزمایش ذخیره‌شده را نگه می‌دارد.
راهنمای اختصاصی: `python optimize.py evolve --help`.

خروجی مستقل Smart یا Grid هم می‌تواند مبدأ `evolve` باشد:

```powershell
python optimize.py evolve outputs/trend_pullback/smart_2026 --strategy trend_pullback --auto --output-dir outputs/trend_pullback/auto_2026 --cycles 12
```

در این حالت `best_params.json` مبنای Auto می‌شود و همان برنده دوباره تست می‌شود.
پارامترهای لانگ و شورت حفظ می‌شوند؛ Auto جدید پنجره‌های زمانی خودش را تا آخرین داده محاسبه می‌کند.
راهنمای کامل: [انتقال Smart/Grid به Auto](SMART_GRID_EVOLVE_FA.md).

## دو معنی متفاوت «فقط short»

فقط معامله short باز شود:

```powershell
python optimize.py pulse --profile full --trade-side short --auto-block-search --cycles 12 --output-dir outputs/pulse/short1
```

هر دو جهت معامله کنند، ولی فقط پارامترهای short تغییر کنند و بقیه روی تنظیمات قبلی بمانند:

```powershell
python optimize.py evolve outputs/pulse/run1 --output-dir outputs/pulse/tune_short --trade-side both --optimize-side short --cycles 12
```

## تست در زمان‌های مختلف از خود optimize

`audit` یک تنظیم ثابت را در پنجره‌های زمانی تصادفی آزمایش می‌کند. جست‌وجوی پارامتر انجام نمی‌دهد.
برای یک کمپین، `best_params.json` خوانده می‌شود؛ می‌توانید مسیر JSON دیگری هم بدهید.

ابتدا طرح را ببینید:

```powershell
python optimize.py audit outputs/pulse/run1 --tests 100 --min-months 1 --max-months 3 --output-dir outputs/pulse/audit1 --dry-run
```

اجرای همان طرح:

```powershell
python optimize.py audit outputs/pulse/run1 --tests 100 --min-months 1 --max-months 3 --output-dir outputs/pulse/audit1
```

ادامه بعد از توقف، با همان گزینه‌ها و `--resume`:

```powershell
python optimize.py audit outputs/pulse/run1 --tests 100 --min-months 1 --max-months 3 --output-dir outputs/pulse/audit1 --resume
```

پنجره‌های تکمیل‌شده دوباره اجرا نمی‌شوند. اگر پارامتر، کد، داده یا تنظیمات ارزیابی تغییر کند،
برای جلوگیری از مخلوط شدن نتایج باید ارزیابی جدید بسازید.

برای تست یک JSON مستقل:

```powershell
python optimize.py audit winner.json --strategy pulse --data-file data_candle/btc_1m_data_2025_to_2026.csv --timeframe 1m --tests 100 --min-months 1 --max-months 3 --output-dir outputs/pulse/custom_audit
```

| گزینه audit | معنی |
| --- | --- |
| `--tests 100` | ۱۰۰ پنجره زمانی؛ هر پنجره یک بک‌تست با همان پارامترها |
| `--min-months 1 --max-months 3` | طول هر پنجره بین یک تا سه ماه تقویمی |
| `--start DATE --end DATE` | حدود مجاز پنجره‌ها؛ انتها انحصاری است |
| `--seed 42` | تکرارپذیری انتخاب پنجره‌ها |
| `--min-trades 5` | حداقل معاملات بسته‌شده در هر پنجره |
| `--max-drawdown 30` | سقف افت سرمایه ۳۰ درصد |
| `--min-positive-ratio 0.7` | حداقل ۷۰ درصد پنجره‌ها سود مثبت داشته باشند |
| `--min-pass-ratio 0.7` | حداقل ۷۰ درصد پنجره‌ها تمام شروط پنجره را پاس کنند |

برای کمپین، استراتژی، داده و تایم‌فریم از اطلاعات ذخیره‌شده خوانده می‌شود.
محدوده پیش‌فرض از ابتدای جست‌وجو/Stress تا انتهای توسعه همان کمپین است؛ snapshot قدیمی
انتهای توسعه خودش را نگه می‌دارد. می‌توانید حدود تاریخ را صریح تغییر دهید.
برای JSON فاقد اطلاعات کمپین، `--strategy` لازم است؛ محدوده پیش‌فرض کل داده خواهد بود.

نتایج در پوشه جدا ذخیره می‌شوند؛ پیش‌فرض، پوشه هم‌سطح با پسوند `_audit` است:

- `evaluation_report.xlsx`: گزارش قابل بررسی، جزئیات پنجره‌ها و نمودار توزیع بازده.
- `summary.json`: جمع‌بندی و نتیجه شروط ارزیابی.
- `window_results.csv`: نتیجه هر پنجره.
- `frozen_params.json`: پارامترهای ثابت استفاده‌شده.
- `windows/`: checkpoint مستقل هر پنجره برای ادامه اجرا.

این خروجی به مدل optimizer یا Hall of Fame آن برنمی‌گردد و برنده کمپین را جایگزین نمی‌کند.
برای سنجیدن ثابت بودن یک تنظیم، این تفکیک مناسب است. تست خودکار snapshotهای `--staged`
همچنان با گزینه‌های قدیمی `--random-audit-*` کار می‌کند؛ آن مسیر بخشی از انتخاب توسعه است.

«زمان‌های مختلف» در این دستور یعنی تاریخ‌های متفاوت روی همان تایم‌فریم کندل.
برای 1m در مقابل 15m باید داده و `--timeframe` متناظر را در ارزیابی جدا بدهید؛ تبدیل خودکار انجام نمی‌شود.
پنجره‌های تصادفی ممکن است هم‌پوشانی داشته باشند. PASS نتیجه شروط تعیین‌شده است و جای
Research مستقل یا Holdout ندیده را نمی‌گیرد.

راهنمای کامل گزینه‌ها: `python optimize.py audit --help`.
