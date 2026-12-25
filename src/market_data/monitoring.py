"""Local series diagnostics independent of provider clients."""

import pandas as pd

from .models import Timeframe
from .validation import TIMEFRAME_DURATIONS, count_binance_gaps, validate_candles


def _expected(start, end, tf, forex):
    """Count complete UTC slots intersecting the weekly trading session."""
    if tf == Timeframe.MN1:
        return (end.year - start.year) * 12 + end.month - start.month
    step = {
        **TIMEFRAME_DURATIONS,
        Timeframe.D1: pd.Timedelta(days=1),
        Timeframe.W1: pd.Timedelta(days=7),
    }[tf]
    slots = int((end - start) // step)
    if not forex or tf == Timeframe.W1 or slots <= 0:
        return max(0, slots)

    # A Sunday H4 or D1 candle may start before the first tradable minute.
    opens = pd.date_range(start, periods=slots, freq=step)

    def in_session(times):
        local = times.tz_convert("America/New_York")
        hour = local.day_of_week * 24 + local.hour
        return (hour < 4 * 24 + 17) | (hour >= 6 * 24 + 17)

    return int(
        (in_session(opens) | in_session(opens + step - pd.Timedelta(seconds=1))).sum()
    )


def diagnose(candles, row, cutoff):
    tf = Timeframe(row.timeframe)
    validate_candles(candles, tf)
    forex = row.asset_class == "forex"
    if not forex and row.asset_class != "crypto":
        return None, None
    # Both current feeds use a UTC grid. Unknown calendars stay unassessed.
    gaps = count_binance_gaps(candles, tf)
    if forex and gaps:
        previous = candles.close_time.shift()
        gaps = sum(
            _expected(previous.at[i], candles.open_time.at[i], tf, True)
            for i in candles.index[candles.open_time > previous]
        )
    late = _expected(candles.close_time.iloc[-1], cutoff, tf, forex)
    return gaps, late
