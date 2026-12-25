from dataclasses import fields
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pandas as pd

from .models import Instrument, StoredInstrument, Timeframe


class Storage:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self._conn: duckdb.DuckDBPyConnection | None = None

    @property
    def connection(self) -> duckdb.DuckDBPyConnection:
        if self._conn is None:
            raise RuntimeError("Database connection is not established.")

        return self._conn

    def connect(self) -> None:
        if self._conn is None:
            self.db_path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )
            self._conn = duckdb.connect(self.db_path)
            self._conn.execute("SET TimeZone = 'UTC'")

    def initialize(self) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        self.connection.execute(schema)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def upsert_instrument(self, instrument: Instrument) -> int:
        query = """
            INSERT INTO market_data.instruments BY NAME
            SELECT unnest($instrument)
            ON CONFLICT (provider, provider_instrument_id)
            DO UPDATE SET
                symbol = excluded.symbol,
                exchange = excluded.exchange,
                asset_class = excluded.asset_class,
                instrument_type = excluded.instrument_type,
                base_currency = excluded.base_currency,
                quote_currency = excluded.quote_currency,
                timezone = excluded.timezone,
                volume_type = excluded.volume_type,
                is_active = excluded.is_active
        """

        data = {
            field.name: getattr(instrument, field.name) for field in fields(Instrument)
        }
        self.connection.execute(query, {"instrument": data})

        result = self.connection.execute(
            """
            SELECT id
            FROM market_data.instruments
            WHERE provider = ?
            AND provider_instrument_id = ?
            """,
            [instrument.provider, instrument.provider_instrument_id],
        ).fetchone()

        if result is None:
            raise RuntimeError("Failed to retrieve instrument ID.")

        return result[0]

    def get_instrument(
        self, provider: str, provider_instrument_id: str
    ) -> StoredInstrument | None:
        result = self.connection.execute(
            """
            SELECT *
            FROM market_data.instruments
            WHERE provider = ?
            AND provider_instrument_id = ?
            """,
            [provider, provider_instrument_id],
        )

        row = result.fetchone()
        if row is None:
            return None

        columns = [column[0] for column in result.description]
        data = dict(zip(columns, row))

        instrument = StoredInstrument(**data)

        return instrument

    def list_instruments(self) -> list[StoredInstrument]:
        result = self.connection.execute(
            """
            SELECT *
            FROM market_data.instruments
            ORDER BY id
            """
        )

        rows = result.fetchall()
        columns = [column[0] for column in result.description]

        return [StoredInstrument(**dict(zip(columns, row))) for row in rows]

    def insert_candles(
        self,
        instrument_id: int,
        timeframe: str,
        candles: pd.DataFrame,
    ) -> int:
        if candles.empty:
            return 0

        query = """
            INSERT INTO market_data.candles BY NAME
            SELECT
                $instrument_id AS instrument_id,
                $timeframe AS timeframe,
                *
            FROM candles
            ON CONFLICT (instrument_id, timeframe, open_time)
            DO NOTHING
        """

        result = self.connection.execute(
            query,
            {
                "instrument_id": instrument_id,
                "timeframe": timeframe,
            },
        )

        return result.fetchone()[0]

    def series_coverage(
        self,
        provider: str,
        prefix: str,
    ) -> dict[tuple[str, Timeframe], tuple[datetime, datetime]]:
        rows = self.connection.execute(
            """
            SELECT i.symbol, c.timeframe, min(c.open_time), max(c.close_time)
            FROM market_data.candles c
            JOIN market_data.instruments i ON i.id = c.instrument_id
            WHERE i.provider = ?
              AND i.provider_instrument_id = ? || i.symbol
            GROUP BY i.symbol, c.timeframe
            ORDER BY i.symbol, c.timeframe
        """,
            [provider, prefix],
        ).fetchall()
        return {
            (symbol, Timeframe(tf)): (first, last) for symbol, tf, first, last in rows
        }

    def get_last_close_time(
        self, instrument_id: int, timeframe: str
    ) -> datetime | None:
        row = self.connection.execute(
            """
            SELECT max(close_time)
            FROM market_data.candles
            WHERE instrument_id = ? AND timeframe = ?
            """,
            [instrument_id, timeframe],
        ).fetchone()
        return row[0]

    def get_candles(
        self,
        instrument_id: int,
        timeframe: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
        as_of: datetime | None = None,
    ) -> pd.DataFrame:
        """Return available candles in [start, end), oldest first."""
        if limit is not None and (type(limit) is not int or limit <= 0):
            raise ValueError("limit must be a positive integer")

        conditions = [
            "instrument_id = $instrument_id",
            "timeframe = $timeframe",
            "available_at <= $as_of",
        ]

        params: dict[str, object] = {
            "instrument_id": instrument_id,
            "timeframe": timeframe,
            "as_of": datetime.now(UTC) if as_of is None else as_of,
        }

        if start is not None:
            conditions.append("open_time >= $start")
            params["start"] = start

        if end is not None:
            conditions.append("open_time < $end")
            params["end"] = end

        where = " AND ".join(conditions)
        query = f"""
            SELECT open_time, close_time, open, high, low, close, volume, available_at
            FROM market_data.candles
            WHERE {where}
        """

        if limit is not None:
            params["limit"] = limit
            query = f"""
                SELECT * FROM (
                    {query}
                    ORDER BY open_time DESC
                    LIMIT $limit
                ) AS latest
            """

        return self.connection.execute(query + " ORDER BY open_time ASC", params).df()

    def candle_summary(
        self,
        symbol: str | None,
        timeframe: Timeframe | None,
        as_of: datetime,
        provider: str | None = "binance",
        prefix: str = "usdm:",
    ) -> pd.DataFrame:
        """Aggregate visible series without loading OHLCV into Python."""
        result = self.connection.execute(
            """
            SELECT i.id AS instrument_id, i.provider, i.asset_class, i.symbol, c.timeframe,
                   count(*) AS candles, min(c.open_time) AS first_open,
                   max(c.close_time) AS last_close
            FROM market_data.candles c
            JOIN market_data.instruments i ON c.instrument_id = i.id
            WHERE ($provider IS NULL OR (i.provider = $provider
              AND i.provider_instrument_id = $prefix || i.symbol))
              AND ($symbol IS NULL OR i.symbol = $symbol)
              AND ($tf IS NULL OR c.timeframe = $tf)
              AND c.available_at <= $cutoff
            GROUP BY i.id, i.provider, i.asset_class, i.symbol, c.timeframe
            ORDER BY i.provider, i.symbol, c.timeframe
            """,
            {
                "symbol": symbol.strip().upper() if symbol is not None else None,
                "tf": Timeframe(timeframe).value if timeframe is not None else None,
                "cutoff": as_of,
                "provider": provider,
                "prefix": prefix,
            },
        ).df()
        return (
            result
            if provider is None
            else result.drop(columns=["provider", "asset_class"])
        )
