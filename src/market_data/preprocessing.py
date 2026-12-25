import warnings

import pandas as pd

from .models import Timeframe
from .validation import PRICE_COLUMNS, TIMEFRAME_DURATIONS, validate_candles


def fill_gaps(
    candles: pd.DataFrame,
    timeframe: Timeframe,
    *,
    max_gap: int = 1,
) -> pd.DataFrame:
    """Fill short internal gaps for one 24/7 instrument or one continuous session.

    Pass only candles available at the research cutoff. The following candle
    confirms the gap length, so synthetic rows cannot be used before it arrives.
    """
    if type(max_gap) is not int or max_gap < 1:
        raise ValueError("max_gap must be a positive integer")

    timeframe = Timeframe(timeframe)
    step = TIMEFRAME_DURATIONS.get(timeframe)

    if step is None:
        raise ValueError("Calendar timeframes require a trading calendar")

    if not candles.empty:

        validate_candles(candles, timeframe)
    result = candles.copy()

    if "is_synthetic" not in result:
        result["is_synthetic"] = False

    if result.empty:
        return result

    result = result.sort_values("open_time", ignore_index=True)
    intervals = result["open_time"].diff().dropna()

    if (intervals % step != pd.Timedelta(0)).any():
        raise ValueError("Candle times do not share a common timeframe grid")

    # Expand only eligible gaps, without building a grid across long outages.
    missing = intervals // step - 1
    long_gaps = missing > max_gap

    if long_gaps.any():
        warnings.warn(
            f"Skipped {long_gaps.sum()} gaps longer than {max_gap} candles",
            UserWarning,
            stacklevel=2,
        )
    eligible = missing[missing.between(1, max_gap)]

    if eligible.empty:
        return result

    right = eligible.index.repeat(eligible)
    synthetic = result.loc[right - 1].copy()
    offsets = synthetic.groupby(level=0).cumcount() + 1
    synthetic["open_time"] += offsets * step
    synthetic["close_time"] = synthetic["open_time"] + step

    for column in PRICE_COLUMNS:
        synthetic[column] = synthetic["close"]

    synthetic["volume"] = float("nan")
    synthetic["is_synthetic"] = True
    previous = synthetic["available_at"]
    following = result.loc[right, "available_at"].set_axis(synthetic.index)
    synthetic["available_at"] = previous.where(previous >= following, following)

    return pd.concat([result, synthetic]).sort_values("open_time", ignore_index=True)
