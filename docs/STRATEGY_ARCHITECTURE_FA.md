# ساختار پوشه‌ای استراتژی‌ها

هر شش استراتژی MA، Pulse، Example، Trend Pullback، BB Reversion و Squeeze Breakout در پوشهٔ مستقل داخل `strategies/` نگهداری می‌شوند. افزودن پوشه و descriptor جدید، ویرایش engine یا فهرست نام‌ها در adapter را لازم ندارد.

```text
indicators.py                 محاسبات مشترک اندیکاتورها
chart_contract.py             تعریف ChartSpec و ChartPanel
chart_renderer.py             نمایش مشترک PNG، HTML و JSON
strategies/
  registry.py                 کشف descriptorها بدون import همهٔ استراتژی‌ها
  ma/                         strategy، config، backtest، presentation، profiles
  pulse/                      strategy، config، logic، features، presentation، profiles، presets
  example/                    strategy، config، profiles
  trend_pullback/              strategy، config، profiles
  bb_reversion/               strategy، config، profiles
  squeeze_breakout/            strategy، config، profiles
  _shared/                    ابزارهای اختیاری مشترک سه استراتژی ATR
```

فایل‌های ریشه مثل `ma_strategy.py` و `pulse_features.py` فقط واسط سازگاری‌اند. نسخهٔ اصلی کد در پوشهٔ مربوط است و import قدیمی و جدید به همان object ماژول متصل می‌شوند؛ دو نسخهٔ مستقل از منطق وجود ندارد. فایل‌های `research_*` هم فقط واسط‌اند.

## مرز مسئولیت‌ها

- استراتژی: شروط سیگنال، خروج اختیاری، تنظیمات، انتخاب اندیکاتورها، معرفی خطوط و پنل‌های چارت.
- `indicators.py`: محاسبات قابل استفادهٔ مجدد؛ بدون اطلاع از نام استراتژی یا تصمیم ورود و خروج.
- engine و runner: اجرای سفارش، موجودی، اندازه پوزیشن، هزینه‌ها، سود و زیان، ساعت اجرا و گزارش‌های مشترک.
- renderer: نمایش درخواست `ChartSpec`؛ بدون شرط بر اساس اسم استراتژی.
- `_shared`: کمک به آماده‌سازی بک‌تست و رفتار مشترک سه استراتژی ATR؛ برای MA، Pulse یا استراتژی جدید اجباری نیست.

محاسبات عمومی از `research_features` و بخش محاسبات Pulse به `indicators.py` منتقل شده‌اند. آماده‌سازی داده، cache و انتخاب ترکیب اندیکاتورها در feature builder استراتژی باقی می‌ماند. قانون ترکیبی شکست یا تأیید ورود نیز در استراتژی قرار دارد.

## حفظ روش محاسبه

`Indicator.get_EMA` رفتار قدیمی MA با seed میانگین ساده و گردکردن مرحله‌ای را حفظ می‌کند؛ `ema_unrounded` با seed اولین قیمت و بدون گردکردن است. `atr_sma` روش تاریخی Pulse است و `atr_wilder` برای سه استراتژی جدید استفاده می‌شود. این‌ها روش‌های متفاوت و مشخص در یک فایل‌اند؛ انتقال فایل‌ها فرمول معاملات را تغییر نمی‌دهد. در محاسبات جدید، گردکردن فقط برای نمایش انجام می‌شود.

## اجرای استراتژی‌ها

```powershell
python -m strategies.ma --help
python -m strategies.pulse --help
python -m strategies.example --start 2025-01-02 --end 2025-01-05
python -m strategies.trend_pullback --start 2025-01-01 --end 2025-04-01
python -m strategies.bb_reversion --start 2025-01-01 --end 2025-04-01
python -m strategies.squeeze_breakout --start 2025-01-01 --end 2025-04-01
python optimize.py --strategy trend_pullback --list-profiles
```

دستورهای قدیمی مثل `python ma_strategy.py` و نام‌های کوتاه optimize همچنان کار می‌کنند. هویت مالکیت خروجی‌های موجود، مثل `ma_strategy:ma_strategy`، حفظ شده است. profileها و presetها اکنون داخل پوشهٔ استراتژی‌اند؛ ارجاع مستقیم به مسیر قدیمی JSON باید از مسیر جدید استفاده کند.

کد این مهاجرت fingerprint جدیدی دارد؛ کمپین قدیمی که fingerprint کد را ثبت کرده، ممکن است طبق همان محافظ موجود اجازهٔ resume ندهد. این بررسی دور زده نمی‌شود. پارامترها قابل بازپخش‌اند و برای ادامهٔ پژوهش با کد جدید باید از مسیر انتقال/evolve به کمپین جدید استفاده شود.

## چارت پویا

