import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import dukascopy_python as duka
import pytest

from market_data import MarketData, Timeframe
from market_data.providers.dukascopy import DukascopyProvider

START = datetime(2024, 1, 1, tzinfo=UTC)


def bar(stamp):
    return duka.Candle(stamp, 1.1, 1.3, 1.0, 1.2, 340, duka.TimeUnit.HOUR, 4)


@pytest.mark.parametrize(
    "tf,interval,unit,minutes",
    [
        ("5m", 5, "MINUTE", 5),
        ("15m", 15, "MINUTE", 15),
        ("1h", 1, "HOUR", 60),
        ("4h", 4, "HOUR", 240),
        ("1d", 1, "DAY", 1440),
        ("1w", 1, "WEEK", 10080),
        ("1M", 1, "MONTH", 31 * 1440),
    ],
)
def test_native_bid(monkeypatch, tf, interval, unit, minutes):
    end = START + timedelta(minutes=minutes)
    fetch = Mock(return_value=[bar(START - timedelta(days=31)), bar(START), bar(end)])
    monkeypatch.setattr(duka, "fetch_candles", fetch)
    bars = asyncio.run(
        DukascopyProvider().fetch_candles("eurusd", tf, start=START, end=end)
    )
    params = fetch.call_args.kwargs
    assert params["instrument"] == "EUR-USD"
    assert params["version"] == 1
    assert params["interval"] == interval
    assert params["time_unit"].name == unit
    assert params["offer_side"] == duka.OfferSide.BID
    assert bars.open_time.tolist() == [START]
    assert bars.close_time.tolist() == bars.available_at.tolist() == [end]


def test_sync_and_resume(tmp_path, monkeypatch):
    fetch = Mock(return_value=[bar(START), bar(START + timedelta(hours=4))])
    monkeypatch.setattr(duka, "fetch_candles", fetch)
    path = tmp_path / "fx.db"
    market = MarketData(path, provider="dukascopy")
    key = ("EURUSD", Timeframe.H4)
    end = START + timedelta(hours=8)
    assert (
        asyncio.run(
            market.sync(["EURUSD"], ["4h"], start=START, end=end - timedelta(seconds=1))
        )[key]
        == 1
    )
    assert asyncio.run(market.sync(end=end))[key] == 1
    assert fetch.call_args.kwargs["start"] == START + timedelta(hours=4)
    assert asyncio.run(market.sync(end=end))[key] == 0
    assert fetch.call_count == 2
    assert market.get_candles("EURUSD", "4h", as_of=START).empty
    assert market.validate().missing_candles.isna().all()
    assert market.info().candles.tolist() == [2]
    assert MarketData(path).info().empty


def test_reject_unsupported_before_download(tmp_path, monkeypatch):
    fetch = Mock()
    monkeypatch.setattr(duka, "fetch_candles", fetch)
    market = MarketData(tmp_path / "fx.db", provider="dukascopy")
    with pytest.raises(ValueError, match="12h"):
        asyncio.run(market.sync(["EURUSD"], ["4h", "12h"], start=START))
    with pytest.raises(ValueError, match="Unknown"):
        asyncio.run(market.sync(["XYZABC"], ["4h"], start=START))
    fetch.assert_not_called()


def test_leap_month(monkeypatch):
    feb = datetime(2024, 2, 1, tzinfo=UTC)
    march = datetime(2024, 3, 1, tzinfo=UTC)
    monkeypatch.setattr(duka, "fetch_candles", Mock(return_value=[bar(feb)]))
    bars = asyncio.run(
        DukascopyProvider().fetch_candles("XAUUSD", "1M", start=feb, end=march)
    )
    assert bars.available_at.tolist() == [march]
    assert DukascopyProvider.asset_class("XAUUSD") == "metal"
