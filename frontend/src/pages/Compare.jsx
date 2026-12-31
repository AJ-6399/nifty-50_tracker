import { Link } from "react-router-dom";
import { day, num, pct, useData, words } from "../lib.js";
import { Bars, Card, Command, Table, Title, Verdict, Waiting } from "../ui.jsx";

export default function Compare() {
  const { data, error } = useData("/api/backtests");
  if (!data) return <Waiting error={error} />;
  const rows = data.filter((r) => r.summary.length).map((r) => ({ ...r.summary[0], name: r.title, strategy: r.strategy }));
  if (!rows.length) return <><Title>Strategy comparison</Title><p>There is no backtest yet. Run: <Command>docker compose run --rm cli backtest</Command></p></>;
  const kinds = data.flatMap((r) => r.summary.filter((k) => k.kind !== "all").map((k) => ({ ...k, title: r.title, strategy: r.strategy })))
    .sort((a, b) => b.average_net - a.average_net);
  return (
    <>
      <Title note={`Backtest from ${day(data[0].start)} to ${day(data[0].end)}. All strategies are judged by the same target, stop, time window and costs.`}>Strategy comparison</Title>
      <Card title="Overall">
        <Table rows={rows} columns={[
          ["Strategy", (r) => <Link className="text-action hover:underline" to={`/strategy/${r.strategy}`}>{r.name}</Link>], ["Signals", (r) => r.signals], ["Success", (r) => pct(r.success_rate)],
          ["By chance", (r) => pct(r.chance_rate)], ["Verdict", (r) => <Verdict value={r.verdict} />, "text"], ["Average move", (r) => pct(r.average_move, 2)], ["Best move", (r) => pct(r.average_best, 2)],
          ["Worst move", (r) => pct(r.average_worst, 2)], ["Hours to result", (r) => num(r.average_bars, 1)], ["Average win", (r) => pct(r.average_win, 2)], ["Average loss", (r) => pct(r.average_loss, 2)],
          ["After costs", (r) => pct(r.average_net, 2)]]} />
      </Card>
      <Card title="Success rate" note="The thin line is the rate by chance: entering at every hour." className="mt-4">
        <Bars rows={rows} max={100} parts={[{ name: "Success", colour: "c1", of: (r) => r.success_rate ?? 0, show: (r) => pct(r.success_rate) }]}
          mark={{ name: "By chance", of: (r) => r.chance_rate, show: (r) => pct(r.chance_rate) }} value={(r) => pct(r.success_rate)} />
      </Card>
      <Card title="Every kind of signal, best average trade first" className="mt-4"
        note="The top of a long list always looks good, partly by luck. The verdict allows for that: “above chance” needs at least 30 signals and a difference too large for luck to explain easily.">
        <Table rows={kinds} columns={[["Signal", (k) => words(k.kind)], ["Strategy", (k) => k.title, "text"], ["Signals", (k) => k.signals], ["Success", (k) => pct(k.success_rate)],
          ["By chance", (k) => pct(k.chance_rate)], ["Verdict", (k) => <Verdict value={k.verdict} />, "text"], ["After costs", (k) => pct(k.average_net, 2)]]} />
      </Card>
    </>
  );
}
