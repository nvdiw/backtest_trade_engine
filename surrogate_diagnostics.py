"""Search-label diagnostics. These metrics do not measure trading profitability."""
import math
import statistics

from optimizer_learning import ExtraTreesSurrogate
from surrogate_history import cycle_number


def rolling_probe_splits(history, max_folds=3):
    """Disjoint recent validation blocks; fit only on strictly earlier cycles."""
    cycles = sorted({cycle_number(row) for row in history})
    if not cycles or cycles[0] < 0 or len(cycles) < 3:
        return []
    width = max(1, len(cycles) // 5)
    splits = []
    for offset in reversed(range(max_folds)):
        end = len(cycles) - offset * width
        start = end - width
        if start < 2:
            continue
        held = set(cycles[start:end])
        fit = [i for i, row in enumerate(history) if cycle_number(row) < cycles[start]]
        valid = [i for i, row in enumerate(history) if cycle_number(row) in held]
        if len(fit) >= 8 and len(valid) >= 4:
            splits.append((valid, fit))
    return splits


def conservative_trust(fold_metrics):
    """Shrink unstable rank estimates and require measured top-selection gain."""
    correlations = [m['rank_correlation'] or 0.0 for m in fold_metrics]
    mean = statistics.fmean(correlations)
    spread = statistics.pstdev(correlations)
    positive_gain_fraction = sum(m['mean_label_gain_over_random'] > 0 for m in fold_metrics)/len(fold_metrics)
    return {
        'mean_rank_correlation': mean,
        'std_rank_correlation': spread,
        'positive_gain_fold_fraction': positive_gain_fraction,
        'model_trust': min(1.0, max(0.0, mean-spread)) * positive_gain_fraction,
        'rule': 'clamp(mean_rank - std_rank, 0, 1) * fraction_of_folds_beating_random',
    }


def rank_correlation(actual, predicted):
    def ranks(values):
        order = sorted(range(len(values)), key=values.__getitem__)
        result = [0.0] * len(values)
        start = 0
        while start < len(order):
            end = start + 1
            while end < len(order) and values[order[end]] == values[order[start]]:
                end += 1
            for index in order[start:end]:
                result[index] = (start + end - 1) / 2
            start = end
        return result

    if len(actual) < 2:
        return None
    a, b = ranks(actual), ranks(predicted)
    am, bm = statistics.fmean(a), statistics.fmean(b)
    denominator = math.sqrt(sum((v-am)**2 for v in a) * sum((v-bm)**2 for v in b))
    return sum((x-am)*(y-bm) for x, y in zip(a, b)) / denominator if denominator else 0.0


def selection_metrics(actual, predicted, fraction):
    """Compare top-k against exact uniform-random expectations, with fair ties.

    Boundary prediction ties receive fractional inclusion weights: a constant
    model therefore cannot benefit from input ordering. Random standard error
    uses the finite-population correction for sampling without replacement.
    """
    if not actual or len(actual) != len(predicted):
        raise ValueError('actual and predicted must have equal non-zero lengths')
    if not 0 < fraction <= 1:
        raise ValueError('selection fraction must be in (0, 1]')
    n = len(actual)
    k = max(1, min(n, math.ceil(n * fraction)))
    threshold = sorted(predicted, reverse=True)[k-1]
    above = sum(v > threshold for v in predicted)
    tied = sum(v == threshold for v in predicted)
    weights = [1.0 if v > threshold else (k-above)/tied if v == threshold else 0.0
               for v in predicted]
    selected_mean = sum(w*y for w, y in zip(weights, actual)) / k
    baseline = statistics.fmean(actual)
    se = math.sqrt(statistics.pvariance(actual) * (n-k) / (k*(n-1))) if n > 1 else 0.0
    nonzero = [i for i, y in enumerate(actual) if y > 0]
    return {
        'samples': n, 'top_k': k, 'selection_fraction': fraction,
        'rank_correlation': rank_correlation(actual, predicted),
        'nonzero_samples': len(nonzero),
        'nonzero_rank_correlation': rank_correlation(
            [actual[i] for i in nonzero], [predicted[i] for i in nonzero]),
        'top_mean_label': selected_mean, 'random_expected_mean_label': baseline,
        'mean_label_gain_over_random': selected_mean-baseline,
        'random_mean_standard_error': se,
        'top_nonzero_rate': sum(weights[i] for i in nonzero)/k,
        'random_expected_nonzero_rate': len(nonzero)/n,
    }


class TwoStageSurrogate:
    """Experimental hurdle model: nonzero label gate times conditional quality.

    The gate is a regression on binary labels, not a calibrated probability of
    profit. Ensemble product disagreement is only an exploration heuristic.
    """
    def __init__(self, **kwargs):
        self.gate = ExtraTreesSurrogate(**kwargs)
        self.quality = ExtraTreesSurrogate(**{**kwargs, 'seed': kwargs.get('seed', 42)+1})

    def fit(self, features, targets, progress_label=None):
        if any(y < 0 for y in targets) or not any(y > 0 for y in targets):
            raise ValueError('two-stage targets must be nonnegative with positive samples')
        self.gate.fit(features, [float(y > 0) for y in targets], progress_label=progress_label)
        positive = [i for i, y in enumerate(targets) if y > 0]
        self.quality.fit([features[i] for i in positive], [targets[i] for i in positive], progress_label=progress_label)
        return self

    def predict_mean_std(self, rows, progress_label=None):
        output = []
        for row in rows:
            values = [self.gate._predict_tree(g, row) * self.quality._predict_tree(q, row)
                      for g, q in zip(self.gate.trees, self.quality.trees)]
            output.append((statistics.fmean(values), statistics.pstdev(values)))
        return output


def probe_diagnostics(train_x, train_y, valid_x, valid_y, predictions, fraction, trees, seed, shape=None):
    report = {
        'scope': 'held-back search labels; not market OOS, profit, or acceptance probability',
        'baseline': 'exact uniform sampling without replacement expectation',
        'single_stage': selection_metrics(valid_y, predictions, fraction),
        'training_zero_fraction': sum(y == 0 for y in train_y)/len(train_y),
        'two_stage': {'enabled': False, 'reason': 'requires nonnegative labels and 16 zero and 16 positive training samples'},
    }
    if min(train_y) >= 0 and sum(y == 0 for y in train_y) >= 16 and sum(y > 0 for y in train_y) >= 16:
        model = TwoStageSurrogate(n_trees=trees, **(shape or dict(max_depth=8, min_leaf=3)), seed=seed).fit(train_x, train_y)
        challenger = [v[0] for v in model.predict_mean_std(valid_x)]
        metrics = selection_metrics(valid_y, challenger, fraction)
        report['two_stage'] = {
            'enabled': True, 'mode': 'shadow_only', **metrics,
            'mean_label_gain_over_single_stage': metrics['top_mean_label']-report['single_stage']['top_mean_label'],
        }
    return report
