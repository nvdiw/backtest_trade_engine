"""Presentation and archive policy, independent of optimizer economics."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ReportOptions:
    mode: str = 'auto'
    row_limit: int = 5000
    deep_analysis: bool = False

    def __post_init__(self):
        if self.mode not in ('auto', 'summary', 'full') or self.row_limit < 1:
            raise ValueError('Report mode must be auto, summary or full; row limit must be positive')

    def compact(self, directory):
        from pathlib import Path
        from optimization_persistence import read_json
        if self.mode != 'auto':
            return self.mode == 'summary'
        state = read_json(Path(directory)/'auto_state.json', {})
        if state:
            return state.get('total_evaluations', 0) > 25000
        summary = read_json(Path(directory)/'optimization_summary.json', {})
        return summary.get('completed_tests', 0) > 25000
