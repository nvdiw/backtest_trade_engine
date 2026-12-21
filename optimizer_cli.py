"""Optimizer command-line options, separate from execution."""
import argparse
import os
from runtime_settings import add_runtime_arguments
from optimizer_help import DESCRIPTION, EXAMPLES, organize_help
from optimizer_defaults import (
    DEFAULT_DEVELOPMENT_START,
    DEFAULT_AUTO_VALIDATION_START,
    DEFAULT_AUTO_DISCOVERY_START,
    DEFAULT_DEVELOPMENT_END,
    DEFAULT_RESEARCH_END,
    DEFAULT_HOLDOUT_START,
    DEFAULT_ROLLING_DEVELOPMENT_MONTHS,
    DEFAULT_ROLLING_OOS_MONTHS,
    DEFAULT_ROLLING_EMBARGO_MONTHS,
    DEFAULT_ROLLING_HOLDOUT_MONTHS,
    DEFAULT_ROLLING_STRESS_MONTHS,
    DEFAULT_ROLLING_VALIDATION_MONTHS,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_AUTO_TESTS,
    DEFAULT_AUTO_HALVING_RUNGS,
    DEFAULT_STAGNATION_STOP_CYCLES,
    AUTO_STAGE_ORDER,
    AUTO_STAGE_WEIGHTS,
    DEFAULT_EXECUTION_SCENARIOS
)


class _OptimizerHelpFormatter(
    argparse.ArgumentDefaultsHelpFormatter,
    argparse.RawDescriptionHelpFormatter,
):
    """Keep command examples readable while still showing option defaults."""

    def _get_help_string(self, action):
        help_text = action.help
        if (
            "%(default)" not in help_text
            and "(default:" not in help_text
            and action.dest not in ('output_dir', 'base_params', 'workers')
            and action.default not in (None, False, argparse.SUPPRESS)
        ):
            help_text += " (default: %(default)s)"
        return help_text

