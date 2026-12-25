# argus-market-data

Python-библиотека для загрузки нативных свечей Binance USDⓈ-M Futures
и Dukascopy BID. Хранит историю в локальной DuckDB, возвращает Pandas DataFrame.
Время задаётся с часовым поясом. В хранилище используется UTC.

## Установка

Из каталога с `pyproject.toml` в окружении Python 3.12 или новее:

```bash
python -m pip install .
```

Для разработки и запуска тестов из того же каталога:

```bash
python -m pip install -e ".[test]"
python -m pytest -q
```

Для сборки wheel и исходного архива:

```bash
python -m pip install build
python -m build
```

## Примеры

Выполняй примеры по порядку в одной сессии Python. Для первого примера
нужен доступ к публичному API Binance. Остальные работают локально.
По умолчанию база находится в `data/argus.duckdb`. Для примеров используем
отдельный файл, чтобы не менять рабочую историю.

## 1. Загрузить историю и повторить синхронизацию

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

Первый вызов загружает 1–3 января. Второй проверяет уже сохранённые пары
до той же границы. При полной истории для каждой пары вернётся ноль новых свечей.
Для обновления всех локальных серий до текущего момента используй
`await market.sync()` внутри асинхронной функции. В Jupyter замени
`asyncio.run(sync_example())` на `await sync_example()`.

## 2. Прочитать последние 12 часовых свечей

```python
candles = market.get_candles("BTCUSDT", Timeframe.H1, start=start, end=end, limit=12)
print(candles[["open_time", "open", "high", "low", "close", "volume"]])
```

Диапазон задаётся по времени открытия свечи. Левая граница включена, правая
исключена. Результат отсортирован от старых свечей к новым. По умолчанию
пропуски сохраняются. Для фиксированных внутридневных интервалов
`fill_missing=True` заполняет одиночные пропуски предыдущей ценой закрытия
и помечает добавленные строки в `is_synthetic`. Данные в DuckDB не меняются.

## 3. Получить несколько таймфреймов на один момент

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

Каждая выборка содержит до 10 свечей с `available_at <= as_of`.
При полной истории последние закрытия 2 января будут в 14:15, 14:00
и 00:00 UTC соответственно. Для исторических данных Binance модуль
принимает время закрытия за время доступности.

## 4. Проверить покрытие и качество данных

```python
print(market.info())
print(market.validate(symbol="BTCUSDT"))
```

`info()` показывает число свечей и границы каждой локальной серии.
`validate()` проверяет исходные данные и возвращает статус по каждой серии.

- `ok` — проверка пройдена.
- `warning` — между первой и последней свечой есть пропуски. Их число указано в `missing_candles`.
- `error` — описание первой найденной ошибки находится в колонке `error`.

Синхронизация расширяет историю по краям. Внутренние пропуски она не дозагружает.

## Dukascopy — Forex и металлы без API-ключа

Пример для Jupyter. В обычном скрипте помести вызовы
с `await` в асинхронную функцию и запусти её через `asyncio.run()`.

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

# При следующем запуске обновить сохранённые серии Dukascopy
await fx.sync()
```

Используется BID из `dukascopy-python` с явным `version=1`. Каждый интервал
запрашивается отдельно у сервера, без локального ресемплинга. Поддерживаются
`5m`, `15m`, `1h`, `4h`, `1d`, `1w`, `1M`. Запрос `12h` вызывает ValueError.
Указывай символ без разделителя, например EURUSD, GBPUSD или XAUUSD.

Время в UTC. Для EURUSD H4 начинается в 00, 04, 08, 12, 16 и 20 часов,
D1 — в полночь. Возможны короткие воскресные сессии. Границы свечей
могут отличаться у разных брокеров. Доступность принимается равной концу интервала,
задержка публикации не моделируется. В Python-методе `validate()` и при чтении Forex
подсчёт и заполнение пропусков отключены. Объём сохраняется в единицах источника.
