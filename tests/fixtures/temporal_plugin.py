"""Synthetic parameter-only fixture for generic temporal evidence tests."""
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parents[2] / 'data_candle/btc_1m_data_2025_to_2026.csv'
TIMEFRAME = '1m'
CANONICAL_PARAMETER_DOMAINS = {'allocation': [i / 100 for i in range(1, 101)]}
PARAMETER_PROFILES = {'focused': {'allocation': [.1, .2]}}


def build_strategy_config(tune=None):
    return {'allocation': .1, **dict(tune or {})}


def run(tune=None, start=0, end='latest', **options):
    raise AssertionError('Temporal tests must supply their synthetic evaluation worker')
