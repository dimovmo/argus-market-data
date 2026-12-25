import asyncio
import logging
from asyncio import sleep
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic

import httpx
import pandas as pd
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from ..models import Timeframe


logger = logging.getLogger(__name__)


def _retryable(error: BaseException) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        return status == 429 or 500 <= status < 600
    return isinstance(
        error, (httpx.NetworkError, httpx.TimeoutException, httpx.RemoteProtocolError)
    )


def _retry_after(response: httpx.Response) -> float:
    value = response.headers.get("Retry-After", "").strip()
    if value.isdecimal():
        return int(value)
    try:
        deadline = parsedate_to_datetime(value)
        return max(0, (deadline - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 60


class BinanceProvider:
    BASE_URL = "https://fapi.binance.com"

    def __init__(self) -> None:
        self._slots = asyncio.Semaphore(2)
        self._next_request = 0.0
        self._blocked = False

    async def fetch_candles(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        start: datetime,
        end: datetime | None = None,
        limit: int = 500,
    ) -> pd.DataFrame:
        """Return all closed candles in [start, end). Limit sets the page size."""
        pages = [
            page
            async for page in self._iter_pages(
                symbol, timeframe, start=start, end=end, limit=limit
            )
        ]
        if not pages:
            return self._normalize_candles([])

        return await asyncio.to_thread(pd.concat, pages, ignore_index=True)

    async def _iter_pages(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        start: datetime,
        end: datetime | None,
        limit: int,
    ) -> AsyncIterator[pd.DataFrame]:
        if end is None:
            end = datetime.now(UTC)

        if start >= end:
            raise ValueError("Start must be earlier than end")

        current_start = start

        while current_start < end:
            candles = await self._fetch_page(
                symbol=symbol,
                timeframe=timeframe,
                start=current_start,
                end=end,
                limit=limit,
            )

            if candles.empty:
                break

            next_start = candles["close_time"].iloc[-1].to_pydatetime()

            if next_start <= current_start:
                raise RuntimeError("Pagination is not progressing")

            yield candles

            current_start = next_start

    async def _fetch_page(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> pd.DataFrame:
        params = {
            "symbol": symbol,
            "interval": timeframe.value,
            "limit": limit,
        }

        if start is not None:
            params["startTime"] = int(start.timestamp() * 1000)

        if end is not None:
            params["endTime"] = int(end.timestamp() * 1000) - 1

        as_of = pd.Timestamp.now(tz="UTC")

        try:
            response = await self._request_page(params)
        except httpx.HTTPError:
            logger.exception(
                "Binance klines failed: %s %s start=%s", symbol, timeframe, start
            )
            raise

        df = self._normalize_candles(response.json())

        return df.loc[df["available_at"] <= as_of].reset_index(drop=True)

    async def _wait_for_slot(self) -> None:
        # Recheck after each wakeup: another task may have received a 429.
        while True:
            if self._blocked:
                raise RuntimeError(
                    "Binance blocked this IP (418). Stop requests until the ban expires."
                )
            now = monotonic()
            delay = self._next_request - now
            if delay <= 0:
                # Local ceiling of two request starts per second across symbols.
                self._next_request = now + 0.5
                return
            await sleep(delay)

    @retry(
        retry=retry_if_exception(_retryable),
        stop=stop_after_attempt(4),
        wait=wait_exponential_jitter(initial=1, max=15),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    async def _request_page(self, params: dict) -> httpx.Response:
        async with self._slots:
            await self._wait_for_slot()
            async with httpx.AsyncClient(base_url=self.BASE_URL, timeout=10) as client:
                response = await client.get("/fapi/v1/klines", params=params)
                if response.status_code == 418:
                    self._blocked = True
                elif response.status_code == 429 or (
                    response.is_server_error and "Retry-After" in response.headers
                ):
                    delay = _retry_after(response)
                    self._next_request = max(self._next_request, monotonic() + delay)
                    logger.warning(
                        "Binance HTTP %s: pausing requests for %.1fs",
                        response.status_code,
                        delay,
                    )
                response.raise_for_status()
                return response

    @staticmethod
    def _normalize_candles(data: list) -> pd.DataFrame:
        columns = [
            "open_time",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "close_time",
            "quote_volume",
            "trades",
            "taker_buy_volume",
            "taker_buy_quote_volume",
            "ignore",
        ]

        df = pd.DataFrame(data, columns=columns)

        df = df[
            [
                "open_time",
                "close_time",
                "open",
                "high",
                "low",
                "close",
                "volume",
            ]
        ].copy()

        numeric_columns = ["open", "high", "low", "close", "volume"]
        df[numeric_columns] = df[numeric_columns].astype("float64")
        df["open_time"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
        df["close_time"] = pd.to_datetime(
            df["close_time"], unit="ms", utc=True
        ) + pd.Timedelta(milliseconds=1)

        df["available_at"] = df["close_time"]

        return df
