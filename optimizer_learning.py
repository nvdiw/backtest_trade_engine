"""Learning targets, parameter importance and the surrogate model."""
from collections import defaultdict
import itertools
import math
import random
import statistics
from evaluation_termination import hard_rejected
from optimizer_defaults import AUTO_STAGE_WEIGHTS
from optimizer_progress import _show_loading_progress


def _finite_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None

def _record_comparable_score(record):
    if record.get('error') or hard_rejected(record):
        return None
    stable = _finite_number(record.get('search_stability_score'))
    if stable is not None:
        return stable
    normalized = _finite_number(record.get("time_normalized_score"))
    return normalized if normalized is not None else _finite_number(
        record.get("objective_score")
    )

def _surrogate_target(record):
    """Return a range-comparable learning label, preferring funnel feedback."""
    if record.get('error') or hard_rejected(record):
        return None
    for key in ("learning_score", "robust_score", "search_stability_score", "time_normalized_score"):
        value = _finite_number(record.get(key))
        if value is not None:
            return value
    return _finite_number(record.get("objective_score"))


def monthly_stability_evidence(result):
    """Bounded Auto search preference; account returns and shared scores stay intact."""
    from monthly_consistency import monthly_consistency
    from economic_targets import DEFAULT_TARGETS
    nested = result.get('objective_observations')
    if nested is not None:
        rows = [monthly_stability_evidence(r) for r in nested]
        available = bool(rows) and all(r['available'] for r in rows)
        penalties = [r['penalty'] for r in rows]
        return dict(available=available, penalty=(.5 * statistics.fmean(penalties) + .5 * max(penalties)) if penalties else 40.,
                    scope='separate fold observations; not a continuous account', folds=rows)
    evidence = monthly_consistency(result)
    dd = _finite_number(result.get('maximum_drawdown'))
    if not evidence['monthly_consistency_available'] or dd is None:
        return dict(available=False, penalty=40., scope='monthly or drawdown evidence unavailable')
    values = [float(v) for v in result['monthly_returns']]
    expected = float(result.get('calendar_months', len(values)))
    downside = 100 * math.fsum(max(0., -v) for v in values) / expected
    worst_loss = 100 * max(0., -min(values))
    loss_risk = .5 * downside / (downside + DEFAULT_TARGETS.monthly_floor_percent) + \
                .5 * worst_loss / (worst_loss + DEFAULT_TARGETS.maximum_drawdown_percent)
    drawdown_risk = abs(dd) / (abs(dd) + DEFAULT_TARGETS.maximum_drawdown_percent)
    penalty = 20 * (1 - evidence['monthly_reliability_score'] / 100) + 10 * loss_risk + 10 * drawdown_risk
    return dict(available=True, penalty=penalty, calendar_months=int(expected),
                positive_months=sum(v > 0 for v in values), losing_months=sum(v < 0 for v in values),
                positive_ratio=evidence['monthly_positive_ratio'], reliability=evidence['monthly_reliability_score'],
                history_coverage=evidence['monthly_history_coverage'], mean_monthly_downside_percent=downside,
                worst_month_percent=100 * min(values), maximum_drawdown=dd,
                scope='bounded search preference, not future profitability or a success probability')


def annotate_auto_stability(records):
    for record in records:
        evidence = monthly_stability_evidence(record.get('result') or {})
        base = _finite_number(record.get('time_normalized_score'))
        if base is None:
            base = _finite_number(record.get('objective_score'))
        record['search_stability'] = evidence
        record['search_stability_score'] = (base - evidence['penalty']
            if base is not None and not record.get('error') and not hard_rejected(record) else None)
    return records

