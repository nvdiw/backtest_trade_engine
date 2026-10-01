"""Minimal author-owned configuration; no directional or staged capabilities."""
from pathlib import Path

CANONICAL_PARAMETER_DOMAINS = {'span': [1, 2, 3], 'active': [False, True]}
OPTIMIZER_PROFILE_SOURCES = {
    name: Path(__file__).with_name('author_' + name + '.json')
    for name in ('focused', 'full')
}


def build_strategy_config(tune=None):
    return {'span': 1, 'active': True, **(tune or {})}


def is_valid_candidate(params):
    return params.get('span', 1) in CANONICAL_PARAMETER_DOMAINS['span']


def canonicalize_candidate(params, baseline):
    return {**params, 'span': params['span'] if params['active'] else baseline['span']}
