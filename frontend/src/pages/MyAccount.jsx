import { useState } from "react";
import { send } from "../lib.js";
import { useSession } from "../session.jsx";
import { Button, Card, Field, Title } from "../ui.jsx";

export default function MyAccount() {
  const { user } = useSession(), [answer, setAnswer] = useState(null);
  async function submit(e) {
    e.preventDefault();
    const form = e.target, value = (name) => form.elements[name].value;
    if (value("new") !== value("again")) return setAnswer({ error: "The two new passwords differ." });
    try {
      await send("PUT", "/api/account/password", { current: value("current"), new: value("new") });
      form.reset();
      setAnswer({ done: "Password changed. Your other browsers have been logged out." });
    } catch (problem) { setAnswer({ error: problem.message }); }
  }
  return (
    <>
      <Title note={`You are logged in as ${user.name}, with the role ${user.role}.`}>Your account</Title>
      <Card title="Change your password" className="max-w-md">
        <form onSubmit={submit} className="space-y-4">
          <input type="text" name="username" autoComplete="username" value={user.name} readOnly hidden />
          <Field label="Current password" name="current" type="password" autoComplete="current-password" required maxLength={200} />
          <Field label="New password" note="At least 12 characters." name="new" type="password" autoComplete="new-password" required minLength={12} maxLength={200} />
          <Field label="New password again" name="again" type="password" autoComplete="new-password" required maxLength={200} />
          <p role="status" className={`text-sm font-medium empty:hidden ${answer?.error ? "text-down" : "text-up"}`}>{answer?.error ?? answer?.done}</p>
          <Button type="submit">Change password</Button>
        </form>
      </Card>
    </>
  );
}
