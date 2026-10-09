"""Read-only campaign transfer: reuse evidence only in an identical environment."""
import gzip
import csv
import json
import math
import random
from itertools import zip_longest
from pathlib import Path
from parameter_profiles import representable


def read_json(path, default=None):
    path = Path(path)
    if not path.is_file():
        return default
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8') as handle:
        return json.load(handle)


def standard_search_source(source):
    """Require a saved standalone search and its exported winner."""
    source = Path(source)
    config = read_json(source / 'campaign_config.json', {})
    if (config.get('mode') not in ('smart', 'grid') or
            any(config.get(key) for key in ('auto', 'research', 'sealed_holdout', 'staged'))):
        raise ValueError('Source needs auto_state.json or a standalone smart/grid campaign_config.json')
    winner = source / 'best_params.json'
    if not winner.is_file():
        raise ValueError('Smart/grid source has no best_params.json; finish a search with a valid winner first')
    return config, winner


def _standard_transfer(source, config, grid, adapter):
    previous, winner = standard_search_source(source)
    from strategy_adapter import resolve_strategy
    if resolve_strategy(previous.get('resolved_strategy') or previous['strategy']).identifier != adapter.identifier:
        raise ValueError('Seed campaign belongs to another strategy')
    # Evolution freezes the winner (including deliberate direction overrides)
    # into base_tune. No old objective scores become training or funnel evidence.
    original = {**previous.get('frozen_base_tune', {}), **adapter.load_tune(winner),
                **config.get('base_tune', {})}
    known = adapter.default_values()
    if known:
        original = {key: value for key, value in original.items() if key in known}
    defaults = adapter.candidate_defaults(grid, original)
    params = {key: defaults[key] for key in grid}
    fixed = adapter.default_values(config.get('base_tune', {}))
    effective = {**adapter.default_values(original), **params}
    if not representable(effective, grid, fixed) or not adapter.validate_candidate(effective):
        raise ValueError('Smart/grid winner differs from the new grid or fixed baseline; use evolve to preserve its exact values')
    summary = dict(source=str(source), source_kind=previous['mode'], source_cycles=0,
                   source_start=previous.get('start'), source_end=previous.get('end'),
                   source_parameter_file=str(winner), source_hall_candidates=0,
                   source_history_samples=0, proposal_count=1, training_samples=0,
                   mode='retest_proposals', exact_seed=True,
                   explanation='Retest the saved smart/grid winner in Auto; source scores are not Auto evidence.')
    return dict(summary=summary, proposals=[params], history=[],
                source_importance={}, source_mutation_guidance={})


