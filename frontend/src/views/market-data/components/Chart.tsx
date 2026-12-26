import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardAction,
  CardContent,
  CardFooter,
} from "@/components/ui/card";
import Picker from "./Picker";
import { useEffect, useRef, useState } from "react";
import {
  createChart,
  CandlestickSeries,
  HistogramSeries,
  type UTCTimestamp,
} from "lightweight-charts";
import { getCandles, type Series, type Candle } from "@api";
import { fmt, providerName, stamp } from "../helpers";

export default function Chart({
  dark,
  row,
  updated,
}: {
  dark: boolean;
  row: Series;
  updated: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const instance = useRef<ReturnType<typeof createChart> | null>(null);
  const [count, setCount] = useState(250);
  const [status, setStatus] = useState("");
  const [sample, setSample] = useState<Candle>();
  const { symbol, timeframe, instrument_id, provider } = row;
  useEffect(() => {
    const controller = new AbortController();
    const chart = createChart(ref.current!, {
      autoSize: true,
      timeScale: { timeVisible: true, borderVisible: false },
      rightPriceScale: {
        borderVisible: false,
        scaleMargins: { top: 0.06, bottom: 0.25 },
      },
    });
    instance.current = chart;
    const price = chart.addSeries(CandlestickSeries, {
      upColor: "#059669",
      downColor: "#dc2626",
      borderVisible: false,
      wickUpColor: "#059669",
      wickDownColor: "#dc2626",
    });
    const volume = chart.addSeries(HistogramSeries, {
      priceScaleId: "volume",
      priceFormat: { type: "volume" },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    volume
      .priceScale()
      .applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    setStatus("Loading…");
    setSample(undefined);
    getCandles(instrument_id, timeframe, count, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        const mapped = data.map((c) => ({
          ...c,
          time: c.time as UTCTimestamp,
        }));
        const precision = Math.min(
          8,
          Math.max(
            2,
            ...data.flatMap((c) =>
              [c.open, c.high, c.low, c.close].map(
                (v) => v.toFixed(8).split(".")[1].replace(/0+$/, "").length,
              ),
            ),
          ),
        );
        price.applyOptions({
          priceFormat: { type: "price", precision, minMove: 10 ** -precision },
        });
        price.setData(mapped);
        volume.setData(
          mapped.map((c) =>
            c.volume === null
              ? { time: c.time }
              : {
                  time: c.time,
                  value: c.volume,
                  color: c.close >= c.open ? "#05966988" : "#dc262688",
                },
          ),
        );
        chart.timeScale().fitContent();
        setStatus(data.length ? "" : "No candles available");
        setSample(data.at(-1));
        chart.subscribeCrosshairMove((p) =>
          setSample(data[p.logical as number] ?? data.at(-1)),
        );
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setStatus("Could not render the chart");
      });
    return () => {
      controller.abort();
      instance.current = null;
      chart.remove();
    };
  }, [instrument_id, timeframe, count, updated]);
  useEffect(() => {
    instance.current?.applyOptions({
      layout: {
        background: { color: dark ? "#171717" : "#ffffff" },
        textColor: dark ? "#a3a3a3" : "#737373",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: dark ? "#202020" : "#f5f5f5" },
        horzLines: { color: dark ? "#292929" : "#e5e5e5" },
      },
    });
  }, [dark, instrument_id, timeframe, count, updated]);
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {providerName(provider)} · {symbol} · {timeframe}
        </CardTitle>
        <CardAction>
          <Picker
            label="Candles on chart"
            value={String(count)}
            onChange={(v) => setCount(Number(v))}
            options={Object.fromEntries(
              [100, 250, 500, 1000].map((n) => [n, n + " candles"]),
            )}
          />
        </CardAction>
        <CardDescription className="col-span-full min-h-5">
          {sample ? (
            <>
              {stamp(sample.time * 1000)} UTC　 O {fmt(sample.open)}　 H{" "}
              {fmt(sample.high)}　 L {fmt(sample.low)}　 C {fmt(sample.close)}
              {" · "}
              Volume {sample.volume === null ? "—" : fmt(sample.volume)}
            </>
          ) : (
            status
          )}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <div ref={ref} className="h-80 sm:h-96" />
      </CardContent>
      <CardFooter className="text-xs text-muted-foreground">
        <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">
          Lightweight Charts™ by TradingView
        </a>
      </CardFooter>
    </Card>
  );
}
