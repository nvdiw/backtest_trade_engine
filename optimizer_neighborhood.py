"""Explicit, valid one-axis perturbations and conservative finalist penalties."""
import json
import math
import random
import statistics


def parameter_neighbors(params, grid, adapter, limit=24, seed=42):
    proposals, seen = [], set()
    for key, values in grid.items():
        values = list(values)
        current = params.get(key)
        if len(values) < 2 or current not in values:
            continue
        index = values.index(current)
        for other in (index - 1, index + 1):
            if not 0 <= other < len(values):
                continue
            proposal = {**params, key: values[other]}
            if not adapter.validate_candidate(proposal):
                continue
            canonical = adapter.canonicalize_candidate(proposal, params)
            if all(canonical.get(k) == params.get(k) for k in grid):
                continue
            signature = json.dumps(canonical, sort_keys=True)
            if signature not in seen:
                seen.add(signature)
                proposals.append(canonical)
    # Stable across process order; randomized order avoids favoring early keys.
    random.Random(seed).shuffle(proposals)
    return proposals[:max(0, limit)]


def neighbor_evidence(center_score, scores, requested):
    valid = [float(v) for v in scores if v is not None and math.isfinite(float(v))]
    coverage = len(valid) / requested if requested else 1.
    if not requested:
        return dict(neighbor_status='NOT_APPLICABLE', neighbor_count=0,
            neighbor_coverage=1., neighbor_penalty=0., neighbor_adjusted_score=center_score)
    median = statistics.median(valid) if valid else None
    lower = statistics.mean(sorted(valid)[:max(1, math.ceil(len(valid) / 4))]) if valid else None
    penalty = (0.5 * max(0., center_score - median) + .25 * max(0., center_score - lower)
               if valid else 50.) + 20 * (1 - coverage)
    return dict(neighbor_status='MEASURED' if valid else 'FAILED', neighbor_count=len(valid),
        neighbor_requested=requested, neighbor_coverage=coverage,
        neighbor_median_score=median, neighbor_lower_quarter_score=lower,
        neighbor_penalty=penalty, neighbor_adjusted_score=center_score - penalty)
