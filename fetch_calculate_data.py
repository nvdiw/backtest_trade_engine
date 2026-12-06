import pandas as pd
from datetime import datetime, timezone
from pathlib import Path


DATA_FILE = Path(__file__).resolve().parent / "data_candle" / "btc_15m_data_2018_to_2026.csv"

# Fetch data from CSV file
def fetch_all_data(start: int, end: int):
    """Load only the required candle window from CSV (start:end)."""
    if start is None or end is None or end <= start:
        return None

    from market_data import MarketDataSource
    data = MarketDataSource(DATA_FILE, '15m').load(start, end)
    closed = pd.to_datetime(data['close_times'], utc=True) - pd.Timedelta(milliseconds=1)

    return {
        "Open time": data['open_times'],
        "Close time": closed.strftime('%Y-%m-%d %H:%M:%S.%f').tolist(),
        **{name: data[name.lower() + '_prices'] for name in ('Open', 'Close', 'Low', 'High', 'Volume')},
    }


# Calculate Trade Duration
def trade_duration(open_time: str, close_time: str):
    """Return elapsed whole days/hours/minutes for ISO-like timestamps."""

    def parse(value):
        text = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    seconds = max(0, int((parse(close_time) - parse(open_time)).total_seconds()))
    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60
    return days, hours, minutes
