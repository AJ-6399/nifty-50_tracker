import { useState } from "react";
import { Link } from "react-router-dom";
import { PriceChart } from "../charts.jsx";
import { day, moment, num, pct, shortDay, shortMoment, signed, useData, words } from "../lib.js";
import { Bars, Card, Command, Expects, Result, Segments, Table, Title, Toggle, Verdict, Waiting } from "../ui.jsx";

const TREND = { up: "▲ Up", down: "▼ Down", mixed: "Mixed" };
const PERIODS = [[35, "1 week"], [147, "1 month"], [441, "3 months"], [1750, "1 year"], [Infinity, "All"]];  // hourly candles, seven a day

export default function Dashboard() {
  const { data, error } = useData("/api/overview");
  const [side, setSide] = useState(0), [right, setRight] = useState("CE");
  if (!data) return <Waiting error={error} />;
  const { market: m, options: o } = data;
  if (!m) return <><Title>NIFTY 50</Title><p>Nothing is stored yet. Run: <Command>docker compose run --rm cli load-history</Command></p></>;
  const signals = data.signals.filter((s) => !side || s.direction === side);
  const strategies = data.strategies.filter((r) => r.all).map((r) => ({ ...r.all, name: r.title, strategy: r.strategy }));
  return (
    <>
      <Now market={m} />
      <History market={m} />

      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <Card title="Signals of the last five trading days" side={<Segments label="Expected direction" value={side} onChange={setSide} options={[[0, "All"], [1, "▲ Rise"], [-1, "▼ Fall"]]} />}>
          <Table tall rows={signals} empty="No signals." columns={[
            ["Signal", (r) => <Link className="text-action hover:underline" to={`/strategy/${r.strategy}`}>{words(r.kind)}</Link>],
            ["Time (IST)", (r) => shortMoment(r.ts)], ["Expects", (r) => <Expects direction={r.direction} />, "text"],
            ["Level", (r) => num(r.level)], ["Result", (r) => <Result value={r.result} />, "text"]]} />
        </Card>
        <Card title="Options" side={<Segments label="Calls or puts" value={right} onChange={setRight} options={[["CE", "Calls"], ["PE", "Puts"]]} />}
          note={o && `Expiry ${day(o.expiry)}${o.hours_to_expiry > 0 ? `, ${Math.floor(o.hours_to_expiry / 24)} days and ${Math.floor(o.hours_to_expiry % 24)} hours left` : ", expired"}. Last values of ${day(o.day)}${o.sideways ? ", a sideways day" : ""}.`}>
          <Table rows={(o?.contracts ?? []).filter((c) => c.right === right)} empty="No options saved yet." columns={[
            ["Option", (r) => <Link className="text-action hover:underline" to="/options">{num(r.strike, 0)} {r.label}</Link>],
            ["Premium", (r) => num(r.premium)], ["Day", (r) => (r.change_percent == null ? "–" : <span className={r.change_percent < 0 ? "text-down" : "text-up"}>{signed(r.change_percent, 1)}%</span>)],
            ["IV", (r) => pct(r.iv)], ["Theta", (r) => num(r.theta, 1)], ["Open interest", (r) => num(r.oi, 0)]]} />
          {o && <Link to="/options" className="mt-4 inline-block text-sm font-medium text-action hover:underline">See the whole day and the Greeks</Link>}
        </Card>
        <Card title="Do the strategies beat chance?" note="The bar is the success rate over the backtest period. The thin line is the rate of entering at every hour.">
          {strategies.length ? <>
            <Bars rows={strategies} max={100} parts={[{ name: "Success", colour: "c1", of: (r) => r.success_rate ?? 0, show: (r) => pct(r.success_rate) }]}
              mark={{ name: "By chance", of: (r) => r.chance_rate, show: (r) => pct(r.chance_rate) }} value={(r) => pct(r.success_rate)} />
            <div className="mt-5"><Table rows={strategies} columns={[["Strategy", (r) => <Link className="text-action hover:underline" to={`/strategy/${r.strategy}`}>{r.name}</Link>],
              ["Signals", (r) => num(r.signals, 0)], ["By chance", (r) => pct(r.chance_rate)], ["After costs", (r) => pct(r.average_net, 2)], ["Verdict", (r) => <Verdict value={r.verdict} />, "text"]]} /></div>
          </> : <p className="text-sm text-muted">No backtest yet. Run: <Command>docker compose run --rm cli backtest</Command></p>}
        </Card>
        <Card title="Chart patterns" note="Forming now, or finished in the last five trading days.">
          <Table tall rows={data.patterns} empty="No patterns right now." columns={[
            ["Pattern", (r) => words(r.kind)], ["Status", (r) => <Result value={r.status === "open" ? "forming" : r.status} />, "text"],
            ["Started", (r) => shortMoment(r.started)], ["Finished", (r) => (r.finished ? shortMoment(r.finished) : "–")]]} />
        </Card>
      </div>
    </>
  );
}

