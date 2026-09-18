"""Prepare a separate, reproducible MA focus campaign from a saved incumbent."""
import argparse
import json
from pathlib import Path


def prepare(source, output, parser, grid_override=None, managed_builtin_grid=None, grid_source_override=None):
    from directional_focus import materialize_ma, plan_focus
    from optimize import _adapter_from_spec, _restore_auto_resume_args, _json_safe
    source, output = Path(source).resolve(), Path(output).resolve()
    if output == source or source in output.parents:
        raise ValueError('Use a separate output folder outside the source campaign')
    if output.exists() and any(output.iterdir()):
        raise ValueError('Focus output must be new or empty; run the saved plan or resume instead')
    read = lambda name: json.loads((source / name).read_text(encoding='utf-8'))
    state = read('auto_state.json')
    config = state['config']
    config.setdefault('strategy', 'ma_strategy:ma_strategy')
    if config['strategy'] != 'ma_strategy:ma_strategy':
        raise ValueError('Adaptive direction focus currently supports MA only')
    hall = read('hall_of_fame.json')
    if not hall:
        raise ValueError('Source needs a qualified finalist before creating a focused campaign')
    adapter = _adapter_from_spec(config['strategy'])
    tune = {**config.get('base_tune', {}), **(hall[0].get('effective_params') or hall[0]['params'])}
    grid, base = materialize_ma(grid_override or config['parameter_grid'], tune)
    if not adapter.validate_candidate(base):
        raise ValueError('Source incumbent is invalid under the current strategy')
    args = parser.parse_args([])
    saved_path = source / 'campaign_config.json'
    if saved_path.is_file():
        for key, value in read('campaign_config.json').items():
            if hasattr(args, key):
                setattr(args, key, value)
    args.strategy = config['strategy']
    args.profile = config['profile']
    args._strategy_adapter = adapter
    _restore_auto_resume_args(args, state)
    args.data_file = config.get('data_file')
    args.timeframe = config.get('timeframe')
    args.output_dir = str(output)
    args.param_grid = str(output / 'focus_grid.json')
    args.base_params = str(output / 'focus_base.json')
    args.base_source = 'file'
    args.profile = 'full'
    args.auto_direction_focus = args.auto = True
    args.date_policy = 'fixed'
    args.start, args.end = config['ranges']['final']
    # This is a new experiment. No imported labels, checkpoints or stale models.
    for key in ('resume', 'staged', 'directional', 'autopilot', 'research', 'sealed_holdout',
                'dry_run', 'refresh_auto_report', 'list_params', 'list_profiles'):
        setattr(args, key, False)
    # Carry representative previous configurations as proposals, not old scores.
    # Only a bounded subset is re-evaluated under the expanded search space.
    args.seed_campaign = str(source)
    args.auto_cycles = 0
    arguments = []
    for action in parser._actions:
        if not action.option_strings or action.dest in ('help', 'resume'):
            continue
        value = getattr(args, action.dest, None)
        if value is None:
            continue
        if isinstance(action, argparse._StoreTrueAction):
            if value:
                arguments.append(action.option_strings[0])
        elif isinstance(action, argparse._StoreFalseAction):
            if not value:
                arguments.append(action.option_strings[0])
        elif isinstance(action, argparse._StoreAction):
            arguments.append(action.option_strings[0])
            arguments.extend(map(str, value if isinstance(value, list) else [value]))
    # Validate the serialized command before creating any output artifacts.
    parser.parse_args(arguments)
    signal = plan_focus(hall, grid, adapter.identifier, base=base)
    parent_seed_path = source / 'direction_focus_seed.json'
    parent_seed = json.loads(parent_seed_path.read_text(encoding='utf-8')) if parent_seed_path.is_file() else {}
    payload = dict(version=2, source=str(source), source_cycle=state.get('cycles_completed'),
                   source_total_evaluations=int(state.get('inherited_evaluations', 0)) + int(state.get('total_evaluations', 0)),
                   source_incomplete_cycle=state.get('cycle'), source_stage=state.get('stage'),
                   search_profile=parent_seed.get('search_profile', config.get('profile', 'full')),
                   search_grid_source=grid_source_override or parent_seed.get('search_grid_source', config.get('parameter_grid_source')),
                   managed_builtin_grid=(not config.get('parameter_grid_source') if managed_builtin_grid is None else managed_builtin_grid),
                   anchor_candidate_id=hall[0].get('candidate_id'),
                   indicator_warmup=config.get('indicator_warmup', False),
                   hall=hall[:5], initial_signal=signal,
                   scope='historical evidence guides proposals only; all new results are recomputed')
    output.mkdir(parents=True, exist_ok=True)
    for name, value in (('focus_grid.json', grid), ('focus_base.json', base),
                        ('direction_focus_seed.json', payload), ('focus_arguments.json', arguments)):
        (output / name).write_text(json.dumps(_json_safe(value), indent=2, allow_nan=False), encoding='utf-8')
    return arguments, payload