def build_parser():
    parser = argparse.ArgumentParser(
        prog="optimize.py",
        formatter_class=_OptimizerHelpFormatter,
        usage="%(prog)s [COMMAND] [OPTIONS]",
        description=DESCRIPTION,
        epilog=EXAMPLES,
    )

    search = parser.add_argument_group("search mode and parameter scope")
    search.add_argument(
        "--strategy", default="ma", metavar="NAME|MODULE:FUNCTION",
        help=(
            "strategy callable (ma, pulse, example, or module:function; the callable "
            "must accept tune/start/end and return result metrics)"
        ),
    )
    search.add_argument(
        "--param-grid", metavar="JSON|MODULE:ATTRIBUTE",
        help=(
            "override registered JSON source; --profile selects a collection member "
            "or labels a single grid; values must satisfy strategy domains"
        ),
    )
    search.add_argument(
        "--auto", action="store_true",
        help="run the resumable Auto campaign (overrides --mode); positional strategy enables Auto only without explicit --mode",
    )
    search.add_argument(
        "--mode", choices=("smart", "grid", "walk-forward"), default="smart",
        help="smart/grid search, or walk-forward: Smart and finalist replays on trailing months, then one locked reporting month; positional strategy + --mode does not enable Auto",
    )
    search.add_argument(
        '--robust-monthly', action='store_true',
        help='rank Smart/Grid or Walk-forward by monthly consistency, rolling 3-month returns and drawdown (12+ full months)',
    )
    search.add_argument(
        "--tests", type=int, default=5000, metavar="N",
        help="candidate budget in smart mode; ignored by grid and auto",
    )
    search.add_argument(
        "--profile", default=None, metavar="NAME",
        help="search scope, e.g. focused or full; Pulse Auto defaults to quality; use --list-profiles",
    )
    search.add_argument(
        "--base-source", "--params-source", choices=("config", "best", "file"), default="config",
        help="fixed/base values come from the selected strategy config or --base-params JSON",
    )
    search.add_argument(
        "--base-params", "--params-file", default=os.path.join("outputs", "optimize", "best_params.json"),
        metavar="PATH", help="saved parameter JSON; --params-file selects file source automatically; default path follows strategy",
    )

    execution = parser.add_argument_group("execution and reproducibility")
    execution.add_argument('--neighbor-tests', type=int, default=0, metavar='N',
        help='explicit one-axis neighbor audit per finalist on validation (0 disables; suggested 24)')
    execution.add_argument('--neighbor-top', type=int, default=3, metavar='N',
        help='finalists retained for the explicit neighbor audit')
    execution.add_argument(
        "-w", "--workers", type=int, default=min(8, os.cpu_count() or 1), metavar="N",
        help="parallel worker processes; when omitted, --performance sets the count",
    )
    execution.add_argument(
        "--batch-size", type=int, default=0, metavar="N",
        help="candidates evaluated before adapting/checkpointing; 0 selects automatically",
    )
    execution.add_argument(
        "--chunksize", type=int, default=0, metavar="N",
        help="tasks sent to each worker at once; 0 selects automatically",
    )
    execution.add_argument(
        "--elite-size", type=int, default=20, metavar="N",
        help="top candidates that guide smart search",
    )
    execution.add_argument(
        "--seed", type=int, default=42, metavar="N",
        help="random seed for reproducible smart/auto candidate generation",
    )
    execution.add_argument(
        "--data-file", metavar="PATH",
        help=(
            "market OHLCV CSV override for this run; otherwise use the strategy's DATA_FILE"
        ),
    )
    execution.add_argument(
        "--data-audit", choices=("strict", "warn", "off"), default="strict",
        help="pre-run market-data gate; gaps/zero volume remain warnings in strict mode",
    )
    execution.add_argument(
        "--refresh-auto-report", action="store_true",
        help=(
            "re-evaluate saved Auto finalists for monthly analytics and rebuild "
            "the colored report/snapshot"
        ),
    )

    ranges = parser.add_argument_group("standard search ranges and robustness")
    ranges.add_argument(
        "--date-policy", choices=("auto", "fixed"), default="auto",
        help=(
            "auto derives and freezes recent ranges from the latest candle; "
            "fixed uses the explicit date options below; smart/grid always use --start/--end"
        ),
    )
    ranges.add_argument(
        "--rolling-development-months", type=int,
        default=DEFAULT_ROLLING_DEVELOPMENT_MONTHS, metavar="N",
        help="Final history ending at latest candle, shared by all strategies (default: 36 calendar months)",
    )
    ranges.add_argument(
        "--rolling-oos-months", type=int, default=DEFAULT_ROLLING_OOS_MONTHS,
        metavar="N", help="reporting-only OOS reservation before the embargo",
    )
    ranges.add_argument(
        "--rolling-embargo-months", type=int,
        default=DEFAULT_ROLLING_EMBARGO_MONTHS, metavar="N",
        help="unused calendar months between research OOS and sealed holdout",
    )
    ranges.add_argument(
        "--rolling-holdout-months", type=int,
        default=DEFAULT_ROLLING_HOLDOUT_MONTHS, metavar="N",
        help="latest calendar months reserved as the sealed holdout",
    )
    ranges.add_argument(
        "--rolling-stress-months", type=int,
        default=DEFAULT_ROLLING_STRESS_MONTHS, metavar="N",
        help="small historical stability slice immediately before the recent window",
    )
    ranges.add_argument(
        "--rolling-validation-months", type=int,
        default=DEFAULT_ROLLING_VALIDATION_MONTHS, metavar="N",
        help="Validation months at the start of Final history, before Discovery (default: 6)",
    )
    ranges.add_argument(
        "--rolling-walk-forward-months", type=int, default=6, metavar="N",
        help="recent Auto fold history ending at latest candle (default: 6 calendar months)",
    )
    ranges.add_argument(
        "--start", default=DEFAULT_DEVELOPMENT_START, metavar="DATE|INDEX",
        help="inclusive smart/grid search start; used directly without --date-policy fixed",
    )
    ranges.add_argument('--monthly-evaluation', action='store_true',
                        help='evaluate Smart/Auto one calendar month at a time; --start/--end are reporting months, outcomes never feed selection')
    ranges.add_argument('--monthly-train-months', type=int, default=12,
                        help='fixed trailing search window before inner validation')
    ranges.add_argument('--pressure-continuous', action='store_true',
                        help='Pressure Walk-forward with a shared first month, expanding and trailing '
                             'training windows, four selectors and continuous accounts through --end')
    ranges.add_argument('--monthly-validation-months', type=int, default=3,
                        help='fixed inner-validation months before each reporting-only month')
    ranges.add_argument('--monthly-auto-cycles', type=int, default=1,
                        help='finite Auto cycles inside each monthly selection (no feedback from reporting months)')
    ranges.add_argument(
        "--end", default=DEFAULT_DEVELOPMENT_END, metavar="DATE|INDEX",
        help="exclusive smart/grid search end; no Auto date ranges are applied",
    )
    ranges.add_argument(
        "--validation-start", metavar="DATE|INDEX",
        help="inclusive inner-validation start; requires --validation-end",
    )
    ranges.add_argument(
        "--validation-end", metavar="DATE|INDEX",
        help="exclusive inner-validation end; requires --validation-start",
    )
    ranges.add_argument(
        "--validation-top", type=int, default=20, metavar="N",
        help="training finalists re-tested on inner validation (used for selection)",
    )
    ranges.add_argument(
        "--overfit-penalty", type=float, default=0.25, metavar="FLOAT",
        help="penalty when training score exceeds validation score",
    )
    ranges.add_argument(
        "--min-trades", type=int, default=0, metavar="N",
        help="disqualify candidates with fewer closed trades (0 disables)",
    )
    ranges.add_argument(
        "--max-drawdown", type=float, metavar="PERCENT",
        help="disqualify candidates above this absolute drawdown percentage",
    )
    from evaluation_termination import DEFAULT_MAX_DRAWDOWN_TERMINATION_LIMIT
    ranges.add_argument('--max-drawdown-termination-limit', nargs='?', type=float,
        const=DEFAULT_MAX_DRAWDOWN_TERMINATION_LIMIT, default=None, metavar='PERCENT',
        help='opt-in hard rejection and early stop on authoritative MaxDD (bare flag: 45%%; default off)')

    output = parser.add_argument_group("output, checkpoints, and planning")
    output.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR, metavar="PATH",
                        help="directory for reports; CLI default: outputs/<strategy>/optimize (research/holdout for those modes)")
    output.add_argument("--resume", nargs="?", const=True, default=False, metavar="FOLDER",
                        help="resume with saved settings; optionally give a campaign path or unique folder name")
    output.add_argument("--log-every", type=int, default=10, metavar="N",
                        help="show latest test and progress every N completed tests and at stage end; 1 shows every test, 0 disables test/progress lines")
    output.add_argument('--profile-optimize', nargs='?', const='optimizer_performance.json',
                        default=None, metavar='JSON',
                        help='opt-in aggregated parent runtime/stage metrics; separate diagnostic JSON')
    output.add_argument('--debug-optimize', action='store_true',
                        help='opt-in parent CPU profile and aggregated runtime diagnostics (adds profiling overhead)')
    output.add_argument('--verbose-optimize', action='store_true',
                        help='bounded representative candidate details in addition to normal progress')
    output.add_argument('--runtime-events', metavar='JSONL', default=None,
                        help='optional parent-only progress/best event log; never used for search')
    output.add_argument("--top-n", type=int, default=20, metavar="N",
                        help="ranked candidates saved to top_results.json")
    output.add_argument(
        "--excel-top", type=int, default=5000,
        metavar="N", help="top candidates included in the search workbook (0 disables Excel reports)",
    )
    output.add_argument('--analytics-summary', action='store_true',
                        help='use the compact Smart/Grid analytics workbook and retain all source evaluations')
    output.add_argument('--compact-reports', action='store_true',
                        help='skip duplicate Smart/Grid CSV and legacy workbook exports, keeping raw checkpoints and final analytics')
    output.add_argument('--list-params', action='store_true',
                        help='show every parameter and search value in the selected profile without running backtests')
    output.add_argument("--list-profiles", action="store_true",
                        help="show profile parameter counts/grid sizes and exit")
    output.add_argument("--dry-run", action="store_true",
                        help="print the resolved plan without running backtests")

    research = parser.add_argument_group(
        "nested walk-forward research (reporting-only OOS validation)"
    )
    research.add_argument(
        "--research", action="store_true",
        help="run nested chronological walk-forward instead of a normal/auto search",
    )
    research.add_argument(
        "--wf-start", default=DEFAULT_DEVELOPMENT_START, metavar="DATE|INDEX",
        help="earliest nested walk-forward training candle",
    )
    research.add_argument(
        "--wf-end", default=DEFAULT_RESEARCH_END, metavar="DATE|INDEX|latest",
        help=(
            "exclusive development end, not the dataset end; later candles "
            "through --holdout-end stay sealed"
        ),
    )
    research.add_argument("--wf-train-months", type=float, default=24.0, metavar="N")
    research.add_argument("--wf-validation-months", type=float, default=3.0, metavar="N")
    research.add_argument("--wf-test-months", type=float, default=2.0, metavar="N")
    research.add_argument("--wf-step-months", type=float, default=2.0, metavar="N")
    research.add_argument(
        "--wf-rolling", action="store_true",
        help="use a fixed rolling train window instead of anchored expanding history",
    )
    research.add_argument(
        "--wf-purge-candles", type=int, default=0, metavar="N",
        help="unused candles between train/validation/test boundaries",
    )
    research.add_argument(
        "--research-tests", type=int, default=500, metavar="N",
        help="fixed candidate pool evaluated independently inside every fold",
    )
    research.add_argument(
        "--research-seeds", metavar="JSON",
        help=(
            "optional Auto snapshot/top-results JSON; compatible winners are "
            "inserted before deterministic Halton candidates"
        ),
    )
    research.add_argument(
        "--allow-research-seed-overlap", action="store_true",
        help=(
            "allow unverifiable/overlapping seed history for diagnostics; the "
            "research_seed_provenance gate remains false"
        ),
    )
    research.add_argument(
        "--research-validation-top", type=int, default=50, metavar="N",
        help="training finalists evaluated on each inner validation window",
    )
    research.add_argument(
        "--research-pbo-candidates", type=int, default=20, metavar="N",
        help="fixed candidates retained across validation blocks for CSCV/PBO",
    )
    research.add_argument("--bootstrap-samples", type=int, default=1000, metavar="N")
    research.add_argument("--bootstrap-confidence", type=float, default=0.95, metavar="RATIO")
    research.add_argument("--min-oos-folds", type=int, default=4, metavar="N")
    research.add_argument(
        "--min-fold-trades", type=int, default=5, metavar="N",
        help="minimum closed trades required in every train/validation/OOS evaluation",
    )
    research.add_argument(
        "--min-total-oos-trades", type=int, default=30, metavar="N",
        help="minimum closed trades across the stitched reporting-only OOS folds",
    )
    research.add_argument(
        "--max-oos-liquidations", type=int, default=0, metavar="N",
        help="maximum liquidations allowed across all reporting-only OOS folds",
    )
    research.add_argument(
        "--research-max-drawdown", type=float, default=40.0, metavar="PERCENT",
        help="per-window drawdown gate used during nested selection",
    )
    research.add_argument(
        "--max-oos-drawdown", type=float, default=40.0, metavar="PERCENT",
        help="maximum drawdown allowed on the stitched OOS return series",
    )
    research.add_argument("--min-positive-fold-ratio", type=float, default=0.60, metavar="RATIO")
    research.add_argument("--min-dsr-probability", type=float, default=0.95, metavar="RATIO")
    research.add_argument("--max-pbo", type=float, default=0.20, metavar="RATIO")
    research.add_argument(
        "--min-parameter-consensus", type=float, default=0.50, metavar="RATIO",
        help="minimum mean modal frequency across mutable parameters and fold winners",
    )
    research.add_argument(
        "--max-parameter-spread", type=float, default=0.35, metavar="RATIO",
        help="maximum mean normalized grid spread across mutable parameters",
    )
    research.add_argument(
        "--require-positive-ci", action="store_true",
        help="require the bootstrap lower bound of periodic OOS return to exceed zero",
    )
    research.add_argument(
        "--allow-nonpositive-ci", dest="require_positive_ci", action="store_false",
        help="diagnostic override: do not reject a result whose bootstrap lower bound is non-positive",
    )
    research.set_defaults(require_positive_ci=True)
    research.add_argument(
        "--sealed-holdout", action="store_true",
        help="evaluate frozen parameters once on the sealed range and record its consumption",
    )
    research.add_argument("--holdout-params", metavar="PATH")
    research.add_argument(
        "--holdout-start", default=DEFAULT_HOLDOUT_START, metavar="DATE|INDEX",
        help="inclusive sealed range start; by default this is also --wf-end",
    )
    research.add_argument(
        "--holdout-end", default="latest", metavar="DATE|INDEX|latest",
        help="exclusive sealed range end; latest means one interval after the final candle",
    )
    research.add_argument(
        "--holdout-min-trades", type=int, default=20, metavar="N",
        help="minimum closed trades required in every sealed cost scenario",
    )
    research.add_argument(
        "--holdout-max-drawdown", type=float, default=30.0, metavar="PERCENT",
        help="maximum absolute drawdown allowed in every sealed cost scenario",
    )
    research.add_argument(
        "--cost-scenarios", metavar="JSON",
        help="scenario-name to strategy-tune overrides; MA gets base/adverse/severe defaults",
    )
    research.add_argument(
        "--allow-holdout-repeat", action="store_true",
        help="allow a repeat but mark it contaminated and never call it unseen",
    )

    auto = parser.add_argument_group("auto campaign (used only with --auto)")
    auto.add_argument(
        "--auto-tests", type=int, default=DEFAULT_AUTO_TESTS,
        metavar="N",
        help="Discovery base budget; automatic 12/18/36-month cycles use 100/60/40 percent (default 5000/3000/2000); fixed dates use this budget every cycle",
    )
    auto.add_argument(
        "--auto-validation-top", type=int, default=500,
        metavar="N",
        help="Discovery finalists sent to development validation (not independent OOS)",
    )
    auto.add_argument(
        "--auto-stress-top", type=int, default=250,
        metavar="N",
        help="validation finalists sent to the older stress range",
    )
    auto.add_argument(
        "--auto-final-top", type=int, default=100,
        metavar="N",
        help="stress finalists tested on the complete development range",
    )
    auto.add_argument(
        "--auto-hall-size", type=int, default=100,
        metavar="N",
        help="maximum robust winners retained across all auto cycles",
    )
    auto.add_argument(
        "--auto-cycles", "--cycles", type=int, default=0,
        metavar="N",
        help="TOTAL completed Auto cycles, including prior cycles on resume; 0 continues until stopped or the space is exhausted",
    )
    auto.add_argument('--stagnation-stop-cycles', type=int, default=DEFAULT_STAGNATION_STOP_CYCLES, metavar='N',
                      help='optional stop after N stagnant cycles; default 0 keeps searching with periodic recovery')
    auto.add_argument('--stagnation-min-improvement', type=float, default=.1, metavar='PP',
                      help='minimum Final return gain in percentage points to reset stagnation (default: 0.1)')
    auto.add_argument(
        "--auto-discovery-start", default=DEFAULT_AUTO_DISCOVERY_START,
        metavar="DATE|INDEX",
        help="start of the recent discovery range",
    )
    auto.add_argument(
        "--auto-validation-start", default=DEFAULT_AUTO_VALIDATION_START,
        metavar="DATE|INDEX",
        help="start of validation; it ends at auto-discovery-start",
    )
    auto.add_argument(
        "--auto-stress-start", default=DEFAULT_DEVELOPMENT_START,
        metavar="DATE|INDEX",
        help="inclusive start of the older stability-only stress slice",
    )
    auto.add_argument(
        "--auto-stress-end", default=None, metavar="DATE|INDEX",
        help=(
            "exclusive end of the older stability slice; in fixed mode defaults "
            "to --auto-validation-start"
        ),
    )
    auto.add_argument(
        "--auto-end", default=DEFAULT_DEVELOPMENT_END,
        metavar="DATE|INDEX|latest",
        help=(
            "exclusive candidate-search end; auto policy sets this immediately "
            "after the latest candle"
        ),
    )
    auto.add_argument(
        "--auto-importance-target",
        choices=("objective_score", "total_profit", "total_profit_percent"),
        default="objective_score",
        help="metric used to learn which parameters deserve more mutations",
    )
    auto.add_argument(
        "--auto-advanced-min-candidates", type=int, default=64, metavar="N",
        help="minimum cycle size that activates halving/surrogate/walk-forward",
    )
    auto.add_argument(
        "--auto-halving-rungs", type=int, default=DEFAULT_AUTO_HALVING_RUNGS, metavar="N",
        help="optional cheap screening before full Discovery; default 0 evaluates the full candidate budget",
    )
    auto.add_argument(
        "--auto-discovery-first-months", type=int, default=12, metavar="N",
        help="first Auto date-policy rung uses the latest N calendar months (0 restores fractional rungs)",
    )
    auto.add_argument(
        "--auto-halving-keep", type=float, default=0.25, metavar="RATIO",
        help="fraction promoted after each cheap Discovery rung",
    )
    auto.add_argument(
        "--auto-surrogate-min-samples", type=int, default=64, metavar="N",
        help="historical full-Discovery samples required before Extra Trees is used",
    )
    auto.add_argument(
        "--auto-surrogate-pool", type=int, default=8, metavar="MULTIPLIER",
        help="unevaluated quality/uncertainty/diversity pool relative to --auto-tests",
    )
    auto.add_argument(
        "--auto-surrogate-trees", type=int, default=64, metavar="N",
        help="trees learning normalized ranks and robust funnel outcomes",
    )
    auto.add_argument(
        "--auto-surrogate-max-samples", type=int, default=10_000, metavar="N",
        help="representative historical samples retained for tree training",
    )
    search.add_argument('--auto-direction-focus', action='store_true',
        help=argparse.SUPPRESS)
    search.add_argument('--seed-campaign', metavar='FOLDER',
                        help='seed a NEW Auto campaign with prior finalists and representative history; incompatible scores are reevaluated')
    search.add_argument('--trade-side', choices=('both', 'long', 'short'),
                        help='lock enabled trading directions in a new campaign')
    search.add_argument('--optimize-side', choices=('long', 'short'),
                        help='only mutate this side; preserve other settings and trading switches')
    auto.add_argument('--auto-block-search', action='store_true',
                      help='adaptively rotate parameter groups; reserve 40%% of proposals for global search')
    auto.add_argument(
        '--auto-learning-target', choices=('rank', 'profit-evidence'), default='rank',
        help='profit-evidence learns net return, monthly downside and failed candidates; persists across resume',
    )
    auto.add_argument('--auto-min-trades-per-day', type=float, default=0.0,
                      help='minimum average closed trades per day in every Auto stage; 0 disables')
    auto.add_argument('--auto-trade-count-policy', choices=('fixed', 'duration'), default='fixed',
                      help='duration scales the trade gate to each stage relative to Discovery')
    auto.add_argument(
        "--auto-walk-forward-folds", type=int, default=3, metavar="N",
        help="disjoint Validation time folds; Auto selection evidence, not independent OOS (0 disables; minimum enabled value is 2)",
    )
    auto.add_argument(
        "--auto-walk-forward-top", type=int, default=150, metavar="N",
        help="Stress finalists evaluated on every walk-forward fold",
    )
    auto.add_argument(
        "--auto-walk-forward-stability-penalty", type=float, default=0.15,
        metavar="FLOAT",
        help="penalty multiplier applied to score variation across folds",
    )
    auto.add_argument(
        "--staged", action="store_true",
        help="fixed-length strategy-defined phases; for adaptive groups use --auto-block-search",
    )
    auto.add_argument(
        "--stage-cycles", type=int, default=10, metavar="N",
        help="completed auto cycles allocated to each staged parameter phase",
    )
    auto.add_argument(
        "--snapshot-cycles", type=int, default=50, metavar="N",
        help="completed auto cycles between ranked Top-N snapshots (default: 50)",
    )
    auto.add_argument(
        "--snapshot-top", type=int, default=100, metavar="N",
        help="ranked candidates and standalone parameter JSON files per snapshot",
    )
    from dataclasses import asdict
    from optimizer_temporal import TemporalPolicy
    auto.add_argument('--sample-min-trades-per-month', type=float, default=None,
                      help='new temporal campaign activity rate; overrides strategy metadata then generic 30/year')
    auto.add_argument('--sample-directional-trades-per-month', type=float, default=None,
                      help='required rate per enabled side; overrides strategy metadata then generic 15/year')
    auto.add_argument('--auto-temporal-learning', choices=('off', 'bounded', 'completed'), default='off',
                      help='experimental bounded temporal feedback; default off; frozen on resume')
    auto.add_argument('--auto-rung-sample-uncertainty', action='store_true',
                      help='experimental reserve for sparse safe rung observations; frozen on resume')
    auto.add_argument('--temporal-sample-policy', choices=('duration', 'fixed'), default='duration',
                      help='new temporal protocol sample semantics; existing checkpoints keep their saved policy')
    for name, default in asdict(TemporalPolicy()).items():
        if name in ('version', 'sample_mode', 'minimum_per_month', 'directional_per_month', 'sample_source'):
            continue
        auto.add_argument('--temporal-audit-' + name.replace('_', '-'),
                          type=type(default), default=default,
                          help=f'periodic post-Final temporal policy: {name} (default: {default})')
    auto.add_argument(
        "--random-audit-tests", type=int, default=500, metavar="N",
        help="STAGED snapshots only: random-window backtest budget; standalone evaluation: optimize.py audit --help",
    )
    auto.add_argument(
        "--random-audit-top", type=int, default=10, metavar="N",
        help="staged finalists compared on identical random windows",
    )
    auto.add_argument(
        "--random-audit-earliest", default=DEFAULT_DEVELOPMENT_START, metavar="DATE|INDEX",
        help="earliest allowed random-window candle",
    )
    auto.add_argument(
        "--random-audit-recent-start", default=DEFAULT_AUTO_DISCOVERY_START, metavar="DATE|INDEX",
        help="start boundary used for the recent-window quota",
    )
    auto.add_argument(
        "--random-audit-recent-ratio", type=float, default=0.70, metavar="RATIO",
        help="fraction of random windows starting on recent data",
    )
    auto.add_argument(
        "--random-audit-min-months", type=int, default=6, metavar="N",
        help="minimum random audit window duration",
    )
    auto.add_argument(
        "--random-audit-max-months", type=int, default=12, metavar="N",
        help="maximum random audit window duration",
    )
    parser.add_argument('--directional', action='store_true',
                        help='MA: optimize long/short separately; use side phases with --staged')
    parser.add_argument('--autopilot', action='store_true',
                        help='MA: start staged directional Auto with automatic snapshot and audit workbooks')
    add_runtime_arguments(parser, data_file=False)
    organize_help(parser)
    return parser
