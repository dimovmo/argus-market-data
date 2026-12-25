"""Opt-in integration test. Uses public Binance endpoints and a temporary database."""

import asyncio
import os
from datetime import UTC, datetime

import pytest

from market_data import MarketData, Timeframe


@pytest.mark.skipif(os.getenv("ARGUS_LIVE") != "1", reason="Requires Binance access")
def test_binance_round_trip(tmp_path):
    market = MarketData(tmp_path / "live.duckdb")
    symbols = ["BTCUSDT", "ETHUSDT"]
    daily, hourly, minutes = Timeframe.D1, Timeframe.H1, Timeframe.M5
    end = datetime(2026, 1, 1, tzinfo=UTC)

    async def sync():
        counts = await market.sync(
            symbols, [daily], start=datetime(2023, 1, 1, tzinfo=UTC), end=end
        )
        counts.update(
            await market.sync(
                symbols,
                [hourly, minutes],
                start=datetime(2025, 12, 29, tzinfo=UTC),
                end=end,
            )
        )
        assert counts == {
            (symbol, tf): count
            for symbol in symbols
            for tf, count in [(daily, 1096), (hourly, 72), (minutes, 864)]
        }
        assert await market.sync(end=end) == dict.fromkeys(counts, 0)

    asyncio.run(sync())
    report = market.validate()
    assert len(report) == 6
    assert report.status.eq("ok").all(), report.to_string()
    cutoff = datetime(2025, 12, 30, 14, 15, tzinfo=UTC)
    for symbol in symbols:
        frames = market.get_mtf(symbol, [daily, hourly, minutes], as_of=cutoff, limit=1)
        assert frames[daily].close_time.item() == cutoff.replace(hour=0, minute=0)
        assert frames[hourly].close_time.item() == cutoff.replace(minute=0)
        assert frames[minutes].close_time.item() == cutoff
