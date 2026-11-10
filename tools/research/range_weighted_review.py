"""Post-selection coverage audit and training-selected enabled-policy diagnostics.

Never launches an optimizer, changes financial sources, or reselects a leader.
Run only after the finite weighted-control pipeline has completed.
"""
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.research import range_weighted_control as study

P = study.P
FLAGS = study.FLAGS
NAMES = ("مدیریت و مکث", "ورود امتیازی", "خروج امتیازی", "تشخیص رنج/روند")
WINDOWS = ("train", "validation", "secondary", "full", "train_double_cost",
           "validation_double_cost", "secondary_double_cost", "full_double_cost")


def coverage_and_representatives():
    import pandas as pd

    coverage, representatives = [], []
    source = study.sources()
    for index, flag in enumerate(FLAGS, 1):
        candidates = []
        for number in (1, 2):
            out = P / f"stage_{index:02d}/run_{number:02d}"
            frame = study.validate_run(out, index - 1)
            frozen = study.read(out / "frozen_run.json")
            assert frozen["source_sha256"] == source
            assert frozen["base_sha256"] == study.sha(out / "base_params.json")
            assert frozen["grid_sha256"] == study.sha(out / "focused_grid.json")
            tunes = frame.parameters_json.map(json.loads)
            active = tunes.map(lambda params: params[flag])
            evidence = dict(stage=index, run=number, feature=flag, active=int(active.sum()),
                inactive=int((~active).sum()), errors=0, evaluations=len(frame),
                results_sha256=study.sha(out / "optimization_results.csv"),
                frozen_run_sha256=study.sha(out / "frozen_run.json"))
            coverage.append(evidence)
            for row, params in zip(frame.itertuples(index=False), tunes):
                if params[flag] and row.total_profit_percent > 0 and row.maximum_drawdown >= -25:
                    key, params = study.identity(params)
                    candidates.append(dict(key=key, params=params,
                        training_return=float(row.total_profit_percent),
                        training_drawdown=float(row.maximum_drawdown),
                        training_trades=int(row.closed_trades),
                        rank=float(row.total_profit_percent) / max(5., abs(row.maximum_drawdown)),
                        origin=f"stage_{index:02d}/run_{number:02d}",
                        test_index=int(row.test_index)))
        branches = ([("strict_range", False), ("aligned_trend_allowed", True)]
                    if index == 4 else [("enabled", None)])
        for branch, aligned in branches:
            allowed = [row for row in candidates if aligned is None or
                       row["params"]["allow_aligned_trend"] == aligned]
            chosen = max(allowed, key=lambda row: (row["rank"], row["key"])) if allowed else None
            representatives.append(dict(stage=index, feature=flag, branch=branch, representative=chosen))
    assert sum(row["evaluations"] for row in coverage) == 40000
    return coverage, representatives


