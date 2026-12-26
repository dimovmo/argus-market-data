import asyncio
from unittest.mock import AsyncMock

from market_data.dashboard import Dashboard
from market_data import MarketData, Timeframe


def test_empty_dashboard(tmp_path):
    app = Dashboard(MarketData(tmp_path / "empty.db"))
    assert app.read("/api/catalog", {})["symbols"] == []
    assert app.read("/api/report", {"symbol": ["BTCUSDT"]}) == []


def test_download_includes_last_day(tmp_path):
    market = MarketData(tmp_path / "test.db")
    market.sync = AsyncMock(return_value={("BTCUSDT", Timeframe.M5): 288})
    result = asyncio.run(
        Dashboard(market).sync(
            {
                "symbol": "btcusdt",
                "timeframes": ["5m"],
                "start": "2025-01-01",
                "end": "2025-01-01",
            }
        )
    )
    assert result == {"added": 288}
    assert (
        market.sync.await_args.kwargs["end"].isoformat() == "2025-01-02T00:00:00+00:00"
    )


def test_provider_specific_charts(tmp_path):
    import pandas as pd
    from market_data.models import Instrument
    from market_data.storage import Storage

    path = tmp_path / "both.db"
    db = Storage(path)
    db.connect()
    db.initialize()
    try:
        # Same symbol and timeframe, different providers and prices.
        for source, price in [("dukascopy", 1.1), ("other", 1.2)]:
            key = db.upsert_instrument(
                Instrument(source, "pair:EURUSD", "EURUSD", "forex", "spot")
            )
            opens = pd.to_datetime(["2025-03-07T21:00Z", "2025-03-09T21:00Z"])
            closes = opens + pd.Timedelta(hours=1)
            db.insert_candles(
                key,
                "1h",
                pd.DataFrame(
                    dict(
                        open_time=opens,
                        close_time=closes,
                        available_at=closes,
                        open=price,
                        high=price,
                        low=price,
                        close=price,
                        volume=10,
                    )
                ),
            )
    finally:
        db.close()
    app = Dashboard(MarketData(path))
    rows = app.read("/api/catalog", {})["series"]
    assert [r["provider"] for r in rows] == ["dukascopy", "other"]
    for row, price in zip(rows, [1.1, 1.2]):
        assert row["missing_candles"] == 0
        data = app.read(
            "/api/candles", {"instrument_id": [str(row["instrument_id"])], "tf": ["1h"]}
        )
        assert [c["close"] for c in data] == [price, price]


def test_dashboard_session(tmp_path, monkeypatch):
    import json
    from urllib.request import build_opener, ProxyHandler, Request

    import market_data.dashboard as dashboard

    opened = []
    monkeypatch.setattr(dashboard.webbrowser, "open", opened.append)
    market = MarketData(tmp_path / "session.db")
    market.sync = AsyncMock(return_value={})
    client = build_opener(ProxyHandler({}))

    async def notebook():
        session = market.dashboard(port=0)
        try:
            assert opened == [session.url]
            for path, mime in [("/", "text/html"), ("/app.js", "text/javascript"),
                               ("/style.css", "text/css")]:
                with client.open(session.url + path, timeout=5) as response:
                    assert response.headers.get_content_type() == mime
                    assert response.read()
            with client.open(session.url + "/api/catalog", timeout=5) as response:
                assert json.load(response)["series"] == []
            request = Request(session.url + "/api/sync",
                              data=b'{"symbol":"BTCUSDT","timeframes":["5m"]}',
                              headers={"X-Argus": "dashboard"})
            with client.open(request, timeout=5) as response:
                assert json.load(response) == {"added": 0}
            market.sync.assert_awaited_once()
        finally:
            session.close()
        assert not session._thread.is_alive()

    asyncio.run(notebook())
