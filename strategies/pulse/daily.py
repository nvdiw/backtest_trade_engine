"""Causal UTC-day controls and marked-to-market daily evidence for Pulse."""
from datetime import datetime, timezone
import statistics

DAY_NS = 86_400_000_000_000


class DailySession:
    def __init__(self, cfg, interval_ns):
        self.cfg, self.interval_ns = cfg, interval_ns
        self.day, self.row, self.rows = None, None, []

    def begin(self, timestamp_ns, previous_equity):
        day = int(timestamp_ns) // DAY_NS
        if day != self.day:
            if self.row is not None:
                self.rows.append(self.row)
            self.day = day
            self.row = dict(date=str(datetime.fromtimestamp(day * 86400, timezone.utc).date()),
                            start_equity=previous_equity, end_equity=previous_equity,
                            return_percent=0., minimum_return_percent=0., entries=0,
                            target_touched=False, blocked_reason=None, candles=0,
                            first_ns=int(timestamp_ns), last_ns=int(timestamp_ns))
        self.row['candles'] += 1
        self.row['last_ns'] = int(timestamp_ns)

    def observe(self, equity):
        row = self.row
        ret = 100 * (equity / row['start_equity'] - 1) if row['start_equity'] > 0 else 0.
        row.update(end_equity=equity, return_percent=ret,
                   minimum_return_percent=min(row['minimum_return_percent'], ret))
        if self.cfg.daily_profit_target_percent and ret >= self.cfg.daily_profit_target_percent:
            row['target_touched'] = True
            if self.cfg.stop_after_daily_target and row['blocked_reason'] is None:
                row['blocked_reason'] = 'daily_target_exit'
        if self.cfg.daily_loss_limit_percent and ret <= -self.cfg.daily_loss_limit_percent:
            row['blocked_reason'] = 'daily_loss_exit'
        return row['blocked_reason']

    def entry_block(self):
        if self.row['blocked_reason']:
            return self.row['blocked_reason']
        if self.cfg.max_entries_per_day and self.row['entries'] >= self.cfg.max_entries_per_day:
            return 'daily_entry_limit'
        return None

    def metrics(self):
        rows = [*self.rows, self.row] if self.row is not None else []
        clean = []
        for row in rows:
            complete = (row['first_ns'] % DAY_NS == 0
                        and (row['last_ns'] + self.interval_ns) % DAY_NS == 0
                        and row['candles'] * self.interval_ns == DAY_NS)
            clean.append({k: v for k, v in row.items() if not k.endswith('_ns')} | {'complete_day': complete})
        full = [row for row in clean if row['complete_day']]
        return dict(daily_results=clean, daily_observed_days=len(clean), daily_complete_days=len(full),
                    daily_profit_target_percent=self.cfg.daily_profit_target_percent,
                    daily_target_close_ratio=(sum(r['return_percent'] >= self.cfg.daily_profit_target_percent for r in full) / len(full)
                                              if full and self.cfg.daily_profit_target_percent else None),
                    daily_positive_ratio=sum(r['return_percent'] > 0 for r in full)/len(full) if full else None,
                    daily_average_return_percent=statistics.fmean(r['return_percent'] for r in full) if full else None,
                    daily_median_return_percent=statistics.median(r['return_percent'] for r in full) if full else None,
                    daily_average_entries=statistics.fmean(r['entries'] for r in full) if full else None,
                    daily_activity_in_range_ratio=sum(self.cfg.activity_min_entries_per_day <= r['entries'] <= self.cfg.activity_max_entries_per_day
                                                      for r in full)/len(full) if full else None,
                    daily_metrics_scope='UTC marked-to-market, modeled costs; ratios use complete observed days including no-trade days')
