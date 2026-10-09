"""Continue knowledge in a new experiment under current code and search space."""
import argparse
import json
from pathlib import Path

from campaign_transfer import read_json, standard_search_source


def _winner_search_space(args, adapter, base, explicit_grid):
    """Snapshot the current profile with the exact winner available as a seed."""
    from optimize import _profiles_from_args
    profiles = _profiles_from_args(args)
    if args.profile not in profiles:
        raise ValueError(f'Unknown evolution profile {args.profile!r}; available: {", ".join(profiles)}')
    grid = profiles[args.profile]
    grid, base = adapter.materialize_search_space(grid, base)
    if args.trade_side or args.optimize_side:
        from optimizer_blocks import scope_search
        grid, base = scope_search(grid, base, adapter, args.trade_side, args.optimize_side)
    defaults = adapter.candidate_defaults(grid, base)
    changed = {}
    switches = {'enable_long', 'enable_short', 'long_enabled', 'short_enabled'}
    for key, values in grid.items():
        value = defaults[key]
        if explicit_grid:
            if value not in values:
                raise ValueError(f'Explicit --param-grid excludes winner value {key}={value!r}; include it to evolve exactly')
            continue
        # Keep frozen dimensions and trading switches at the winner; append
        # missing values on mutable axes instead of rounding the winner away.
        options = [value] if len(values) == 1 or key in switches else list(values)
        if value not in options:
            options.append(value)
        if options != values:
            changed[key] = dict(before=values, after=options)
        grid[key] = options
    grid = adapter.validate_profile(grid, profile_name='evolution winner space')
    return grid, base, changed


