import pandas as pd
import pytest

from market_data.models import Timeframe
from market_data.preprocessing import fill_gaps


def frame(*minutes):
    start = pd.Timestamp("2025-01-01", tz="UTC") + pd.to_timedelta(minutes, unit="min")
    end = start + pd.Timedelta(minutes=5)
    return pd.DataFrame(dict(
        open_time=start, close_time=end, open=100, high=110, low=95,
        close=range(101, 101 + len(start)), volume=12, available_at=end,
    ))


def test_single_gap():
    df = frame(0, 10)
    original = df.copy()
    out = fill_gaps(df, Timeframe.M5)
    pd.testing.assert_frame_equal(df, original)
    assert out.is_synthetic.tolist() == [False, True, False]
    row = out.iloc[1]
    assert row.open_time == df.close_time[0]
    assert row.close_time == df.open_time[1]
    assert row.available_at == df.available_at[1]
    assert row.open == row.high == row.low == row.close == 101
    assert pd.isna(row.volume)
    pd.testing.assert_frame_equal(fill_gaps(out, Timeframe.M5), out)


def test_skip_whole_long_gap():
    with pytest.warns(UserWarning, match="Skipped 1"):
        out = fill_gaps(frame(0, 15, 25), Timeframe.M5)
    assert out.open_time.dt.minute.tolist() == [0, 15, 20, 25]
    assert out.is_synthetic.tolist() == [False, False, True, False]


def test_explicit_limit_and_delayed_data():
    df = frame(0, 15)
    df.loc[0, "available_at"] += pd.Timedelta(hours=1)
    out = fill_gaps(df, Timeframe.M5, max_gap=2)
    assert out.open_time.dt.minute.tolist() == [0, 5, 10, 15]
    assert out.available_at.iloc[1:3].eq(df.available_at[0]).all()


def test_empty_and_continuous():
    assert fill_gaps(frame(0).iloc[:0], Timeframe.M5).empty
    assert not fill_gaps(frame(0, 5), Timeframe.M5).is_synthetic.any()


def test_invalid_inputs():
    with pytest.raises(ValueError, match="max_gap"):
        fill_gaps(frame(0), Timeframe.M5, max_gap=0)
    with pytest.raises(ValueError, match="calendar"):
        fill_gaps(frame(0), Timeframe.D1)
    with pytest.raises(ValueError, match="grid"):
        fill_gaps(frame(0, 11), Timeframe.M5)