def _score_percentiles(records, score_getter=_record_comparable_score):
    """Return tie-aware [0, 1] percentiles without assuming score scale."""
    ranked = sorted(
        (
            (float(score), record.get("candidate_id"))
            for record in records
            for score in [score_getter(record)]
            if score is not None and record.get("candidate_id") is not None
        ),
        key=lambda item: item[0],
    )
    if not ranked:
        return {}
    if len(ranked) == 1:
        return {ranked[0][1]: 1.0}
    denominator = max(1, len(ranked) - 1)
    output = {}
    index = 0
    while index < len(ranked):
        end = index + 1
        while end < len(ranked) and ranked[end][0] == ranked[index][0]:
            end += 1
        percentile = ((index + end - 1) / 2) / denominator
        for _, candidate_id in ranked[index:end]:
            output[candidate_id] = percentile
        index = end
    return output

def _annotate_discovery_learning_scores(records):
    """Use within-range ranks so cycles with different durations remain comparable."""
    percentiles = _score_percentiles(records)
    for record in records:
        candidate_id = record.get("candidate_id")
        if candidate_id in percentiles:
            record["learning_score"] = percentiles[candidate_id]
            record["learning_source"] = "normalized_discovery_rank"
    return records

def _apply_funnel_learning_scores(history, stage_records):
    """Teach the surrogate which Discovery candidates survive robust later stages."""
    if not stage_records or "discovery" not in stage_records:
        return history
    weights = AUTO_STAGE_WEIGHTS
    stage_percentiles = {
        stage: _score_percentiles(records)
        for stage, records in stage_records.items()
        if stage in weights and records
    }
    discovery_ids = set(stage_percentiles.get("discovery", {}))
    targets = {}
    absolute_targets = {}
    recent = any(r.get('selection_scope') == 'recent_chronological'
                 for rows in stage_records.values() for r in rows)
    absolute_weights = ({'discovery': .35, 'validation': .40, 'stress': 0.,
                         'walk_forward': .15, 'final': .10} if recent else weights)
    maps = {s:{r['candidate_id']:r for r in rows} for s,rows in stage_records.items()
            if s in absolute_weights and rows and absolute_weights[s] > 0}
    from optimizer_objective import robust_objective
    total_weight = sum(absolute_weights[s] for s in maps)
    for candidate_id in discovery_ids:
        targets[candidate_id] = sum(
            weights[stage] * percentiles.get(candidate_id, 0.0)
            for stage, percentiles in stage_percentiles.items()
        )
        measured = [(rows[candidate_id], absolute_weights[s]) for s,rows in maps.items()
                    if candidate_id in rows]
        evidence = robust_objective([r.get('result') for r,w in measured],
                                    [w for r,w in measured])
        if evidence['robust_objective_available']:
            # Unknown later-stage evidence reduces confidence, never becomes a
            # fabricated financial return. Weak absolute quality stays weak
            # even if this candidate was the best of its batch.
            coverage = sum(w for r,w in measured) / total_weight
            stable = [r['search_stability']['penalty'] for r, w in measured if r.get('search_stability')]
            penalty = .5 * statistics.fmean(stable) + .5 * max(stable) if stable else 0.
            absolute_targets[candidate_id] = max(0., min(1.,
                (evidence['robust_objective_score'] - penalty + 100.) / 200.) - (1. - coverage))
    for record in history:
        candidate_id = record.get("candidate_id")
        if candidate_id in absolute_targets:
            record['learning_score'] = absolute_targets[candidate_id]
            record['learning_source'] = 'absolute_robust_funnel_quality'
        elif candidate_id in targets:
            record["learning_score"] = targets[candidate_id]
            record["learning_source"] = "robust_funnel_rank"
    return history

def _importance_target(record, target):
    if hard_rejected(record):
        return None
    if target == "objective_score":
        return _surrogate_target(record)
    return _finite_number((record.get("result") or {}).get(target))

