"""Local dashboard shared by Market Data and Argus."""

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
import webbrowser
from urllib.parse import parse_qs, urlsplit

import pandas as pd

from market_data import MarketData, Timeframe

STATIC = Path(__file__).parent / "static"
FILES = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}


class Dashboard:
    def __init__(self, market):
        self.market = market

    def read(self, path, query):
        if path == "/api/catalog":
            rows = self.market.dashboard_report()
            return {
                "symbols": sorted({r["symbol"] for r in rows}),
                "timeframes": list(Timeframe),
                "series": rows,
            }
        if path == "/api/report":
            return self.market.dashboard_report(query.get("symbol", [None])[0])
        if path == "/api/candles":
            tf = Timeframe(query["tf"][0])
            limit = int(query.get("limit", ["500"])[0])
            if not 1 <= limit <= 5000:
                raise ValueError("Invalid sample size")
            if "instrument_id" in query:
                df = self.market.series_candles(
                    int(query["instrument_id"][0]), tf, limit
                )
            else:
                df = self.market.get_candles(query["symbol"][0], tf, limit=limit)
            return [
                dict(
                    time=int(r.open_time.timestamp()),
                    open=r.open,
                    high=r.high,
                    low=r.low,
                    close=r.close,
                    volume=None if pd.isna(r.volume) else r.volume,
                )
                for r in df.itertuples()
            ]
        raise KeyError(path)

    async def sync(self, body):
        symbol = body["symbol"].strip().upper()
        if not symbol.isascii() or not symbol.isalnum() or not 2 <= len(symbol) <= 40:
            raise ValueError("Check the symbol")
        frames = [Timeframe(t) for t in body["timeframes"]]
        if not frames:
            raise ValueError("Select a timeframe")
        start = end = None
        if body.get("start"):
            first, last = map(date.fromisoformat, (body["start"], body["end"]))
            if not first <= last <= datetime.now(UTC).date():
                raise ValueError("Check the download dates")
            start = datetime.combine(first, time.min, UTC)
            end = datetime.combine(last + timedelta(days=1), time.min, UTC)
        added = await self.market.sync([symbol], frames, start=start, end=end)
        return {"added": sum(added.values())}


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, status=200, mime="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'",
        )
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self):
        port = self.server.server_port
        if self.headers.get("Host") not in {f"localhost:{port}", f"127.0.0.1:{port}"}:
            return self.reply({}, 403)
        url = urlsplit(self.path)
        app = self.server.dashboard
        try:
            if self.command == "POST":
                if (
                    url.path != "/api/sync"
                    or self.headers.get("X-Argus") != "dashboard"
                ):
                    return self.reply({}, 403)
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 4096:
                    return self.reply({}, 400)
                body = json.loads(self.rfile.read(size))
                if not self.server.lock.acquire(False):
                    return self.reply({"error": "A download is already in progress"}, 409)
                try:
                    result = self.server.worker.submit(
                        self.server.runner.run, app.sync(body)
                    ).result()
                finally:
                    self.server.lock.release()
                return self.reply(result)
            if url.path in FILES:
                name, mime = FILES[url.path]
                return self.reply((self.server.static / name).read_bytes(), mime=mime)
            if url.path not in {"/api/catalog", "/api/report", "/api/candles"}:
                return self.reply({}, 404)
            return self.reply(app.read(url.path, parse_qs(url.query)))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            self.reply({"error": str(exc)}, 400)
        except Exception:
            logging.exception("Dashboard request failed")
            self.reply({"error": "Operation failed. See the terminal for details."}, 500)

    do_GET = do_POST = handle_request


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, market: MarketData, port: int, static: Path = STATIC):
        self.static = static
        self.dashboard = Dashboard(market)
        self.lock = Lock()
        super().__init__(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.worker = ThreadPoolExecutor(1)
        self.runner = asyncio.Runner()

    def server_close(self):
        super().server_close()
        # HTTPServer also calls server_close when binding the port fails.
        if hasattr(self, "worker"):
            self.worker.submit(self.runner.close).result()
            self.worker.shutdown()
            del self.worker


class DashboardSession:
    """Background dashboard for interactive Python sessions."""

    def __init__(self, market: MarketData, port: int, open_browser: bool):
        self._server = DashboardServer(market, port)
        self.url = self._server.url
        self._thread = Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        if open_browser:
            try:
                webbrowser.open(self.url)
            except Exception:
                self.close()
                raise

    def close(self):
        if self._thread.is_alive():
            self._server.shutdown()
            self._thread.join()
            self._server.server_close()

    def __repr__(self):
        return f"DashboardSession({self.url!r})"


def serve(market: MarketData, *, static: Path = STATIC, port: int = 8765):
    """Run in the foreground until Ctrl+C."""
    with DashboardServer(market, port, static) as server:
        print(server.url, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
