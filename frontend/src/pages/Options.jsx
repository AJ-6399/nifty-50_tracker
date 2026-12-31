import { useMemo, useState } from "react";
import { LinesChart } from "../charts.jsx";
import { clock, day, num, pct, useData } from "../lib.js";
import { Card, Choice, Table, Title, Waiting } from "../ui.jsx";
import OptionsChat from "./OptionsChat.jsx";

const COLOURS = { ATM: "c1", OTM1: "c2", OTM2: "c3", OTM3: "c4" };  // one for each distance; puts are dashed
const MEASURES = [["premium", "Premium", 2], ["theta", "Theta: rupees lost per day", 1], ["vega", "Vega: rupees per point of IV", 2],
  ["gamma", "Gamma: change in delta per NIFTY point", 5], ["iv", "Implied volatility, %", 1], ["volume", "Volume so far", 0], ["oi", "Open interest", 0]];
const change = (c, key, digits) => (c[`${key}_first`] == null || c[`${key}_last`] == null ? "–" : `${num(c[`${key}_first`], digits)} → ${num(c[`${key}_last`], digits)}`);

export default function Options() {
  const index = useData("/api/options"), [chosenDay, setDay] = useState(null), [expiry, setExpiry] = useState("");
  const date = chosenDay ?? index.data?.days[0];
  const report = useData(date && `/api/options/day/${date}${expiry ? `?expiry=${expiry}` : ""}`);
  if (!index.data) return <Waiting error={index.error} />;
  if (!date) return <><Title>Options</Title><p>No options saved yet. They are fetched near the close of each trading day.</p></>;
  return (
    <>
      <Title note="The at-the-money strike and the nearest out-of-the-money calls and puts. They are chosen from the first price of the day and then followed.">Options</Title>
      <div className="mb-4 flex flex-wrap gap-4">
        <Choice label="Day" value={date} onChange={(d) => { setDay(d); setExpiry(""); }} options={index.data.days.map((d) => [d, day(d)])} />
        <Choice label="Expiry" value={expiry} onChange={setExpiry} options={[["", "Nearest"], ...index.data.expiries.filter((e) => e >= date).map((e) => [e, day(e)])]} />
      </div>
      {report.data ? <Day key={`${date}${expiry}`} report={report.data} />
        : report.error?.status === 404 ? <p>This expiry wasn't recorded on that day.</p> : <Waiting error={report.error} />}
      <OptionsChat day={date} expiry={expiry} />
    </>
  );
}

function Day({ report: r }) {
  const [hidden, setHidden] = useState([]), [from, setFrom] = useState(0), [to, setTo] = useState(r.times.length - 1), [one, setOne] = useState(0);
  const week = useData(`/api/options/week/${r.expiry}`);
  const contracts = r.contracts.map((c) => ({ ...c, name: `${num(c.strike, 0)} ${c.label}`, colour: COLOURS[c.label.split(" ")[0]] ?? "neutral" }));
  const inTime = (p) => p.slot >= r.times[from] && p.slot <= r.times[to];
  const lines = useMemo(() => Object.fromEntries([...MEASURES.map(([key]) => [key, contracts.filter((c) => !hidden.includes(c.label)).map((c) => (
    { name: c.name, colour: c.colour, dashed: c.right === "PE", points: c.points.filter(inTime).map((p) => ({ time: p.slot, value: p[key] })) }))]),
  ["spot", [{ name: "NIFTY", colour: "c1", points: (contracts[0]?.points ?? []).filter(inTime).map((p) => ({ time: p.slot, value: p.spot })) }]]]), [r, hidden, from, to]);
  const show = (labels) => setHidden(contracts.map((c) => c.label).filter((x) => !labels(x)));
  const times = r.times.map((t, i) => [i, clock(t)]), left = r.hours_to_expiry;

  return (
    <>
      <p className="mb-4 max-w-3xl">
        NIFTY moved from {num(r.spot_first)} to {num(r.spot_last)} between {clock(r.times[0])} and {clock(r.times.at(-1))}.{r.sideways && " It counts as a sideways day."}{" "}
        {left > 0 ? `Expires on ${day(r.expiry)}, in ${Math.floor(left / 24)} days and ${Math.floor(left % 24)} hours.` : `These contracts expired on ${day(r.expiry)}.`}
        {r.missing_times.length > 0 && ` Not recorded: ${r.missing_times.map(clock).join(", ")}.`}
        {r.expiry !== r.expected_expiry && ` The weekday rule expected ${day(r.expected_expiry)}; the exchange's list is used.`}
      </p>
      <Card>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
          {contracts.map((c) => (
            <label key={c.label} className="flex cursor-pointer items-center gap-1.5">
              <input type="checkbox" checked={!hidden.includes(c.label)} onChange={() => setHidden((h) => (h.includes(c.label) ? h.filter((x) => x !== c.label) : [...h, c.label]))} />
              <span className="w-4 border-t-2" style={{ borderColor: `var(--${c.colour})`, borderStyle: c.right === "PE" ? "dashed" : "solid" }} />{c.name}
            </label>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-4 text-sm">
          {[["All", () => true], ["Calls", (x) => x.endsWith("CE")], ["Puts", (x) => x.endsWith("PE")], ["At the money", (x) => x.startsWith("ATM")]].map(([name, test]) => (
            <button key={name} className="cursor-pointer rounded border border-line px-2 py-1 hover:bg-page" onClick={() => show(test)}>{name}</button>))}
          <Choice label="From" value={from} onChange={(v) => setFrom(Math.min(+v, to))} options={times} />
          <Choice label="To" value={to} onChange={(v) => setTo(Math.max(+v, from))} options={times} />
        </div>
      </Card>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card title="NIFTY"><LinesChart series={lines.spot} /></Card>
        {MEASURES.map(([key, name, digits]) => <Card key={key} title={name}>{lines[key].length ? <LinesChart series={lines[key]} digits={digits} /> : <p className="text-sm text-muted">Choose an option above.</p>}</Card>)}
      </div>

      <Card title="First and last values of the day" className="mt-4">
        <Table rows={contracts} columns={[["Option", (c) => c.name], ["Premium", (c) => change(c.change, "premium", 2)], ["Change", (c) => pct(c.change.premium_percent)], ["IV %", (c) => change(c.change, "iv", 1)],
          ["Theta", (c) => change(c.change, "theta", 1)], ["Gamma", (c) => change(c.change, "gamma", 5)], ["Vega", (c) => change(c.change, "vega", 2)],
          ["Greeks from", (c) => [...new Set(c.points.map((p) => p.greeks_source).filter(Boolean))].join(" + ") || "none", "text"]]} />
      </Card>
      <Card title="What moved the premium" note="Rupees gained or lost, split by cause with the Greeks. “Other” is what they don't explain." className="mt-4">
        <Table rows={contracts} columns={[["Option", (c) => c.name], ...[["NIFTY's move", "index"], ["Time (theta)", "time"], ["Volatility (vega)", "volatility"], ["Other", "other"]].map(([name, key]) => [name, (c) => num(c.change.moved_by?.[key])]),
          ["Total", (c) => num(c.change.premium_last - c.change.premium_first)]]} />
      </Card>
      <Card title={`Week to expiry on ${day(r.expiry)}`} note="Daily averages. “Theta share” is one day's time decay as a share of the premium, so cheap and expensive options can be compared." className="mt-4">
        {week.data ? <Table rows={week.data} columns={[["Day", (d) => day(d.day)], ["Days left", (d) => d.days_to_expiry], ["NIFTY", (d) => `${num(d.spot_first, 0)} → ${num(d.spot_last, 0)}`], ["Sideways", (d) => (d.sideways ? "yes" : "no"), "text"],
          ...[["theta", "theta", 1], ["theta share", "theta_percent", 1], ["gamma", "gamma", 5], ["vega", "vega", 2], ["IV %", "iv", 1], ["premium change %", "premium_change_percent", 1]]
            .flatMap(([name, key, digits]) => [["ATM", "atm"], ["OTM", "otm"]].map(([group, g]) => [`${group} ${name}`, (d) => num(d[g][key], digits)]))]} /> : <Waiting error={week.error} />}
      </Card>
      <Card title="Every 15 minutes" className="mt-4">
        <div className="mb-3"><Choice label="Option" value={one} onChange={setOne} options={contracts.map((c, i) => [i, c.name])} /></div>
        <Table tall rows={contracts[one]?.points ?? []} columns={[["Time", (p) => clock(p.slot)], ["NIFTY", (p) => num(p.spot)], ["Premium", (p) => num(p.premium)], ["IV %", (p) => num(p.iv, 1)], ["Theta", (p) => num(p.theta, 1)],
          ["Vega", (p) => num(p.vega)], ["Gamma", (p) => num(p.gamma, 5)], ["Delta", (p) => num(p.delta)], ["Volume", (p) => num(p.volume, 0)], ["Open interest", (p) => num(p.oi, 0)], ["Greeks from", (p) => p.greeks_source ?? "none", "text"]]} />
      </Card>
      <Card title="Model check" className="mt-4" note="Angel One gives Greeks only for the moment of asking, marked “provider”. Other times are marked “model”: estimates from the Black-Scholes formula, using the option and NIFTY prices of that time.">
        {r.model_check ? <><p className="mb-2 text-sm">Average difference between the two, where both exist:</p>
          <Table rows={[r.model_check]} columns={[["Compared", (m) => m.compared], ["IV", (m) => num(m.iv)], ["Delta", (m) => num(m.delta, 3)], ["Gamma", (m) => num(m.gamma, 5)], ["Theta", (m) => num(m.theta)], ["Vega", (m) => num(m.vega)]]} /></>
          : <p className="text-sm text-muted">There were no provider Greeks to compare with on this day.</p>}
      </Card>
    </>
  );
}
