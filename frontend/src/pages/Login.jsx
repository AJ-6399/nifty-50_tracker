import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useSession } from "../session.jsx";
import { Brand } from "../shell.jsx";
import { Button, Command, Field } from "../ui.jsx";

export default function Login() {
  const { logIn, ready, ended } = useSession(), asked = useLocation().state?.from;
  const [error, setError] = useState(null), [busy, setBusy] = useState(false), [visible, setVisible] = useState(false);
  async function submit(e) {
    e.preventDefault();
    const form = new FormData(e.target);
    setBusy(true); setError(null);
    try {
      await logIn(form.get("name"), form.get("password"));  // the page asked for opens by itself
    } catch (problem) { setError(problem.message); setBusy(false); }
  }
  return (
    <div className="on-ink flex min-h-dvh flex-col bg-ink text-ink-text">
      <header className="mx-auto w-full max-w-6xl px-5 py-5"><Brand /></header>
      <main className="mx-auto w-full max-w-md flex-1 px-5 pt-[8vh]">
        <h1 className="wide text-3xl font-bold">Log in</h1>
        <p className="mt-2 text-ink-muted">{ended ? "Your login has ended. Log in again to go on." : asked ? "Log in to open that page." : "The market data and reports are for account holders."}</p>
        <form onSubmit={submit} className="mt-6 space-y-4 rounded-xl border border-line bg-card p-5 text-text sm:p-6">
          {ready === false && <p className="text-sm">There is no account yet. Create the first one on the server: <Command>docker compose run --rm cli account yourname</Command></p>}
          <Field label="User name" name="name" autoComplete="username" autoCapitalize="none" spellCheck="false" autoFocus required maxLength={100} />
          <Field label="Password" name="password" type={visible ? "text" : "password"} autoComplete="current-password" required maxLength={200} />
          <label className="flex w-fit items-center gap-2 text-sm text-muted"><input type="checkbox" checked={visible} onChange={() => setVisible(!visible)} />Show the password</label>
          <p role="alert" className="text-sm font-medium text-down empty:hidden">{error}</p>
          <Button type="submit" disabled={busy} className="w-full py-2.5">{busy ? "Logging in…" : "Log in"}</Button>
        </form>
        <p className="mt-5 text-sm text-ink-muted">No account? The admin of this site can create one for you. <Link to="/" className="text-ink-text underline underline-offset-4">What this site does</Link></p>
      </main>
    </div>
  );
}
