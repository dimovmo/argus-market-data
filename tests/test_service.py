from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pandas as pd
import pytest

from market_data.models import Timeframe
from market_data.service import MarketDataService, update_market_data
from market_data.storage import Storage

pytestmark = pytest.mark.anyio
START = datetime(2025, 1, 1, tzinfo=UTC)
STEP = timedelta(minutes=5)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def service(tmp_path):
    db = Storage(tmp_path / "test.duckdb")
    try:
        db.connect()
        db.initialize()
        yield MarketDataService(db, AsyncMock())
    finally:
        db.close()


def batch():
    times = pd.date_range(START, periods=3, freq="5min")
    return pd.DataFrame(
        dict(
            open_time=times,
            close_time=times + STEP,
            available_at=times + STEP,
            open=1.0,
            high=3.0,
            low=1.0,
            close=2.0,
            volume=10.0,
        )
    )


async def test_resume_and_skip_unfinished_interval(service):
    fetch = service.provider.fetch_candles
    fetch.return_value = batch()
    update = service.update
    assert await update("BTCUSDT", Timeframe.M5, start=START, end=START + 2 * STEP) == 2
    db = service.storage
    btc = db.get_instrument("binance", "usdm:BTCUSDT")
    assert db.get_last_close_time(btc.id, "5m") == START + 2 * STEP
    assert db.get_last_close_time(btc.id, "15m") is None
    assert (
        await update(
            "BTCUSDT", Timeframe.M5, end=START + 3 * STEP - timedelta(seconds=1)
        )
        == 0
    )
    assert fetch.await_count == 1
    assert await update("BTCUSDT", Timeframe.M5, end=START + 3 * STEP) == 1
    fetch.assert_awaited_with(
        "BTCUSDT", Timeframe.M5, start=START + 2 * STEP, end=START + 3 * STEP
    )
    assert await update("BTCUSDT", Timeframe.M5, start=START, end=START + 3 * STEP) == 0
    assert fetch.await_count == 2
    assert len(db.get_candles(btc.id, "5m")) == 3


async def test_empty_series_requires_start(service):
    with pytest.raises(ValueError, match="start"):
        await service.update("BTCUSDT", Timeframe.M5)
    service.provider.fetch_candles.assert_not_awaited()


async def test_bad_batch_does_not_advance_cursor(service):
    fetch = service.provider.fetch_candles
    fetch.return_value = batch().iloc[:1]
    await service.update("BTCUSDT", Timeframe.M5, start=START)
    fetch.return_value = batch().iloc[1:].assign(high=0)
    with pytest.raises(ValueError, match="OHLC"):
        await service.update("BTCUSDT", Timeframe.M5)
    btc = service.storage.get_instrument("binance", "usdm:BTCUSDT")
    assert service.storage.get_last_close_time(btc.id, "5m") == START + STEP


async def test_batch_closes_database_on_failure(tmp_path, monkeypatch):
    db = Storage(tmp_path / "batch.duckdb")
    monkeypatch.setattr("market_data.service.Storage", lambda path: db)
    with pytest.raises(ExceptionGroup) as error:
        await update_market_data(("BTCUSDT",), (Timeframe.M5,))
    assert isinstance(error.value.exceptions[0], ValueError)
    with pytest.raises(RuntimeError):
        _ = db.connection


async def test_batch_resumes_each_pair_independently(tmp_path, monkeypatch):
    calls = []
    steps = {Timeframe.M5: STEP, Timeframe.H1: timedelta(hours=1)}

    async def fetch(symbol, timeframe, *, start, end):
        calls.append((symbol, timeframe, start))
        step = steps[timeframe]
        times = pd.date_range(start, end, freq=step, inclusive="left")
        return pd.DataFrame(
            dict(
                open_time=times,
                close_time=times + step,
                available_at=times + step,
                open=1.0,
                high=3.0,
                low=1.0,
                close=2.0,
                volume=10.0,
            )
        )

    provider = AsyncMock()
    provider.fetch_candles.side_effect = fetch
    monkeypatch.setattr("market_data.service.BinanceProvider", lambda: provider)
    path = str(tmp_path / "batch.duckdb")
    m5, h1 = Timeframe.M5, Timeframe.H1
    hour = steps[h1]
    await update_market_data(
        ["BTCUSDT"], [m5], start=START, end=START + hour, db_path=path
    )
    calls.clear()
    symbols = [" btcusdt ", "ETHUSDT", "BTCUSDT"]
    intervals = [m5, h1, m5]
    end = START + 2 * hour
    result = await update_market_data(
        symbols, intervals, start=START, end=end, db_path=path
    )
    assert result == {
        ("BTCUSDT", m5): 12,
        ("BTCUSDT", h1): 2,
        ("ETHUSDT", m5): 24,
        ("ETHUSDT", h1): 2,
    }
    assert len(calls) == 4
    assert ("BTCUSDT", m5, START + hour) in calls
    calls.clear()
    repeated = await update_market_data(symbols, intervals, end=end, db_path=path)
    assert repeated == dict.fromkeys(result, 0)
    assert not calls


@pytest.mark.parametrize(
    "symbols, intervals", [("BTCUSDT", [Timeframe.M5]), (["BTCUSDT"], Timeframe.M5)]
)
async def test_batch_rejects_scalar_strings(symbols, intervals, tmp_path):
    with pytest.raises(TypeError):
        await update_market_data(symbols, intervals, db_path=str(tmp_path / "test.db"))
