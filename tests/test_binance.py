import asyncio
from datetime import UTC, datetime
from unittest.mock import patch

import httpx
import pandas as pd
import pytest

from market_data.models import Timeframe
from market_data.providers.binance import BinanceProvider
from market_data.service import update_market_data


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_fetch_candles_paginates_without_overlap(monkeypatch):
    clients = []
    starts = []

    async def get(client, url, *, params):
        clients.append(client)
        starts.append(params["startTime"])
        times = range(params["startTime"], params["endTime"] + 1, 300_000)
        rows = [
            [t, "1", "2", "1", "2", "10", t + 299_999, "0", 1, "0", "0", "0"]
            for t in times[: params["limit"]]
        ]
        return httpx.Response(200, json=rows, request=client.build_request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    start = datetime(2025, 1, 1, tzinfo=UTC)
    end = datetime(2025, 1, 1, 0, 25, tzinfo=UTC)
    provider = BinanceProvider()
    history = await provider.fetch_candles(
        "BTCUSDT", Timeframe.M5, start=start, end=end, limit=2
    )

    assert len(starts) == 3
    assert len(set(clients)) == 3
    assert all(client.is_closed for client in clients)
    assert isinstance(history, pd.DataFrame)
    assert history.index.equals(pd.RangeIndex(5))
    expected = pd.date_range(start, end, freq="5min", inclusive="left")
    assert history.open_time.tolist() == expected.tolist()


async def test_fetch_candles_defaults_to_fixed_utc_end():
    start = datetime(2025, 1, 1, tzinfo=UTC)
    end = datetime(2025, 1, 1, 0, 10, tzinfo=UTC)
    pages = [
        pd.DataFrame({"close_time": [pd.Timestamp(end.replace(minute=m))]})
        for m in (5, 10)
    ]
    provider = BinanceProvider()
    with (
        patch("market_data.providers.binance.datetime") as clock,
        patch.object(provider, "_fetch_page", side_effect=pages) as fetch,
    ):
        clock.now.return_value = end
        assert (
            len(await provider.fetch_candles("BTCUSDT", Timeframe.M5, start=start)) == 2
        )
        clock.now.assert_called_once_with(UTC)
        assert [call.kwargs["end"] for call in fetch.call_args_list] == [end, end]


async def test_fetch_candles_empty_response():
    provider = BinanceProvider()
    response = httpx.Response(
        200, json=[], request=httpx.Request("GET", provider.BASE_URL)
    )
    with patch.object(httpx.AsyncClient, "get", return_value=response):
        result = await provider.fetch_candles(
            "BTCUSDT", Timeframe.M5, start=datetime(2025, 1, 1, tzinfo=UTC)
        )

    assert result.empty
    assert result.columns.tolist() == [
        "open_time",
        "close_time",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "available_at",
    ]
    assert str(result.open_time.dt.tz) == "UTC"


async def test_parallel_downloads(monkeypatch, tmp_path):
    barrier = asyncio.Barrier(2)

    async def get(client, url, *, params):
        await asyncio.wait_for(barrier.wait(), timeout=5)
        rows = [
            [t, "1", "2", "1", "2", "10", t + 299_999, "0", 1, "0", "0", "0"]
            for t in range(params["startTime"], params["endTime"] + 1, 300_000)[:500]
        ]
        return httpx.Response(200, json=rows, request=client.build_request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    results = await update_market_data(
        ("BTCUSDT", "ETHUSDT"),
        (Timeframe.M5,),
        start=datetime(2025, 1, 1, tzinfo=UTC),
        end=datetime(2025, 2, 1, tzinfo=UTC),
        db_path=str(tmp_path / "test.duckdb"),
    )
    assert results == {
        ("BTCUSDT", Timeframe.M5): 8928,
        ("ETHUSDT", Timeframe.M5): 8928,
    }


async def test_request_error_closes_client(monkeypatch):
    clients = []

    async def get(client, url, *, params):
        clients.append(client)
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    with pytest.raises(httpx.ReadTimeout):
        await BinanceProvider().fetch_candles(
            "BTCUSDT", Timeframe.M5, start=datetime(2025, 1, 1, tzinfo=UTC)
        )
    assert len(set(clients)) == 4
    assert all(client.is_closed for client in clients)


async def test_cancelled_request_closes_client(monkeypatch):
    started = asyncio.get_running_loop().create_future()

    async def get(client, url, *, params):
        started.set_result(client)
        await asyncio.Event().wait()

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    task = asyncio.create_task(BinanceProvider()._request_page({"symbol": "BTCUSDT"}))
    client = await asyncio.wait_for(started, timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert client.is_closed


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    from market_data.providers import binance

    now = [0.0]
    real_sleep = asyncio.sleep

    async def sleep(seconds):
        now[0] += seconds
        await real_sleep(0)

    monkeypatch.setattr(binance, "monotonic", lambda: now[0])
    monkeypatch.setattr(binance, "sleep", sleep)
    monkeypatch.setattr(BinanceProvider._request_page.retry, "sleep", sleep)
    return now


def response(status, **headers):
    return httpx.Response(
        status,
        request=httpx.Request("GET", BinanceProvider.BASE_URL),
        headers=headers,
        json=[],
    )


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("timeout"), response(503)])
async def test_retry_same_page(failure, clock):
    provider = BinanceProvider()
    with patch.object(
        httpx.AsyncClient, "get", side_effect=[failure, response(200)]
    ) as get:
        await provider.fetch_candles(
            "BTCUSDT", Timeframe.M5, start=datetime(2025, 1, 1, tzinfo=UTC)
        )
        assert get.await_count == 2
        assert get.await_args_list[0] == get.await_args_list[1]
        assert clock[0] >= 1


@pytest.mark.parametrize("headers, expected", [({"Retry-After": "30"}, 30), ({}, 60)])
async def test_shared_rate_limit(headers, expected, clock):
    provider = BinanceProvider()
    with patch.object(
        httpx.AsyncClient,
        "get",
        side_effect=[response(429, **headers), response(200), response(200)],
    ) as get:
        await provider._request_page({"symbol": "BTCUSDT"})
        assert clock[0] >= expected
        then = clock[0]
        await provider._request_page({"symbol": "ETHUSDT"})
        assert clock[0] >= then + 0.5
        assert get.await_count == 3


@pytest.mark.parametrize("status", [400, 418, 500])
async def test_error_budget(status, caplog):
    provider = BinanceProvider()
    with patch.object(httpx.AsyncClient, "get", return_value=response(status)) as get:
        with pytest.raises(httpx.HTTPStatusError) as error:
            await provider.fetch_candles(
                "BTCUSDT", Timeframe.M5, start=datetime(2025, 1, 1, tzinfo=UTC)
            )
        assert error.value.response.status_code == status
        assert "BTCUSDT" in caplog.text
        if status == 418:
            with pytest.raises(RuntimeError, match="418"):
                await provider._request_page({"symbol": "ETHUSDT"})
        assert get.await_count == (4 if status == 500 else 1)


async def test_other_symbol_waits_during_retry(clock, monkeypatch):
    paused = asyncio.Event()
    resume = asyncio.Event()

    async def backoff(seconds):
        paused.set()
        await resume.wait()

    monkeypatch.setattr(BinanceProvider._request_page.retry, "sleep", backoff)
    replies = [response(429, **{"Retry-After": "15"}), response(200), response(200)]
    provider = BinanceProvider()
    with patch.object(httpx.AsyncClient, "get", side_effect=replies):
        async with asyncio.timeout(2), asyncio.TaskGroup() as tasks:
            tasks.create_task(provider._request_page({"symbol": "BTCUSDT"}))
            await paused.wait()
            await provider._request_page({"symbol": "ETHUSDT"})
            assert clock[0] >= 15
            resume.set()
