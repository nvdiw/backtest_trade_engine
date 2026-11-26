"""Grid enumeration and adaptive candidate generation, independent of execution."""
import itertools
import math
import random
from optimizer_progress import _show_loading_progress

from optimizer_compat import (build_ma_strategy_config, legacy_candidate_defaults,
                              legacy_validate, legacy_canonicalize)

def grid_size(grid):
    return math.prod(len(values) for values in grid.values())

def iter_grid_candidates(grid):
    """Yield the full Cartesian grid lazily without allocating it in memory."""
    keys = tuple(grid)
    for combo in itertools.product(*(grid[key] for key in keys)):
        yield dict(zip(keys, combo))

def _nearest_value(values, target):
    if target in values:
        return target
    if isinstance(target, (int, float)) and not isinstance(target, bool):
        numeric = [value for value in values if isinstance(value, (int, float))]
        if numeric:
            return min(numeric, key=lambda value: abs(value - target))
    return values[0]

def is_valid_candidate(candidate, strategy_adapter=None):
    """Reject combinations that violate basic parameter relationships."""
    if strategy_adapter is not None:
        return strategy_adapter.validate_candidate(candidate)
    return legacy_validate(candidate)

class SmartCandidateGenerator:
    """Reproducible adaptive search over discrete or locally refined values."""

    def __init__(
        self,
        grid,
        seed=42,
        baseline_params=None,
        continuous_refinement=False,
        parameter_importance=None,
        mutation_guidance=None,
        refinement_round=1,
        strategy_adapter=None,
        parameter_interactions=None,
    ):
        if not grid or any(not values for values in grid.values()):
            raise ValueError("param_grid must contain at least one value per parameter")
        self.grid = {key: tuple(values) for key, values in grid.items()}
        self.keys = tuple(self.grid)
        self.mutable_keys = tuple(key for key, values in self.grid.items() if len(values) > 1)
        self.seed = seed
        self.random = random.Random(seed)
        self.strict_profile = strategy_adapter is not None
        # Registered JSON arrays enumerate the search space, including gaps.
        self.continuous_refinement = bool(continuous_refinement) and not self.strict_profile
        self.refinement_round = max(1, int(refinement_round))
        self.strategy_adapter = strategy_adapter
        self.parameter_interactions = list(parameter_interactions or ())
        self._interaction_evidence = {}
        supplied_importance = parameter_importance or {}
        self.parameter_importance = {
            key: max(0.01, float(supplied_importance.get(key, 1.0)))
            for key in self.mutable_keys
        }
        supplied_guidance = mutation_guidance or {}
        self.mutation_guidance = {
            key: dict(supplied_guidance.get(key, {})) for key in self.mutable_keys
        }
        self.seen = set()
        self.generation_stats = dict(proposed=0, canonical_unique=0, previously_seen=0,
                                     invalid=0, canonicalized=0, sources={})
        self.generation_sources = {}
        self.local_queue = []
        self.local_queued = set()
        self.baseline_attempted = False
        if strategy_adapter is None:
            defaults = legacy_candidate_defaults(self.grid, baseline_params)
        else:
            defaults_hook = getattr(strategy_adapter, 'candidate_defaults', None)
            defaults = (defaults_hook(self.grid, baseline_params) if callable(defaults_hook)
                        else strategy_adapter.default_values(baseline_params))
        # Focused proposals contain only grid keys. Relationships may also
        # depend on fixed values from the selected base (e.g. exit MA100).
        self.validation_defaults = dict(defaults) if isinstance(defaults, dict) else vars(defaults).copy()
        self.baseline = {
            key: _nearest_value(
                values,
                (
                    defaults.get(key, values[0])
                    if isinstance(defaults, dict)
                    else getattr(defaults, key, values[0])
                ),
            )
            for key, values in self.grid.items()
        }
        if self.continuous_refinement:
            for key in self.mutable_keys:
                value = defaults.get(key) if isinstance(defaults, dict) else getattr(defaults, key, None)
                if self._is_numeric_values(self.grid[key]) and isinstance(value, (int, float)):
                    lower, upper = self._search_bounds(key)
                    if lower <= value <= upper:
                        self.baseline[key] = value

    def learn_from(self, records, iteration=1):
        """Adapt the existing Smart proposals using good and poor completed trials."""
        from optimizer_learning import (_surrogate_target, _learn_parameter_importance,
            _learn_mutation_guidance, learn_interactions, interaction_importance)
        usable = [r for r in records if not r.get('error') and _surrogate_target(r) is not None]
        if len(usable) < 8:
            return
        learned = _learn_parameter_importance(usable, self.keys)
        hints = getattr(self.strategy_adapter.module, 'OPTIMIZER_INTERACTION_HINTS', ()) if self.strategy_adapter else ()
        self._interaction_evidence = learn_interactions(usable, self.grid, self._interaction_evidence,
            cycle=iteration, seed=self.seed, hints=hints)
        learned = interaction_importance(learned, self._interaction_evidence)
        self.parameter_importance = {key: max(.01, item['weight']) for key, item in learned.items()}
        self.mutation_guidance = _learn_mutation_guidance(usable, self.keys, self.grid)
        self.parameter_interactions = self._interaction_evidence.get('pairs', [])

    def _signature(self, candidate):
        return tuple(candidate[key] for key in self.keys)

    def _accept_generated(self, candidate, source):
        stats = self.generation_stats
        stats['proposed'] += 1
        entry = stats['sources'].setdefault(source, dict(proposed=0, canonical_unique=0))
        entry['proposed'] += 1
        canonical = self._canonicalize(candidate)
        stats['canonicalized'] += canonical != candidate
        signature = self._signature(canonical)
        if signature in self.seen:
            stats['previously_seen'] += 1
            return None
        if not is_valid_candidate({**self.validation_defaults, **canonical}, self.strategy_adapter):
            stats['invalid'] += 1
            return None
        self.seen.add(signature)
        self.generation_sources[signature] = source
        stats['canonical_unique'] += 1
        entry['canonical_unique'] += 1
        return canonical

    def _canonicalize(self, candidate):
        """Collapse inactive conditional parameters to avoid duplicate backtests."""
        candidate = dict(candidate)
        if self.strategy_adapter is not None:
            candidate = self.strategy_adapter.canonicalize_candidate(
                candidate, self.baseline
            )
        else:
            candidate = legacy_canonicalize(candidate, self.baseline)
        return self.project(candidate)

    def project(self, candidate):
        """Project proposal parents, never historical scores, onto this space."""
        return {key: (_nearest_value(values, candidate.get(key, self.baseline[key]))
                      if self.strict_profile or len(values) == 1
                      else candidate.get(key, self.baseline[key]))
                for key, values in self.grid.items()}

    def _random_candidate(self):
        candidate = {key: self.random.choice(values) for key, values in self.grid.items()}
        if self.continuous_refinement:
            for key in self._weighted_mutation_keys(max(1, len(self.mutable_keys) // 4)):
                self._wide_mutation(candidate, key)
        return candidate

    def _search_bounds(self, key):
        values = self.grid[key]
        lower, upper = min(values), max(values)
        hook = getattr(self.strategy_adapter.module, 'search_parameter_bounds', None) if self.strategy_adapter else None
        if self.continuous_refinement and callable(hook):
            limits = hook(key)
            if limits is not None:
                span = (upper - lower) * min(2., .25 * self.refinement_round)
                lower, upper = max(limits[0], lower - span), min(limits[1], upper + span)
        return lower, upper

    def _wide_mutation(self, candidate, key):
        values = self.grid[key]
        if not self.continuous_refinement or not self._is_numeric_values(values):
            candidate[key] = self.random.choice(values)
            return
        lower, upper = self._search_bounds(key)
        if all(isinstance(value, int) for value in values):
            candidate[key] = self.random.randint(math.ceil(lower), math.floor(upper))
        else:
            candidate[key] = round(self.random.uniform(lower, upper), 6)

    @staticmethod
    def _is_numeric_values(values):
        return all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in values
        )

    def _numeric_refinement_step(self, values):
        ordered = sorted(set(values))
        if all(isinstance(value, int) and not isinstance(value, bool) for value in ordered):
            return 1
        gaps = [
            right - left for left, right in zip(ordered, ordered[1:])
            if right > left
        ]
        if not gaps:
            return 0
        # Each completed auto cycle can halve the smallest coarse-grid gap. The
        # cap avoids creating meaningless floating-point precision indefinitely.
        divisor = 2 ** min(4, self.refinement_round)
        return min(gaps) / divisor

    @staticmethod
    def _float_precision(values, step):
        def decimal_places(value):
            text = f"{float(value):.12f}".rstrip("0")
            return len(text.partition(".")[2])

        return min(12, max([decimal_places(value) for value in values] + [decimal_places(step)]))

    def _refined_neighbors(self, key, current):
        values = self.grid[key]
        if not self.continuous_refinement or not self._is_numeric_values(values):
            ordered = list(values)
            if current in ordered:
                index = ordered.index(current)
            else:
                index = min(range(len(ordered)), key=lambda i: abs(ordered[i] - current))
            return [
                ordered[neighbor_index]
                for neighbor_index in (index - 1, index + 1)
                if 0 <= neighbor_index < len(ordered)
            ]

        lower, upper = self._search_bounds(key)
        step = self._numeric_refinement_step(values)
        if step <= 0:
            return []
        precision = self._float_precision(values, step)
        neighbors = []
        guidance = self.mutation_guidance.get(key, {})
        preferred_direction = int(guidance.get("direction", 0) or 0)
        directions = [-1, 1]
        if preferred_direction in (-1, 1):
            directions.sort(key=lambda item: item != preferred_direction)
        step_multiplier = max(1, min(3, int(guidance.get("step_multiplier", 1) or 1)))
        for direction in directions:
            value = current + direction * step * step_multiplier
            value = max(lower, min(upper, value))
            if all(isinstance(item, int) and not isinstance(item, bool) for item in values):
                value = int(round(value))
            else:
                value = round(value, precision)
            if value != current and value not in neighbors:
                neighbors.append(value)
        return neighbors

    def _weighted_mutation_keys(self, count):
        available = list(self.mutable_keys)
        chosen = []
        while available and len(chosen) < count:
            weights = [self.parameter_importance.get(key, 1.0) for key in available]
            key = self.random.choices(available, weights=weights, k=1)[0]
            available.remove(key)
            chosen.append(key)
        return chosen

    def _mutate_key(self, candidate, key, prefer_local=True):
        values = self.grid[key]
        neighbors = self._refined_neighbors(key, candidate[key])
        if prefer_local and neighbors and self.random.random() < 0.85:
            guidance = self.mutation_guidance.get(key, {})
            confidence = max(0.0, min(1.0, float(guidance.get("confidence", 0.0))))
            preferred_direction = int(guidance.get("direction", 0) or 0)
            preferred = [
                value for value in neighbors
                if preferred_direction and (value - candidate[key]) * preferred_direction > 0
            ]
            if preferred and self.random.random() < 0.50 + 0.45 * confidence:
                candidate[key] = self.random.choice(preferred)
            else:
                candidate[key] = self.random.choice(neighbors)
        else:
            candidate[key] = self.random.choice(values)

    def _coupled_mutation_keys(self, selected):
        """Occasionally vary strategy-declared interactions together within scope."""
        selected = list(selected)
        module = self.strategy_adapter.module if self.strategy_adapter else None
        bundles = getattr(module, 'OPTIMIZER_MUTATION_BUNDLES', ())
        allowed = set(self.mutable_keys)
        for bundle in bundles:
            if set(selected).intersection(bundle) and self.random.random() < .35:
                selected.extend(key for key in bundle if key in allowed and key not in selected)
        # Learned pairs only affect new campaigns which explicitly supplied
        # evidence. Both members must be mutable in the current local scope.
        original = set(selected)
        for pair in self.parameter_interactions:
            fields = tuple(pair.get('parameters', ()))
            if len(fields) == 2 and set(fields).issubset(allowed) and original.intersection(fields):
                strength = max(0., min(1., float(pair.get('strength', 0.))))
                if self.random.random() < .25 + .5 * strength:
                    selected.extend(key for key in fields if key not in selected)
        return selected

    def _elite_choice(self, elites):
        # Rank weighting prevents one early lucky candidate from monopolizing search.
        weights = list(range(len(elites), 0, -1))
        return self.random.choices(elites, weights=weights, k=1)[0]

    def _guided_candidate(self, elites, progress=0.0, crossover_probability=0.20, wide=False):
        # Occasionally cross two good candidates, then mutate. Mutation becomes
        # narrower as the budget is consumed (exploration -> exploitation).
        parent = self._elite_choice(elites)
        candidate = self.project(parent['params'])
        if len(elites) > 1 and self.random.random() < crossover_probability:
            other = self.project(self._elite_choice(elites)['params'])
            side_choices = {side: self.random.random() < 0.5 for side in ('long', 'short')}
            for key in self.mutable_keys:
                # Preserve a parent's complete directional setup rather than
                # splicing incompatible MA periods and exit settings together.
                side = key.split('_', 1)[0]
                take_other = side_choices[side] if side in side_choices else self.random.random() < 0.5
                if take_other:
                    candidate[key] = other[key]

        max_mutations = max(2, round(math.sqrt(max(1, len(self.mutable_keys)))))
        mutation_count = max(1, round(max_mutations * (1.0 - 0.70 * progress)))
        mutation_count = min(len(self.mutable_keys), mutation_count)
        if wide:
            mutation_count = max(1, math.ceil(len(self.mutable_keys) * .35))
        for key in self._coupled_mutation_keys(self._weighted_mutation_keys(mutation_count)):
            if wide:
                self._wide_mutation(candidate, key)
            else:
                self._mutate_key(candidate, key, prefer_local=True)
        return candidate

    def _crossover_candidate(self, elites, progress=0.0):
        candidate = self._guided_candidate(
            elites, progress=progress, crossover_probability=1.0
        )
        return candidate

    def _queue_elite_neighbors(self, elites):
        """Queue deterministic one-step neighbors around the current elites."""
        for elite in elites:
            parent = self.project(elite['params'])
            ordered_keys = sorted(
                self.mutable_keys,
                key=lambda key: self.parameter_importance.get(key, 1.0),
                reverse=True,
            )
            for key in ordered_keys:
                current = parent[key]
                for neighbor in self._refined_neighbors(key, current):
                    candidate = dict(parent)
                    candidate[key] = neighbor
                    candidate = self._canonicalize(candidate)
                    signature = self._signature(candidate)
                    if (
                        signature not in self.seen
                        and signature not in self.local_queued
                        and is_valid_candidate({**self.validation_defaults, **candidate}, self.strategy_adapter)
                    ):
                        self.local_queue.append(candidate)
                        self.local_queued.add(signature)

    def generate(self, count, elites=None, progress=0.0, progress_label=None):
        candidates = []
        attempts = 0
        max_attempts = max(1000, count * 100)
        if elites:
            self._queue_elite_neighbors(elites)
        while len(candidates) < count and attempts < max_attempts:
            attempts += 1
            if not self.baseline_attempted:
                source = 'baseline'
                candidate = dict(self.baseline)
                self.baseline_attempted = True
            elif self.local_queue and self.random.random() < (0.35 + 0.50 * progress):
                source = 'neighbor'
                candidate = self.local_queue.pop(0)
                self.local_queued.discard(self._signature(candidate))
            elif elites and self.random.random() >= max(0.12, 0.40 * (1.0 - progress)):
                source = 'mutation'
                candidate = self._guided_candidate(elites, progress=progress)
            else:
                source = 'random'
                candidate = self._random_candidate()
            candidate = self._accept_generated(candidate, source)
            if candidate is None:
                continue
            candidates.append(candidate)
            if progress_label and (
                len(candidates) == count
                or len(candidates) % max(1, math.ceil(count / 20)) == 0
            ):
                _show_loading_progress(progress_label, len(candidates), count)
        return candidates

    def generate_random(self, count):
        """Reserve an explicit, reproducible global exploration share in Auto."""
        candidates = []
        for _ in range(max(1000, count * 200)):
            if len(candidates) >= count:
                break
            candidate = self._accept_generated(self._random_candidate(), 'random')
            if candidate is not None:
                candidates.append(candidate)
        return candidates

    def generate_auto(self, count, elites=None, progress_label=None, recovery=False):
        """Keep global exploration and coordinated large jumps in every cycle."""
        if not elites:
            return self.generate(count, progress_label=progress_label)
        if recovery:
            diverse = []
            distance = max(1, math.ceil(len(self.mutable_keys) * .20))
            for elite in elites[:50]:
                if all(sum(elite['params'].get(key) != parent['params'].get(key)
                           for key in self.mutable_keys) >= distance for parent in diverse):
                    diverse.append(elite)
                if len(diverse) >= 12:
                    break
            elites = diverse or elites[:1]
        self._queue_elite_neighbors(elites)
        candidates = []
        attempts = 0
        max_attempts = max(2000, count * 200)
        while len(candidates) < count and attempts < max_attempts:
            attempts += 1
            roll = self.random.random()
            if roll < (0.45 if recovery else 0.25):
                source = 'random'
                candidate = self._random_candidate()
            elif roll < (0.55 if recovery else 0.40):
                source = 'crossover'
                candidate = self._crossover_candidate(elites, progress=0.85)
            elif roll < (0.90 if recovery else 0.65):
                source = 'wide_mutation'
                candidate = self._guided_candidate(elites, wide=True)
            elif self.local_queue and self.random.random() < 0.50:
                source = 'neighbor'
                candidate = self.local_queue.pop(0)
                self.local_queued.discard(self._signature(candidate))
            else:
                source = 'mutation'
                candidate = self._guided_candidate(
                    elites, progress=0.85, crossover_probability=0.0
                )
            candidate = self._accept_generated(candidate, source)
            if candidate is None:
                continue
            candidates.append(candidate)
            if progress_label and (
                len(candidates) == count
                or len(candidates) % max(1, math.ceil(count / 20)) == 0
            ):
                _show_loading_progress(progress_label, len(candidates), count)
        return candidates
