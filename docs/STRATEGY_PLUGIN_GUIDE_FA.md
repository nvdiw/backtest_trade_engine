# راهنمای ساخت استراتژی

استراتژی‌های پشتیبانی‌شده فقط **MA، Pulse و Example** هستند.
Example قالب آموزشی قابل کپی است: ورود Long در کندل ۵ و خروج پس از `period`
کندل؛ سایر کندل‌ها HOLD هستند. اجرای سفارش و حسابداری در موتور مشترک انجام می‌شود.

سه فایل `example_strategy.py`، `example_strategy_config.py` و
`strategies/example/profiles/example_focused.json` را کپی و تغییر نام دهید. import تنظیمات و مسیر
JSON را اصلاح کنید؛ منطق سیگنال، مقدار پیش‌فرض و دامنهٔ پارامتر را تغییر دهید.
برای استراتژی عادی هیچ فایل عمومی نیاز به تغییر ندارد.

```powershell
python optimize.py --strategy my_strategy:run --list-profiles
```

قرارداد کامل، اجرای واقعی، داده و فرمان grid در
[راهنمای نویسندگی](STRATEGY_AUTHORING.md) آمده است. فقط hookهایی را پیاده کنید که
استراتژی شما نیاز دارد؛ Example قابلیت staged یا directional ندارد.
