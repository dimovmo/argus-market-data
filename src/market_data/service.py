import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import product

from .models import Instrument, Timeframe
from .providers.binance import BinanceProvider
from .providers.dukascopy import DukascopyProvider
from .storage import Storage
from .validation import TIMEFRAME_DURATIONS, validate_candles


class MarketDataService:
    def __init__(
        self, storage: Storage, provider: BinanceProvider | DukascopyProvider
    ) -> None:
        self.storage = storage
        self.provider = provider
        self.source, self.prefix = (
            ("dukascopy", "bid:")
            if isinstance(provider, DukascopyProvider)
            else ("binance", "usdm:")
        )

    async def update(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> int:
        """Append closed candles. Start seeds an empty series."""
        timeframe = Timeframe(timeframe)
        symbol = symbol.strip().upper()

        if not symbol:
            raise ValueError("Symbol is required")
        for value in (start, end):
            if value is not None and value.utcoffset() is None:
                raise ValueError("Dates must be timezone-aware")

        now = datetime.now(UTC)
        cutoff = min(end, now) if end is not None else now
        key = self.prefix + symbol
        instrument = self.storage.get_instrument(self.source, key)
        last = (
            self.storage.get_last_close_time(instrument.id, timeframe.value)
            if instrument
            else None
        )
        cursor = last or start

        if cursor is None:
            raise ValueError("Provide start for the first download")
        return await self._load_range(symbol, timeframe, cursor, cutoff)

    async def sync(
        self,
        symbols: Sequence[str] | None = None,
        timeframes: Sequence[Timeframe] | None = None,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> dict[tuple[str, Timeframe], int]:
        if isinstance(symbols, str) or isinstance(timeframes, str):
            raise TypeError("Pass symbols and timeframes as lists or tuples")
        if any(t is not None and t.utcoffset() is None for t in (start, end)):
            raise ValueError("Dates must be timezone-aware")
        if start is not None and end is not None and start >= end:
            raise ValueError("Start must be earlier than end")

        now = datetime.now(UTC)
        cutoff = min(end, now) if end is not None else now
        tickers = (
            None
            if symbols is None
            else dict.fromkeys(s.strip().upper() for s in symbols)
        )
        intervals = (
            None if timeframes is None else dict.fromkeys(map(Timeframe, timeframes))
        )
        if tickers and "" in tickers:
            raise ValueError("Symbol is required")

        if isinstance(self.provider, DukascopyProvider):
            for tf in intervals or ():
                self.provider.check_timeframe(tf)
            for ticker in tickers or ():
                self.provider.asset_class(ticker)

        coverage = self.storage.series_coverage(self.source, self.prefix)
        if tickers is not None and intervals is not None:
            pairs = list(product(tickers, intervals))
        else:
            pairs = [
                (symbol, tf)
                for symbol, tf in coverage
                if (tickers is None or symbol in tickers)
                and (intervals is None or tf in intervals)
            ]
        for pair in pairs:
            if pair not in coverage and start is None:
                raise ValueError(
                    f"Provide start for the first download of {pair[0]} {pair[1]}"
                )

        async def sync_pair(symbol: str, tf: Timeframe) -> int:
            bounds = coverage.get((symbol, tf))
            if bounds is None:
                assert start is not None
                return await self._load_range(symbol, tf, start, cutoff)
            first, last = bounds
            count = 0
            if start is not None and start < first:
                count += await self._load_range(symbol, tf, start, min(first, cutoff))
            cursor = max(last, start) if start is not None else last
            if cursor < cutoff:
                count += await self._load_range(symbol, tf, cursor, cutoff)
            return count

        async with asyncio.TaskGroup() as tasks:
            jobs = {pair: tasks.create_task(sync_pair(*pair)) for pair in pairs}
        return {pair: job.result() for pair, job in jobs.items()}

    async def _load_range(
        self, symbol: str, timeframe: Timeframe, cursor: datetime, cutoff: datetime
    ) -> int:
        key = self.prefix + symbol
        step = TIMEFRAME_DURATIONS.get(timeframe)

        if cursor >= cutoff or (step is not None and cursor + step > cutoff):
            return 0

        candles = await self.provider.fetch_candles(
            symbol, timeframe, start=cursor, end=cutoff
        )

        if candles.empty:
            return 0

        validate_candles(candles, timeframe)
        candles = candles.loc[
            (candles["open_time"] >= cursor) & (candles["available_at"] <= cutoff)
        ]

        if candles.empty:
            return 0

        # Another task may have updated this series during the HTTP request.
        instrument = self.storage.get_instrument(self.source, key)
        if instrument is None and self.source == "dukascopy":
            instrument_id = self.storage.upsert_instrument(
                Instrument(
                    provider=self.source,
                    provider_instrument_id=key,
                    symbol=symbol,
                    asset_class=self.provider.asset_class(symbol),
                    instrument_type="spot",
                    base_currency=symbol[:3],
                    quote_currency=symbol[3:],
                    timezone="UTC",
                )
            )
        elif instrument is None:
            instrument_id = self.storage.upsert_instrument(
                Instrument(
                    provider="binance",
                    provider_instrument_id=key,
                    symbol=symbol,
                    asset_class="crypto",
                    instrument_type="perpetual",
                    exchange="binance",
                    timezone="UTC",
                    volume_type="base",
                )
            )
        else:
            instrument_id = instrument.id

        return self.storage.insert_candles(instrument_id, timeframe.value, candles)


async def update_market_data(
    symbols: Sequence[str],
    timeframes: Sequence[Timeframe],
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    db_path: str = "data/argus.duckdb",
) -> dict[tuple[str, Timeframe], int]:
    """Return the number of new candles for each unique symbol and timeframe."""
    if isinstance(symbols, str) or isinstance(timeframes, str):
        raise TypeError("Pass symbols and timeframes as lists or tuples")

    tickers = dict.fromkeys(symbol.strip().upper() for symbol in symbols)
    intervals = dict.fromkeys(Timeframe(value) for value in timeframes)
    if "" in tickers:
        raise ValueError("Symbol is required")
    if not tickers or not intervals:
        return {}

    if end is None:
        end = datetime.now(UTC)
    storage = Storage(db_path)

    try:
        storage.connect()
        storage.initialize()
        service = MarketDataService(storage, BinanceProvider())
        jobs = {}

        async with asyncio.TaskGroup() as tasks:
            for symbol, timeframe in product(tickers, intervals):
                jobs[symbol, timeframe] = tasks.create_task(
                    service.update(symbol, timeframe, start=start, end=end)
                )

        return {pair: job.result() for pair, job in jobs.items()}

    finally:
        storage.close()