def _learn_parameter_importance(records, parameter_keys, target="objective_score"):
    """Estimate which parameters explain the largest share of result variance.

    Exact values are grouped for small discrete spaces. Highly varied numeric
    parameters are binned so locally refined off-grid values remain useful.
    A small exploration floor prevents an early noisy estimate from permanently
    freezing any parameter.
    """
    usable = []
    for record in records:
        value = _importance_target(record, target)
        if value is not None:
            usable.append((record["params"], value))
    if len(usable) < 4:
        equal = 1.0 / max(1, len(parameter_keys))
        return {
            key: {"weight": equal, "effect": 0.0, "groups": 0, "samples": len(usable)}
            for key in parameter_keys
        }

    targets = [value for _, value in usable]
    overall_mean = statistics.fmean(targets)
    total_variance = statistics.fmean((value - overall_mean) ** 2 for value in targets)
    raw = {}
    for key in parameter_keys:
        key_values = [params[key] for params, _ in usable]
        unique = list(dict.fromkeys(key_values))
        numeric = all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in unique
        )
        groups = {}
        if numeric and len(unique) > 12:
            lower, upper = min(unique), max(unique)
            width = (upper - lower) / 8 if upper > lower else 0
            for (params, target_value) in usable:
                group = 0 if width == 0 else min(7, int((params[key] - lower) / width))
                groups.setdefault(group, []).append(target_value)
        else:
            for params, target_value in usable:
                groups.setdefault((type(params[key]).__name__, params[key]), []).append(target_value)

        between = sum(
            len(values) * (statistics.fmean(values) - overall_mean) ** 2
            for values in groups.values()
        ) / len(usable)
        effect = between / total_variance if total_variance > 0 else 0.0
        confidence = min(1.0, len(usable) / max(20.0, len(groups) * 4.0))
        raw[key] = {
            "effect": max(0.0, min(1.0, effect)) * confidence,
            "groups": len(groups),
            "samples": len(usable),
        }

    # The floor reserves exploration for every variable while high-effect
    # variables receive most local mutations and deterministic neighbor tests.
    scores = {key: 0.05 + item["effect"] for key, item in raw.items()}
    total = sum(scores.values()) or 1.0
    return {
        key: {**raw[key], "weight": scores[key] / total}
        for key in parameter_keys
    }

def _smooth_parameter_importance(previous, learned, previous_weight=0.65):
    if not previous:
        return learned
    blended = {}
    for key, item in learned.items():
        old = previous.get(key, {})
        weight = previous_weight * float(old.get("weight", 0.0)) + (
            1.0 - previous_weight
        ) * float(item.get("weight", 0.0))
        blended[key] = {**item, "weight": weight}
    total = sum(item["weight"] for item in blended.values()) or 1.0
    for item in blended.values():
        item["weight"] /= total
    return blended

def _learn_mutation_guidance(records, parameter_keys, grid):
    """Learn promising numeric directions and safe local step sizes in O(rows*keys)."""
    usable = [
        record for record in records
        if _surrogate_target(record) is not None
    ]
    guidance = {}
    if len(usable) < 8:
        return guidance
    targets = [_surrogate_target(record) for record in usable]
    target_mean = statistics.fmean(targets)
    target_variance = statistics.fmean(
        (value - target_mean) ** 2 for value in targets
    )
    top_count = max(2, math.ceil(len(usable) * 0.20))
    top_records = sorted(
        usable, key=lambda record: _surrogate_target(record), reverse=True
    )[:top_count]
    for key in parameter_keys:
        values = [record.get("params", {}).get(key) for record in usable]
        if not values or not all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in values
        ):
            continue
        lower, upper = min(values), max(values)
        if lower == upper or target_variance <= 1e-15:
            continue
        value_mean = statistics.fmean(values)
        value_variance = statistics.fmean(
            (value - value_mean) ** 2 for value in values
        )
        if value_variance <= 1e-15:
            continue
        covariance = statistics.fmean(
            (value - value_mean) * (target - target_mean)
            for value, target in zip(values, targets)
        )
        correlation = covariance / math.sqrt(value_variance * target_variance)
        confidence = min(1.0, abs(correlation))
        direction = 1 if correlation > 0.05 else -1 if correlation < -0.05 else 0
        ordered_grid = sorted({
            value for value in grid.get(key, ())
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        })
        hard_lower = ordered_grid[0] if ordered_grid else lower
        hard_upper = ordered_grid[-1] if ordered_grid else upper
        span = hard_upper - hard_lower
        top_values = [record["params"][key] for record in top_records]
        top_mean = statistics.fmean(top_values)
        boundary_pressure = 0
        if span > 0 and top_mean >= hard_upper - 0.10 * span:
            boundary_pressure = 1
        elif span > 0 and top_mean <= hard_lower + 0.10 * span:
            boundary_pressure = -1
        if boundary_pressure and (direction == 0 or confidence < 0.20):
            direction = boundary_pressure
        step_multiplier = 3 if confidence >= 0.65 else 2 if confidence >= 0.30 else 1
        guidance[key] = {
            "direction": direction,
            "confidence": confidence,
            "step_multiplier": step_multiplier,
            "boundary_pressure": boundary_pressure,
            "samples": len(usable),
        }
    return guidance

