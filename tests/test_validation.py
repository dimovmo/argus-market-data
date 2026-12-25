import numpy as np
import pandas as pd
import pytest

from market_data.models import Timeframe
from market_data.validation import validate_candles


@pytest.fixture
def candles():
    start = pd.date_range("2025-01-01", periods=2, freq="5min", tz="UTC")
    end = start + pd.Timedelta(minutes=5)
    return pd.DataFrame({
        "open_time": start,
        "close_time": end,
        "available_at": end,
        "open": [100.0, 102.0],
        "high": [105.0, 104.0],
        "low": [99.0, 98.0],
        "close": [102.0, 101.0],
        "volume": [0.0, np.nan],
    })


def test_valid_batch_is_unchanged(candles):
    original = candles.copy()
    validate_candles(candles, Timeframe.M5)
    pd.testing.assert_frame_equal(candles, original)


def test_flat_negative_prices(candles):
    candles[["open", "high", "low", "close"]] = -1.0
    validate_candles(candles, Timeframe.M5)


@pytest.mark.parametrize("column", [
    "open_time", "close_time", "available_at", "open", "high", "low", "close", "volume"
])
def test_missing_column(candles, column):
    with pytest.raises(ValueError, match=column):
        validate_candles(candles.drop(columns=column), Timeframe.M5)


@pytest.mark.parametrize("column", ["open", "high", "low", "close"])
@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_nonfinite_price(candles, column, value):
    candles.loc[1, column] = value
    with pytest.raises(ValueError, match="OHLC"):
        validate_candles(candles, Timeframe.M5)


@pytest.mark.parametrize("column", ["open", "close"])
@pytest.mark.parametrize("value", [97.0, 106.0])
def test_price_outside_range(candles, column, value):
    candles.loc[1, column] = value
    with pytest.raises(ValueError, match="Invalid OHLC in 1"):
        validate_candles(candles, Timeframe.M5)


@pytest.mark.parametrize("value", [-0.1, np.inf, -np.inf])
def test_invalid_volume(candles, value):
    candles.loc[1, "volume"] = value
    with pytest.raises(ValueError, match="Volume"):
        validate_candles(candles, Timeframe.M5)


def test_all_volume_missing(candles):
    validate_candles(candles.assign(volume=None), Timeframe.M5)


@pytest.mark.parametrize("column", ["open_time", "close_time", "available_at"])
@pytest.mark.parametrize("kind", ["missing", "naive", "string"])
def test_invalid_timestamp(candles, column, kind):
    if kind == "missing":
        candles.loc[1, column] = pd.NaT
    elif kind == "naive":
        candles[column] = candles[column].dt.tz_localize(None)
    else:
        candles[column] = candles[column].astype(str)

    error = ValueError if kind == "missing" else TypeError
    with pytest.raises(error, match=column):
        validate_candles(candles, Timeframe.M5)


@pytest.mark.parametrize("seconds", [0, -1])
def test_nonpositive_duration(candles, seconds):
    candles["close_time"] = candles["open_time"] + pd.Timedelta(seconds=seconds)
    with pytest.raises(ValueError, match="duration"):
        validate_candles(candles, Timeframe.M5)


def test_premature_availability(candles):
    candles.loc[1, "available_at"] -= pd.Timedelta(seconds=1)
    with pytest.raises(ValueError, match="before closing"):
        validate_candles(candles, Timeframe.M5)


def test_delayed_availability_in_another_timezone(candles):
    candles["available_at"] = (
        candles["close_time"].dt.tz_convert("America/New_York") + pd.Timedelta(seconds=1)
    )
    validate_candles(candles, Timeframe.M5)


def test_duplicate_open_time_with_different_prices(candles):
    candles.loc[1, "open_time"] = candles.loc[0, "open_time"]
    with pytest.raises(ValueError, match="1 duplicate"):
        validate_candles(candles, Timeframe.M5)


@pytest.mark.parametrize(
    "timeframe, minutes",
    [
        (Timeframe.M5, 5),
        (Timeframe.M15, 15),
        (Timeframe.H1, 60),
        (Timeframe.H4, 240),
        (Timeframe.H12, 720),
    ],
)
@pytest.mark.parametrize("offset_seconds", [-1, 0, 1])
def test_fixed_duration(candles, timeframe, minutes, offset_seconds):
    start = pd.date_range("2025-01-01", periods=2, freq=f"{minutes}min", tz="UTC")
    candles["open_time"] = start
    candles["close_time"] = start + pd.Timedelta(minutes=minutes)
    candles.loc[1, "close_time"] += pd.Timedelta(seconds=offset_seconds)
    candles["available_at"] = candles["close_time"]

    if offset_seconds == 0:
        validate_candles(candles, timeframe)
    else:
        with pytest.raises(ValueError, match=f"Invalid duration for {timeframe}: 1"):
            validate_candles(candles, timeframe)


@pytest.mark.parametrize("value", ["1m", "3m", "1H"])
def test_unsupported_timeframe(candles, value):
    with pytest.raises(ValueError, match="Timeframe"):
        validate_candles(candles, value)
