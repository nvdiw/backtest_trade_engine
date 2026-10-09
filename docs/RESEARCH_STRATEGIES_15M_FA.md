# سه استراتژی پژوهشی ۱۵ دقیقه

این سه پلاگین از موتور مشترک اجرا، حسابداری، کارمزد، funding، CSV و Excel استفاده می‌کنند.
نام‌های عمومی optimize: `trend_pullback`، `bb_reversion` و `squeeze_breakout`.
کد اصلی هرکدام اکنون در `strategies/<name>/` است؛ فایل‌های ریشه فقط واسط سازگاری‌اند. محاسبات در `indicators.py` و نمایش در renderer مشترک قرار دارند؛ [معماری پروژه](STRATEGY_ARCHITECTURE_FA.md).
هر استراتژی config، دامنه پارامترها، پروفایل و مسیر خروجی مستقل دارد.
دیتای پیش‌فرض `data_candle/btc_15m_data_2018_to_2026.csv` است؛ دیتای ۱ دقیقه پذیرفته نمی‌شود و resample خودکار نداریم.

## قوانین دقیق

**Trend Pullback:** برای لانگ، EMA سریع بالای EMA کند است، شیب EMA کند مثبت است و قیمت بالای آن قرار دارد.
کندل قبلی زیر EMA سریع بسته شده اما low آن بیش از `pullback_tolerance_atr × ATR قبلی` زیر EMA نرفته است.
کندل فعلی بالای EMA سریع بسته می‌شود و RSI حداقل `rsi_confirmation` است. شورت قرینه همین شروط است؛ RSI حداکثر `100 - rsi_confirmation`.
خروج اختیاری هنگام ازدست‌رفتن EMA کند یا پایان زمان نگهداری انجام می‌شود؛ ATR stop، هدف ثابت و trailing هم در موتور اجرا فعال‌اند.

**BB Reversion:** کندل قبلی بیرون باند بسته شده و RSI همان کندل در ناحیه افراط قرار دارد.
کندل فعلی دوباره داخل دو باند بسته شده و ADX حداکثر `max_adx` است.
خروج اختیاری با رسیدن close به باند میانی، افزایش ADX از سقف یا پایان زمان نگهداری انجام می‌شود.
هدف ثابت پیش‌فرض غیرفعال است (`take_profit_r=0`)؛ حد ضرر ATR همچنان فعال است.
انحراف معیار Bollinger با `ddof=0` محاسبه می‌شود.

**Squeeze Breakout:** هر دو باند BB داخل Keltner باشند، برای حداقل `squeeze_min_bars` کندل متوالی.
فقط اولین کندل خروج از فشردگی بررسی می‌شود: close باید کانال high/low کندل‌های قبلی را با buffer ATR بشکند.
کندل سیگنال جزو کانال شکست نیست. فیلتر حجم، نسبت حجم فعلی به میانگین حجم کندل‌های قبلی است؛ مقدار صفر آن را غیرفعال می‌کند.
Keltner از EMA و ATR ساخته می‌شود. حد ضرر، هدف، trailing و خروج زمانی فعال هستند.

## قرارداد اجرا و ریسک

- سیگنال پس از بسته‌شدن کندل ساخته می‌شود؛ ورود و خروج اختیاری در open کندل بعد اجرا می‌شوند.
- فاصله حد ضرر از ATR کندل سیگنال گرفته می‌شود؛ سطح stop و target به قیمت واقعی fill متصل است.
- ریسک پیش‌فرض هر معامله ۰٫۵٪ سرمایه، اهرم ۱ و سقف exposure برابر ۱ است؛ در هر لحظه فقط یک پوزیشن باز می‌شود.
- stop و target داخل کندل بررسی می‌شوند؛ اگر هر دو لمس شوند، stop اولویت دارد. گپ نامطلوب و هزینه‌ها اعمال می‌شوند.
- trailing فقط سفت‌تر می‌شود و تغییر آن از کندل بعد اثر دارد.
- با گپ داده، سفارش معلق لغو و پوزیشن باز با سیاست مشترک موتور بسته می‌شود؛ اندیکاتورها پس از گپ دوباره warmup می‌شوند.
- برای یکسان‌بودن EMA/Wilder در optimize و replay، warmup فعال تمام prefix پیش از start را برای محاسبه اندیکاتورها می‌خواند؛ قبل از start معامله‌ای انجام نمی‌شود.
  `indicator_warmup_candles` این seed ثابت را تغییر نمی‌دهد. با `use_indicator_warmup=False` اندیکاتورها از start آغاز می‌شوند و نتایج ممکن است فرق کنند.
- پوزیشن پایان بازه با close نهایی ارزش‌گذاری می‌شود؛ خروج مصنوعی نداریم. پایان بازه exclusive و تمام زمان‌ها UTC هستند.

## اجرای بک‌تست و چارت

