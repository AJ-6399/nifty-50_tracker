import { useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import { PriceChart } from "../charts.jsx";
import { day, moment, num, pct, useData, words } from "../lib.js";
import { Bars, Card, Choice, Command, Expects, Legend, Result, Table, Title, Verdict, Waiting } from "../ui.jsx";

const ABOUT = {
  round_levels: "What NIFTY does at round numbers such as 25,000, and at its 100-period moving average.",
  chart_patterns: "Head and shoulders and flags, found by fixed measurements on the hourly chart.",
  previous_day: "What NIFTY does at the high and low of the trading day before.",
};
const OUTCOME = [{ name: "Successful", colour: "c1", of: (r) => r.successful }, { name: "Failed", colour: "c2", of: (r) => r.failed }];
const quarter = (iso) => `${iso.slice(0, 4)} Q${Math.ceil(iso.slice(5, 7) / 3)}`;

export default function Strategy() {
  const { name } = useParams();
  return <Page key={name} name={name} />;  // the key clears the choices when the strategy changes
}

function Page({ name }) {
  const runs = useData("/api/backtests"), chart = useData("/api/chart");
  const run = runs.data?.find((r) => r.strategy === name);
  const signals = useData(run && `/api/backtests/${run.id}/signals`);
  const [kind, setKind] = useState("all"), [result, setResult] = useState("any"), [focus, setFocus] = useState(null);
  const shown = useMemo(() => (signals.data ?? []).filter((s) => (kind === "all" || s.kind === kind) && (result === "any" || s.result === result)), [signals.data, kind, result]);
  const quarters = useMemo(() => {
    const out = new Map();
    for (const s of signals.data ?? []) {
      if ((kind !== "all" && s.kind !== kind) || s.result === "open") continue;
      const key = quarter(s.ts), row = out.get(key) ?? { name: key, successful: 0, failed: 0 };
      row[s.result === "success" ? "successful" : "failed"] += 1;
      out.set(key, row);
    }
    return [...out.values()];
  }, [signals.data, kind]);

  if (!ABOUT[name]) return <p>There is no strategy at this address.</p>;
  if (!runs.data) return <Waiting error={runs.error} />;
  if (!run) return <><Title note={ABOUT[name]}>{words(name)}</Title><p>There is no backtest yet. Run: <Command>docker compose run --rm cli backtest</Command></p></>;
  const o = run.rules.outcome, kinds = run.summary.filter((k) => k.kind !== "all"), all = run.summary.find((k) => k.kind === kind);
  const levels = name === "previous_day" ? ["previous_day"] : name === "round_levels" ? run.rules.round_levels.levels : [];

  return (
    <>
      <Title note={ABOUT[name]}>{run.title}</Title>
      <p className="mb-4 max-w-3xl text-sm text-muted">
        Backtest from {day(run.start)} to {day(run.end)}. A signal succeeds when price moves {o.target_percent}% the expected way before it moves {o.stop_percent}% the
        wrong way, within {o.window_bars} hourly candles. Trades pay {o.cost_percent}% in costs.{run.gaps > 0 && ` The candles had ${run.gaps} gaps.`}
      </p>
      <div className="mb-4 flex flex-wrap gap-4">
        <Choice label="Signal" value={kind} onChange={setKind} options={[["all", "All signals"], ...kinds.map((k) => [k.kind, words(k.kind)])]} />
        <Choice label="Result" value={result} onChange={setResult} options={[["any", "Any"], ["success", "Successful"], ["failed", "Failed"], ["open", "Still open"]]} />
      </div>

      <Card title="Signals on the hourly chart" note="Arrows show the expected direction: green succeeded, red failed, grey is still open. Scroll to zoom and drag to move, or pick a time in the list below.">
        {chart.data ? <PriceChart data={chart.data} signals={shown} levels={levels} focus={focus} /> : <Waiting error={chart.error} />}
      </Card>
      <Card title={`Signals (${shown.length})`} className="mt-4">
        {signals.data ? <SignalTable rows={shown} focus={focus} onPick={setFocus} /> : <Waiting error={signals.error} />}
      </Card>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card title="Successful and failed signals">
          <Legend items={OUTCOME.map((p) => [p.name, p.colour])} />
          <Bars rows={kinds} parts={OUTCOME} value={(r) => `${r.successful} of ${r.signals}`} />
        </Card>
        <Card title="Success rate" note="The thin line is the rate by chance.">
          <Bars rows={kinds} max={100} parts={[{ name: "Success", colour: "c1", of: (r) => r.success_rate ?? 0, show: (r) => pct(r.success_rate) }]}
            mark={{ name: "By chance", of: (r) => r.chance_rate, show: (r) => pct(r.chance_rate) }} value={(r) => pct(r.success_rate)} />
        </Card>
        <Card title={`By quarter: ${kind === "all" ? "all signals" : words(kind).toLowerCase()}`}>
          <Legend items={OUTCOME.map((p) => [p.name, p.colour])} />
          <Bars rows={quarters} parts={OUTCOME} value={(r) => pct((100 * r.successful) / (r.successful + r.failed), 0)} />
        </Card>
        <Card title={`Volume: ${kind === "all" ? "all signals" : words(kind).toLowerCase()}`} note={`Does a signal work better when volume is above its ${run.rules.common.volume_period}-hour average? The thin line is the rate by chance.`}>
          {all && <>
            <p className="mb-3 text-sm">{pct(all.volume_confirmed_rate)} of these signals had high volume.</p>
            <Bars max={100} rows={[{ name: "High volume", rate: all.success_rate_with_volume }, { name: "Low volume", rate: all.success_rate_without_volume }]}
              parts={[{ name: "Success", colour: "c1", of: (r) => r.rate ?? 0, show: (r) => pct(r.rate) }]}
              mark={{ name: "By chance", of: () => all.chance_rate, show: () => pct(all.chance_rate) }} value={(r) => pct(r.rate)} />
          </>}
        </Card>
      </div>

      {run.patterns.length > 0 && <Card title="Patterns found" note="A pattern is confirmed when price breaks out of it. Only confirmed patterns become signals." className="mt-4">
        <Table rows={run.patterns} columns={[["Pattern", (p) => words(p.kind)], ["Found", (p) => p.found], ["Confirmed", (p) => p.confirmed], ["Failed", (p) => p.failed],
          ["Still open", (p) => p.open], ["Hours to form", (p) => num(p.average_bars_to_form, 1)]]} />
      </Card>}
      <Card title="All statistics" className="mt-4">
        <Table rows={run.summary} strong={(k) => k.kind === "all"} columns={[
          ["Signal", (k) => words(k.kind)], ["Total", (k) => k.signals], ["Successful", (k) => k.successful], ["Failed", (k) => k.failed], ["Success", (k) => pct(k.success_rate)],
          ["By chance", (k) => pct(k.chance_rate)], ["Verdict", (k) => <Verdict value={k.verdict} />, "text"], ["Level held", (k) => pct(k.level_held_rate, 0)], ["Average move", (k) => pct(k.average_move, 2)],
          ["Best move", (k) => pct(k.average_best, 2)], ["Worst move", (k) => pct(k.average_worst, 2)], ["Hours to result", (k) => num(k.average_bars, 1)],
          ["Volume confirmed", (k) => pct(k.volume_confirmed_rate, 0)], ["After costs", (k) => pct(k.average_net, 2)]]} />
      </Card>
    </>
  );
}

function SignalTable({ rows, focus, onPick }) {
  const newest = useMemo(() => rows.toReversed().slice(0, 300), [rows]);
  return (
    <>
      <Table tall rows={newest} empty="No signals match." onPick={onPick} picked={(r) => r === focus} columns={[
        ["Time (IST)", (r) => moment(r.ts)], ["Signal", (r) => words(r.kind), "text"], ["Expects", (r) => <Expects direction={r.direction} />, "text"], ["Level", (r) => num(r.level)],
        ["Volume ratio", (r) => num(r.volume_ratio)], ["Against 100 MA", (r) => r.price_vs_ma ?? "–", "text"], ["Result", (r) => <Result value={r.result} />, "text"],
        ["Hours", (r) => r.bars ?? "–"], ["Best move", (r) => pct(r.best_percent, 2)], ["Worst move", (r) => pct(r.worst_percent, 2)], ["After costs", (r) => pct(r.net_percent, 2)]]} />
      {rows.length > newest.length && <p className="mt-2 text-sm text-muted">Showing the newest {newest.length}. The chart shows all of them.</p>}
    </>
  );
}
