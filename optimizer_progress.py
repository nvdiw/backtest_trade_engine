"""Small console progress renderer shared by optimizer components."""

from collections import Counter

from optimization_ranking import number, rejection_reasons


class StageProgress:
    """Incremental display evidence only; never supplies selection candidates.

    Best observed means highest finite net return among successful evaluations,
    including rejected results. Best eligible uses the existing normalized score.
    Replayed checkpoint rows are counted once on construction by the caller.
    """

    def __init__(self, minimum_trades, maximum_drawdown, base_params=None):
        self.minimum_trades = minimum_trades
        self.maximum_drawdown = maximum_drawdown
        self.base_params = base_params or {}
        self.eligible = self.rejected = self.errors = 0
        self.reasons = Counter()
        self.best_observed = self.best_eligible = self.current = None

    def observe(self, record):
        result = record.get('result') or {}
        params = {**self.base_params, **record.get('params', {})}
        row = {**result, **{key: params[key] for key in ('enable_long', 'enable_short') if key in params},
               'required_trades': self.minimum_trades,
               'required_directional_trades': record.get('required_directional_trades'),
               'maximum_allowed_drawdown': self.maximum_drawdown,
               'objective_score': record.get('objective_score'), 'error': record.get('error')}
        eligible = number(record.get('objective_score')) is not None and not record.get('error')
        reasons = rejection_reasons(row, {}) if not eligible else []
        observation = dict(record=record, reasons=reasons, eligible=eligible)
        self.current = observation
        if record.get('error'):
            self.errors += 1
            return
        if eligible:
            self.eligible += 1
            score = self._selection_score(record)
            if self.best_eligible is None or score > self._selection_score(self.best_eligible['record']):
                self.best_eligible = observation
        else:
            self.rejected += 1
            self.reasons[reasons[0]] += 1
        net_return = number(result.get('total_profit_percent'))
        if net_return is not None and (self.best_observed is None or net_return > number(
                self.best_observed['record']['result'].get('total_profit_percent'))):
            self.best_observed = observation

    @staticmethod
    def _selection_score(record):
        return number(record.get('time_normalized_score'), number(record.get('objective_score')))

    def _describe(self, observation):
        if observation is None:
            return 'none'
        record = observation['record']
        result = record.get('result') or {}
        def show(key, suffix='', precision=2):
            value = number(result.get(key))
            return 'unavailable' if value is None else f'{value:.{precision}f}{suffix}'
        if record.get('error'):
            status = 'ERROR: ' + ' '.join(str(record['error']).split())[:160]
        else:
            status = 'ELIGIBLE' if observation['eligible'] else 'REJECTED(' + ','.join(observation['reasons']) + ')'
        directional = number(record.get('required_directional_trades'), 0)
        side_counts = (f" long={show('long_trades', precision=0)} short={show('short_trades', precision=0)}"
                       f" min_per_enabled_side={directional:g}" if directional else '')
        return (f"{record.get('candidate_id')} return={show('total_profit_percent', '%')} "
                f"raw_score={show('score', precision=4)} "
                f"trades={show('closed_trades', precision=0)}/{self.minimum_trades} "
                f"DD={show('maximum_drawdown', '%')}{side_counts} status={status}")

    def render(self, completed, total, speed, elapsed, eta):
        lines = [f'  [{completed:,}/{total:,}] eligible={self.eligible} rejected={self.rejected} errors={self.errors} | '
                 f'{speed:.2f} tests/s | elapsed={elapsed:.1f}s eta={eta:.1f}s',
                 '    current: ' + self._describe(self.current),
                 '    best_observed_by_return: ' + self._describe(self.best_observed)]
        if self.best_eligible is None:
            lines.append('    best_eligible: none (no candidate has passed the stage gates)')
        else:
            best = self.best_eligible['record']
            lines.append(f"    best_eligible: {best['candidate_id']} objective_score={number(best['objective_score']):.4f} "
                         f"normalized_score={self._selection_score(best):.4f}")
        if self.reasons:
            lines.append('    rejected_by_primary_reason: ' + ', '.join(
                f'{reason}={count}' for reason, count in self.reasons.most_common()))
        return '\n'.join(lines)


def _show_loading_progress(label, completed, total):
    """Render one in-place startup progress line for potentially large histories."""
    if total < 5:
        return
    percent = 100.0 * completed / max(1, total)
    end = "\n" if completed >= total else ""
    print(
        f"\r{label}: {percent:6.2f}% ({completed:,}/{total:,})",
        end=end,
        flush=True,
    )
