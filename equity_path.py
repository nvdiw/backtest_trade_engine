"""Streaming time-under-water statistics; never changes the financial ledger."""
import math


class EquityPath:
    def __init__(self, balance):
        self.peak = float(balance)
        self.first = self.last = self.peak_time = None
        self.last_equity = None
        self.underwater = self.longest = self.area = self.elapsed = 0.
        self.last_depth = 0.
        self.marks = 0

    def observe(self, seconds, equity):
        if not math.isfinite(seconds) or not math.isfinite(equity):
            return
        if self.last is not None and seconds < self.last:
            raise ValueError('Equity observation clock moved backwards')
        if seconds == self.last and equity == self.last_equity:
            return
        if self.first is None:
            self.first = self.peak_time = seconds
        if self.last is not None:
            elapsed = seconds - self.last
            self.elapsed += elapsed
            # Left-continuous sampled equity: no future value fills past time.
            if self.last_depth > 1e-10:
                self.underwater += elapsed
                self.area += elapsed * self.last_depth
        if equity >= self.peak - max(1., abs(self.peak)) * 1e-12:
            if self.peak_time is not None and self.last_depth > 1e-10:
                self.longest = max(self.longest, seconds - self.peak_time)
            self.peak = max(self.peak, equity)
            self.peak_time = seconds
            depth = 0.
        else:
            depth = max(0., 100 * (self.peak - equity) / self.peak) if self.peak > 0 else 100.
            self.longest = max(self.longest, seconds - self.peak_time)
        self.last, self.last_depth = seconds, depth
        self.last_equity = equity
        self.marks += 1

    def summary(self):
        observed = self.marks >= 2 and self.elapsed > 0
        return dict(equity_path_observed=observed, equity_path_marks=self.marks,
            equity_path_model='sampled_close_left_continuous',
            drawdown_duration_days=self.longest / 86400 if observed else None,
            underwater_time_ratio=self.underwater / self.elapsed if observed else None,
            mean_underwater_depth_percent=self.area / self.elapsed if observed else None,
            unrecovered_drawdown_days=(max(0., self.last - self.peak_time) / 86400
                if observed and self.last_depth > 1e-10 else 0. if observed else None))