def focus_command(arguments, optimizer_parser):
    parser = argparse.ArgumentParser(prog='python optimize.py focus')
    parser.add_argument('source', type=Path, help='source campaign, or a previously prepared focus folder')
    parser.add_argument('--output-dir', type=Path, help='new folder; omit to run a prepared plan')
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--cycles', type=int)
    parser.add_argument('-w', '--workers', type=int)
    args = parser.parse_args(arguments)
    if args.output_dir:
        command, payload = prepare(args.source, args.output_dir, optimizer_parser)
        directory = args.output_dir
        print(f"Prepared focus on {payload['initial_signal']['side']}: {directory}")
    else:
        directory = args.source
        if (directory / 'auto_state.json').exists():
            command = ['--resume', str(directory)]
        else:
            command = json.loads((directory / 'focus_arguments.json').read_text(encoding='utf-8'))
    if args.prepare_only:
        print(f'Run: python optimize.py focus "{directory}"')
        return None
    for flag, value in (('--auto-cycles', args.cycles), ('--workers', args.workers)):
        if value is not None:
            command += [flag, str(value)]
    return command


def automatic_continuation(args, arguments, parser):
    """Continue old shared-grid MA campaigns through the ordinary Auto command.

    A sibling checkpoint keeps historical parameter columns and model labels
    intact. Repeating the original resume command finds the same continuation.
    """
    from directional_focus import auto_search_space
    state = getattr(args, '_resume_state', None)
    if state and (state.get('optimizer_features') or {}).get('block_search'):
        return None  # Group campaigns preserve their own schedule; evolve upgrades their grid.
    if not state or not args.auto or any(getattr(args, key, False) for key in
            ('staged', 'research', 'sealed_holdout', 'dry_run', 'list_params', 'list_profiles', 'refresh_auto_report')):
        return None
    config = state['config']
    if not auto_search_space(config.get('parameter_grid') or {}, config.get('base_tune', {}),
                             config.get('strategy', 'ma_strategy:ma_strategy'))[2]:
        return None
    source = Path(args.output_dir).resolve()
    from campaign_search_space import upgraded_grid, grid_signature
    from optimize import _adapter_from_spec
    grid_override = getattr(args, 'param_grid', None)
    desired, managed = upgraded_grid(state, source, _adapter_from_spec(config.get('strategy', 'ma')), grid_override)
    already_adaptive = (state.get('optimizer_features') or {}).get('direction_focus')
    if already_adaptive and desired == config['parameter_grid']:
        return None
    hall_path = source / 'hall_of_fame.json'
    if not hall_path.is_file() or not json.loads(hall_path.read_text(encoding='utf-8')):
        return None
    suffix = '_space_' + grid_signature(desired) if already_adaptive else '_adaptive_auto'
    target = source.with_name(source.name + suffix)
    marker = target / 'direction_focus_seed.json'
    if marker.is_file():
        origin = json.loads(marker.read_text(encoding='utf-8')).get('source')
        if Path(origin or '').resolve() != source:
            raise ValueError('Existing Auto continuation belongs to another source: ' + str(target))
        if (target / 'auto_state.json').is_file():
            command = ['--resume', str(target)]
        else:
            command = json.loads((target / 'focus_arguments.json').read_text(encoding='utf-8'))
    else:
        command, _ = prepare(source, target, parser, grid_override=desired, managed_builtin_grid=managed,
                             grid_source_override=grid_override)
    for names, dest in ((('--workers', '-w'), 'workers'), (('--performance',), 'performance'),
                        (('--auto-cycles', '--cycles'), 'auto_cycles')):
        if any(token.split('=', 1)[0] in names for token in arguments):
            command.extend([names[0], str(getattr(args, dest))])
    print(f"Auto: continuing at cycle {int(state.get('cycles_completed', 0)) + 1} with upgraded Long/Short parameters. "
          'Historical results remain in ' + str(source))
    print('Auto continuation: ' + str(target))
    return command
