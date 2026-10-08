"""Parent-only reporting events. No optimizer RNG, result or checkpoint writes."""
from contextlib import contextmanager
from collections import deque
import json
import math
import os
import shutil
from pathlib import Path
import sys
import threading
import time


def duration(seconds):
    if seconds is None or not math.isfinite(seconds):
        return 'calculating...'
    seconds = max(0., seconds)
    if seconds < 60:
        return f'{seconds:.1f}s'
    whole = int(seconds)
    return (f'{whole//3600:02}:{whole//60%60:02}:{whole%60:02}' if whole >= 3600
            else f'{whole//60:02}:{whole%60:02}')


class LiveProgress:
    """In-place NORMAL TTY status, bounded newline fallback, full JSONL events.

    Heartbeats explicitly describe elapsed time, never invented percentages or
    worker activity. Optional JSONL contains display events only, not results.
    """
    def __init__(self, enabled=True, mode='normal', stream=None, clock=None,
                 interval=5., heartbeat_interval=15., events_path=None, color='auto'):
        if color not in ('auto', 'always', 'never'):
            raise ValueError('color must be auto, always or never')
        self.color = color
        self.enabled, self.mode = enabled, mode
        self.stream = stream if stream is not None else sys.stdout
        self.clock = clock or time.perf_counter
        self.started = self.clock()
        self.interval, self.heartbeat_interval = interval, heartbeat_interval
        self.events_path = Path(events_path) if events_path else None
        self.lock = threading.RLock()
        self.label = None
        self.phase_started = self.started
        self.last_print = self.started
        self.samples = deque(maxlen=32)
        self.history = []
        self.failure_reported = False
        self._lines = 0
        self._status = None
        self._displayed_best = None
        self.displayed_bests = 0
        self._sheet_count = 0

    @property
    def interactive(self):
        return self.mode == 'normal' and bool(getattr(self.stream, 'isatty', lambda: False)())

    def clear_status(self):
        if self._lines:
            self.stream.write(f'\x1b[{self._lines}F\x1b[J')
            self._lines = 0

    def styled(self, text, kind):
        use_color = self.color == 'always' or (self.color == 'auto' and
                    'NO_COLOR' not in os.environ and os.environ.get('TERM') != 'dumb' and
                    bool(getattr(self.stream, 'isatty', lambda: False)()))
        if not use_color:
            return text
        # Milestones stand out from best candidates; keep their metric tail plain.
        codes = {
            'ERROR': '1;91', 'FAILED': '1;91', 'INTERRUPTED': '1;91',
            'WARNING': '1;93', 'NEW_BEST': '1;92',
            'STAGE_STARTED': '1;94', 'RUN_STARTED': '1;94',
            'PHASE_STARTED': '94', 'WORKER_INITIALIZATION': '94',
            'HEARTBEAT': '90', 'SAMPLE': '0', 'PROGRESS': '36',
        }
        code = codes.get(kind, '1;95' if kind.endswith('COMPLETED') else '0')
        if kind.endswith('COMPLETED') or kind in ('STAGE_STARTED', 'RUN_STARTED'):
            heading, separator, details = text.partition(' | ')
            return f'\x1b[{code}m{heading}\x1b[0m{separator}{details}'
        return f'\x1b[{code}m{text}\x1b[0m'

    def status(self, text):
        if not self.enabled:
            return
        with self.lock:
            self._status = text
            if self.interactive:
                self.clear_status()
                # Clip status lines to keep cursor movement correct in narrow
                # terminals; complete, unabridged text remains in JSONL.
                width = max(2, shutil.get_terminal_size(fallback=(120, 24)).columns)-1
                visible = '\n'.join(line[:width] for line in text.splitlines())
                self.stream.write(self.styled(visible, 'PROGRESS')+'\n')
                self._lines = len(visible.splitlines())
                self.stream.flush()

    def emit(self, kind, text, **fields):
        with self.lock:
            event = {'type':kind, 'elapsed_seconds':self.clock()-self.started, **fields}
            self.record_event(event, text)
            if not self.enabled:
                return
            transient = kind in ('PROGRESS', 'HEARTBEAT', 'PHASE_STARTED') and self.interactive
            if transient:
                if kind == 'HEARTBEAT' and self._status:
                    text = self._status.split('\nStatus:')[0] + '\nStatus: '+text
                self.status(text)
            else:
                self.clear_status()
                display_kind = 'INTERRUPTED' if fields.get('interrupted') else kind
                print(self.styled(text, display_kind), file=self.stream, flush=True)
                if kind.endswith('COMPLETED'):
                    self._status = None
                elif self.interactive and self._status:
                    self.status(self._status)

    def record_event(self, event, text):
        with self.lock:
            if self.events_path:
                try:
                    self.events_path.parent.mkdir(parents=True, exist_ok=True)
                    with self.events_path.open('a', encoding='utf-8') as handle:
                        handle.write(json.dumps({'schema_version': 1,
                            'log_id': str(self.events_path.resolve()), 'phase': self.label,
                            **event, 'text': text}, allow_nan=False, default=str)+'\n')
                except (OSError, ValueError) as error:
                    if not self.failure_reported:
                        print(f'WARNING: runtime event log unavailable: {error}', file=sys.stderr, flush=True)
                        self.failure_reported = True

    def phase(self, label):
        with self.lock:
            self.label, self.phase_started = label, self.clock()
            text = f'{label}...'
            if label.startswith('Writing sheet:'):
                self._sheet_count += 1
                if self.mode == 'normal' and not self.interactive and self._sheet_count % 5 and 'All Results' not in label:
                    self.record_event(dict(type='PHASE_STARTED', phase=label,
                                          elapsed_seconds=self.clock()-self.started), text)
                    return
                text = f'Writing workbook | {self._sheet_count} sheets | {label}'
            self.emit('PHASE_STARTED', text, phase=label)

    def progress(self, label, completed, total=None, force=False, **fields):
        if not self.enabled and not self.events_path:
            return
        now = self.clock()
        with self.lock:
            if label != self.label:
                self.phase(label)
                self.samples.clear()
            self.samples.append((completed, now))
            if not force and completed != total and now-self.last_print < self.interval:
                return
            first, began = self.samples[0]
            rate = (completed-first)/(now-began) if now > began and completed > first else None
            eta = (total-completed)/rate if total is not None and rate else None
            count = f'{completed:,}' if total is None else f'{completed:,}/{total:,} ({100*completed/max(1,total):.1f}%)'
            speed = f' | {rate:.2f}/s | ETA {duration(eta)}' if rate and total is not None else ''
            text = f'[{label}] {count}{speed}'
            if self.interactive and total is not None:
                filled = int(24*min(completed,total)/max(1,total))
                text += f'\n[{"#"*filled}{"-"*(24-filled)}]'
            self.emit('PROGRESS', text, phase=label,
                      completed=completed, total=total, rate=rate, eta_seconds=eta, **fields)
            self.last_print = now

    @contextmanager
    def watch(self):
        stop = threading.Event()
        def heartbeat():
            while not stop.wait(self.heartbeat_interval):
                with self.lock:
                    if self.label:
                        self.emit('HEARTBEAT', f'[{self.label}] working | elapsed {duration(self.clock()-self.phase_started)}',
                                  phase=self.label)
        thread = None
        if self.enabled or self.events_path:
            thread = threading.Thread(target=heartbeat, daemon=True, name='reporting-heartbeat')
            thread.start()
        try:
            yield self
        finally:
            stop.set()
            if thread:
                thread.join()

    def new_best(self, record, score, completed, stage):
        result = record.get('result') or {}
        event = dict(candidate_id=record.get('candidate_id'), stage=stage,
                     evaluation_index=completed, score=score,
                     elapsed_seconds=self.clock()-self.started,
                     profit=result.get('total_profit_percent'), drawdown=result.get('maximum_drawdown'))
        event = {key: (None if isinstance(value,float) and not math.isfinite(value) else value)
                 for key,value in event.items()}
        self.history.append(event)
        metrics = ' | '.join(f'{label} {result[key]:+.2f}%' for label,key in
                            [('profit','total_profit_percent'),('DD','maximum_drawdown')]
                            if isinstance(result.get(key),(int,float)) and math.isfinite(result[key]))
        text = f'NEW BEST [{stage}] {record.get("candidate_id")} | comparable score {score:.2f}' + (' | '+metrics if metrics else '')
        previous = self._displayed_best
        meaningful = (previous is None or previous['stage'] != stage or
                      score-previous['score'] >= .02*max(abs(previous['score']), 1e-12) or
                      completed-previous['evaluation_index'] >= 50 or
                      event['elapsed_seconds']-previous['elapsed_seconds'] >= 10)
        if self.mode != 'normal' or meaningful:
            self.emit('NEW_BEST', text, **event)
            self._displayed_best = event
            self.displayed_bests += 1
        else:
            self.record_event(dict(type='NEW_BEST', displayed=False, **event), text)

    @staticmethod
    def sample_due(completed, total):
        return completed % max(1, math.ceil(total/10)) == 0


