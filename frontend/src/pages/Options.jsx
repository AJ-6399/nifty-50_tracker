import { useMemo, useState } from "react";
import { LinesChart } from "../charts.jsx";
import { clock, day, num, pct, signed, useData } from "../lib.js";
import { Card, Choice, Segments, Stat, Table, Title, Toggle, Waiting } from "../ui.jsx";
import OptionsChat from "./OptionsChat.jsx";

const COLOURS = { ATM: "c1", OTM1: "c2", OTM2: "c3", OTM3: "c4" };  // one for each distance; puts are dashed
const MEASURES = [["premium", "Premium", 2, "What the option costs, in rupees."], ["theta", "Theta", 1, "Rupees the premium loses in one day, if nothing else changes."],
  ["gamma", "Gamma", 5, "How much delta changes when NIFTY moves one point."], ["vega", "Vega", 2, "Rupees the premium changes for one point of implied volatility."],
  ["iv", "Implied volatility", 1, "The yearly movement, in percent, that the premium expects."], ["oi", "Open interest", 0, "Contracts that are still open."], ["volume", "Volume", 0, "Traded so far on this day."]];
const TABLES = {
  change: ["First and last values", "How each option changed between the first and last recorded time of the day."],
  moved: ["What moved the premium", "Rupees gained or lost, split by cause with the Greeks. “Other” is what they don't explain."],
  week: ["Week to expiry", "Daily averages. “Theta share” is one day's time decay as a share of the premium, so cheap and expensive options can be compared."],
  all: ["Every 15 minutes", "All recorded values of one option."],
  model: ["Model check", "Angel One gives Greeks only for the moment of asking, marked “provider”. Other times are marked “model”: estimates from the Black-Scholes formula, using the option and NIFTY prices of that time."],
};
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
  const [measure, setMeasure] = useState("premium"), [table, setTable] = useState("change");
  const week = useData(`/api/options/week/${r.expiry}`);
  const contracts = r.contracts.map((c) => ({ ...c, name: `${num(c.strike, 0)} ${c.label}`, colour: COLOURS[c.label.split(" ")[0]] ?? "neutral" }));
  const inTime = (p) => p.slot >= r.times[from] && p.slot <= r.times[to];
  const lines = useMemo(() => Object.fromEntries([...MEASURES.map(([key]) => [key, contracts.filter((c) => !hidden.includes(c.label)).map((c) => (
    { name: c.name, colour: c.colour, dashed: c.right === "PE", points: c.points.filter(inTime).map((p) => ({ time: p.slot, value: p[key] })) }))]),
  ["spot", [{ name: "NIFTY", colour: "c1", points: (contracts[0]?.points ?? []).filter(inTime).map((p) => ({ time: p.slot, value: p.spot })) }]]]), [r, hidden, from, to]);
  const show = (labels) => setHidden(contracts.map((c) => c.label).filter((x) => !labels(x)));
  const times = r.times.map((t, i) => [i, clock(t)]), left = r.hours_to_expiry;

  const atm = contracts.filter((c) => c.label.startsWith("ATM")), moved = r.spot_last - r.spot_first;
  const [, name, digits, meaning] = MEASURES.find(([key]) => key === measure) ?? [null, "NIFTY", 2, "The index itself, at the same times."];

  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label={`NIFTY, ${clock(r.times[0])} to ${clock(r.times.at(-1))}`} value={num(r.spot_last)} tone={moved >= 0 ? "up" : "down"} note={`${moved >= 0 ? "▲" : "▼"} ${signed(moved)} points${r.sideways ? ", a sideways day" : ""}`} />
        {atm.map((c) => <Stat key={c.label} label={`${c.name} premium`} value={num(c.change.premium_last)} tone={c.change.premium_percent >= 0 ? "up" : "down"}
          note={c.change.premium_percent == null ? "–" : `${c.change.premium_percent >= 0 ? "▲" : "▼"} ${signed(c.change.premium_percent, 1)}% on the day`} />)}
        <Stat label="Expiry" value={day(r.expiry)} note={left > 0 ? `${Math.floor(left / 24)} days and ${Math.floor(left % 24)} hours left` : "Expired"} />
      </div>
      {(r.missing_times.length > 0 || r.expiry !== r.expected_expiry) && <p className="mt-3 text-sm text-muted">
        {r.missing_times.length > 0 && `Not recorded: ${r.missing_times.map(clock).join(", ")}. `}
        {r.expiry !== r.expected_expiry && `The weekday rule expected ${day(r.expected_expiry)}; the exchange's list is used.`}
      </p>}

      <Card className="mt-4">
        <Segments label="What to draw" value={measure} onChange={setMeasure} options={[...MEASURES.map(([key, text]) => [key, text]), ["spot", "NIFTY"]]} />
        {measure !== "spot" && <>
          <div className="mt-4 flex flex-wrap gap-2">
            {contracts.map((c) => <Toggle key={c.label} on={!hidden.includes(c.label)} colour={c.colour} dashed={c.right === "PE"} onChange={(on) => setHidden((h) => (on ? h.filter((x) => x !== c.label) : [...h, c.label]))}>{c.name}</Toggle>)}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
            <span className="text-muted">Show only</span>
            {[["All", () => true], ["Calls", (x) => x.endsWith("CE")], ["Puts", (x) => x.endsWith("PE")], ["At the money", (x) => x.startsWith("ATM")]].map(([text, test]) => (
              <button key={text} className="py-1 font-medium text-action hover:underline" onClick={() => show(test)}>{text}</button>))}
          </div>
        </>}
        <div className="mt-5 flex flex-wrap items-end justify-between gap-3">
          <div><h2 className="wide text-lg font-semibold">{name}</h2><p className="text-sm text-muted">{meaning}</p></div>
          <div className="flex flex-wrap gap-4">
            <Choice label="From" value={from} onChange={(v) => setFrom(Math.min(+v, to))} options={times} />
            <Choice label="To" value={to} onChange={(v) => setTo(Math.max(+v, from))} options={times} />
          </div>
        </div>
        <div className="mt-3">{lines[measure].length ? <LinesChart series={lines[measure]} digits={digits} height={380} /> : <p className="text-sm text-muted">Choose an option above.</p>}</div>
      </Card>

      <Card className="mt-4" note={TABLES[table][1]} side={<Segments label="Table" value={table} onChange={setTable} options={Object.entries(TABLES).map(([key, [text]]) => [key, text])} />}>
        {table === "change" && <Table rows={contracts} columns={[["Option", (c) => c.name], ["Premium", (c) => change(c.change, "premium", 2)], ["Change", (c) => pct(c.change.premium_percent)], ["IV %", (c) => change(c.change, "iv", 1)],
          ["Theta", (c) => change(c.change, "theta", 1)], ["Gamma", (c) => change(c.change, "gamma", 5)], ["Vega", (c) => change(c.change, "vega", 2)],
          ["Greeks from", (c) => [...new Set(c.points.map((p) => p.greeks_source).filter(Boolean))].join(" + ") || "none", "text"]]} />}
        {table === "moved" && <Table rows={contracts} columns={[["Option", (c) => c.name], ...[["NIFTY's move", "index"], ["Time (theta)", "time"], ["Volatility (vega)", "volatility"], ["Other", "other"]].map(([name, key]) => [name, (c) => num(c.change.moved_by?.[key])]),
          ["Total", (c) => num(c.change.premium_last - c.change.premium_first)]]} />}
        {table === "week" && (week.data ? <Table rows={week.data} columns={[["Day", (d) => day(d.day)], ["Days left", (d) => d.days_to_expiry], ["NIFTY", (d) => `${num(d.spot_first, 0)} → ${num(d.spot_last, 0)}`], ["Sideways", (d) => (d.sideways ? "yes" : "no"), "text"],
          ...[["theta", "theta", 1], ["theta share", "theta_percent", 1], ["gamma", "gamma", 5], ["vega", "vega", 2], ["IV %", "iv", 1], ["premium change %", "premium_change_percent", 1]]
            .flatMap(([name, key, digits]) => [["ATM", "atm"], ["OTM", "otm"]].map(([group, g]) => [`${group} ${name}`, (d) => num(d[g][key], digits)]))]} /> : <Waiting error={week.error} />)}
        {table === "all" && <>
          <div className="mb-3"><Choice label="Option" value={one} onChange={setOne} options={contracts.map((c, i) => [i, c.name])} /></div>
        <Table tall rows={contracts[one]?.points ?? []} columns={[["Time", (p) => clock(p.slot)], ["NIFTY", (p) => num(p.spot)], ["Premium", (p) => num(p.premium)], ["IV %", (p) => num(p.iv, 1)], ["Theta", (p) => num(p.theta, 1)],
          ["Vega", (p) => num(p.vega)], ["Gamma", (p) => num(p.gamma, 5)], ["Delta", (p) => num(p.delta)], ["Volume", (p) => num(p.volume, 0)], ["Open interest", (p) => num(p.oi, 0)], ["Greeks from", (p) => p.greeks_source ?? "none", "text"]]} />
        </>}
        {table === "model" && (r.model_check ? <><p className="mb-2 text-sm">Average difference between the two, where both exist:</p>
          <Table rows={[r.model_check]} columns={[["Compared", (m) => m.compared], ["IV", (m) => num(m.iv)], ["Delta", (m) => num(m.delta, 3)], ["Gamma", (m) => num(m.gamma, 5)], ["Theta", (m) => num(m.theta)], ["Vega", (m) => num(m.vega)]]} /></>
          : <p className="text-sm text-muted">There were no provider Greeks to compare with on this day.</p>)}
      </Card>
    </>
  );
}