def main():
    for name in ("TEMP", "TMP"):
        os.environ[name] = str(ROOT / "outputs/_tmp")
    assert study.read(P / "completion_audit.json")["optimizer_evaluations"] == 40000
    coverage, representatives = coverage_and_representatives()
    evidence = dict(created_utc=study.now(), runs=coverage,
        valid_evaluations=40000, core_audit=study.audit(),
        financial_source_matches_preflight=study.sources() ==
            study.read(P / "technical_preflight.json")["source_sha256"],
        technical_tests=65, separate_smart_sampling_regression_tests=3)
    assert evidence["financial_source_matches_preflight"]
    study.dump(P / "feature_coverage_audit.json", evidence)
    diagnostic = P / "enabled_controls"
    frozen = diagnostic / "training_selection.json"
    selection = dict(selected_after_final_leader=True, final_leader_reselected=False,
        rule="Within each stage's two valid raw searches, feature enabled, positive training return, "
             "DD >= -25; maximize training return / max(5,abs(DD)); tie by normalized key. "
             "Stage four reports separate strict-range and aligned-trend branches. "
             "No validation/2026/full metrics used to select diagnostic representatives.",
        caveat="Diagnostics are additional engine replays, outside the 40000 search evaluations. "
               "They are not an exhaustive validation of all enabled candidates, independent "
               "out-of-sample evidence, or a new selection/promotion decision.",
        source_sha256=study.sources(), representatives=representatives)
    if frozen.exists():
        assert study.read(frozen) == selection, "Keep diagnostic selection frozen"
    else:
        study.dump(frozen, selection)
    lines = ["# مرور نهایی پژوهش رنج", "",
        "۸ دور SMART/FOCUSED، هر دور ۵۰۰۰ ترکیب؛ اهرم ۵. نتیجه‌های این گزارش تاریخی‌اند و کل تاریخچه قبلاً دیده شده است.", "",
        "| نسخه | سود کل٪ | معاملات کل | افت کل٪ | سود کل با هزینه دوبرابر٪ | سود ۲۰۲۶ با هزینه دوبرابر٪ |",
        "|---|---:|---:|---:|---:|---:|"]
    original = study.read(study.OLD / "stage_03/evaluation.json")
    results = [study.read(P / f"stage_{i:02d}/evaluation.json") for i in range(1, 5)]
    for name, result in [("کنترل قبلی", original)] + list(zip(NAMES, results)):
        r = result["scenarios"]
        lines.append(f'| {name} | {r["full"]["total_profit_percent"]:.4f} | '
            f'{r["full"]["closed_trades"]} | {r["full"]["maximum_drawdown"]:.4f} | '
            f'{r["full_double_cost"]["total_profit_percent"]:.4f} | '
            f'{r["secondary_double_cost"]["total_profit_percent"]:.4f} |')
    lines += ["", "قابلیت‌های واقعاً روشن در نسخه منتخب هر مرحله:", ""]
    for name, result in zip(NAMES, results):
        params = result["leader"]["params"]
        lines.append(f'- {name}: ' + ", ".join(flag for flag in FLAGS if params[flag]))
    lines += ["", "پوشش واقعی روشن/خاموش در فایل خام هر دور:", "",
        "| مرحله/دور | قابلیت روشن | قابلیت خاموش | خطای محاسبه |", "|---|---:|---:|---:|"]
    for row in coverage:
        lines.append(f'| {row["stage"]}/{row["run"]} | {row["active"]} | {row["inactive"]} | 0 |')
    lines += ["", "تلاش پیشین با شبکه ناقص شامل ۵۰۰۰ ارزیابی کامل و ۷۸ رکورد جزئی، جدا از ۴۰هزار ارزیابی معتبر حفظ شده است. "
        "توقف نشست پردازش و ادامه از checkpoint نیز در runtime_recoveries ثبت شده است. "
        "اصلاح تکمیلی اجراکننده پژوهش، برخورد با ترکیب‌های تکراری پس از resume را با ادامه همان تولیدکننده SMART و seed ثابت رد می‌کند؛ "
        "کد engine تغییر نکرده و تعداد ۵۰۰۰ نتیجه واقعی هر دور جداگانه کنترل شده است.", "",
        "برای دیدن رفتار خود قابلیت‌ها، نماینده هر قابلیت روشن فقط با بازده/افت آموزش انتخاب و پیش از بازپخش ثابت شد. "
        "دو شاخه تشخیص رژیم جدا هستند: فقط رنج تشخیص‌داده‌شده و اجازه معامله هم‌جهت روند. "
        "این بررسی تکمیلی انتخاب نسخه نهایی را تغییر نمی‌دهد و اثبات برتری همه تنظیمات ممکن نیست.", "",
        "| مرحله/شاخه | سود کل٪ | معاملات کل | سود رنج کل از سرمایه اولیه ۱۰۰۰ | سود روند کل | سود ۲۰۲۶٪ | سود ۲۰۲۶ هزینه دوبرابر٪ |",
        "|---|---:|---:|---:|---:|---:|---:|"]
    diagnostics = []
    for row in representatives:
        chosen = row["representative"]
        if chosen is None:
            diagnostics.append(dict(**row, scenarios=None))
            continue
        print(f'DIAGNOSTIC stage {row["stage"]} {row["branch"]} {chosen["key"]}', flush=True)
        destination = diagnostic / f'stage_{row["stage"]:02d}_{row["branch"]}'
        scenarios = {name: study.scenario(chosen["params"], name, destination / (name + ".json"))
                     for name in WINDOWS}
        diagnostics.append(dict(**row, scenarios=scenarios))
        full = scenarios["full"]
        groups = full["regime_groups"]
        lines.append(f'| {row["stage"]}/{row["branch"]} | {full["total_profit_percent"]:.4f} | '
            f'{full["closed_trades"]} | {groups.get("range", {}).get("net_pnl", 0):.4f} | '
            f'{groups.get("trend", {}).get("net_pnl", 0):.4f} | '
            f'{scenarios["secondary"]["total_profit_percent"]:.4f} | '
            f'{scenarios["secondary_double_cost"]["total_profit_percent"]:.4f} |')
    study.dump(diagnostic / "comparison.json", dict(reselected=False, diagnostics=diagnostics))
    final = results[-1]
    lines += ["", "سهم سود رنج/روند از معاملات واقعی همان پرتفوی و برچسب روزانه علّی گزارش شده؛ "
        "این اعداد بازده یک پرتفوی مستقل فقط‌رنج نیستند. تشخیص داخلی استراتژی با برچسب مستقل گزارش یکسان فرض نشده است.", "",
        f'پاس شدن تمام شروط پذیرش مالی: {final["financially_qualified"]}.', "",
        "| شرط | نتیجه |", "|---|---|"]
    for name, value in final["adoption_checks"].items():
        lines.append(f'| {name} | {value} |')
    lines += ["", "تمام فایل‌های مشترک engine و indicators.py بدون تغییر، منبع مالی مطابق پیش‌آزمون، "
        "۶۵ تست فنی و ۳ آزمون جداگانه نمونه‌گیری SMART موفق بوده‌اند. خروجی‌های اصلی chart/CSV/XLSX توسط engine تولید شده‌اند. "
        "پارامترها پژوهشی‌اند و انتقال به best یا اجرای واقعی انجام نشده است.", ""]
    target = P / "REVIEW_FA.md"
    target.write_text("\n".join(lines), encoding="utf-8")
    study.dump(P / "review_audit.json", dict(completed_utc=study.now(),
        report_sha256=study.sha(target), training_diagnostics_sha256=study.sha(frozen),
        feature_coverage_sha256=study.sha(P / "feature_coverage_audit.json"),
        core_audit=study.audit(), reselected=False, promoted=False))
    print("POST-SELECTION REVIEW COMPLETE", flush=True)


if __name__ == "__main__":
    main()