class ExtraTreesSurrogate:
    """Small dependency-free extremely-randomized tree ensemble.

    It is intentionally limited to the numeric/boolean parameter spaces used by
    this optimizer.  The ensemble predicts both a mean score and disagreement
    between trees, which lets auto mode balance exploitation and exploration.
    """

    def __init__(
        self, n_trees=32, max_depth=10, min_leaf=4, max_features=None, seed=42,
    ):
        self.n_trees = max(1, int(n_trees))
        self.max_depth = max(1, int(max_depth))
        self.min_leaf = max(1, int(min_leaf))
        self.max_features = max_features
        self.seed = int(seed)
        self.trees = []

    @staticmethod
    def _leaf(targets, indices):
        return ("leaf", statistics.fmean(targets[index] for index in indices))

    def _build_tree(self, features, targets, indices, depth, randomizer):
        if depth >= self.max_depth or len(indices) < self.min_leaf * 2:
            return self._leaf(targets, indices)
        node_targets = [targets[index] for index in indices]
        if max(node_targets) - min(node_targets) <= 1e-12:
            return self._leaf(targets, indices)

        feature_count = len(features[0])
        requested = self.max_features or max(
            1, round(2.0 * math.sqrt(feature_count))
        )
        selected_features = randomizer.sample(
            range(feature_count), min(feature_count, requested)
        )
        best = None
        for feature_index in selected_features:
            values = [features[index][feature_index] for index in indices]
            lower, upper = min(values), max(values)
            if lower == upper:
                continue
            scored_partitions = set()
            # More randomized thresholds substantially improve split quality in
            # wide, conditional parameter spaces while keeping the model cheap.
            for _ in range(8):
                threshold = randomizer.uniform(lower, upper)
                left = []
                right = []
                for index in indices:
                    target = (
                        left
                        if features[index][feature_index] <= threshold
                        else right
                    )
                    target.append(index)
                if len(left) < self.min_leaf or len(indices) - len(left) < self.min_leaf:
                    continue
                # Keep drawing every threshold, preserving RNG state and the
                # first winning threshold. Equal partitions have exactly the
                # same ordered sums and loss; rescoring cannot improve best.
                partition = tuple(left)
                if partition in scored_partitions:
                    continue
                scored_partitions.add(partition)
                left_mean = statistics.fmean(targets[index] for index in left)
                right_mean = statistics.fmean(targets[index] for index in right)
                loss = sum((targets[index] - left_mean) ** 2 for index in left)
                loss += sum((targets[index] - right_mean) ** 2 for index in right)
                if best is None or loss < best[0]:
                    best = (loss, feature_index, threshold, left, right)
        if best is None:
            return self._leaf(targets, indices)
        _, feature_index, threshold, left, right = best
        return (
            "node", feature_index, threshold,
            self._build_tree(features, targets, left, depth + 1, randomizer),
            self._build_tree(features, targets, right, depth + 1, randomizer),
        )

    def fit(self, features, targets, progress_label=None):
        if not features or len(features) != len(targets):
            raise ValueError("surrogate training features and targets must be non-empty")
        sample_count = len(features)
        self.trees = []
        for tree_index in range(self.n_trees):
            randomizer = random.Random(self.seed + tree_index * 104729)
            # Random subsampling gives useful model disagreement without letting
            # duplicate bootstrap rows dominate small optimization histories.
            subset_size = max(self.min_leaf * 2, round(sample_count * 0.80))
            subset_size = min(sample_count, subset_size)
            indices = randomizer.sample(range(sample_count), subset_size)
            self.trees.append(
                self._build_tree(features, targets, indices, 0, randomizer)
            )
            if progress_label and (
                tree_index + 1 == self.n_trees
                or (tree_index + 1) % max(1, math.ceil(self.n_trees / 20)) == 0
            ):
                _show_loading_progress(progress_label, tree_index + 1, self.n_trees)
        return self

    @staticmethod
    def _predict_tree(tree, features):
        while tree[0] == "node":
            _, feature_index, threshold, left, right = tree
            tree = left if features[feature_index] <= threshold else right
        return tree[1]

    def predict_mean_std(self, feature_rows, progress_label=None):
        if not self.trees:
            raise ValueError("surrogate must be fitted before prediction")
        output = []
        total = len(feature_rows)
        for index, row in enumerate(feature_rows, start=1):
            predictions = [self._predict_tree(tree, row) for tree in self.trees]
            output.append((
                statistics.fmean(predictions),
                statistics.pstdev(predictions) if len(predictions) > 1 else 0.0,
            ))
            if progress_label and (
                index == total or index % max(1, math.ceil(total / 20)) == 0
            ):
                _show_loading_progress(progress_label, index, total)
        return output


