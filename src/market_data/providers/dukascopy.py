"""Native Dukascopy BID bars via the synchronous v1 chart feed."""

import asyncio
from datetime import UTC, datetime, timedelta

import dukascopy_python as duka
import pandas as pd
import requests
from dukascopy_python.instruments import INSTRUMENT_CODE_TO_DATA

from ..models import Timeframe
from ..validation import REQUIRED_COLUMNS, TIMEFRAME_DURATIONS, validate_candles

INTERVALS = {
    Timeframe.M5: (5, duka.TimeUnit.MINUTE),
    Timeframe.M15: (15, duka.TimeUnit.MINUTE),
    Timeframe.H1: (1, duka.TimeUnit.HOUR),
    Timeframe.H4: (4, duka.TimeUnit.HOUR),
    Timeframe.D1: (1, duka.TimeUnit.DAY),
    Timeframe.W1: (1, duka.TimeUnit.WEEK),
    Timeframe.MN1: (1, duka.TimeUnit.MONTH),
}


class _Session(requests.Session):
    def get(self, url, **kwargs):
        response = super().get(url, timeout=(5, 30), **kwargs)
        response.raise_for_status()
        return response


class DukascopyProvider:
    @staticmethod
    def check_timeframe(tf: Timeframe) -> None:
        if tf not in INTERVALS:
            raise ValueError(f"No native Dukascopy interval for {tf}")

    @staticmethod
    def asset_class(symbol: str) -> str:
        code = f"{symbol[:3]}-{symbol[3:]}"
        group = INSTRUMENT_CODE_TO_DATA.get(code, {}).get("platformGroupId")
        if group == "FX_METAL":
            return "metal"
        if group in {"FX_MAJOR", "FX_CROSS", "FX_RSRV"}:
            return "forex"
        raise ValueError(f"Unknown Dukascopy currency pair or metal: {symbol}")

    async def fetch_candles(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        start: datetime,
        end: datetime | None = None,
    ) -> pd.DataFrame:
        symbol = symbol.strip().upper()
        self.asset_class(symbol)
        tf = Timeframe(timeframe)
        self.check_timeframe(tf)
        if any(t is not None and t.utcoffset() is None for t in (start, end)):
            raise ValueError("Dates must be timezone-aware")
        now = datetime.now(UTC)
        cutoff = min(now, end.astimezone(UTC)) if end else now
        start = start.astimezone(UTC)
        if start >= cutoff:
            return pd.DataFrame(columns=sorted(REQUIRED_COLUMNS))
        return await asyncio.to_thread(self._fetch, symbol, tf, start, cutoff)

    @staticmethod
    def _fetch(
        symbol: str, tf: Timeframe, start: datetime, cutoff: datetime
    ) -> pd.DataFrame:
        interval, unit = INTERVALS[tf]
        # Feed v2 aggregates multi-hour bars locally. Always use v1.
        bars = duka.fetch_candles(
            instrument=f"{symbol[:3]}-{symbol[3:]}",
            interval=interval,
            time_unit=unit,
            offer_side=duka.OfferSide.BID,
            start=start,
            end=cutoff,
            version=1,
            create_session=_Session,
        )
        df = pd.DataFrame.from_records(
            ((b.timestamp, b.open, b.high, b.low, b.close, b.volume) for b in bars),
            columns=["open_time", "open", "high", "low", "close", "volume"],
        )
        if df.empty:
            return pd.DataFrame(columns=sorted(REQUIRED_COLUMNS))
        times = pd.to_datetime(df.open_time, utc=True)
        df["open_time"] = times
        if tf == Timeframe.MN1:
            closes = times + pd.offsets.MonthBegin()
        elif tf == Timeframe.W1:
            closes = times + timedelta(days=7)
        elif tf == Timeframe.D1:
            closes = times + timedelta(days=1)
        else:
            closes = times + TIMEFRAME_DURATIONS[tf]
        df["close_time"] = df["available_at"] = closes
        # The service can return a leading calendar bar before the requested start.
        df = df.loc[(times >= start) & (closes <= cutoff)].sort_values(
            "open_time", ignore_index=True
        )
        validate_candles(df, tf)
        return df