```powershell
python trend_pullback_strategy.py --start 2025-01-01 --end 2025-04-01
python bb_reversion_strategy.py --start 2025-01-01 --end 2025-04-01
python squeeze_breakout_strategy.py --start 2025-01-01 --end 2025-04-01
```

خروجی هرکدام در `outputs/<name>/backtest` است. PNG، HTML تعاملی و `chart.data.json` به همراه گزارش‌های مشترک ساخته می‌شوند.
HTML بدون اینترنت و بدون CDN کار می‌کند؛ فایل را مستقیماً در مرورگر باز کنید. `--show-chart` آن را در مرورگر باز می‌کند؛ پیش‌فرض فقط فایل می‌سازد.
برای حذف نمایش/ذخیره چارت از `--no-chart` استفاده کنید. `--save-chart FILE.png` مسیر تصویر را عوض می‌کند و HTML/JSON کنار آن ساخته می‌شوند.

چارت شامل OHLC، تمام EMA/باندها/کانال‌های مرتبط، حد ضرر و هدف فعال، سرمایه و equity، ATR، حجم، RSI/ADX یا وضعیت فشردگی و نسبت حجم است.
کنار چارت، مقادیر کامل هر کندل، سیگنال لانگ/شورت، تمام تنظیمات و تمام معیارهای نتیجه نمایش داده می‌شوند.
جدول معاملات تمام رویدادها را نگه می‌دارد؛ کلیک روی ردیف، زمان معامله و جزئیات آن را انتخاب می‌کند.
علت ورود/خروج، کندل سیگنال، شروط تأیید، قیمت fill، اندازه پوزیشن، اهرم، ریسک، stop، target، سود خالص، هزینه‌ها و مدت نگهداری در جزئیات موجود است.
برای حرکت از دکمه‌ها، slider، drag یا کلیدهای چپ/راست استفاده کنید؛ wheel و Window اندازه نمای کندل‌ها را تغییر می‌دهند.
PNG آخرین ۵۰۰ کندل را نشان می‌دهد؛ `--plot-max-candles` این تعداد را تغییر می‌دهد. HTML و JSON همیشه تمام کندل‌های بازه را حفظ می‌کنند.

## optimize و بازپخش

هر دو پروفایل `focused` و `full` همه پارامترهای تصمیم‌گیری سیگنال، خروج، ریسک و اندازه سفارش را **مستقل برای لانگ و شورت** جست‌وجو می‌کنند.
در `full` هر پارامتر عددی ۸ تا ۱۱ مقدار دارد؛ `focused` زیرمجموعه کوچک‌تر همان دامنه‌هاست.
`enable_long` و `enable_short` در هر دو پروفایل مقادیر `false` و `true` دارند؛ اجرای فقط لانگ، فقط شورت و هر دو جهت همچنان ممکن است.
اهرم در `full` مقادیر `1, 2, 3, 5, 8, 10, 20, 30, 50, 75, 100` و در `focused` مقادیر `1, 2, 3, 5, 10` را دارد.
پارامتر درصد تخصیص با نام‌های `long_trade_amount_percent` و `short_trade_amount_percent` تعریف شده است: `0.1` یعنی سقف مارجین برابر ۱۰٪ equity، نه ۱۰٪ ریسک.
پیش‌فرض آن `1.0` است و رفتار قبلی را حفظ می‌کند؛ اندازه واقعی سفارش کمینه سقف ریسک، exposure، مارجین و موجودی قابل‌استفاده است.
بنابراین تغییر اهرم یا درصد تخصیص فقط وقتی سقف مارجین محدودکننده باشد اندازه پوزیشن را تغییر می‌دهد.
grid کامل هر دو پروفایل بسیار بزرگ است؛ برای اجرای محدود از `smart --tests` یا Auto استفاده کنید.

تمام پارامترهای معاملاتی نسخه‌های `long_*` و `short_*` دارند؛ مثلاً در Trend Pullback:
`long_fast_ema_period`، `short_fast_ema_period`، `long_rsi_confirmation`، `short_rsi_confirmation`،
`long_leverage`، `short_leverage` و درصد تخصیص هر جهت جدا هستند.
برای BB Reversion، دوره و ضریب باند، RSI و ADX هر جهت مستقل‌اند؛ برای Squeeze Breakout، باند، Keltner، کانال شکست و فیلتر حجم مستقل‌اند.
ATR، حد ضرر، هدف، trailing، زمان نگهداری و cooldown هم از تنظیمات جهت همان پوزیشن خوانده می‌شوند.
دوره‌های اندیکاتور هر جهت جدا محاسبه و cache می‌شوند و در چارت با برچسب‌های `long_*` و `short_*` نمایش داده می‌شوند.
`balance`، هزینه‌ها و funding مربوط به حساب مشترک‌اند.