class StageConsole:
    """Observe completed parent results; production supplies the best decision."""
    def __init__(self, args, stage, total, reused, workers, clock=None):
        self.clock = clock or time.perf_counter
        self.started = self.clock()
        self.last = self.started
        self.last_count = reused
        self.stage, self.total, self.reused, self.workers = stage, total, reused, workers
        self.interval = getattr(args, 'log_every', 10)
        mode = 'debug' if getattr(args, 'debug_optimize', False) else 'verbose' if getattr(args, 'verbose_optimize', False) else 'normal'
        self.live = LiveProgress(enabled=bool(self.interval), mode=mode, clock=self.clock,
                                 events_path=getattr(args, 'runtime_events', None))
        self.rates = deque([(0, self.started)], maxlen=128)
        self.best_score = None
        self.best_record = None
        self.errors = 0
        self.stage_counts = {}
        self._weak_sample = None
        self._strong_samples = []
        self.live.emit('STAGE_STARTED', f'{stage.upper()} | {reused:,} restored | '
                       f'{total-reused:,} remaining', stage=stage, completed=reused, total=total,
                       workers_configured=workers)
        if self.live.interactive:
            self.live.status(f'MAGNAL OPTIMIZER | {stage.upper()}\nProgress {reused:,}/{total:,}\n'
                             f'Workers {workers} configured | Reused {reused} | Errors 0\nStatus: waiting for workers...')

    def completed(self, record, count, evidence, is_new_best, score):
        if not self.live.enabled and not self.live.events_path and not record.get('error'):
            return
        self.live.record_event(dict(type='EVALUATION_COMPLETED', stage=self.stage,
            candidate_id=record.get('candidate_id'), evaluation_index=count,
            score=score if score is not None and math.isfinite(score) else None,
            error=str(record['error']) if record.get('error') else None,
            elapsed_seconds=self.clock()-self.live.started),
            f'Evaluation {count}/{self.total}: {record.get("candidate_id")}')
        now = self.clock()
        self.stage_counts = dict(eligible=evidence.eligible,rejected=evidence.rejected,errors=evidence.errors)
        if score is not None and math.isfinite(score) and not record.get('error'):
            if self._weak_sample is None or score < self._weak_sample[0]:
                self._weak_sample = (score,record)
            self._strong_samples = sorted([*self._strong_samples,(score,record)],
                                          key=lambda item:item[0],reverse=True)[:2]
        processed = count-self.reused
        self.rates.append((processed, now))
        while len(self.rates)>2 and now-self.rates[1][1] > 30:
            self.rates.popleft()
        if record.get('error'):
            self.errors += 1
            # Errors remain visible even with progress disabled.
            self.live.clear_status()
            LiveProgress(stream=sys.stderr, events_path=self.live.events_path, clock=self.clock).emit(
                'ERROR', f'ERROR [{self.stage}] {record.get("candidate_id")}: {str(record["error"])[:300]}',
                stage=self.stage, candidate_id=record.get('candidate_id'), error=str(record['error']))
            if self.live.interactive and self.live._status:
                self.live.status(self.live._status)
        if is_new_best and score is not None and math.isfinite(score) and not record.get('error') and (
                self.best_score is None or score > self.best_score):
            self.best_score = score
            self.best_record = record
            self.live.new_best(record, score, count, self.stage)
        # Detailed cadences belong to VERBOSE/DEBUG. The production checkpoint
        # cadence remains untouched even when NORMAL suppresses console lines.
        if self.live.mode != 'normal' and 0 < self.interval <= 5:
            if count % self.interval == 0 or count == self.total:
                first, began = self.rates[0]
                speed = (processed-first)/(now-began) if now>began else 0.
                eta = (self.total-count)/speed if speed else 0.
                self.live.emit('PROGRESS', evidence.render(count,self.total,speed,now-self.started,eta,
                    workers=self.workers,reused=self.reused),stage=self.stage,completed=count,total=self.total)
            return
        if self.live.mode == 'normal' and count in {max(1, self.total//3), max(1, 2*self.total//3), self.total} and self.total >= 100:
            sampled,kind = record,'ordinary'
            if count == 2*self.total//3 and self._weak_sample:
                sampled,kind = self._weak_sample[1],'weak observed'
            elif count == self.total and len(self._strong_samples)>1:
                sampled,kind = self._strong_samples[1][1],'strong non-best'
            result = sampled.get('result') or {}
            metrics = ' | '.join(f'{key}={result[key]}' for key in ('score','total_profit_percent','maximum_drawdown','closed_trades') if key in result)
            self.live.emit('SAMPLE', f'SAMPLE {sampled.get("candidate_id")} ({kind}) | {metrics} | promotion=not yet known',
                           stage=self.stage,candidate_id=sampled.get('candidate_id'),sample_kind=kind)
        elif self.live.mode != 'normal' and self.live.sample_due(count, self.total):
            self.live.emit('SAMPLE', 'SAMPLE '+evidence.render_test(count, self.total), stage=self.stage,
                           candidate_id=record.get('candidate_id'))
        due = (count==self.total or (self.live.mode != 'normal' and self.interval==1) or
               (self.live.interactive and now-self.last >= .2) or
               count-self.last_count>=max(100,self.interval) or now-self.last>=5.)
        if not due or not self.interval:
            return
        first, began = self.rates[0]
        speed = (processed-first)/(now-began) if now>began else 0.
        eta = (self.total-count)/speed if speed>0 else None
        text = (f'[{self.stage}] {count:,}/{self.total:,} ({100*count/max(1,self.total):.1f}%) | '
                f'{speed:.2f} eval/s | elapsed {duration(now-self.started)} | ETA {duration(eta)} | '
                f'workers configured={self.workers} | reused={self.reused:,} | errors={evidence.errors}')
        if self.live.interactive:
            filled = int(24*count/max(1,self.total))
            result = (self.best_record or {}).get('result') or {}
            metric = lambda key: f'{result[key]:+.2f}%' if isinstance(result.get(key),(int,float)) and math.isfinite(result[key]) else 'NA'
            text = (f'MAGNAL OPTIMIZER | {self.stage.upper()}\n'
                    f'Progress {count:,}/{self.total:,} ({100*count/max(1,self.total):.1f}%)\n'
                    f'[{"#"*filled}{"-"*(24-filled)}]\n'
                    f'Speed {speed:.2f} eval/s | Elapsed {duration(now-self.started)} | ETA {duration(eta)}\n'
                    f'Best {(self.best_record or {}).get("candidate_id", "NA")} | Score {self.best_score if self.best_score is not None else "NA"}\n'
                    f'Profit {metric("total_profit_percent")} | Max DD {metric("maximum_drawdown")}\n'
                    f'Workers {self.workers} configured | Reused {self.reused} | Errors {evidence.errors}')
        self.live.emit('PROGRESS', text, stage=self.stage, completed=count, total=self.total,
                       evaluations_per_second=speed, eta_seconds=eta, workers_configured=self.workers,
                       reused=self.reused, errors=evidence.errors)
        self.last, self.last_count = now, count

    def finish(self, count, interrupted=False):
        elapsed = self.clock()-self.started
        self.live._status = None
        self.live.clear_status()
        result = (self.best_record or {}).get('result') or {}
        score_text = f'{self.best_score:.2f}' if self.best_score is not None else 'NA'
        best = (f' | Best {self.best_record.get("candidate_id")} score={score_text}'
                + ''.join(f' | {key}={result[key]:+.2f}%' for key in ('total_profit_percent','maximum_drawdown')
                          if isinstance(result.get(key),(int,float)) and math.isfinite(result[key]))) if self.best_record else ''
        self.live.emit('STAGE_COMPLETED', f'{self.stage.upper()} {"INTERRUPTED" if interrupted else "COMPLETE"} | '
                       f'{count-self.reused:,} new | {self.reused:,} restored | errors={self.stage_counts.get("errors",self.errors)} | '
                       f'eligible={self.stage_counts.get("eligible","NA")} rejected={self.stage_counts.get("rejected","NA")} | '
                       f'{duration(elapsed)} | {(count-self.reused)/elapsed if elapsed else 0:.2f} eval/s'+best,
                       stage=self.stage, completed=count, total=self.total, interrupted=interrupted,
                       best_candidate_id=(self.best_record or {}).get('candidate_id'),best_score=self.best_score,
                       **self.stage_counts)
