from datetime import UTC
from unittest.mock import patch

import pandas as pd
import pytest

from market_data import MarketData, Timeframe
from market_data.models import Instrument, StoredInstrument
from market_data.storage import Storage


def test_empty_catalog(tmp_path):
    market = MarketData(tmp_path / "empty.duckdb")
    assert market.list_instruments() == []
    assert market.get_instrument("BTCUSDT") is None


def test_list_and_lookup_local_instruments(tmp_path):
    path = tmp_path / "catalog.duckdb"
    storage = Storage(path)
    symbols = ["BTCUSDT", "ETHUSDT"]
    try:
        storage.connect()
        storage.initialize()
        for symbol in symbols:
            storage.upsert_instrument(
                Instrument("binance", f"usdm:{symbol}", symbol, "crypto", "perpetual")
            )
    finally:
        storage.close()

    market = MarketData(path)
    instruments = market.list_instruments()
    assert all(isinstance(item, StoredInstrument) for item in instruments)
    assert [item.symbol for item in instruments] == symbols
    assert market.get_instrument(" btcusdt ") == instruments[0]


@pytest.fixture
def market(tmp_path):
    api = MarketData(tmp_path / "candles.duckdb")
    times = pd.date_range("2025-01-01", periods=4, freq="5min", tz="UTC")
    starts = times[[0, 1, 3]]
    ends = starts + pd.Timedelta(minutes=5)
    frame = pd.DataFrame(
        {
            "open_time": starts,
            "close_time": ends,
            "available_at": ends,
            "open": 100,
            "high": 105,
            "low": 99,
            "close": [101, 102, 103],
            "volume": 5,
        }
    )
    with api._storage() as storage:
        key = storage.upsert_instrument(
            Instrument("binance", "usdm:BTCUSDT", "BTCUSDT", "crypto", "perpetual")
        )
        storage.insert_candles(key, "5m", frame)
    return api


def test_read_range_and_cutoff(market):
    start = pd.Timestamp("2025-01-01", tz="UTC")
    times = pd.date_range(start, periods=4, freq="5min")
    result = market.get_candles(" btcusdt ", Timeframe.M5, start=times[1], end=times[3])
    assert result.close.tolist() == [102]
    past = market.get_candles("BTCUSDT", Timeframe.M5, as_of=times[2], limit=1)
    assert past.close.tolist() == [102]


def test_fill_optional_and_limited(market):
    filled = market.get_candles("BTCUSDT", Timeframe.M5, limit=2, fill_missing=True)
    assert filled.is_synthetic.tolist() == [True, False]
    assert filled.close.tolist() == [102, 103]
    raw = market.get_candles("BTCUSDT", Timeframe.M5)
    assert raw.open_time.dt.minute.tolist() == [0, 5, 15]


def test_missing_instrument_or_timeframe(market):
    with pytest.raises(ValueError, match="ETHUSDT"):
        market.get_candles("ETHUSDT", Timeframe.M5)
    assert market.get_candles("BTCUSDT", Timeframe.H1).empty


def test_mtf_one_cutoff_and_one_read_per_timeframe(market):
    with patch.object(market, "get_candles", wraps=market.get_candles) as read:
        result = market.get_mtf("BTCUSDT", [Timeframe.M5, Timeframe.H1, Timeframe.M5])
    assert list(result) == [Timeframe.M5, Timeframe.H1]
    assert result[Timeframe.H1].empty
    first, second = read.call_args_list
    cutoff = first.kwargs["as_of"]
    assert cutoff.tzinfo == UTC
    assert second.kwargs["as_of"] is cutoff


def test_mtf_historical_cutoff_and_filters(market):
    times = pd.date_range("2025-01-01", periods=5, freq="5min", tz="UTC")
    result = market.get_mtf(
        "BTCUSDT",
        [Timeframe.M5, Timeframe.H1],
        start=times[0],
        end=times[4],
        as_of=times[2],
        limit=1,
        fill_missing=True,
    )
    assert result[Timeframe.M5].open_time.tolist() == [times[1]]
    assert result[Timeframe.M5].is_synthetic.tolist() == [False]
    assert result[Timeframe.H1].empty
    subset = market.get_mtf("BTCUSDT", [Timeframe.M5], start=times[1], end=times[3])
    assert subset[Timeframe.M5].open_time.tolist() == [times[1]]


def test_mtf_rejects_scalar_timeframe(market):
    with pytest.raises(TypeError, match="timeframes"):
        market.get_mtf("BTCUSDT", Timeframe.M5)


def test_empty_diagnostics(tmp_path):
    api = MarketData(tmp_path / "empty.duckdb")
    assert api.info().empty
    report = api.validate()
    assert report.empty
    assert {"status", "missing_candles", "error"} <= set(report.columns)


def test_diagnostics_raw_gap(market):
    info = market.info(" btcusdt ", Timeframe.M5)
    assert info.candles.tolist() == [3]
    assert info.first_open[0] == pd.Timestamp("2025-01-01", tz="UTC")
    assert info.last_close[0] == pd.Timestamp("2025-01-01 00:20", tz="UTC")
    assert market.info("ETHUSDT").empty
    assert market.validate(timeframe=Timeframe.H1).empty
    report = market.validate()
    assert report.status.tolist() == ["warning"]
    assert report.missing_candles.tolist() == [1]
    pd.testing.assert_frame_equal(market.info(), info)


def test_diagnostics_isolate_errors_and_check_calendar(market):
    with market._storage() as storage:
        key = market.get_instrument("BTCUSDT").id
        for tf, start, end in [
            ("1M", "2024-02-01", "2024-03-01"),
            ("1M", "2024-04-01", "2024-05-01"),
            ("1w", "2025-01-06", "2025-01-13"),
            ("1d", "2025-01-01", "2025-01-03"),
            ("1h", "2025-01-01 00:05", "2025-01-01 01:05"),
            ("15m", "2100-01-01", "2100-01-01 00:15"),
        ]:
            storage.connection.execute(
                """INSERT INTO market_data.candles
                (instrument_id,timeframe,open_time,close_time,open,high,low,close,available_at)
                VALUES (?,?,?,?,1,2,1,2,?)""",
                [key, tf, start, end, end],
            )
    report = market.validate("BTCUSDT").set_index("timeframe")
    assert report.loc["1M", "missing_candles"] == 1
    assert report.loc["1w", "status"] == "ok"
    assert report.loc["1d", "status"] == "error"
    assert "grid" in report.loc["1h", "error"]
    assert "15m" not in report.index


def test_diagnostics_detect_nonfinite_prices(market):
    with market._storage() as storage:
        storage.connection.execute(
            "UPDATE market_data.candles SET high = 'Infinity'::DOUBLE"
        )
    report = market.validate("BTCUSDT", Timeframe.M5)
    assert report.status.tolist() == ["error"]
    assert "OHLC" in report.error[0]
    assert pd.isna(report.missing_candles[0])
