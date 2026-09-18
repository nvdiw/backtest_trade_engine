"""Read-only campaign defaults for the integrated fixed-parameter audit command."""
import json
from pathlib import Path


def resolve_audit_input(args, workflow='audit'):
    path = Path(args.params).resolve()
    params = path / 'best_params.json' if path.is_dir() else path
    if not params.is_file():
        raise ValueError(f'No parameter file at {params}; provide a saved winner or a specific parameter JSON')
    config, owner, root, snapshot = {}, {}, params.parent, {}
    for directory in (params.parent, *params.parent.parents):
        if not owner and (directory / 'strategy_workspace.json').is_file():
            owner = json.loads((directory / 'strategy_workspace.json').read_text(encoding='utf-8'))
        if not snapshot and (directory / 'manifest.json').is_file():
            candidate = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
            if candidate.get('development_end_exclusive') is not None:
                snapshot = candidate
        state = directory / 'auto_state.json'
        if state.is_file():
            config = json.loads(state.read_text(encoding='utf-8')).get('config', {})
            root = directory
            break
        saved = directory / 'campaign_config.json'
        if saved.is_file():
            config = json.loads(saved.read_text(encoding='utf-8'))
            root = directory
            break
        manifest = directory / 'research_manifest.json'
        if manifest.is_file():
            metadata = json.loads(manifest.read_text(encoding='utf-8'))
            config = {**metadata.get('resolved_config', {}),
                      'strategy': metadata.get('strategy'), 'data_file': metadata.get('data_file')}
            root = directory
            break
    args.strategy = args.strategy or config.get('strategy') or owner.get('strategy')
    if not args.strategy:
        raise ValueError('Cannot infer strategy from plain JSON; add --strategy ma|pulse|module:function')
    args.data_file = args.data_file or config.get('data_file')
    args.timeframe = args.timeframe or config.get('timeframe') or 'auto'
    ranges = config.get('ranges', {})
    final = ranges.get('final', [config.get('start'), config.get('end')])
    earliest = ranges.get('stress', final)[0]
    args.start = args.start if args.start is not None else (final[0] if workflow == 'backtest' else earliest)
    args.end = args.end if args.end is not None else snapshot.get('development_end_exclusive') or final[1] or 'latest'
    args._selection_end = snapshot.get('development_end_exclusive') or final[1]
    args.params = str(params)
    args._source_config = config
    args.output_dir = args.output_dir or str(root.with_name(root.name + '_' + workflow))
    target = Path(args.output_dir).resolve()
    if target == root or (config and root in target.parents) or target in root.parents:
        raise ValueError(f'{workflow.title()} output must be separate from the source campaign (use a sibling folder)')
