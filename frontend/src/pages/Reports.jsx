import { day, moment, useData } from "../lib.js";
import { Card, Command, Table, Title, Waiting } from "../ui.jsx";

export default function Reports() {
  const { data, error } = useData("/api/reports");
  if (!data) return <Waiting error={error} />;
  return (
    <>
      <Title note="An Excel report is written after each fetch near the close. A provisional report is made before the day's data is complete, and the final one replaces it.">Daily reports</Title>
      <Card>
        <Table rows={data} empty={<>No reports yet. To make one now, run: <Command>docker compose run --rm cli report</Command></>} columns={[
          ["Trading day", (r) => day(r.day)], ["Kind", (r) => (r.kind === "final" ? "✓ Final" : "Provisional"), "text"], ["Created (IST)", (r) => moment(r.created)],
          ["Size", (r) => `${Math.ceil(r.size / 1024)} KB`], ["Excel file", (r) => <a className="text-c1 underline-offset-2 hover:underline" href={`/api/reports/${r.name}`} download>Download</a>]]} />
      </Card>
    </>
  );
}
