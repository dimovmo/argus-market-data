from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pandas as pd
import pytest

from market_data import MarketData, Timeframe
from market_data.providers.binance import BinanceProvider

pytestmark = pytest.mark.anyio
START = datetime(2025, 1, 1, tzinfo=UTC)
STEP = timedelta(minutes=5)
BTC = ("BTCUSDT", Timeframe.M5)
ETH = ("ETHUSDT", Timeframe.H1)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def market(tmp_path):
    return MarketData(tmp_path / "test.duckdb")


@pytest.fixture
def fetch(monkeypatch):
    def page(symbol, timeframe, *, start, end):
        step = {Timeframe.M5: STEP, Timeframe.H1: timedelta(hours=1)}[timeframe]
        times = pd.date_range(start, end, freq=step, inclusive="left")
        return pd.DataFrame(
            dict(
                open_time=times,
                close_time=times + step,
                available_at=times + step,
                open=100.0,
                high=102.0,
                low=99.0,
                close=101.0,
                volume=1.0,
            )
        )

    mock = AsyncMock(side_effect=page)
    monkeypatch.setattr(BinanceProvider, "fetch_candles", mock)
    return mock


async def test_sync_both_edges_and_repeat(market, fetch):
    args = ([" btcusdt ", "BTCUSDT"], [Timeframe.M5, Timeframe.M5])
    assert await market.sync(*args, start=START + STEP, end=START + 3 * STEP) == {
        BTC: 2
    }
    assert await market.sync(*args, start=START, end=START + 4 * STEP) == {BTC: 2}
    assert [c.kwargs for c in fetch.await_args_list] == [
        dict(start=START + STEP, end=START + 3 * STEP),
        dict(start=START, end=START + STEP),
        dict(start=START + 3 * STEP, end=START + 4 * STEP),
    ]
    assert len(market.get_candles(*BTC)) == 4
    fetch.reset_mock()
    assert await market.sync(*args, start=START, end=START + 4 * STEP) == {BTC: 0}
    fetch.assert_not_awaited()


async def test_sync_existing_pairs_only(market, fetch):
    assert await market.sync() == {}
    hour = timedelta(hours=1)
    for symbol, tf in (BTC, ETH):
        await market.sync([symbol], [tf], start=START, end=START + hour)
    with patch("market_data.service.datetime") as clock:
        clock.now.return_value = START + 2 * hour
        assert await market.sync() == {BTC: 12, ETH: 1}
        assert await market.sync(symbols=["ETHUSDT"]) == {ETH: 0}
        assert await market.sync(timeframes=[Timeframe.M5]) == {BTC: 0}
    assert fetch.await_count == 4


async def test_sync_leaves_internal_gap_and_incomplete_candle_alone(market, fetch):
    args = (["BTCUSDT"], [Timeframe.M5])
    await market.sync(*args, start=START, end=START + STEP)
    await market.sync(*args, start=START + 2 * STEP, end=START + 3 * STEP)
    fetch.reset_mock()
    end = START + 4 * STEP - timedelta(seconds=1)
    assert await market.sync(*args, start=START, end=end) == {BTC: 0}
    fetch.assert_not_awaited()
    assert market.get_candles(*BTC).open_time.tolist() == [START, START + 2 * STEP]


async def test_sync_rejects_bad_range_before_fetching(market, fetch):
    with pytest.raises(ValueError, match="first download"):
        await market.sync(["BTCUSDT"], [Timeframe.M5])
    with pytest.raises(ValueError, match="timezone"):
        await market.sync(start=datetime(2025, 1, 1))
    with pytest.raises(ValueError, match="earlier"):
        await market.sync(start=START, end=START)
    fetch.assert_not_awaited()
