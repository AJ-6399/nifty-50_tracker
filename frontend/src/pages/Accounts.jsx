import { useEffect, useState } from "react";
import { day, moment, send } from "../lib.js";
import { useSession } from "../session.jsx";
import { Button, Card, Field, Segments, Table, Title, Waiting } from "../ui.jsx";

export default function Accounts() {
  const { user } = useSession();
  const [rows, setRows] = useState(null), [role, setRole] = useState("viewer"), [made, setMade] = useState(null), [error, setError] = useState(null), [sure, setSure] = useState(null);
  const load = () => send("GET", "/api/admin/accounts").then(setRows, setError);
  useEffect(() => { load(); }, []);
  async function run(action) {
    setError(null); setMade(null); setSure(null);
    try { const answer = await action(); if (answer.password) setMade(answer); await load(); return true; } catch (problem) { setError(problem); }
  }
  async function add(e) {
    e.preventDefault();
    const form = e.target;
    if (await run(() => send("POST", "/api/admin/accounts", { name: form.elements.name.value, role }))) form.reset();
  }
  if (!rows) return <Waiting error={error} />;
  const actions = (a) => a.name === user.name ? <span className="text-muted">you</span>
    : sure?.id === a.id ? (
      <span className="inline-flex items-center gap-2">
        {sure.what === "remove" ? "Remove this account?" : "Replace the password?"}
        <Button danger className="px-3 py-1" onClick={() => run(() => sure.what === "remove" ? send("DELETE", `/api/admin/accounts/${a.id}`) : send("POST", `/api/admin/accounts/${a.id}/password`))}>{sure.what === "remove" ? "Remove" : "Replace"}</Button>
        <Button quiet className="px-3 py-1" onClick={() => setSure(null)}>Cancel</Button>
      </span>
    ) : (
      <span className="inline-flex gap-2">
        <Button quiet className="px-3 py-1" onClick={() => setSure({ id: a.id, what: "password" })}>New password</Button>
        <Button danger className="px-3 py-1" onClick={() => setSure({ id: a.id, what: "remove" })}>Remove</Button>
      </span>
    );
  return (
    <>
      <Title note="Viewers can read the dashboard, options, strategies and reports. Admins can also see the data status and manage accounts.">Accounts</Title>
      <p role="alert" className="mb-4 font-medium text-down empty:hidden">{error?.message}</p>
      {made && <Card className="mb-4" title={`Password for ${made.name}`} note="It is shown only now. Pass it on safely; it can be changed after logging in.">
        <code className="select-all break-all rounded-lg bg-page px-3 py-2 text-lg">{made.password}</code>
      </Card>}
      <div className="grid items-start gap-4 xl:grid-cols-[1fr_20rem]">
        <Card title="Who can log in">
          <Table rows={rows} columns={[["User name", (a) => a.name], ["Role", (a) => a.role, "text"], ["Created", (a) => day(a.created), "text"],
            ["Last login (IST)", (a) => (a.last_login ? moment(a.last_login) : "never"), "text"], ["", actions]]} />
        </Card>
        <Card title="Add an account">
          <form onSubmit={add} className="space-y-4">
            <Field label="User name" name="name" autoComplete="off" autoCapitalize="none" spellCheck="false" required maxLength={40} />
            <Segments label="Role" value={role} onChange={setRole} options={[["viewer", "Viewer"], ["admin", "Admin"]]} />
            <Button type="submit" className="block w-full">Create account</Button>
          </form>
        </Card>
      </div>
    </>
  );
}