def prepare_transfer(source, config, features, grid, adapter, fingerprints, limit=256):
    source = Path(source).resolve()
    state = read_json(source / 'auto_state.json', {})
    if not state:
        return _standard_transfer(source, config, grid, adapter)
    previous = state.get('config', {})
    if previous.get('strategy') != adapter.identifier:
        raise ValueError('Seed campaign belongs to another strategy')
    if previous.get('timeframe') != config.get('timeframe'):
        raise ValueError('Seed campaign timeframe differs from the new campaign')
    market_path = lambda value: Path(value).resolve() if value else None
    if market_path(previous.get('data_file')) != market_path(config.get('data_file')):
        raise ValueError('Seed campaign market/data file differs from the new campaign')
    hall = read_json(source / 'hall_of_fame.json', [])
    from evaluation_termination import hard_rejected
    hall = [r for r in hall if not hard_rejected(r)]
    cache = read_json(source / 'surrogate_history_cache.json.gz', {})
    old_keys = cache.get('parameter_keys', [])
    history = []
    for row in cache.get('rows', []):
        if len(row) != len(old_keys) + 3 or not isinstance(row[1], (int, float)) or not math.isfinite(row[1]):
            continue
        history.append(dict(candidate_id='transfer-' + str(row[0]), learning_score=row[1],
                            learning_source=row[2], params=dict(zip(old_keys, row[3:]))))
    cached_evidence = bool(history) and cache.get('version') in (2, 3)
    if not history:
        old_keys = list(previous.get('parameter_grid', {}))
        files = sorted((source / 'cycles').glob('cycle_*/discovery_results.csv*'))
        # Read representative complete cycles without modifying/rebuilding the source cache.
        if len(files) > 64:
            files = [files[round(i * (len(files)-1) / 63)] for i in range(64)]
        for path in files:
            opener = gzip.open if path.suffix == '.gz' else open
            with opener(path, 'rt', encoding='utf-8', newline='') as handle:
                for row in csv.DictReader(handle):
                    if hard_rejected(json.loads(row.get('result_json') or '{}')):
                        continue
                    if row.get('error') or not all(row.get(key) not in (None, '') for key in old_keys):
                        continue
                    def decode(value):
                        try: return json.loads(value.lower() if value in ('True', 'False') else value)
                        except (ValueError, TypeError): return value
                    score = decode(row.get('objective_score', ''))
                    if not isinstance(score, (int, float)) or not math.isfinite(score):
                        score = -1e30
                    history.append(dict(candidate_id='transfer-' + str(row.get('candidate_id')),
                                        learning_score=score, learning_source='proposal_only_csv',
                                        params={key: decode(row[key]) for key in old_keys}))
    ordered = sorted(history, key=lambda row: row['learning_score'])
    # Cover poor, middle and strong outcomes, not just the Hall of Fame.
    sample_count = min(max(1, limit - min(len(hall), limit // 2)), len(ordered))
    sample = [ordered[round(i * (len(ordered)-1) / max(1, sample_count-1))]
              for i in range(sample_count)] if ordered else []
    proposals, seen = [], set()
    classifications = dict(directly_representable=0, partially_reusable=0, proposal_only=0, incompatible=0)
    previous_grid = previous.get('parameter_grid', {})
    inherited_parameter = getattr(adapter, 'inherited_parameter', lambda key: None)
    def old_options(key):
        if key in previous_grid:
            return previous_grid[key]
        parent = inherited_parameter(key)
        return previous_grid.get(parent, ()) if parent is not None else ()
    new_keys = [key for key, values in grid.items() if len(values) > 1 and previous_grid
                and (len(old_options(key)) <= 1 or any(v not in old_options(key) for v in values))]
    base = config.get('base_tune', {})
    defaults = adapter.default_values(base) if hasattr(adapter, 'default_values') else dict(base)
    keys = tuple(grid)

    def valid_proposal(params):
        return (representable({**base, **params}, grid, defaults)
                and adapter.validate_candidate({**base, **params}))
    random.Random(0).shuffle(sample)
    candidates = [record for pair in zip_longest(hall[:limit // 2], sample) for record in pair if record is not None]
    for record in candidates:
        original = {**previous.get('base_tune', {}), **(record.get('effective_params') or record.get('params', {}))}
        matching = [key for key, values in grid.items() if original.get(key) in values]
        classification = ('directly_representable' if representable(original, grid, defaults)
                          else 'partially_reusable' if matching else 'proposal_only')
        classifications[classification] += 1
        params = {}
        for key, values in grid.items():
            value = original.get(key, defaults.get(key))
            parent = inherited_parameter(key)
            if value is None and parent is not None:
                value = original.get(parent)
            if value in values:
                params[key] = value
            elif (isinstance(value, (int, float)) and not isinstance(value, bool)
                  and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in values)):
                params[key] = min(values, key=lambda candidate: abs(candidate-value))
            else:
                params[key] = values[0]
        signature = tuple(params[key] for key in keys)
        if signature not in seen and valid_proposal(params):
            seen.add(signature)
            proposals.append(params)
    # Retain old configurations, but give newly unlocked dimensions explicit
    # trials rather than mapping every transferred candidate to one default.
    if new_keys and proposals:
        # Reserve proposal capacity for new values even when history fills the cap.
        anchors = list(proposals[:max(1, limit // 2)])
        seen = {tuple(params[key] for key in keys) for params in anchors}
        rng = random.Random(0)
        options = {}
        for key in new_keys:
            added = [value for value in grid[key] if value not in old_options(key)]
            retained = [value for value in grid[key] if value in old_options(key)]
            options[key] = rng.sample(added, len(added)) + rng.sample(retained, len(retained))
        variants = []
        for index in range(max(0, limit - len(anchors))):
            params = dict(anchors[index % len(anchors)])
            for key in new_keys:
                params[key] = options[key][index % len(options[key])]
            signature = tuple(params[key] for key in keys)
            if signature not in seen and valid_proposal(params):
                seen.add(signature)
                variants.append(params)
        proposals = [record for pair in zip_longest(anchors, variants) for record in pair if record is not None][:limit]
    old_fp = read_json(source / 'research_manifest.json', {}).get('fingerprints', {})
    same_fingerprints = all(fingerprints.get(key) and fingerprints[key] == old_fp.get(key)
                            for key in ('data_sha256', 'code_sha256'))
    compatible = (cached_evidence and same_fingerprints and previous == config and state.get('optimizer_features') == features
                  and set(old_keys) == set(grid))
    usable_history = [row for row in history if representable({**base, **row['params']}, grid, defaults)]
    summary = dict(source=str(source), source_cycles=state.get('cycles_completed', 0),
                   history_through_cycle=cache.get('latest_cycle'),
                   source_hall_candidates=len(hall), source_history_samples=len(history),
                   proposal_count=len(proposals), training_samples=len(usable_history) if compatible else 0,
                   newly_unlocked_parameters=new_keys,
                   representability=classifications,
                   mode='compatible_history' if compatible else 'retest_proposals',
                   explanation='Old scores are never copied into the new Hall of Fame; proposals run through the new funnel.')
    return dict(summary=summary, proposals=proposals, history=usable_history if compatible else [],
                source_importance={k: v for k, v in read_json(source / 'parameter_importance.json', {}).items()
                                   if k in grid and len(grid[k]) > 1},
                source_mutation_guidance={k: v for k, v in read_json(source / 'mutation_guidance.json', {}).items()
                                         if k in grid and len(grid[k]) > 1})


def save_transfer(path, payload):
    path = Path(path)
    temporary = path.with_suffix('.tmp')
    with gzip.open(temporary, 'wt', encoding='utf-8') as handle:
        json.dump(payload, handle)
    temporary.replace(path)
