"""Strategy-owned market-data loading and date/index resolution.

Every strategy may expose ``DATA_FILE`` and ``TIMEFRAME``.  This module keeps
the CSV contract in one place so engines and optimizers do not need hard-coded
knowledge of BTC, a filename, or a candle interval.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any
import multiprocessing

import numpy as np
import pandas as pd


MARKET_COLUMNS = (
    "Open time",
    "Close time",
    "Open",
    "High",
    "Low",
    "Close",
    "Volume",
)
TAKER_BUY_BASE_VOLUME = "Taker buy base asset volume"

_REPORTED_CLOSE_TIME_NOTICES = set()


def _report_close_time_notice(path_key, timeframe, count, revision):
    """One short parent-process notice; worker output must not flood progress."""
    if not count or multiprocessing.current_process().name != 'MainProcess':
        return
    key = (path_key, timeframe, revision)
    if key in _REPORTED_CLOSE_TIME_NOTICES:
        return
    _REPORTED_CLOSE_TIME_NOTICES.add(key)
    print(f'Market data: {count} nonstandard candle close timestamps in {Path(path_key).name}. '
          f'Test timing uses full {timeframe} candles; prices and volumes are unchanged.', flush=True)


@lru_cache(maxsize=16)
def _close_time_notice_count(path_key, timeframe, revision):
    """Inspect timestamp columns once, without loading OHLCV or changing the CSV."""
    frame = pd.read_csv(path_key, usecols=['Open time', 'Close time'])
    opened = pd.to_datetime(frame['Open time'], utc=True, format='mixed', errors='coerce')
    closed = pd.to_datetime(frame['Close time'], utc=True, format='mixed', errors='coerce')
    expected = opened + _timeframe_delta(timeframe)
    # Invalid timestamps remain errors in the selected backtest window. This
    # notice concerns only valid early closes which execution already normalizes.
    early = (closed > opened) & (closed < expected) & (closed != expected - pd.Timedelta(milliseconds=1))
    return int(early.sum())


def _path_key(path: str | Path) -> str:
    return str(Path(path).expanduser().resolve())


def _file_revision(path: str | Path) -> tuple[int, int]:
    """Cheap source identity checked before looking up any cached file content."""
    stat = Path(path).stat()
    return stat.st_mtime_ns, stat.st_size


def _timeframe_delta(timeframe: str | None) -> pd.Timedelta | None:
    if timeframe is None or str(timeframe).strip().lower() in {"", "auto", "infer"}:
        return None
    text = str(timeframe).strip().lower()
    aliases = {
        "m": "min",
        "h": "h",
        "d": "d",
    }
    if text[-1:] in aliases and text[:-1].isdigit():
        text = text[:-1] + aliases[text[-1]]
    delta = pd.Timedelta(text)
    if pd.isna(delta) or delta <= pd.Timedelta(0):
        raise ValueError("TIMEFRAME must be a positive pandas-compatible interval")
    return delta


@lru_cache(maxsize=16)
def _open_times(path_key: str, revision: tuple[int, int]) -> pd.Series:
    raw = pd.read_csv(path_key, usecols=["Open time"])["Open time"]
    # One UTC convention for indexing, inference and the execution arrays.
    # CSV rows can mix ISO strings with/without fractional seconds or offsets.
    values = pd.to_datetime(raw, format='mixed', utc=True, errors='raise').dt.tz_localize(None)
    if values.empty:
        raise ValueError(f"market-data file contains no candles: {path_key}")
    if values.isna().any():
        raise ValueError(f"market-data file contains invalid Open time values: {path_key}")
    return values


def clear_market_data_cache() -> None:
    """Release cached source revisions; normal file updates invalidate automatically."""
    _open_times.cache_clear()
    _inferred_interval.cache_clear()
    _load_market_window.cache_clear()
    _close_time_notice_count.cache_clear()
    _REPORTED_CLOSE_TIME_NOTICES.clear()


@lru_cache(maxsize=16)
def _inferred_interval(path_key, revision):
    times = _open_times(path_key, revision)
    deltas = times.diff().dropna()
    if (deltas <= pd.Timedelta(0)).any():
        raise ValueError('Open time must be strictly increasing without duplicates')
    if deltas.empty:
        return None
    counts = deltas.value_counts()
    interval = counts.index[0]
    if counts.iloc[0] / len(deltas) < .8:
        raise ValueError('Ambiguous or mixed candle spacing; provide one consistent timeframe per file')
    if ((deltas.to_numpy(dtype='timedelta64[ns]').astype('int64') % interval.value) != 0).any():
        raise ValueError('Mixed candle spacing: gaps must be whole multiples of the base interval')
    return interval


def timeframe_label(interval):
    for suffix, unit in (('d', 86400), ('h', 3600), ('m', 60), ('s', 1)):
        seconds = interval.total_seconds()
        if seconds >= unit and seconds % unit == 0:
            return f'{int(seconds // unit)}{suffix}'
    return str(interval)


@dataclass(frozen=True)
class MarketDataSource:
    """A reusable OHLCV source owned by a strategy plug-in."""

    data_file: str | Path
    timeframe: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "data_file", Path(self.data_file).expanduser().resolve())
        _timeframe_delta(self.timeframe)

    @property
    def path_key(self) -> str:
        return _path_key(self.data_file)

    def open_times(self) -> pd.Series:
        return _open_times(self.path_key, _file_revision(self.data_file))

    def inferred_interval(self) -> pd.Timedelta:
        inferred = _inferred_interval(self.path_key, _file_revision(self.data_file))
        if inferred is None:
            declared = _timeframe_delta(self.timeframe)
            if declared is None:
                raise ValueError("cannot infer timeframe from fewer than two valid candles")
            return declared
        return inferred

    def interval(self) -> pd.Timedelta:
        declared = _timeframe_delta(self.timeframe)
        inferred = self.inferred_interval()
        if declared is not None and inferred != declared:
            raise ValueError(
                f"declared TIMEFRAME {self.timeframe!r} does not match the detected "
                f"candle interval {inferred} in {self.data_file}"
            )
        return declared or inferred

    def coverage(self) -> dict[str, Any]:
        times = self.open_times()
        interval = self.interval()
        return {
            "data_file": str(self.data_file),
            "timeframe": timeframe_label(interval),
            "first_candle": times.iloc[0].strftime("%Y-%m-%d %H:%M:%S"),
            "last_candle": times.iloc[-1].strftime("%Y-%m-%d %H:%M:%S"),
            "end_exclusive": (times.iloc[-1] + interval).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            "interval_seconds": float(interval.total_seconds()),
        }

    def report_data_notices(self) -> None:
        """Report source timing quirks once before optimizer workers start."""
        if multiprocessing.current_process().name == 'MainProcess':
            timeframe = timeframe_label(self.interval())
            revision = _file_revision(self.data_file)
            _report_close_time_notice(self.path_key, timeframe,
                                      _close_time_notice_count(self.path_key, timeframe, revision),
                                      revision)

    def resolve_index(self, value: Any) -> int:
        if isinstance(value, (int, np.integer)):
            return int(value)
        target = pd.to_datetime(value, utc=True).tz_localize(None)
        return int(self.open_times().searchsorted(target))

    def format_bound(self, value: Any) -> str:
        index = self.resolve_index(value) if not isinstance(value, int) else int(value)
        times = self.open_times()
        if 0 <= index < len(times):
            timestamp = times.iloc[index]
        elif index == len(times):
            timestamp = times.iloc[-1] + self.interval()
        else:
            return str(value)
        return timestamp.isoformat(sep=' ')

    def month_start_indices(self, start: int, end: int) -> list[int]:
        window = self.open_times().iloc[int(start):int(end)]
        month_keys = window.dt.year * 12 + window.dt.month
        keep = ~month_keys.duplicated()
        return [int(index) for index in window.index[keep]]

    def load(self, start: Any, end: Any, warmup_candles: int = 0, *,
             review_volume: bool = False) -> dict[str, Any]:
        from market_identity import validate_market_identity
        interval = self.interval()
        identity = validate_market_identity(self.data_file, timeframe_label(interval))
        start_index = self.resolve_index(start)
        end_index = self.resolve_index(end)
        if end_index <= start_index:
            raise ValueError("end must resolve to a candle after start")
        if start_index < 0 or end_index > len(self.open_times()):
            raise ValueError('Requested candle indices are outside the dataset')
        warmup_candles = max(0, int(warmup_candles))
        data_start = max(0, start_index - warmup_candles)
        window = _load_market_window(
            self.path_key,
            timeframe_label(interval),
            data_start,
            start_index,
            end_index,
            _file_revision(self.data_file),
            review_volume,
        )
        window['market_identity'] = identity
        return window


@lru_cache(maxsize=4)
def _load_market_window(
    path_key: str,
    timeframe: str,
    data_start: int,
    start_index: int,
    end_index: int,
    revision: tuple[int, int],
    review_volume: bool,
) -> dict[str, Any]:
    rows_to_read = end_index - data_start
    columns = list(MARKET_COLUMNS)
    frame = pd.read_csv(
        path_key,
        skiprows=range(1, data_start + 1),
        nrows=rows_to_read,
        usecols=(lambda name: name in columns or name == TAKER_BUY_BASE_VOLUME)
        if review_volume else columns,
    )
    if frame.empty:
        raise ValueError("the selected start/end range contains no candles")
    missing = set(MARKET_COLUMNS).difference(frame.columns)
    if missing:
        raise ValueError(f'Missing market columns in {path_key}: {", ".join(sorted(missing))}')

    close_timestamps = pd.to_datetime(
        frame["Close time"], utc=True, format="mixed", errors="raise")
    open_time_ns = np.asarray(
        pd.to_datetime(
            frame["Open time"], utc=True, format="mixed", errors="raise"
        ).dt.as_unit('ns').array.asi8,
        dtype=np.int64,
    )
    expected_close = open_time_ns + _timeframe_delta(timeframe).value
    # asi8 uses the array's native unit (microseconds with pandas 3), so
    # normalize both sides before comparing against a nanosecond interval.
    close_ns = close_timestamps.dt.as_unit('ns').array.asi8
    invalid = (close_ns <= open_time_ns) | (close_ns >= expected_close)
    if invalid.any():
        row = int(np.flatnonzero(invalid)[0])
        raise ValueError(
            f'Close time must be after Open time and before Open time + timeframe '
            f'({timeframe}); CSV row {data_start + row + 2} in {path_key}: '
            f'{frame["Open time"].iloc[row]!r} -> {frame["Close time"].iloc[row]!r}')
    early = close_ns != expected_close - 1_000_000
    if early.any():
        _report_close_time_notice(path_key, timeframe, int(early.sum()), revision)
    # Interrupted historical candles can close early. Never make their OHLC
    # available before the nominal boundary or extend a candle across a gap.
    # NumPy bulk formatting avoids Python strftime per candle.
    close_time_values = np.char.replace(np.datetime_as_string(
        expected_close.astype('datetime64[ns]'), unit='us'), 'T', ' ').tolist()
    # Reporting and execution use the same normalized UTC timestamps.
    open_time_values = np.char.replace(np.datetime_as_string(
        open_time_ns.astype('datetime64[ns]'), unit='us'), 'T', ' ').tolist()
    warmup_offset = start_index - data_start
    prices = {name.lower(): frame[name].to_numpy(dtype=float) for name in ('Open', 'High', 'Low', 'Close')}
    volume_fields = {}
    if review_volume:
        raw_volume = pd.to_numeric(frame['Volume'], errors='coerce').to_numpy(dtype=float)
        taker_buy = (pd.to_numeric(frame[TAKER_BUY_BASE_VOLUME], errors='coerce').to_numpy(dtype=float)
                     if TAKER_BUY_BASE_VOLUME in frame else np.full(len(frame), np.nan))
        valid_volume = np.isfinite(raw_volume) & (raw_volume >= 0)
        prices['volume'] = np.where(valid_volume, raw_volume, 0.)
        volume_fields = dict(raw_base_volume=raw_volume, taker_buy_base_volume=taker_buy)
    else:
        prices['volume'] = frame['Volume'].to_numpy(dtype=float)
    validate_ohlcv(prices)
    if review_volume:
        prices['volume'] = np.where(valid_volume, raw_volume, np.nan)
    history = {
        **volume_fields,
        **{name + '_prices': values for name, values in prices.items()},
        "open_times": open_time_values,
        "close_times": close_time_values,
        "open_time_ns": open_time_ns,
    }
    source = MarketDataSource(path_key, timeframe)
    return {
        "data_file": path_key,
        "data_revision": revision,
        "timeframe": timeframe,
        "start": start_index,
        "end": end_index,
        "data_start": data_start,
        "warmup_offset": warmup_offset,
        "month_starts": source.month_start_indices(start_index, end_index),
        **{name: values[warmup_offset:] for name, values in history.items()},
        **{f"history_{name}": values for name, values in history.items()},
    }


def validate_ohlcv(arrays):
    if any(not np.isfinite(values).all() for values in arrays.values()):
        raise ValueError('OHLCV must be finite')
    if ((arrays['low'] <= 0).any() or (arrays['volume'] < 0).any()
            or (arrays['high'] < np.maximum(arrays['open'], arrays['close'])).any()
            or (arrays['low'] > np.minimum(arrays['open'], arrays['close'])).any()):
        raise ValueError('invalid positive OHLC / nonnegative volume geometry')


__all__ = [
    "MARKET_COLUMNS",
    "MarketDataSource",
    "clear_market_data_cache",
]
