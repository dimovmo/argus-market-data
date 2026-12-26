import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardAction,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import {
  Table,
  TableHeader,
  TableHead,
  TableBody,
  TableRow,
  TableCell,
} from "@/components/ui/table";
import Picker from "./components/Picker";
import { useEffect, useState } from "react";
import {
  Activity,
  Sun,
  Moon,
  CalendarClock,
  ChartCandlestick,
  ChevronRight,
  Clock3,
  Database,
  Layers3,
  RefreshCw,
  Search,
  ShieldAlert,
} from "lucide-react";
import { getSeries, type Series } from "@api";
import { fmt, providerName, stamp } from "./helpers";
import Chart from "./components/Chart";

const key = (r: Series) => r.instrument_id + "-" + r.timeframe;
export default function MarketDataView({ brand = "Market Data" }: { brand?: string }) {
  const [dark, setDark] = useState(() =>
    document.documentElement.classList.contains("dark"),
  );
  const themeLabel = dark ? "Switch to light mode" : "Switch to dark mode";
  function switchTheme() {
    const next = document.documentElement.classList.toggle("dark");
    setDark(next);
    try {
      localStorage.setItem("argus.theme", next ? "dark" : "light");
    } catch {
      // The theme still works for this page.
    }
  }
  const [rows, setRows] = useState<Series[]>([]);
  const [selected, select] = useState("");
  const [query, search] = useState("");
  const [provider, setProvider] = useState("");
  const [tf, filter] = useState("");
  const [issue, filterIssue] = useState("");
  const [updated, setUpdated] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [rev, refresh] = useState(0);
  const [auto, toggle] = useState(false);
  useEffect(() => {
    const c = new AbortController();
    setLoading(true);
    getSeries(c.signal)
      .then((result) => {
        if (c.signal.aborted) return;
        setRows(result);
        setUpdated(Date.now());
        setError("");
      })
      .catch(() => {
        if (!c.signal.aborted)
          setError(
            "Could not read DuckDB. Check the server and database file permissions.",
          );
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [rev]);
  useEffect(() => {
    if (!auto || loading) return;
    const timer = setTimeout(() => refresh((n) => n + 1), 60000);
    return () => clearTimeout(timer);
  }, [auto, loading]);
  const stale = (r: Series) => (r.late ?? 0) > 0;
  const visible = rows.filter(
    (r) =>
      r.symbol.includes(query.trim().toUpperCase()) &&
      (!provider || provider === r.provider) &&
      (!tf || tf === r.timeframe) &&
      (!issue || (issue === "late" ? stale(r) : r.status === issue)),
  );
  const active = visible.find((r) => key(r) === selected) ?? visible[0];
  const cards = [
    { icon: Layers3, label: "Time series", value: rows.length },
    {
      icon: ChartCandlestick,
      label: "Stored candles",
      value: rows.reduce((n, r) => n + r.candles, 0),
    },
    { icon: CalendarClock, label: "Behind", value: rows.filter(stale).length },
    {
      icon: ShieldAlert,
      label: "Series with errors or gaps",
      value: rows.filter((r) => r.status !== "ok").length,
    },
  ];
  return (
    <>
      <header className="border-b">
        <div className="mx-auto flex h-14 max-w-screen-2xl items-center gap-2 px-3 text-sm sm:gap-3 sm:px-8">
          <span className="flex items-center gap-2 font-semibold">
            <Activity className="size-5" />
            {brand}
          </span>
          {brand !== "Market Data" && <>
            <ChevronRight className="size-4 text-muted-foreground" />
            Market Data
          </>}
          <Badge variant="outline" className="ml-auto">
            <Database />
            DuckDB
          </Badge>
          <Button
            size="icon"
            variant="outline"
            aria-label={themeLabel}
            title={themeLabel}
            onClick={switchTheme}
          >
            {dark ? <Sun /> : <Moon />}
          </Button>
        </div>
      </header>
      <main className="mx-auto max-w-screen-2xl space-y-6 px-4 py-8 tabular-nums sm:px-8">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <h1 className="text-3xl font-bold tracking-tight">
              Market data monitor
            </h1>
            <p className="text-sm text-muted-foreground">
              Local history · All times in UTC
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-4 text-sm">
            <small className="flex items-center gap-2 text-muted-foreground">
              <Clock3 size={15} />
              {updated
                ? "Last checked at " + new Date(updated).toISOString().slice(11, 19)
                : "Not checked yet"}
            </small>
            <div className="flex items-center gap-2">
              <Switch
                id="auto-refresh"
                checked={auto}
                onCheckedChange={toggle}
              />
              <label htmlFor="auto-refresh">Every minute</label>
            </div>
            <Button disabled={loading} onClick={() => refresh((n) => n + 1)}>
              <RefreshCw className={loading ? "animate-spin" : ""} />
              {loading ? "Checking…" : "Check now"}
            </Button>
          </div>
        </div>
        {error && (
          <p className="text-sm text-destructive" role="alert">
            {error} {updated ? "Showing the previous snapshot." : ""}
          </p>
        )}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {cards.map(({ icon: Icon, label, value }) => (
            <Card key={label}>
              <CardHeader>
                <CardDescription>{label}</CardDescription>
                <CardAction>
                  <Icon className="size-4 text-muted-foreground" />
                </CardAction>
                <CardTitle className="text-3xl tracking-tight">
                  {updated ? fmt(value) : "—"}
                </CardTitle>
              </CardHeader>
            </Card>
          ))}
        </div>
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="flex items-center gap-2 text-xl font-semibold tracking-tight">
              Time series <Badge variant="secondary">{visible.length}</Badge>
            </h2>
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute top-2.5 left-3 size-4 text-muted-foreground" />
                <Input
                  className="w-48 pl-9"
                  aria-label="Search symbols"
                  type="search"
                  value={query}
                  onChange={(e) => search(e.target.value)}
                  placeholder="Search symbols"
                />
              </div>
              <Picker
                label="Provider"
                value={provider}
                onChange={setProvider}
                options={{
                  all: "All providers",
                  ...Object.fromEntries(
                    rows.map((r) => [r.provider, providerName(r.provider)]),
                  ),
                }}
              />
              <Picker
                label="Timeframe"
                value={tf}
                onChange={filter}
                options={{
                  all: "All timeframes",
                  ...Object.fromEntries(
                    rows.map((r) => [r.timeframe, r.timeframe]),
                  ),
                }}
              />
              <Picker
                label="Status"
                value={issue}
                onChange={filterIssue}
                options={{
                  all: "All statuses",
                  late: "Behind",
                  warning: "Gaps",
                  error: "Errors",
                }}
              />
            </div>
          </div>
          <div className="overflow-hidden rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  {[
                    "Provider",
                    "Symbol",
                    "TF",
                    "Candles",
                    "First open",
                    "Last close",
                    "Coverage",
                    "Gaps",
                    "Freshness",
                    "",
                  ].map((x) => (
                    <TableHead key={x}>{x}</TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {visible.map((r) => {
                  const n = r.late;
                  const pct =
                    r.missing_candles === null
                      ? null
                      : Math.floor(
                          (10000 * r.candles) / (r.candles + r.missing_candles),
                        ) / 100;
                  return (
                    <TableRow
                      key={key(r)}
                      data-state={r === active ? "selected" : undefined}
                      className="cursor-pointer"
                      onClick={() => select(key(r))}
                    >
                      <TableCell>{providerName(r.provider)}</TableCell>
                      <TableCell>
                        <Button variant="link" className="h-auto p-0">
                          {r.symbol}
                        </Button>
                      </TableCell>
                      <TableCell>{r.timeframe}</TableCell>
                      <TableCell>{fmt(r.candles)}</TableCell>
                      <TableCell>{stamp(r.first_open)}</TableCell>
                      <TableCell>{stamp(r.last_close)}</TableCell>
                      <TableCell>
                        {pct === null ? (
                          r.error ? (
                            <span role="alert">Error</span>
                          ) : (
                            "—"
                          )
                        ) : (
                          <>
                            <Progress
                              aria-label="Coverage"
                              className="mr-2 inline-block h-1.5 w-20 align-middle"
                              value={pct}
                            />
                            {fmt(pct)}%
                          </>
                        )}
                      </TableCell>
                      <TableCell>{r.missing_candles ?? "—"}</TableCell>
                      <TableCell>
                        <Badge variant={n ? "secondary" : "outline"}>
                          {n === null
                            ? "Unknown"
                            : n
                              ? fmt(n) + (n === 1 ? " candle behind" : " candles behind")
                              : "Up to date"}
                        </Badge>
                      </TableCell>
                      <TableCell>
                        <ChevronRight size={16} />
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
          {!visible.length && (
            <p className="text-center text-sm text-muted-foreground">
              {loading
                ? "Checking history…"
                : rows.length
                  ? "No matches"
                  : error
                    ? "Data unavailable"
                    : "The database is empty. Load candles using MarketData.sync()."}
            </p>
          )}
          <p className="text-sm text-muted-foreground">
            Coverage accounts for gaps within the stored history. Freshness shows
            how many candles have closed since the last stored candle. For forex,
            the count excludes weekends from Friday at 17:00 to Sunday at 17:00
            New York time. Holidays are included.
          </p>
        </section>
        {active &&
          (active.error ? (
            <p className="text-sm text-destructive" role="alert">
              {active.error}
            </p>
          ) : (
            <Chart
              dark={dark}
              key={key(active)}
              row={active}
              updated={updated}
            />
          ))}
      </main>
    </>
  );
}