/** The price, and where it stands between the levels that the strategies watch. */
function Now({ market: m }) {
  const before = m.previous_day, up = m.change >= 0;
  const marks = [["Round level below", m.levels_below.at(-1), "neutral"], [before && `Low of ${shortDay(before.day)}`, before?.low, "c2"], [m.ma && `100 MA, ${m.ma_trend ?? "too new"}`, m.ma, "c1"],
    [before && `High of ${shortDay(before.day)}`, before?.high, "c3"], ["Round level above", m.levels_above[0], "neutral"]].filter(([, v]) => v != null).sort((a, b) => a[1] - b[1]);
  const all = [m.price, ...marks.map(([, v]) => v)], low = Math.min(...all), span = Math.max(...all) - low || 1, at = (v) => `${(100 * (v - low)) / span}%`;
  return (
    <section className="grid gap-6 rounded-xl border border-line bg-card p-5 sm:p-6 lg:grid-cols-[auto_1fr] lg:gap-12">
      <div>
        <h1 className="font-semibold">NIFTY 50</h1>
        <div className="wide mt-1 text-4xl font-bold sm:text-5xl">{num(m.price)}</div>
        {m.change != null && <div className={`mt-2 text-lg font-semibold ${up ? "text-up" : "text-down"}`}>{up ? "▲" : "▼"} {signed(m.change)} ({signed(m.change_percent)}%)</div>}
        <p className="mt-2 text-sm text-muted">Trend against the 100 MA: <b className="text-text">{TREND[m.trend] ?? "–"}</b><br />{moment(m.time)} IST</p>
      </div>
      <div className="min-w-0 self-center">
        <div className="relative mx-2 h-9" aria-hidden="true">
          <div className="absolute inset-x-0 top-4 h-1 rounded bg-line" />
          {before && <div className="absolute top-4 h-1 bg-muted" style={{ left: at(before.low), width: `${(100 * (before.high - before.low)) / span}%` }} />}
          {marks.map(([name, v, colour]) => <div key={name} className="absolute top-2 h-5 w-1 -translate-x-1/2 rounded-sm" style={{ left: at(v), background: `var(--${colour})` }} title={`${name}: ${num(v)}`} />)}
          <div className="absolute top-2.5 size-4 -translate-x-1/2 rounded-full border-[3px] border-card bg-text ring-2 ring-text" style={{ left: at(m.price) }} title={`Price: ${num(m.price)}`} />
        </div>
        <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-4 text-sm sm:grid-cols-3 xl:grid-cols-5">
          {marks.map(([name, v, colour]) => (
            <div key={name}>
              <dt className="flex items-center gap-1.5 text-muted"><span className="h-3 w-1 shrink-0 rounded-sm" style={{ background: `var(--${colour})` }} />{name}</dt>
              <dd className="mt-0.5 text-base font-semibold tabular-nums">{num(v, v % 1 ? 2 : 0)}</dd>
              <dd className="text-muted">{num(Math.abs(v - m.price), 0)} points {v > m.price ? "above" : "below"}</dd>
            </div>))}
        </dl>
      </div>
    </section>
  );
}

function History({ market: m }) {
  const chart = useData("/api/chart"), [last, setLast] = useState(147), [show, setShow] = useState({ average: true, previous: true, levels: true, volume: true });
  const layer = (name) => ({ on: show[name], onChange: (on) => setShow({ ...show, [name]: on }) });
  const levels = [...(show.previous ? ["previous_day"] : []), ...(show.levels ? [...m.levels_below, ...m.levels_above] : [])];
  return (
    <Card title="Hourly chart" className="mt-4" side={<Segments label="Period" value={last} onChange={setLast} options={PERIODS} />}>
      <div className="mb-3 flex flex-wrap gap-2">
        <Toggle {...layer("average")} colour="c1">100 MA</Toggle>
        <Toggle {...layer("previous")} colour="c3">Previous day</Toggle>
        <Toggle {...layer("levels")} colour="neutral">Round levels</Toggle>
        <Toggle {...layer("volume")}>Volume</Toggle>
      </div>
      {chart.data ? <PriceChart data={chart.data} levels={levels} last={Math.min(last, chart.data.time.length)} average={show.average} volume={show.volume} /> : <Waiting error={chart.error} />}
    </Card>
  );
}
