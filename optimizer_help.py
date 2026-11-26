"""Task-oriented help text; command behavior stays in the optimizer."""

DESCRIPTION = """Optimize strategy parameters, continue campaigns, or evaluate a fixed winner.

START HERE (replace OLD_FOLDER / NEW_FOLDER with your campaign paths):
  python optimize.py pulse --profile full --auto-block-search --cycles 12 --output-dir outputs/pulse/run1
  python optimize.py resume outputs/pulse/run1 --cycles 24
  python optimize.py evolve OLD_FOLDER --profile full --output-dir NEW_FOLDER --cycles 12
  python optimize.py audit outputs/pulse/run1 --tests 100 --min-months 1 --max-months 3 --dry-run

COMMANDS:
  ma | pulse | module:function   Start Auto for that strategy.
  resume FOLDER                 Continue the saved experiment and parameter space.
  evolve FOLDER                 Start new Auto from Smart/Grid's best_params.json or prior Auto proposals.
  audit FOLDER|PARAMS.json       Test ONE fixed configuration on random time windows; separate reports.
  backtest FOLDER|PARAMS.json    Replay fixed parameters and save trade/Excel/monthly reports.
  status FOLDER | report FOLDER Inspect progress or rebuild reports without new backtests.
  compare FOLDER | sensitivity FOLDER   Advanced search-method / parameter experiments.

Use 'audit --help' and 'evolve --help' for their own options and examples.
Add --dry-run to a search/audit command to preview it without backtests.
Defaults shown below are generic; Pulse supplies its own Auto defaults.
Dates: START inclusive, END exclusive. Search also accepts candle indices.
Persian guide: docs/OPTIMIZE_COMMANDS_FA.md"""

EXAMPLES = """EVERYDAY RECIPES (each command is one line):
  Continuous Auto, repeating 12/18/36-month searches (5,000/3,000/2,000):
    python optimize.py ma --output-dir outputs/ma/long_run

  Inspect available profiles / parameter values:
    python optimize.py pulse --list-profiles
    python optimize.py pulse --profile full --list-params

  Only open SHORT trades; search parameter groups automatically:
    python optimize.py pulse --profile full --trade-side short --auto-block-search --cycles 12 --output-dir outputs/pulse/short_run

  Keep BOTH trading directions; tune only SHORT settings from an old winner:
    python optimize.py evolve OLD_FOLDER --trade-side both --optimize-side short --output-dir NEW_FOLDER --cycles 12

  Reuse a specific parameter file in a new run:
    python optimize.py pulse --params-file winner.json --profile full --cycles 4 --output-dir outputs/pulse/refined

  Fixed-budget smart search (not Auto):
    python optimize.py --strategy ma --mode smart --profile focused --tests 500 --output-dir outputs/ma/smart_run

  Continue a Smart/Grid winner in a new Auto campaign:
    python optimize.py evolve outputs/trend_pullback/smart_2026 --strategy trend_pullback --auto --cycles 12 --output-dir outputs/trend_pullback/auto_2026

  Evaluate a winner across time, without training or replacing it:
    python optimize.py audit outputs/pulse/run1 --tests 100 --min-months 1 --max-months 3 --output-dir outputs/pulse/run1_audit

IMPORTANT DISTINCTIONS:
  --cycles N is the TOTAL completed Auto cycles, including already completed ones.
  New automatic Auto runs cycle through 12/18/36 months with 5,000/3,000/2,000 candidates.
  Final comparisons keep a common frozen range; prior observations are reused only with identical execution context.
  --cycles 0 runs until Ctrl+C or space exhaustion; stagnation recovery repeats automatically.
  --auto-tests sets the base budget (100/60/40 percent); fixed-date runs keep it every cycle.
  Validation adds backtests; optional halving reduces full-Discovery survivors.
  New Auto runs prefer more profitable months, smaller monthly losses and lower drawdown.
  Up to 5 finalists receive up to 50 paired neighbor/cost checks; failed costs reduce eligibility.
  --tests is the smart-search budget; for 'audit', it is the number of time windows.
  focused/full select parameter scope; smart/grid/auto select the search workflow.
  --trade-side short disables LONG trades. --optimize-side short freezes non-SHORT parameters.
  --auto-block-search rotates groups while retaining global exploration; it is enabled by evolve.
  resume preserves the saved space. Use evolve for focused -> full or changed strategy code.
  Smart/Grid -> evolve preserves the winner and retests it; Auto uses its own dates through latest data.
  Auto's internal walk-forward and audit windows are development evidence, not sealed Holdout.
  Auto defaults search through the latest data; reserve unseen dates explicitly before research.
  For explicit search dates, use --date-policy fixed. For independent validation: --research,
  then --sealed-holdout. Repeated random windows can overlap and are not independent samples.
"""


def organize_help(parser):
    """Move existing actions for display only, preserving parsing and aliases."""
    everyday = parser.add_argument_group('1. Everyday controls (start with these)')
    destinations = ('strategy', 'profile', 'auto_cycles', 'auto_tests', 'auto_block_search',
                    'trade_side', 'optimize_side', 'base_params', 'base_source', 'seed_campaign',
                    'resume', 'output_dir', 'workers', 'performance', 'dry_run', 'list_profiles', 'list_params')
    actions = {action.dest: action for action in parser._actions}
    chosen = [actions[dest] for dest in destinations]
    for group in parser._action_groups:
        group._group_actions[:] = [action for action in group._group_actions if action not in chosen]
    everyday._group_actions[:] = chosen
    original = [group for group in parser._action_groups if group is not everyday]
    auto = next(group for group in original if group.title.startswith('auto campaign'))
    research = next(group for group in original if group.title.startswith('nested walk-forward'))
    parser._action_groups[:] = [original[0], everyday,
                               *[group for group in original[1:] if group not in (auto, research)], auto, research]
