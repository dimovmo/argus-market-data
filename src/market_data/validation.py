import numpy as np
import pandas as pd

from .models import Timeframe

REQUIRED_COLUMNS = {
    "open_time",
    "close_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "available_at",
}
PRICE_COLUMNS = ["open", "high", "low", "close"]
TIME_COLUMNS = ["open_time", "close_time", "available_at"]
TIMEFRAME_DURATIONS = {
    Timeframe.M5: pd.Timedelta(minutes=5),
    Timeframe.M15: pd.Timedelta(minutes=15),
    Timeframe.H1: pd.Timedelta(hours=1),
    Timeframe.H4: pd.Timedelta(hours=4),
    Timeframe.H12: pd.Timedelta(hours=12),
}


def validate_candles(
    candles: pd.DataFrame,
    timeframe: Timeframe,
) -> None:
    validate_columns(candles)
    validate_prices(candles)
    validate_volume(candles)
    validate_timestamps(candles)
    validate_duplicates(candles)
    validate_timeframe(candles, timeframe)


def validate_columns(candles: pd.DataFrame) -> None:
    missing = REQUIRED_COLUMNS - set(candles.columns)

    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")


def validate_prices(candles: pd.DataFrame) -> None:
    prices = candles[PRICE_COLUMNS]

    if prices.isna().any().any():
        raise ValueError("OHLC contains missing values")

    if not np.isfinite(prices).all().all():
        raise ValueError("OHLC contains infinite values")

    invalid = (
        (candles["high"] < candles["low"])
        | (candles["high"] < candles["open"])
        | (candles["high"] < candles["close"])
        | (candles["low"] > candles["open"])
        | (candles["low"] > candles["close"])
    )

    if invalid.any():
        raise ValueError(f"Invalid OHLC in {invalid.sum()} candles")


def validate_volume(candles: pd.DataFrame) -> None:
    volume = candles["volume"].dropna()

    if volume.empty:
        return

    if not np.isfinite(volume).all():
        raise ValueError("Volume contains infinite values")

    if (volume < 0).any():
        raise ValueError("Volume contains negative values")


def validate_timestamps(candles: pd.DataFrame) -> None:
    for column in TIME_COLUMNS:
        series = candles[column]

        if not isinstance(series.dtype, pd.DatetimeTZDtype):
            raise TypeError(f"{column} must be timezone-aware datetime")

        if series.isna().any():
            raise ValueError(f"{column} contains missing timestamps")

    if (candles["close_time"] <= candles["open_time"]).any():
        raise ValueError("Invalid candle duration")

    if (candles["available_at"] < candles["close_time"]).any():
        raise ValueError("Candle is available before closing")


def validate_duplicates(candles: pd.DataFrame) -> None:
    duplicates = candles["open_time"].duplicated()

    if duplicates.any():
        raise ValueError(f"Found {duplicates.sum()} duplicate candles")


def validate_timeframe(
    candles: pd.DataFrame,
    timeframe: Timeframe,
) -> None:
    timeframe = Timeframe(timeframe)
    expected = TIMEFRAME_DURATIONS.get(timeframe)

    if expected is None:
        return

    duration = candles["close_time"] - candles["open_time"]
    invalid = duration != expected

    if invalid.any():
        raise ValueError(f"Invalid duration for {timeframe}: {invalid.sum()} candles")


def count_binance_gaps(candles: pd.DataFrame, timeframe: Timeframe) -> int:
    """Count absent UTC slots between the first and last observed Binance bars."""
    times = candles["open_time"].dt.tz_convert("UTC")
    if times.empty:
        return 0
    if timeframe == Timeframe.MN1:
        aligned = times.dt.is_month_start & times.eq(times.dt.normalize())
        expected_close = times + pd.offsets.MonthBegin()
        slots = times.dt.year * 12 + times.dt.month
        span = slots.iloc[-1] - slots.iloc[0]
    else:
        step = {
            **TIMEFRAME_DURATIONS,
            Timeframe.D1: pd.Timedelta(days=1),
            Timeframe.W1: pd.Timedelta(days=7),
        }[timeframe]
        # Monday midnight anchors weekly candles and all shorter UTC intervals.
        aligned = (times - pd.Timestamp("1970-01-05", tz="UTC")) % step == pd.Timedelta(
            0
        )
        expected_close = times + step
        span = (times.iloc[-1] - times.iloc[0]) // step

    if not aligned.all():
        raise ValueError(
            f"Open time outside {timeframe} UTC grid: {times[~aligned].iloc[0]}"
        )
    if not expected_close.eq(candles["close_time"]).all():
        raise ValueError(f"Invalid close time for {timeframe}")
    return int(span) + 1 - len(times)