def evolution_command(arguments, optimizer_parser):
    parser = argparse.ArgumentParser(prog='python optimize.py evolve',
        description='Reuse previous configurations under current code and a fresh search space.\n'
                    'The source stays unchanged; transferred proposals are retested in a NEW Auto campaign.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''Examples:
  python optimize.py evolve outputs/pulse/focused --output-dir outputs/pulse/full_v2 --profile full --cycles 12
  python optimize.py evolve outputs/ma/run1 --output-dir outputs/ma/short_v2 --trade-side both --optimize-side short --cycles 12
  python optimize.py evolve outputs/trend_pullback/smart_2026 --strategy trend_pullback --auto --output-dir outputs/trend_pullback/auto_2026 --cycles 12
  python optimize.py resume outputs/pulse/full_v2 --cycles 24

Additional Auto options are accepted, e.g. --cycles N, -w N, --trade-side short,
--optimize-side short, --auto-tests N and --dry-run (see optimize.py --help).
Adaptive parameter groups are enabled automatically. Auto sources retain their dates/data.
Smart/grid sources use best_params.json as the baseline and an exact retest proposal;
Auto uses its own rolling dates through latest data (override with --auto-end).
Cycles count locally in the NEW campaign. --dry-run prepares files but runs no backtests;
--prepare-only just writes the reusable command/seed. Source: Auto, Smart or Grid output.
''')
    parser.add_argument('source', type=Path, help='Auto campaign or Smart/Grid folder with campaign_config.json and best_params.json')
    parser.add_argument('--output-dir', required=True, type=Path, help='new/empty folder outside the source campaign')
    parser.add_argument('--profile', default='full', help='search space from current code (default: full); focused -> full unlocks more parameters')
    parser.add_argument('--prepare-only', action='store_true', help='write evolution_arguments.json and seed files without starting tests')
    options, overrides = parser.parse_known_args(arguments)
    source, target = options.source.resolve(), options.output_dir.resolve()
    if target == source or source in target.parents:
        raise ValueError('Evolution needs a separate output folder outside the source campaign')
    if target.exists() and any(target.iterdir()):
        raise ValueError('Evolution output must be new or empty; use resume for an existing evolution')
    state = read_json(source / 'auto_state.json')
    standard = not bool(state)
    saved_cli = read_json(source / 'campaign_config.json', {})
    if standard:
        config, winner_path = standard_search_source(source)
    else:
        config = state['config']
    from optimize import _adapter_from_spec, _restore_auto_resume_args
    adapter = _adapter_from_spec(config.get('resolved_strategy') or config['strategy'])
    hall = read_json(source / 'hall_of_fame.json', [])
    incumbent = hall[0] if hall else {}
    original = ({**config.get('frozen_base_tune', {}), **adapter.load_tune(winner_path)} if standard else
                {**config.get('base_tune', {}),
                 **(incumbent.get('effective_params') or incumbent.get('params', {}))})
    known = adapter.default_values()
    removed = sorted(set(original) - set(known)) if known else []
    base = {key: value for key, value in original.items() if key not in removed}
    adapter.default_values(base)  # Fail before writing if the new config is incompatible.
    if standard and not adapter.validate_candidate(base):
        raise ValueError('Smart/grid winner is incompatible with the current strategy')
    args = optimizer_parser.parse_args([])
    args.strategy = adapter.identifier
    if standard:
        for key, value in getattr(adapter.module, 'OPTIMIZER_DEFAULTS', {}).items():
            setattr(args, key, value)
        # Standalone searches do not define an Auto protocol or Auto budgets.
        for key in ('data_file', 'timeframe', 'seed', 'workers', 'performance', 'data_audit',
                    'indicator_warmup', 'max_drawdown_termination_limit'):
            if key in saved_cli:
                setattr(args, key, saved_cli[key])
    else:
        for key, value in saved_cli.items():
            if hasattr(args, key):
                setattr(args, key, value)
        _restore_auto_resume_args(args, state)
    args.strategy = adapter.identifier
    args.data_file, args.timeframe = config.get('data_file'), config.get('timeframe')
    args.profile, args.param_grid = options.profile, None
    args.output_dir = str(target)
    args.base_source, args.base_params = 'file', str(target / 'evolution_base.json')
    args.seed_campaign = str(source)
    args.auto, args.auto_block_search = True, True
    args.auto_direction_focus = False
    args.auto_cycles = 0
    args.date_policy = 'auto' if standard else 'fixed'
    for key in ('resume', 'staged', 'directional', 'autopilot', 'research', 'sealed_holdout',
                'dry_run', 'refresh_auto_report', 'list_params', 'list_profiles'):
        setattr(args, key, False)
    command = []
    for action in optimizer_parser._actions:
        if not action.option_strings or action.dest in ('help', 'resume'):
            continue
        value = getattr(args, action.dest, None)
        if value is None:
            continue
        if isinstance(action, argparse._StoreTrueAction):
            if value:
                command.append(action.option_strings[0])
        elif isinstance(action, argparse._StoreFalseAction):
            if not value:
                command.append(action.option_strings[0])
        elif isinstance(action, argparse._StoreAction):
            command.extend([action.option_strings[0], str(value)])
    command.extend(overrides)
    parsed = optimizer_parser.parse_args(command)
    if parsed.resume or parsed.staged or parsed.autopilot or parsed.research or parsed.sealed_holdout:
        raise ValueError('evolve creates a new Auto experiment; resume/staged/research/holdout are separate commands')
    if _adapter_from_spec(parsed.strategy).identifier != adapter.identifier:
        raise ValueError('Evolution strategy must match the source strategy')
    if (parsed.base_source != 'file' or Path(parsed.base_params).resolve() != target / 'evolution_base.json'
            or Path(parsed.seed_campaign).resolve() != source):
        raise ValueError('evolve owns its winner baseline and source; do not override --base-source/--base-params/--seed-campaign')
    grid, adjustments = None, {}
    if standard:
        grid, base, adjustments = _winner_search_space(parsed, adapter, base, bool(parsed.param_grid))
        command.extend(['--param-grid', str(target / 'evolution_grid.json')])
    target.mkdir(parents=True, exist_ok=True)
    for name, value in {
        'evolution_base.json': base,
        'evolution_arguments.json': command,
        'evolution.json': dict(source=str(source), source_cycles=(state or {}).get('cycles_completed', 0),
                               source_kind=config.get('mode') if standard else 'auto',
                               source_start=config.get('start') if standard else None,
                               source_end=config.get('end') if standard else None,
                               source_parameter_file=str(winner_path) if standard else None,
                               winner_space_adjustments=adjustments, date_policy=parsed.date_policy,
                               profile=parsed.profile, removed_parameters=removed,
                               rule='Reuse configurations as proposals; remeasure changed code, data and parameter spaces'),
    }.items():
        (target / name).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
    if grid is not None:
        (target / 'evolution_grid.json').write_text(json.dumps(grid, indent=2), encoding='utf-8')
    print(f'Evolution prepared: {target}; source remains {source}')
    if options.prepare_only:
        print('Run the argument list in evolution_arguments.json, then use resume on this folder.')
        return None
    return command
