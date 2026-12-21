"""Strategy-owned presentation requests; the renderer knows no strategy names."""
from dataclasses import dataclass, field
from typing import Literal, Mapping, Sequence
from collections.abc import Mapping as MappingABC


def execution_details(result):
    """Detach fill details; account histories belong to equity/summary, once.

    Legacy receipts also carry the entire ledger. Retaining it per fill makes
    multi-year chart evidence grow with candles multiplied by closed trades.
    Preserve costs, PnL, balances, sizing and custom structured fill fields.
    """
    def detached(value):
        if isinstance(value, MappingABC):
            return {key: detached(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [detached(item) for item in value]
        return value
    return {key: detached(value) for key, value in (result or {}).items()
            if key not in ('equity_curve', 'profits_lst')}


def chart_events(events):
    """Also protect third-party/previously saved bundles at publication time."""
    return [{**event, **({'result': execution_details(event['result'])}
                        if 'result' in event else {})} for event in events]


@dataclass(frozen=True)
class ChartPanel:
    title: str
    series: Mapping[str, Sequence]
    limits: tuple[float, float] | None = None
    series_styles: Mapping[str, Literal['points', 'dashed']] = field(default_factory=dict)
    description: str = ''
    trade_scores: bool = False


@dataclass(frozen=True)
class ChartSpec:
    overlays: Mapping[str, Sequence] = field(default_factory=dict)
    panels: tuple[ChartPanel, ...] = ()
    signals: Mapping[str, Sequence] = field(default_factory=dict)
    notes: str = ''
    decision_report: bool = False
    signal_reviews: tuple[Mapping, ...] = ()
    comparison: Mapping = field(default_factory=dict)


def scored_decision(kind, label, score, threshold, components):
    """Describe the score that caused a recorded intent."""
    return dict(kind=kind, label=label, score=score, threshold=threshold,
                components=[dict(code=code, label=text, points=points)
                            for code, text, points in components])


def rule_decision(kind, label, rules=()):
    return dict(kind=kind, label=label,
                components=[dict(code=code, label=text) for code, text in rules])