هر استراتژی `ChartSpec` می‌سازد: خطوط روی قیمت، فهرست `ChartPanel`ها با مقیاس مستقل، سیگنال‌ها و توضیح اجرا. renderer قیمت و سرمایه را نمایش می‌دهد و پنل‌های درخواست‌شده را اضافه می‌کند؛ اندیکاتور استفاده‌نشده به چارت تحمیل نمی‌شود.

```python
from chart_contract import ChartSpec, ChartPanel

spec = ChartSpec(
    overlays={"EMA 20": ema_values, "Active stop": stop_values},
    panels=(ChartPanel("RSI", {"RSI 14": rsi_values}, limits=(0, 100)),),
)
```

HTML بدون اینترنت کار می‌کند و همهٔ کندل‌ها، پنل‌ها، معاملات، تنظیمات و معیارها را نگه می‌دارد؛ hover و کلیک جزئیات را نشان می‌دهند. wheel، drag، slider و کلیدهای چپ/راست برای حرکت و تغییر نمای زمانی‌اند. `--show-chart` نسخهٔ HTML را در مرورگر باز می‌کند. renderer قبلیِ دارای آرگومان‌های مخصوص MA اکنون فقط adapter ورودی به همین renderer عمومی است.

منبع رابط تعاملی در `chart_ui/` نگهداری و داخل HTML نهایی embed می‌شود. پنل‌ها و خطوط قابل مخفی‌کردن‌اند، اندازه و محور Y مستقل دارند و چیدمان زیر هم، کنار هم یا مقایسهٔ روی‌هم ممکن است. راهنمای کنترل‌ها و پیش‌نمایش CSV/PNG در [راهنمای چارت](CHART_WORKSPACE_FA.md) آمده است.

PNG نمای آخرین کندل‌ها و خلاصهٔ تنظیمات است؛ تنظیمات بلند MA/Pulse به‌صورت کامل در HTML و JSON موجودند. فایل `.data.json` تمام شواهد چارت را نگه می‌دارد. Example پنل اندیکاتور ندارد؛ squeeze، مدت squeeze و حجم نسبی روی مقیاس‌های جدا نمایش داده می‌شوند.

## اضافه‌کردن استراتژی جدید

یک پوشه مانند `strategies/my_strategy/` با `strategy.py`، `config.py`، `profiles/`، `__init__.py` و `__main__.py` بسازید. در `strategy.json` بنویسید:

```json
{"name": "my_strategy", "entrypoint": "strategies.my_strategy.strategy:run"}
```

`legacy_entrypoint` فقط برای مهاجرت مسیرهای قبلی است و برای استراتژی تازه لازم نیست. قرارداد `create_strategy`، `prepare_backtest` و `run` همان قرارداد قبلی است. اندیکاتورهای موجود را import کنید و سری‌های چارت را معرفی کنید. پس از آن `--strategy my_strategy` بدون افزودن alias در کد اصلی قابل استفاده است. پلاگین خارج از این پوشه هم با `module:function` همچنان پشتیبانی می‌شود.

## اجرای مستقیم، لاگ و گزارش مشترک

MA، Pulse و استراتژی‌های جدید همگی از `strategies._shared.cli` استفاده می‌کنند.
فایل ورودی استراتژی فقط باید این مسیر مشترک را فراخوانی کند:

```python
from strategies._shared.cli import main
main('strategies.my_strategy.strategy:run')
```

قالب Example این ورودی را دارد؛ با کپی و تغییر نام آن، اجرای
`python my_strategy.py` نیز بدون تغییر کد عمومی همان قالب لاگ و گزارش را می‌گیرد.
لاگ عادی شامل شروع اجرا، منبع پارامترها، مرحله اجرا، تولید گزارش، پایان اجرا،
خلاصه شاخص‌ها و مسیر خروجی‌هاست. `--verbose` جزئیات معاملات را اضافه می‌کند و
`--quiet` نمایش لاگ را خاموش می‌کند. رنگ‌ها با `--color auto|always|never`
کنترل می‌شوند و `--runtime-events FILE` لاگ ساختاریافته JSONL ذخیره می‌کند.

تمام استراتژی‌های بومی از `BacktestJob` و `ReportJob` برای ساخت JSON، CSV،
گزارش Excel و فهرست فایل‌های خروجی استفاده می‌کنند. گزارش کامل پس از تکمیل
نتیجه و نمودار فقط یک‌بار منتشر می‌شود. `--no-excel` ساخت همه گزارش‌های Excel
را خاموش می‌کند؛ قالب اصلی گزارش‌ها یکسان است و اطلاعات تخصصی هر استراتژی
به‌عنوان داده‌های اضافه حفظ می‌شود. برای استراتژی تازه، parser یا logger
جداگانه نسازید.

## بررسی

```powershell
python -m unittest discover -s tests -v
python tools/verify_strategy_packages.py
```

ابزار دوم برای همهٔ استراتژی‌های ثبت‌شده چارت واقعی می‌سازد و خروجی حسابداری را با optimize مقایسه می‌کند. نتیجه و چارت‌ها در `outputs/architecture_migration/` قرار می‌گیرند.
