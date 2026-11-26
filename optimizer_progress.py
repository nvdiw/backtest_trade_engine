"""Small console progress renderer shared by optimizer components."""

from collections import Counter, deque
import sys
import re

from optimization_ranking import number, rejection_reasons


def log_date(value):
    """Short display only; persisted timestamps and range bounds stay exact."""
    match = re.search(r'\d{4}-\d{2}-\d{2}', str(value or ''))
    return match.group() if match else str(value) if value is not None else '-'


def log_time(value):
    match = re.search(r'\d{2}:\d{2}:\d{2}', str(value or ''))
    return match.group() if match else '-'


def log_backtest_bound(value):
    """Keep dates compact, retaining intraday precision when it is relevant."""
    date = log_date(value)
    match = re.search(r'[T ](\d{2}:\d{2})(?::(\d{2})(\.\d+)?)?', str(value or ''))
    if not match or not any(digit != '0' for digit in re.findall(r'\d', match.group(0))):
        return date
    clock = match.group(1)
    if match.group(2) and (match.group(2) != '00' or match.group(3)):
        clock += ':' + match.group(2) + (match.group(3) or '')
    return f'{date} {clock}'


class StageProgress:
    """Incremental display evidence only; never supplies selection candidates.

    Best observed means highest finite net return among successful evaluations,
    including rejected results. Best eligible uses the existing normalized score.
    Replayed checkpoint rows are counted once on construction by the caller.
    """

    def __init__(self, minimum_trades, maximum_drawdown, base_params=None, start=None, end=None,
                 *, candidate_rank=None):
        self.start, self.end = start, end
        self.best_score = None
        self.minimum_trades = minimum_trades
        self.maximum_drawdown = maximum_drawdown
        self.candidate_rank = candidate_rank
        self.base_params = base_params or {}
        self.eligible = self.rejected = self.errors = 0
        self.profitable = self.losing = self.flat = 0
        self.reasons = Counter()
        self.best_observed = self.best_eligible = self.current = None
        self._rate_samples = deque(maxlen=4)

    def recent_rate(self, processed, elapsed):
        """Stage-local rolling display rate; never influences search decisions."""
        self._rate_samples.append((processed, elapsed))
        first_count, first_elapsed = self._rate_samples[0]
        span = elapsed-first_elapsed
        if len(self._rate_samples)>1 and span>0:
            return (processed-first_count)/span
        return processed/elapsed if elapsed>0 else 0.

    def observe(self, record):
        result = record.get('result') or {}
        params = {**self.base_params, **record.get('params', {})}
        row = {**result, **{key: params[key] for key in ('enable_long', 'enable_short') if key in params},
               'required_trades': self.minimum_trades,
               'required_directional_trades': record.get('required_directional_trades'),
               'maximum_allowed_drawdown': self.maximum_drawdown,
               'objective_score': record.get('objective_score'), 'error': record.get('error')}
        eligible = number(record.get('objective_score')) is not None and self._selection_score(record) is not None
        reasons = rejection_reasons(row, {}) if not eligible else []
        observation = dict(record=record, reasons=reasons, eligible=eligible)
        self.current = observation
        if record.get('error'):
            self.errors += 1
            return
        if eligible:
            self.eligible += 1
            from strategy_scoring import selection_key
            rank = self.candidate_rank or (
                lambda row: selection_key(row.get('result'), search_score=self._selection_score(row)))
            if self.best_eligible is None or rank(record) > rank(self.best_eligible['record']):
                self.best_eligible = observation
        else:
            self.rejected += 1
            self.reasons[reasons[0]] += 1
        raw_score = number(result.get('score'))
        if raw_score is not None and (self.best_score is None or raw_score > number(
                self.best_score['record']['result'].get('score'))):
            self.best_score = observation
        net_return = number(result.get('total_profit_percent'))
        if net_return is not None:
            self.profitable += net_return > 0
            self.losing += net_return < 0
            self.flat += net_return == 0
        if net_return is not None and (self.best_observed is None or net_return > number(
                self.best_observed['record']['result'].get('total_profit_percent'))):
            self.best_observed = observation

    @staticmethod
    def _selection_score(record):
        from optimizer_learning import _record_comparable_score
        return _record_comparable_score(record)

    @staticmethod
    def _metric(observation, key, percent=False):
        result = (observation['record'].get('result') or {}) if observation else {}
        if observation and observation['record'].get('error'):
            return '-'
        value = number(result.get(key))
        if value is None:
            return '-'
        return f'{value:+.2f}%' if percent else f'{value:.4f}'

    @staticmethod
    def _identity(observation):
        return str(observation['record'].get('candidate_id', '-')) if observation else '-'

    def _status(self, observation):
        if not observation:
            return 'none'
        record = observation['record']
        if record.get('error'):
            return 'ERROR: ' + ' '.join(str(record['error']).split())[:160]
        return 'ELIGIBLE' if observation['eligible'] else 'REJECTED: ' + ', '.join(observation['reasons'])

    def _scoreboard(self):
        label = 'Raw Score' if self.candidate_rank else 'Score'
        return [
            f"  {f'Current {label}':<14}: {self._metric(self.current, 'score'):>12}  |  Current Profit : {self._metric(self.current, 'total_profit_percent', True):>12}",
            f"  {f'Best {label}':<14}: {self._metric(self.best_score, 'score'):>12}  |  Best Profit    : {self._metric(self.best_observed, 'total_profit_percent', True):>12}",
        ]

    def render(self, completed, total, speed, elapsed, eta, workers=None, reused=None):
        resources = (f' | workers={workers}' if workers is not None else '') + (f' | reused={reused}' if reused is not None else '')
        best_score_label = 'Raw Score' if self.candidate_rank else 'Score'
        eligible_score = self._metric(self.best_eligible, 'score')
        eligible_label = 'Score'
        if self.candidate_rank:
            score = self._selection_score(self.best_eligible['record']) if self.best_eligible else None
            eligible_score = f'{score:.4f}' if score is not None else '-'
            eligible_label = 'Stability score'
        lines = ([self.render_test(completed, total)] if self.current else []) + [
                 f'  SUMMARY [{completed:,}/{total:,}] | {speed:.2f} tests/s | {speed*60:.1f} candidates/min | elapsed={elapsed:.1f}s | ETA={eta:.0f}s{resources}',
                 f'  eligible={self.eligible} rejected={self.rejected} errors={self.errors} | '
                 f'PROFIT={self.profitable} LOSS={self.losing} FLAT={self.flat}',
                 f'  Best {best_score_label} test: {self._identity(self.best_score)} | {self._status(self.best_score)}',
                 f'  Best Profit test: {self._identity(self.best_observed)} | {self._status(self.best_observed)}',
                 f'  Best Eligible: {self._identity(self.best_eligible)} | '
                 f"{eligible_label} {eligible_score} | Profit {self._metric(self.best_eligible, 'total_profit_percent', True)}"]
        if self.current and self.current['record'].get('error'):
            lines.append('  ' + self._status(self.current))
        if self.reasons:
            lines.append('  Rejections: ' + ', '.join(
                f'{reason}={count}' for reason, count in self.reasons.most_common()))
        return '\n'.join(lines)

    def render_test(self, completed, total):
        record = self.current['record']
        result = (record.get('result') or {}) if not record.get('error') else {}
        value = number(result.get('total_profit_percent')) if not record.get('error') else None
        outcome = ('ERROR' if record.get('error') else 'UNKNOWN' if value is None else
                   'PROFIT' if value > 0 else 'LOSS' if value < 0 else 'FLAT')
        cash = number(result.get('total_profit'))
        cash_text = f' | Net {cash:+.2f} $' if cash is not None else ''
        dd = number(result.get('maximum_drawdown'))
        dd_text = f'{abs(dd):.2f}%' if dd is not None else '-'
        start = result.get('backtest_start') or (self.start if self.start is not None else record.get('range_start'))
        end = result.get('backtest_end_exclusive') or (self.end if self.end is not None else record.get('range_end'))
        return '\n'.join([
            f"[{completed:,}/{total:,}] Test {record.get('candidate_id')} | {outcome} | {self._status(self.current)}",
            f"  Backtest Start: {log_backtest_bound(start)}  |  Backtest End: {log_backtest_bound(end)} (exclusive)",
            *self._scoreboard(),
            f"  Trades: {result.get('closed_trades', '-')} / {self.minimum_trades} | DD: {dd_text}{cash_text}",
            f"  Run (UTC): {log_time(record.get('evaluation_started_at'))} -> {log_time(record.get('evaluation_finished_at'))} | Duration {record.get('duration', 0):.3f}s",
            '-' * 72,
        ])


def _show_loading_progress(label, completed, total):
    """Render one in-place startup progress line for potentially large histories."""
    if total < 5:
        return
    if not sys.stdout.isatty() and completed < total:
        return
    percent = 100.0 * completed / max(1, total)
    end = "\n" if completed >= total else ""
    prefix = '\r' if sys.stdout.isatty() else ''
    print(
        f"{prefix}{label}: {percent:6.2f}% ({completed:,}/{total:,})",
        end=end,
        flush=True,
    )
