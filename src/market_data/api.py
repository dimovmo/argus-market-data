from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from .models import StoredInstrument, Timeframe
from .monitoring import diagnose
from .preprocessing import fill_gaps
from .storage import Storage
from .service import MarketDataService
from .providers.binance import BinanceProvider
from .providers.dukascopy import DukascopyProvider
from .validation import count_binance_gaps, validate_candles


class MarketData:
    def __init__(
        self, db_path: str | Path = "data/argus.duckdb", *, provider: str = "binance"
    ) -> None:
        self._db_path = db_path
        self._source = provider
        if provider == "binance":
            self._prefix = "usdm:"
            self._provider = BinanceProvider()
        elif provider == "dukascopy":
            self._prefix = "bid:"
            self._provider = DukascopyProvider()
        else:
            raise ValueError(f"Unknown provider: {provider}")

    @contextmanager
    def _storage(self) -> Generator[Storage, None, None]:
        storage = Storage(self._db_path)

        try:
            storage.connect()
            storage.initialize()
            yield storage
        finally:
            storage.close()

    def _lookup_instrument(
        self, storage: Storage, symbol: str
    ) -> StoredInstrument | None:
        return storage.get_instrument(
            self._source, f"{self._prefix}{symbol.strip().upper()}"
        )

    def get_instrument(self, symbol: str) -> StoredInstrument | None:
        with self._storage() as storage:
            return self._lookup_instrument(storage, symbol)

    def list_instruments(self) -> list[StoredInstrument]:
        with self._storage() as storage:
            return [
                item
                for item in storage.list_instruments()
                if item.provider == self._source
                and item.provider_instrument_id == self._prefix + item.symbol
            ]

    def get_candles(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
        as_of: datetime | None = None,
        fill_missing: bool = False,
    ) -> pd.DataFrame:
        """Read local candles in chronological order. Limit includes synthetic rows."""
        timeframe = Timeframe(timeframe)

        with self._storage() as storage:
            instrument = self._lookup_instrument(storage, symbol)

            if instrument is None:
                raise ValueError(f"Unknown instrument: {symbol}")

            candles = storage.get_candles(
                instrument_id=instrument.id,
                timeframe=timeframe.value,
                start=start,
                end=end,
                limit=limit,
                as_of=as_of,
            )

        if fill_missing and self._source != "binance":
            raise ValueError("Forex gap filling requires a session calendar")
        if fill_missing:
            candles = fill_gaps(candles, timeframe)

            if limit is not None:
                candles = candles.tail(limit).reset_index(drop=True)

        return candles

    def get_mtf(
        self,
        symbol: str,
        timeframes: Sequence[Timeframe],
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int | None = None,
        as_of: datetime | None = None,
        fill_missing: bool = False,
    ) -> dict[Timeframe, pd.DataFrame]:
        """Read each unique timeframe at the same availability cutoff."""
        if isinstance(timeframes, str):
            raise TypeError("Pass timeframes as a list or tuple")
        if as_of is None:
            as_of = datetime.now(UTC)

        return {
            timeframe: self.get_candles(
                symbol,
                timeframe,
                start=start,
                end=end,
                limit=limit,
                as_of=as_of,
                fill_missing=fill_missing,
            )
            for timeframe in dict.fromkeys(map(Timeframe, timeframes))
        }

    async def sync(
        self,
        symbols: Sequence[str] | None = None,
        timeframes: Sequence[Timeframe] | None = None,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> dict[tuple[str, Timeframe], int]:
        """Extend history around existing series, leaving internal gaps untouched."""
        with self._storage() as storage:
            service = MarketDataService(storage, self._provider)
            return await service.sync(symbols, timeframes, start=start, end=end)

    def dashboard(self, *, port: int = 8765, open_browser: bool = True):
        """Show this instance in a background dashboard. Call close() to stop it."""
        from .dashboard import DashboardSession

        return DashboardSession(self, port, open_browser)

    def dashboard_report(self, symbol: str | None = None) -> list[dict]:
        """Inspect all saved providers using one availability cutoff."""
        cutoff = datetime.now(UTC)
        result = []
        with self._storage() as storage:
            summary = storage.candle_summary(symbol, None, cutoff, provider=None)
            for row in summary.itertuples(index=False):
                candles = storage.get_candles(
                    row.instrument_id, row.timeframe, as_of=cutoff
                )
                item = row._asdict()
                item["first_open"] = row.first_open.isoformat()
                item["last_close"] = row.last_close.isoformat()
                try:
                    gaps, late = diagnose(candles, row, cutoff)
                except (TypeError, ValueError) as exc:
                    item.update(
                        status="error", error=str(exc), missing_candles=None, late=None
                    )
                else:
                    item.update(
                        status="warning" if gaps else "ok",
                        error=None,
                        missing_candles=gaps,
                        late=late,
                    )
                result.append(item)
        return result

    def series_candles(
        self, instrument_id: int, tf: Timeframe, limit: int
    ) -> pd.DataFrame:
        """Instrument IDs uniquely identify the provider and instrument in this database."""
        with self._storage() as storage:
            return storage.get_candles(instrument_id, tf.value, limit=limit)

    def info(
        self, symbol: str | None = None, timeframe: Timeframe | None = None
    ) -> pd.DataFrame:
        with self._storage() as storage:
            summary = storage.candle_summary(
                symbol, timeframe, datetime.now(UTC), self._source, self._prefix
            )
        return summary.drop(columns="instrument_id")

    def validate(
        self, symbol: str | None = None, timeframe: Timeframe | None = None
    ) -> pd.DataFrame:
        """Check raw local series independently, reporting the first error per series."""
        cutoff = datetime.now(UTC)
        checks = []
        with self._storage() as storage:
            summary = storage.candle_summary(
                symbol, timeframe, cutoff, self._source, self._prefix
            )
            for row in summary.itertuples(index=False):
                candles = storage.get_candles(
                    row.instrument_id, row.timeframe, as_of=cutoff
                )
                try:
                    tf = Timeframe(row.timeframe)
                    validate_candles(candles, tf)
                    missing = (
                        count_binance_gaps(candles, tf)
                        if self._source == "binance"
                        else None
                    )
                except (ValueError, TypeError) as error:
                    checks.append(("error", None, str(error)))
                else:
                    checks.append(("warning" if missing else "ok", missing, None))

        report = pd.DataFrame(checks, columns=["status", "missing_candles", "error"])
        report["missing_candles"] = report["missing_candles"].astype("Int64")
        return summary.drop(columns="instrument_id").join(report)
