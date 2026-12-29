import { day, moment, num, useData } from "../lib.js";
import { Card, Command, Table, Title, Waiting } from "../ui.jsx";

const SIZE = { "1h": "1 hour", "1d": "1 day", "15m": "15 minutes" };

export default function DataStatus() {
  const status = useData("/api/data/status"), check = useData("/api/data/check");
  if (!status.data) return <Waiting error={status.error} />;
  const { coverage, options, runs } = status.data;
  return (
    <>
      <Title note={!check.data ? "Checking the stored data…" : check.data.passed ? "✓ The stored data passed the check." : "The stored data has gaps. See the check results."}>Data status</Title>
      <div className="grid gap-4">
        <Card title="Stored candles">
          <Table rows={coverage} empty={<>Nothing stored yet. Run: <Command>docker compose run --rm cli load-history</Command></>} columns={[["Instrument", (c) => c.instrument], ["Candles of", (c) => SIZE[c.timeframe] ?? c.timeframe, "text"],
            ["Count", (c) => num(c.candles, 0)], ["First", (c) => day(c.first)], ["Last", (c) => moment(c.last)]]} />
        </Card>
        <Card title="Check results">
          {check.data ? <Table tall rows={check.data.issues} empty="No problems found." columns={[["Instrument", (i) => i.instrument], ["Candles of", (i) => SIZE[i.timeframe] ?? i.timeframe, "text"], ["Day", (i) => (i.day ? day(i.day) : "–")],
            ["Problem", (i) => check.data.counts[i.kind].meaning, "text"], ["Detail", (i) => i.detail, "text"]]} /> : <Waiting error={check.error} />}
        </Card>
        <Card title="Saved options">
          <Table rows={options} empty="Nothing saved yet. They are fetched near the close of each trading day." columns={[["Day", (o) => day(o.day)], ["Times", (o) => o.slots], ["Contracts", (o) => o.contracts], ["Rows", (o) => num(o.rows, 0)], ["Rows with live Greeks", (o) => o.with_greeks]]} />
        </Card>
        <Card title="Recent downloads">
          <Table rows={runs} empty="No downloads yet." columns={[["Started (IST)", (r) => moment(r.started)], ["Instrument", (r) => r.instrument, "text"], ["Candles of", (r) => SIZE[r.timeframe] ?? r.timeframe, "text"], ["Result", (r) => r.status, "text"],
            ["New", (r) => num(r.new, 0)], ["Revised", (r) => r.revised], ["Rejected", (r) => r.rejected], ["Error", (r) => r.error ?? "", "text"]]} />
        </Card>
      </div>
    </>
  );
}
