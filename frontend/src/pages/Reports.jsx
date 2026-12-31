import { day, moment, useData } from "../lib.js";
import { Card, Command, Table, Title, Waiting } from "../ui.jsx";

const SUBJECTS = [["nifty", "NIFTY 50"], ["options", "Options"]];

/** One row for each day or week, with the NIFTY and the options report side by side. */
function byDay(reports, period) {
  const rows = new Map();
  for (const r of reports.filter((x) => x.period === period)) {
    if (!rows.has(r.day)) rows.set(r.day, { day: r.day });
    rows.get(r.day)[r.subject] ??= r;  // the list is newest first, so the first one counts
  }
  return [...rows.values()];
}

function Download({ report, unfinished }) {
  if (!report) return <span className="text-muted">–</span>;
  const final = report.kind === "final";
  return (
    <span title={`Created ${moment(report.created)}, ${Math.ceil(report.size / 1024)} KB`}>
      <a className="text-c1 underline-offset-2 hover:underline" href={`/api/reports/${report.name}`} download>Download</a>
      <span className="ml-2 text-muted">{final ? "✓ Final" : unfinished}</span>
    </span>
  );
}

function Reports({ rows, first, unfinished, empty }) {
  return (
    <Table rows={rows} empty={empty} columns={[
      [first, (r) => day(r.day)],
      ...SUBJECTS.map(([key, name]) => [name, (r) => <Download report={r[key]} unfinished={unfinished} />, "text"]),
      ["Last created (IST)", (r) => moment(SUBJECTS.map(([key]) => r[key]?.created).filter(Boolean).sort().at(-1))]]} />
  );
}

export default function ReportsPage() {
  const { data, error } = useData("/api/reports");
  if (!data) return <Waiting error={error} />;
  return (
    <>
      <Title note="Excel reports are written after each fetch near the close, separately for NIFTY 50 and for options.">Reports</Title>
      <div className="space-y-6">
        <Card title="Daily reports" note="The options report also holds the charts of the earlier days of its expiry week. A provisional report is made before the day's data is complete, and the final one replaces it.">
          <Reports rows={byDay(data, "day")} first="Trading day" unfinished="Provisional"
            empty={<>No reports yet. To make them now, run: <Command>docker compose run --rm cli report --all</Command></>} />
        </Card>
        <Card title="Weekly reports" note="A week ends on the options expiry day, and both reports cover the same days. The current week grows with each trading day.">
          <Reports rows={byDay(data, "week")} first="Week to expiry on" unfinished="Week so far" empty="No weekly reports yet. They are made together with the daily ones." />
        </Card>
      </div>
    </>
  );
}