def _effect(rows, pair):
    """Joint explained variance beyond the two marginals, with cell support."""
    if len(rows) < 24:
        return None
    cells, left, right = defaultdict(list), defaultdict(list), defaultdict(list)
    targets = [y for _, y in rows]
    variance = statistics.pvariance(targets)
    if variance <= 1e-15:
        return None
    mean = statistics.fmean(targets)
    for params, y in rows:
        a, b = (params[k] for k in pair)
        cells[a, b].append(y)
        left[a].append(y)
        right[b].append(y)
    # Sparse/high-cardinality tables must not manufacture interaction credit.
    if len(cells) < 4 or len(left) < 2 or len(right) < 2 or min(map(len, cells.values())) < 3:
        return None
    def explained(groups):
        return sum(len(v) * (statistics.fmean(v) - mean) ** 2 for v in groups.values()) / (len(rows) * variance)
    return max(0., min(1., explained(cells) - explained(left) - explained(right)))


def learn_interactions(records, grid, previous=None, *, cycle=1, seed=42,
                       hints=(), pair_budget=96, sample_limit=2048):
    """Screen a bounded rotating panel; require effects in two disjoint cohorts.

    Numeric axes use at most four ordinal bins. Categorical axes are unordered.
    A shuffled-label control subtracts a noise floor. These are predictive
    associations in adaptively collected search observations, not causal effects.
    The generator's RNG is never touched.
    """
    previous = previous or {}
    keys = [k for k, values in grid.items() if len(values) > 1]
    usable = [r for r in records if not r.get('error') and _surrogate_target(r) is not None
              and all(k in r.get('params', {}) and r['params'][k] in grid[k] for k in keys)]
    # Deduplicate configurations before splitting so repeated rows cannot leak.
    unique = {tuple((type(r['params'][k]).__name__, r['params'][k]) for k in keys): r for r in usable}
    ordered = sorted(unique.values(), key=lambda r: str(r.get('candidate_id', '')))
    rng = random.Random(seed + cycle * 104729)
    if len(ordered) > sample_limit:
        ordered = rng.sample(ordered, sample_limit)
    report = dict(version=1, cycle=cycle, samples=len(ordered), pairs_tested=0,
                  pairs=[], scope='disjoint search cohorts; predictive association, not causal or market OOS',
                  minimum_samples=96, pair_budget=pair_budget, sample_limit=sample_limit)
    if len(ordered) < 96 or len(keys) < 2:
        report['reason'] = 'insufficient_distinct_search_observations'
        return report
    encoded = {}
    for key in keys:
        values = grid[key]
        numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)
        distinct = sorted(set(values)) if numeric else list(dict.fromkeys(values))
        encoded[key] = {v: (min(3, i * 4 // len(distinct)) if numeric else (type(v).__name__, v))
                        for i, v in enumerate(distinct)}
    rows = [({k: encoded[k][r['params'][k]] for k in keys}, float(_surrogate_target(r))) for r in ordered]
    # Identifiable cycles use earlier -> later validation; otherwise split by
    # shuffled unique configurations without consuming market validation data.
    from surrogate_history import cycle_number
    cycles = sorted({cycle_number(r) for r in ordered})
    if len(cycles) >= 3 and cycles[0] >= 0:
        boundary = cycles[max(1, len(cycles) * 2 // 3)]
        fit = [row for r, row in zip(ordered, rows) if cycle_number(r) < boundary]
        held = [row for r, row in zip(ordered, rows) if cycle_number(r) >= boundary]
        report['split'] = 'earlier_to_later_search_cycles'
    else:
        rng.shuffle(rows)
        fit, held = rows[:len(rows) // 2], rows[len(rows) // 2:]
        report['split'] = 'disjoint_unique_configurations'
    shuffled = [y for _, y in held]
    rng.shuffle(shuffled)
    null_rows = [(params, y) for (params, _), y in zip(held, shuffled)]
    all_pairs = list(itertools.combinations(keys, 2))
    available = {tuple(sorted(p)): p for p in all_pairs}
    preferred = [tuple(p.get('parameters', ())) for p in previous.get('pairs', [])]
    preferred += [tuple(p) for p in hints]
    selected = []
    for pair in preferred:
        actual = available.get(tuple(sorted(pair)))
        if actual and actual not in selected and len(selected) < pair_budget // 2:
            selected.append(actual)
    # Reserve at least half the panel for systematic coverage, including pairs
    # whose individual main effects are zero (e.g. XOR).
    start = ((cycle - 1) * max(1, pair_budget // 2)) % len(all_pairs)
    for offset in range(len(all_pairs)):
        pair = all_pairs[(start + offset) % len(all_pairs)]
        if pair not in selected:
            selected.append(pair)
        if len(selected) >= pair_budget:
            break
    survivors = []
    for pair in selected:
        train, valid, null = (_effect(cohort, pair) for cohort in (fit, held, null_rows))
        if train is None or valid is None:
            continue
        strength = min(train, max(0., valid - (null or 0.)))
        if strength >= .05:
            survivors.append(dict(parameters=list(pair), strength=strength,
                                  training_effect=train, validation_effect=valid,
                                  shuffled_effect=null, samples=len(rows)))
    report.update(pairs_tested=len(selected), pairs=sorted(survivors, key=lambda p: (-p['strength'], p['parameters']))[:24],
                  reason='measured' if survivors else 'no_supported_pair_in_tested_panel')
    return report


def interaction_importance(importance, interactions):
    """Add bounded pair credit without permanently freezing any other axis."""
    result = {key: dict(item) for key, item in importance.items()}
    for pair in interactions.get('pairs', []):
        for key in pair['parameters']:
            if key in result:
                result[key]['interaction_credit'] = max(result[key].get('interaction_credit', 0.), .25 * pair['strength'])
    total = sum(item.get('weight', 0.) + item.get('interaction_credit', 0.) for item in result.values()) or 1.
    for item in result.values():
        item['weight'] = (item.get('weight', 0.) + item.get('interaction_credit', 0.)) / total
    return result
