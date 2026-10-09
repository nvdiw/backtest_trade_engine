# بازه تست Smart و Grid

در اجرای معمولی `smart` یا `grid`، تمام کاندیداها دقیقاً روی بازه `--start` تا `--end` ارزیابی می‌شوند.
`start` شامل بازه و `end` خارج از بازه است؛ زمان‌ها UTC هستند.
مثلاً `2026-01-01` تا `2026-09-01` یعنی از شروع اول ژانویه تا پیش از شروع اول سپتامبر.
برای این اجرای معمولی نیازی به `--date-policy fixed` نیست و تاریخ‌ها با بازه‌های rolling یا checkpoint کمپین Auto جایگزین نمی‌شوند.

```powershell
python optimize.py --strategy trend_pullback --mode smart --profile full --tests 500 --start 2026-01-01 --end 2026-09-01 --output-dir outputs/trend_pullback/smart_2026
python optimize.py --strategy trend_pullback --mode grid --profile long --start 2026-01-01 --end 2026-09-01 --output-dir outputs/trend_pullback/grid_2026
```

همین گزینه‌ها برای MA، Pulse، BB Reversion و Squeeze Breakout کار می‌کنند.
نام کوتاه استراتژی نیز با `--mode` صریح، اجرای معمولی است:

```powershell
python optimize.py trend_pullback --mode smart --profile focused --tests 500 --start 2026-01-01 --end 2026-09-01 --output-dir outputs/trend_pullback/smart_focused_2026
```

Smart حداکثر تعداد `--tests` ترکیب را بررسی می‌کند؛ Grid تمام ترکیب‌های پروفایل یا `--param-grid` را بررسی می‌کند.
برای دامنه‌های بزرگ، تعداد ترکیب‌های Grid را ابتدا با `--dry-run` ببینید.
اندیکاتورها می‌توانند از دادهٔ قبل از start برای warmup استفاده کنند؛ معامله و امتیازدهی داخل بازه انتخاب‌شده انجام می‌شوند.
ارزیابی دیگری خارج این بازه تنها با درخواست صریحی مثل `--validation-start` و `--validation-end` انجام می‌شود.

پوشه خروجی Smart/Grid را جدا از کمپین Auto انتخاب کنید. پوشه دارای `auto_state.json`، بدون درخواست صریح ادامه کمپین، Smart/Grid را به Auto تبدیل نمی‌کند.
فرمان‌های دارای `--auto`، `--cycles`، `resume` و نام کوتاه استراتژی بدون `--mode`، رفتار کمپین قبلی خود را حفظ می‌کنند.
