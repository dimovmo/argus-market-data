from dataclasses import replace
from datetime import datetime, timezone

import duckdb
import pandas as pd
import pytest

from market_data.models import Instrument, StoredInstrument
from market_data.storage import Storage


@pytest.fixture
def storage(tmp_path):
    db = Storage(tmp_path / "data" / "test.duckdb")
    try:
        db.connect()
        db.initialize()
        yield db
    finally:
        db.close()


@pytest.fixture
def btc():
    return Instrument(
        provider="binance",
        provider_instrument_id="spot:BTCUSDT",
        symbol="BTCUSDT",
        asset_class="crypto",
        instrument_type="spot",
    )


def test_disconnected_storage(tmp_path):
    db = Storage(tmp_path / "test.duckdb")
    db.close()
    with pytest.raises(RuntimeError):
        db.initialize()


def test_connection_lifecycle(storage):
    conn = storage.connection
    storage.connect()
    assert storage.connection is conn
    assert conn.execute("SELECT current_setting('TimeZone')").fetchone() == ("UTC",)
    storage.close()
    storage.close()
    with pytest.raises(duckdb.ConnectionException):
        conn.execute("SELECT 1")
    with pytest.raises(RuntimeError):
        _ = storage.connection


def test_empty_catalog(storage):
    assert storage.list_instruments() == []
    assert storage.get_instrument("binance", "missing") is None


def test_reopen_and_initialize_preserves_instrument(storage, btc):
    instrument_id = storage.upsert_instrument(btc)
    storage.close()
    storage.connect()
    storage.initialize()
    saved = storage.get_instrument(btc.provider, btc.provider_instrument_id)
    assert isinstance(saved, StoredInstrument)
    assert saved.id == instrument_id
    assert saved.symbol == btc.symbol
    assert saved.exchange is None
    assert saved.created_at.tzinfo is not None


def test_same_symbol_across_markets_and_providers(storage, btc):
    instruments = [
        btc,
        replace(btc, provider="other"),
        replace(btc, provider_instrument_id="usdm:BTCUSDT", instrument_type="perpetual"),
    ]
    ids = [storage.upsert_instrument(item) for item in instruments]
    assert len(set(ids)) == 3
    rows = storage.list_instruments()
    assert [row.id for row in rows] == sorted(ids)
    for item, expected_id in zip(instruments, ids):
        saved = storage.get_instrument(item.provider, item.provider_instrument_id)
        assert saved.id == expected_id
        assert saved in rows


def test_upsert_preserves_system_fields_and_linked_candles(storage, btc):
    instrument_id = storage.upsert_instrument(btc)
    saved = storage.get_instrument(btc.provider, btc.provider_instrument_id)
    storage.connection.execute(
        """
        INSERT INTO market_data.candles
            (instrument_id, timeframe, open_time, close_time, open, high, low,
             close, volume, available_at)
        VALUES (?, '5m', '2025-01-01 10:00:00+00', '2025-01-01 10:05:00+00',
                100, 105, 99, 103, 10, '2025-01-01 10:05:00+00')
        """,
        [instrument_id],
    )
    updated = replace(saved, exchange="binance", is_active=False)
    incoming = replace(
        updated, id=instrument_id + 100, created_at=datetime(2000, 1, 1, tzinfo=timezone.utc)
    )
    assert storage.upsert_instrument(incoming) == instrument_id
    assert storage.list_instruments() == [updated]
    assert storage.connection.execute(
        "SELECT instrument_id, close FROM market_data.candles"
    ).fetchall() == [(instrument_id, 103)]


def candle_frame(minutes=5):
    start = pd.date_range("2025-01-01", periods=3, freq=f"{minutes}min", tz="UTC")
    end = start + pd.Timedelta(minutes=minutes)
    return pd.DataFrame(dict(
        open_time=start, close_time=end, open=100, high=105, low=99,
        close=[101, 102, 103], volume=10, available_at=end,
    ))


def test_insert_overlapping_batches(storage, btc):
    instrument_id = storage.upsert_instrument(btc)
    df = candle_frame()
    storage.insert_candles(instrument_id, "5m", df.iloc[:2])
    storage.insert_candles(instrument_id, "5m", df.iloc[1:])
    storage.insert_candles(instrument_id, "5m", df)
    assert storage.connection.execute(
        "SELECT close FROM market_data.candles ORDER BY open_time"
    ).fetchall() == [(101,), (102,), (103,)]


def test_candles_independent_by_market_and_timeframe(storage, btc):
    first = storage.upsert_instrument(btc)
    second = storage.upsert_instrument(replace(btc, provider="other"))
    storage.insert_candles(first, "5m", candle_frame())
    storage.insert_candles(first, "15m", candle_frame(15))
    storage.insert_candles(second, "5m", candle_frame())
    rows = storage.connection.execute(
        "SELECT instrument_id, timeframe, count(*) FROM market_data.candles GROUP BY ALL"
    ).fetchall()
    assert set(rows) == {(first, "5m", 3), (first, "15m", 3), (second, "5m", 3)}


def test_empty_candles(storage, btc):
    storage.insert_candles(storage.upsert_instrument(btc), "5m", pd.DataFrame())
    assert storage.connection.execute("SELECT count(*) FROM market_data.candles").fetchone() == (0,)


def test_get_candles_range_and_order(storage, btc):
    instrument_id = storage.upsert_instrument(btc)
    df = candle_frame()
    storage.insert_candles(instrument_id, "5m", df.iloc[::-1])
    storage.insert_candles(instrument_id, "15m", candle_frame(15))
    other = storage.upsert_instrument(replace(btc, provider="other"))
    storage.insert_candles(other, "5m", df)
    result = storage.get_candles(instrument_id, "5m")
    assert result.columns.tolist() == df.columns.tolist()
    assert result.close.tolist() == [101, 102, 103]
    times = df.open_time
    subset = storage.get_candles(
        instrument_id, "5m", start=times[0], end=times[2], limit=2
    )
    assert subset.close.tolist() == [101, 102]
    assert storage.get_candles(instrument_id, "5m", start=times[1]).close.tolist() == [102, 103]
    assert storage.get_candles(instrument_id, "5m", limit=2).close.tolist() == [102, 103]


def test_get_candles_availability_before_limit(storage, btc):
    instrument_id = storage.upsert_instrument(btc)
    df = candle_frame()
    df.loc[2, "available_at"] = pd.Timestamp("2100-01-01", tz="UTC")
    storage.insert_candles(instrument_id, "5m", df)
    assert storage.get_candles(instrument_id, "5m").close.tolist() == [101, 102]
    result = storage.get_candles(instrument_id, "5m", as_of=df.close_time[2], limit=1)
    assert result.close.tolist() == [102]
    exact = storage.get_candles(instrument_id, "5m", as_of=df.close_time[0])
    assert exact.close.tolist() == [101]
    empty = storage.get_candles(instrument_id, "5m", as_of=df.open_time[0])
    assert empty.empty and empty.columns.tolist() == df.columns.tolist()


@pytest.mark.parametrize("limit", [0, -1, 1.5, True])
def test_get_candles_invalid_limit(storage, limit):
    with pytest.raises(ValueError, match="limit"):
        storage.get_candles(1, "5m", limit=limit)
