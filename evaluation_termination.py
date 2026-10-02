"""Opt-in evaluation risk policy; account drawdown remains execution-owned."""
from contextvars import ContextVar
from dataclasses import dataclass
import math

DEFAULT_MAX_DRAWDOWN_TERMINATION_LIMIT = 45.0
_current_policy = ContextVar('evaluation_termination_policy', default=None)


@dataclass(frozen=True, slots=True)
class EvaluationTerminationPolicy:
    max_drawdown_limit: float = DEFAULT_MAX_DRAWDOWN_TERMINATION_LIMIT
    early_termination: bool = True

    def __post_init__(self):
        if not math.isfinite(self.max_drawdown_limit) or self.max_drawdown_limit <= 0:
            raise ValueError('Termination drawdown limit must be finite and positive')


@dataclass(slots=True)
class EvaluationTerminationState:
    policy: EvaluationTerminationPolicy
    observed_max_drawdown: float | None = None
    termination_bar: int | None = None
    termination_timestamp: object = None

    def observe(self, drawdown, bar, timestamp):
        if self.termination_bar is None and abs(drawdown) > self.policy.max_drawdown_limit:
            self.observed_max_drawdown = float(drawdown)
            self.termination_bar, self.termination_timestamp = bar, timestamp
        return self.termination_bar is not None and self.policy.early_termination

    def metadata(self, processed, available, *, censored):
        return dict(evaluation_status='EARLY_REJECTED' if censored else 'HARD_REJECTED',
            termination_reason='MAX_DRAWDOWN_LIMIT',
            termination_threshold=self.policy.max_drawdown_limit,
            observed_max_drawdown=self.observed_max_drawdown,
            termination_bar=self.termination_bar, termination_timestamp=str(self.termination_timestamp),
            processed_bars=processed, total_available_bars=available,
            evaluation_censored=censored)


def current_policy():
    return _current_policy.get()


def set_policy(limit=None):
    return _current_policy.set(EvaluationTerminationPolicy(limit) if limit is not None else None)


def reset_policy(token):
    _current_policy.reset(token)


def hard_rejected(record):
    if not isinstance(record, dict):
        return False
    return (record.get('evaluation_status') in ('EARLY_REJECTED', 'HARD_REJECTED')
            or hard_rejected(record.get('result'))
            or any(hard_rejected(metrics) for metrics in (record.get('stage_metrics') or {}).values()))


def validate_termination_metadata(result):
    """Partial native results carry their own portable, strict completion contract."""
    try:
        threshold, observed = result['termination_threshold'], result['observed_max_drawdown']
        bar, processed, available = (result[key] for key in
            ('termination_bar', 'processed_bars', 'total_available_bars'))
        valid = (result['termination_reason'] == 'MAX_DRAWDOWN_LIMIT'
            and math.isfinite(threshold) and threshold > 0 and math.isfinite(observed)
            and abs(observed) > threshold
            and all(type(value) is int for value in (bar, processed, available))
            and 0 <= bar < processed <= available
            and isinstance(result['termination_timestamp'], str) and bool(result['termination_timestamp'])
            and result['evaluation_censored'] is (result['evaluation_status'] == 'EARLY_REJECTED')
            and (result['evaluation_censored'] or processed == available))
    except (KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError('Invalid saved evaluation termination metadata')


def restore_policy(args, config):
    saved = config.get('max_drawdown_termination_limit')
    requested = getattr(args, 'max_drawdown_termination_limit', None)
    if requested is not None and requested != saved:
        raise ValueError('Termination policy differs from checkpoint; use a new/evolution campaign')
    args.max_drawdown_termination_limit = saved
    set_policy(saved)


class EvaluationStopped(Exception):
    pass
