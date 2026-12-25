from market_data import Timeframe


def test_forex_weekend_and_partial_session():
    import pandas as pd
    from market_data.monitoring import _expected

    friday = pd.Timestamp("2026-12-18T22:00Z")
    sunday = pd.Timestamp("2026-12-20T22:00Z")
    assert _expected(friday, sunday, Timeframe.H1, True) == 0
    assert _expected(friday, sunday, Timeframe.H1, False) == 48
    assert _expected(friday, sunday + pd.Timedelta(hours=1), Timeframe.H1, True) == 1
    assert (
        _expected(
            sunday.normalize(),
            sunday.normalize() + pd.Timedelta(days=1),
            Timeframe.H4,
            True,
        )
        == 1
    )
    assert (
        _expected(
            sunday.normalize(),
            sunday.normalize() + pd.Timedelta(days=1),
            Timeframe.D1,
            True,
        )
        == 1
    )