نام‌های عمومی قبلی مثل `leverage` یا `fast_ema_period` همچنان معتبرند؛ override هر جهت با مقدار `null` یا حذف‌شده از مقدار عمومی ارث می‌برد.
مقدار صریح جهت‌دار اولویت دارد. فایل پارامترهای منتخب optimize تنظیمات مستقل هر دو جهت را ذخیره می‌کند و با همان فایل قابل بازپخش است.
پروفایل `directional` همان `full` است. پروفایل‌های `long` و `short` فقط جهت انتخاب‌شده را جست‌وجو و معامله می‌کنند.
`--trade-side long|short|both` جهت‌های قابل معامله را تعیین می‌کند؛ `--optimize-side long|short` فقط پارامترهای همان جهت را تغییر می‌دهد و تنظیمات طرف دیگر را ثابت نگه می‌دارد.
برای ثابت‌ماندن طرف مقابل روی تنظیمات یک نتیجه قبلی، `--base-source file --base-params PATH/best_params.json` را همراه مسیر خروجی جدید بدهید؛ پیش‌فرض منبع پایه، config است.

```powershell
# بهینه‌سازی مستقل هر دو جهت
python optimize.py --strategy trend_pullback --mode smart --profile full --tests 500
# فقط شورت؛ لانگ غیرفعال است
python optimize.py --strategy trend_pullback --mode smart --profile short --tests 500
# هر دو جهت معامله شوند؛ فقط پارامترهای لانگ جست‌وجو شوند
python optimize.py --strategy trend_pullback --mode smart --profile focused --trade-side both --optimize-side long --tests 500
# تنظیمات مختلف دو جهت در بک‌تست
python trend_pullback_strategy.py --set long_fast_ema_period=10 --set short_fast_ema_period=30 --set long_leverage=3 --set short_leverage=5
```

این قرارداد در MA و Pulse هم موجود است. استراتژی `example` یک نمونه آموزشی با ورود ثابت فقط لانگ است.
به‌علت تغییر کلیدها، کمپین‌های قدیمی با fingerprint پروفایل قبلی را در مسیر جدید از طریق seed ادامه دهید؛ پروفایل کمپین در حال resume نباید عوض شود.

```powershell
python optimize.py --strategy trend_pullback --mode smart --tests 500 --profile focused --timeframe 15m --date-policy fixed --start 2025-01-01 --end 2025-02-01 --workers 2 --excel-top 0 --output-dir outputs/trend_pullback/optimize
python optimize.py --strategy bb_reversion --mode smart --tests 500 --profile focused --timeframe 15m --date-policy fixed --start 2025-01-01 --end 2025-02-01 --workers 2 --excel-top 0 --output-dir outputs/bb_reversion/optimize
python optimize.py --strategy squeeze_breakout --mode smart --tests 500 --profile focused --timeframe 15m --date-policy fixed --start 2025-01-01 --end 2025-02-01 --workers 2 --excel-top 0 --output-dir outputs/squeeze_breakout/optimize
```

بازپخش پارامتر منتخب و ساخت چارت روی بازه بعدی:

```powershell
python trend_pullback_strategy.py --params-file outputs/trend_pullback/optimize/best_params.json --start 2025-02-01 --end 2025-04-01 --output-dir outputs/trend_pullback/validation
```

برای دو استراتژی دیگر نام ماژول و مسیر را عوض کنید. `--set risk_per_trade=0.0025`، `--set leverage=5`، `--set trade_amount_percent=0.1` یا `--set enable_short=false` تنظیمات را برای یک اجرای مشخص تغییر می‌دهد.
workerهای optimize چارت و فایل بک‌تست نمی‌سازند؛ برای دیدن چارت نتیجه منتخب، آن را با ماژول استراتژی replay کنید.
Auto، resume و export پارامترها نیز با مسیر عمومی optimize کار می‌کنند؛ جداسازی زمانی توسعه/validation را طبق [راهنمای پژوهش](RESEARCH_GUIDE_FA.md) تنظیم کنید.

## بررسی انجام‌شده

```powershell
python -m unittest tests.test_research_strategies tests.test_supported_strategies -v
python tools/verify_research_strategies.py
```

اسکریپت دوم روی BTC واقعی، بک‌تست سه‌ماهه، ۳۲ ترکیب optimize ژانویه با دو worker، تطابق دقیق replay و بررسی فوریه/مارس را اجرا می‌کند.
شواهد و چارت‌ها در `outputs/research_strategies_verification` و جمع‌بندی عددی در `verification.json` هستند.
نتیجه بررسی فوریه/مارس ۲۰۲۵: Trend Pullback برابر −۱٫۴۶٪، BB Reversion برابر −۴٫۰۴٪ و Squeeze Breakout برابر −۲٫۴۱٪.
این اجرای محدود برای تأیید فنی اتصال و مقایسه اولیه است؛ هیچ‌کدام با این نتایج به‌عنوان استراتژی سودآور تأیید نشده‌اند.
دیتای فعلی ۱۳ Close time غیراستاندارد در تاریخ گذشته دارد؛ loader مشترک مطابق قرارداد پروژه از مرز کامل ۱۵ دقیقه استفاده می‌کند و هشدار ثبت می‌کند.
