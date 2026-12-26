export type Series = {
  instrument_id: number;
  provider: string;
  late: number | null;
  symbol: string;
  timeframe: string;
  candles: number;
  first_open: string;
  last_close: string;
  missing_candles: number | null;
  status: "ok" | "warning" | "error";
  error: string | null;
};
export type Candle = {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number | null;
};
async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch("/api/" + path, { signal });
  if (!response.ok) throw new Error("Could not read data from DuckDB");
  return response.json();
}
export async function getSeries(signal: AbortSignal) {
  const catalog = await read<{ series: Series[]; timeframes: string[] }>(
    "catalog",
    signal,
  );
  return catalog.series.sort(
    (a, b) =>
      a.provider.localeCompare(b.provider) ||
      a.symbol.localeCompare(b.symbol) ||
      catalog.timeframes.indexOf(a.timeframe) -
        catalog.timeframes.indexOf(b.timeframe),
  );
}
export function getCandles(
  instrumentId: number,
  tf: string,
  limit: number,
  signal: AbortSignal,
) {
  return read<Candle[]>(
    "candles?" +
      new URLSearchParams({
        instrument_id: String(instrumentId),
        tf,
        limit: String(limit),
      }),
    signal,
  );
}
