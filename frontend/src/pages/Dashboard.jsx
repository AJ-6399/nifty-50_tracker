import { Link } from "react-router-dom";
import { PriceChart } from "../charts.jsx";
import { clock, day, moment, num, pct, signed, useData, words } from "../lib.js";
import { Card, Command, Expects, Result, Stat, Table, Title, Waiting } from "../ui.jsx";

const TREND = { up: "▲ Up", down: "▼ Down", mixed: "Mixed" };

export default function Dashboard() {
  const { data, error } = useData("/api/overview"), chart = useData("/api/chart");
  if (!data) return <Waiting error={error} />;
  const { market: m, options: o } = data;
  if (!m) return <><Title>NIFTY 50</Title><p>Nothing is stored yet. Run: <Command>docker compose run --rm cli load-history</Command></p></>;
  const before = m.previous_day, trend = TREND[m.trend] ?? "–";
  return (
    <>
      <Title note={`Latest stored price: ${moment(m.time)} IST. New data arrives near the close of each trading day.`}>NIFTY 50</Title>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Price" value={num(m.price)} note={`${m.change >= 0 ? "▲" : "▼"} ${signed(m.change)} (${signed(m.change_percent)}%)`} tone={m.change >= 0 ? "up" : "down"} />
        <Stat label="Trend against the 100 MA" value={trend} note={m.ma && `100 MA ${num(m.ma)}, ${m.ma_trend ?? "too new"}`} />
        <Stat label={before ? `Range on ${day(before.day)}` : "Previous day"} value={before ? `${num(before.low, 0)} to ${num(before.high, 0)}` : "–"}
          note={before && (m.price > before.high ? "Price is above this range" : m.price < before.low ? "Price is below this range" : "Price is inside this range")} />
        <Stat label="Nearest round levels" value={`${num(m.levels_below.at(-1), 0)} and ${num(m.levels_above[0], 0)}`} note={m.levels_above[0] && `${num(m.levels_above[0] - m.price, 0)} points below the next one`} />
      </div>

      <Card title="Hourly chart" className="mt-4">
        {chart.data ? <PriceChart data={chart.data} levels={["previous_day", ...m.levels_below, ...m.levels_above]} /> : <Waiting error={chart.error} />}
      </Card>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card title="Signals of the last five trading days">
          <Table tall rows={data.signals} empty="No signals." columns={[
            ["Signal", (r) => <Link className="text-c1 hover:underline" to={`/strategy/${r.strategy}`}>{words(r.kind)}</Link>],
            ["Time (IST)", (r) => moment(r.ts)], ["Expects", (r) => <Expects direction={r.direction} />, "text"],
            ["Level", (r) => num(r.level)], ["Result", (r) => <Result value={r.result} />, "text"]]} />
        </Card>
        <Card title="Chart patterns" note="Forming now, or finished in the last five trading days.">
          <Table tall rows={data.patterns} empty="No patterns right now." columns={[
            ["Pattern", (r) => words(r.kind)], ["Status", (r) => <Result value={r.status === "open" ? "forming" : r.status} />, "text"],
            ["Started", (r) => moment(r.started)], ["Finished", (r) => (r.finished ? moment(r.finished) : "–")]]} />
        </Card>
        <Card title="Strategies over the backtest period" note="“By chance” is the success rate of entering at every hour. A useful strategy must clearly beat it.">
          <Table rows={data.strategies} empty={<>No backtest yet. Run: <Command>docker compose run --rm cli backtest</Command></>} columns={[
            ["Strategy", (r) => <Link className="text-c1 hover:underline" to={`/strategy/${r.strategy}`}>{r.title}</Link>],
            ["Signals", (r) => r.all?.signals ?? 0], ["Success", (r) => pct(r.all?.success_rate)], ["By chance", (r) => pct(r.all?.chance_rate)],
            ["After costs", (r) => pct(r.all?.average_net, 2)], ["Verdict", (r) => r.all?.verdict ?? "–", "text"]]} />
        </Card>
        <Card title="Options" note={o && `Expiry ${day(o.expiry)}${o.hours_to_expiry > 0 ? `, ${Math.floor(o.hours_to_expiry / 24)} days and ${Math.floor(o.hours_to_expiry % 24)} hours left` : ", expired"}. Last values of ${day(o.day)}${o.sideways ? ", a sideways day" : ""}.`}>
          <Table rows={o?.contracts ?? []} empty="No options saved yet." columns={[
            ["Option", (r) => <Link className="text-c1 hover:underline" to="/options">{num(r.strike, 0)} {r.label}</Link>], ["Time", (r) => clock(r.time)],
            ["Premium", (r) => num(r.premium)], ["Day", (r) => (r.change_percent == null ? "–" : `${signed(r.change_percent, 1)}%`)], ["IV", (r) => pct(r.iv)], ["Theta", (r) => num(r.theta, 1)], ["Open interest", (r) => num(r.oi, 0)]]} />
        </Card>
      </div>
    </>
  );
}
