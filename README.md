# argus-market-data

[![Tests](https://github.com/dimovmo/argus-market-data/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/dimovmo/argus-market-data/actions/workflows/tests.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](https://www.python.org/downloads/)
[![License MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/dimovmo/argus-market-data/blob/main/LICENSE)

Download native candles from Binance USDⓈ-M Futures and Dukascopy (bid prices),
store them locally in DuckDB, and query them as pandas DataFrames.
Pass timezone-aware datetimes to the API. The library stores timestamps in UTC.

[Open the local dashboard](#local-dashboard) to inspect coverage, gaps,
freshness, candlesticks, and volume. The package includes the compiled UI.

![Market Data in Argus showing BTCUSDT and EURUSD coverage, five-minute BTCUSDT candles and volume](docs/dashboard.png)

## Installation

Requires Python 3.12 or later.

### Install directly from GitHub

With Git installed, run this command to install the latest version from the `main` branch.

```bash
python -m pip install git+https://github.com/dimovmo/argus-market-data.git@main
```

### Install from a local checkout

Run the following commands from the directory containing `pyproject.toml`.

```bash
python -m pip install .
```

## Local dashboard

Choose one way to open the dashboard. If you already run Argus, use its
Market Data view. Both modes use port 8765 by default. The standalone
server listens on loopback only and requires no Node.js installation.

### Terminal

```bash
market-data-dashboard
```

Open [the dashboard](http://127.0.0.1:8765/) and press Ctrl+C in the terminal
to stop it. The default database is `data/argus.duckdb` relative to the
working directory. Use an absolute path if you start the server elsewhere.

To inspect the database created by the [Binance examples](#binance-examples)
on a different port, run

```bash
python -m market_data.dashboard --db data/example.duckdb --port 8766
```

Open [the example dashboard](http://127.0.0.1:8766/). Both commands accept
`--db` and `--port`.

### Jupyter or an interactive Python session

Reuse your existing `MarketData` instance to inspect the same database.
The server runs in the background and opens a browser tab by default.

```python
from market_data import MarketData

market = MarketData("data/argus.duckdb")
session = market.dashboard()
print(session.url)
```

Pass `open_browser=False` to skip opening a tab or `port=0` to let the OS
choose a free port. Keep the Python session running while you browse.
When finished, run this in a separate cell.

```python
session.close()
```

### Inspect stored data

Filter by provider, symbol, timeframe, or status. Select a row to inspect
candles and volume in UTC. **Coverage** measures completeness within the
stored range. **Freshness** counts completed intervals since the last
stored close. A series can have 100% coverage and still be behind.

**Check now** and **Every minute** reread DuckDB. Use `market.sync()`
to download candles, then refresh the dashboard.

## Binance examples

Run these four examples in order in the same Python session. The first
requires access to the public Binance API. The other three use local data.

The default database is `data/argus.duckdb`. These examples use a separate
file, `data/example.duckdb`, to keep your existing history intact.

### 1. Download historical candles and repeat the sync

```python
import asyncio
from datetime import UTC, datetime

from market_data import MarketData, Timeframe

market = MarketData(db_path="data/example.duckdb")
start = datetime(2025, 1, 1, tzinfo=UTC)
end = datetime(2025, 1, 4, tzinfo=UTC)

async def sync_example():
    added = await market.sync(
        symbols=["BTCUSDT", "ETHUSDT"],
        timeframes=[Timeframe.M5, Timeframe.H1, Timeframe.D1],
        start=start,
        end=end,
    )
    print(added)
    print(await market.sync(end=end))

asyncio.run(sync_example())
```

The first call downloads candles for January 1–3, 2025. The second checks
the stored symbol and timeframe pairs up to the same cutoff. If the history
is complete, it returns zero new candles for each pair.

To bring all stored Binance series up to date, call `await market.sync()`
inside an async function. In Jupyter, replace `asyncio.run(sync_example())`
with `await sync_example()`.

### 2. Read the last 12 hourly candles

```python
candles = market.get_candles("BTCUSDT", Timeframe.H1, start=start, end=end, limit=12)
print(candles[["open_time", "open", "high", "low", "close", "volume"]])
```

The query filters by candle open time, including `start` and excluding `end`.
Results are sorted from oldest to newest. By default, gaps remain in the data.

For fixed intraday intervals on Binance, `fill_missing=True` fills isolated
one-candle gaps using the previous closing price. The returned DataFrame
marks those rows with `is_synthetic=True`. The stored data stays unchanged.

### 3. Query multiple timeframes at the same point in time

```python
frames = market.get_mtf(
    "BTCUSDT",
    [Timeframe.M5, Timeframe.H1, Timeframe.D1],
    as_of=datetime(2025, 1, 2, 14, 15, tzinfo=UTC),
    limit=10,
)

for timeframe, frame in frames.items():
    print(timeframe, frame["close_time"].max())
```

Each DataFrame contains up to 10 candles that satisfy `available_at <= as_of`.
With complete history, the latest closing times on January 2 are 14:15 UTC
for M5, 14:00 UTC for H1, and 00:00 UTC for D1. For historical Binance data,
the library treats each candle as available at its closing time.

### 4. Check data coverage and quality

```python
print(market.info())
print(market.validate(symbol="BTCUSDT"))
```

`info()` reports the candle count and time range for each stored series.
`validate()` checks the original data and returns a status for each series.

- `ok` — The series passed validation.
- `warning` — The series has gaps between its first and last candles.
  The `missing_candles` column gives the number of missing candles.
- `error` — The `error` column describes the first issue found.

Sync extends the history at either end. It skips gaps within the stored range.

## Dukascopy forex and metals without an API key

Run this example in Jupyter. In a Python script, put the `await` calls
inside an async function and run it with `asyncio.run()`.

```python
from datetime import UTC, datetime, timedelta
from market_data import MarketData, Timeframe

fx = MarketData(provider="dukascopy")
end = datetime.now(UTC)
frames = [Timeframe.H4, Timeframe.D1]
added = await fx.sync(["EURUSD"], frames, start=end - timedelta(days=30), end=end)
print(added)
print(fx.info())

history = fx.get_mtf("EURUSD", frames, as_of=end)
print(history[Timeframe.H4].tail())

# On subsequent runs, update all stored Dukascopy series.
await fx.sync()
```

This example uses the default database, `data/argus.duckdb`.
The library requests bid prices from `dukascopy-python` with `version=1`.
It requests each timeframe directly from the server without local resampling.

- **Timeframes** — `5m`, `15m`, `1h`, `4h`, `1d`, `1w`, and `1M`.
  Requesting `12h` raises `ValueError`.
- **Symbols** — Omit separators, as in `EURUSD`, `GBPUSD`, or `XAUUSD`.
- **Candle boundaries** — EURUSD H4 candles open at 00:00, 04:00, 08:00,
  12:00, 16:00, and 20:00 UTC. D1 candles open at midnight UTC. Short Sunday
  sessions can occur. Candle boundaries may vary across brokers.
- **Availability** — The library treats candles as available at the end of
  each interval. It does not model publication delays.
- **Gaps** — For forex, `validate()` skips gap counting and queries do not
  support filling gaps.
- **Volume** — The library preserves the provider’s original units.

## Development

### Set up a development environment and run the tests

```bash
python -m pip install -e ".[test]"
python -m pytest -q
```

### Rebuild the dashboard after UI changes

Run these commands from the directory containing `pyproject.toml`.

```bash
npm --prefix frontend ci
npm --prefix frontend run build
```

Include the updated files in `src/market_data/dashboard/static/` when
committing UI changes. Python packaging uses those files directly.

### Build a wheel and source distribution

```bash
python -m pip install build
python -m build
```

## Project information

See the [changelog](https://github.com/dimovmo/argus-market-data/blob/main/CHANGELOG.md)
for changes and [GitHub Issues](https://github.com/dimovmo/argus-market-data/issues)
to report bugs. Include your Python version, operating system, and a minimal
example. Remove any credentials or private data before posting.

The code is available under the [MIT License](https://github.com/dimovmo/argus-market-data/blob/main/LICENSE).
Market data remains subject to each provider's terms.
