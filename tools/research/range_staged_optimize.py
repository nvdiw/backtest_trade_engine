"""Public optimizer entry point with a presentation-only numeric adapter.

The existing analytics scatter table can mix serialized '-inf' and numbers.
Normalize only that presentation column; search, accounting, persisted results
and rankings still run through optimize.main without modification.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main():
    import numpy as np
    import pandas as pd
    import analytics_dashboard
    import optimize

    original = analytics_dashboard.chart_tables

    def typed_tables(snapshot):
        tables = original(snapshot)
        if 'candidate_risk_reward' not in tables:
            return tables
        points = tables['candidate_risk_reward'].copy()
        if 'objective_score' in points:
            points['objective_score'] = pd.to_numeric(
                points['objective_score'], errors='coerce').replace(
                    [np.inf, -np.inf], np.nan)
        tables['candidate_risk_reward'] = points
        return tables

    analytics_dashboard.chart_tables = typed_tables
    try:
        return optimize.main()
    finally:
        analytics_dashboard.chart_tables = original


if __name__ == '__main__':
    main()
