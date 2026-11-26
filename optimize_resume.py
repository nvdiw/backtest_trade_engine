"""Resolve a campaign folder before strategy, data and date initialization."""
import json
from pathlib import Path


def restore_campaign(parser, args, arguments):
    explicit = {action.dest for action in parser._actions
                if any(token.split('=', 1)[0] in action.option_strings
                       for token in arguments)}
    target = args.resume if isinstance(args.resume, str) else args.output_dir
    directory = Path(target)
    if isinstance(args.resume, str) and not directory.is_dir():
        matches = sorted({p.parent.resolve() for name in
                          ('campaign_config.json', 'auto_state.json', 'staged_state.json', 'research_manifest.json', 'monthly_protocol.json')
                          for p in Path('outputs').rglob(name)
                          if p.parent.name == target})
        if len(matches) != 1:
            raise ValueError('Campaign folder not found or ambiguous: ' + target
                             + '; provide its full path. Matches: '
                             + ', '.join(map(str, matches)))
        directory = matches[0]
    def read(name):
        path = directory / name
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    monthly = read('monthly_protocol.json')
    saved = (monthly.get('settings', {}) if monthly else None) or read('campaign_config.json') or read('research_manifest.json').get('resolved_config', {})
    if monthly and args.resume:
        args._resume_base_tune = read('monthly_base_params.json')
    state = read('auto_state.json')
    if state and not args.resume and not args.auto:
        raise ValueError('This folder contains an Auto campaign. For smart/grid, choose a new --output-dir; '
                         'use --auto or resume only when continuing that campaign.')
    if saved.get('frozen_base_tune') is not None:
        args._resume_base_tune = saved['frozen_base_tune']
    if not args.resume and not state:
        return arguments
    if not saved and not state:
        if isinstance(args.resume, str):
            raise ValueError(f'No saved campaign settings in {directory}')
        return arguments
    # Runtime controls and bounded execution limits belong to this invocation.
    transient = {'resume', 'output_dir', 'dry_run', 'list_profiles', 'refresh_auto_report',
                 'workers', 'performance', 'auto_cycles', 'seed_campaign',
                 'verbose_optimize', 'runtime_events', 'debug_optimize', 'profile_optimize'}
    if monthly:
        # The monthly protocol freezes batching/resource settings as search
        # inputs too; restore them before configure_runtime derives defaults.
        transient -= {'workers', 'performance'}
    for key, value in saved.items():
        if hasattr(args, key) and key not in explicit | transient and not key.startswith('_'):
            setattr(args, key, value)
    if state:
        args._resume_state = state
        config = state.get('config', {})
        # Older campaigns may only have auto_state.json. Preserve their stop
        # policy while allowing an explicit CLI override for this invocation.
        for key in ('stagnation_stop_cycles', 'stagnation_min_improvement'):
            if key not in explicit and key not in saved and key in config:
                setattr(args, key, config[key])
        for key in ('strategy', 'profile', 'data_file', 'timeframe'):
            if key not in explicit and config.get(key) is not None:
                setattr(args, key, config[key])
        args.auto = True
        # An embedded grid is sufficient even if the original grid file moved.
        args._resume_grid = config.get('parameter_grid')
        if 'param_grid' not in explicit:
            args.param_grid = config.get('parameter_grid_source') if config.get('active_profile') else None
    args.output_dir = str(directory)
    args.resume = True
    from evaluation_termination import restore_policy
    restore_policy(args,state.get('config',{}) if state else saved)
    from strategy_adapter import resolve_strategy
    validator = getattr(resolve_strategy(args.strategy).module, 'validate_resume_campaign', None)
    if callable(validator):
        validator(directory, saved, state)
    # Prevent later strategy defaults from replacing restored paths and dates.
    return list(arguments) + ['--output-dir'] + [
        option for action in parser._actions for option in action.option_strings[:1]
        if action.dest in saved and action.dest not in transient
    ]
