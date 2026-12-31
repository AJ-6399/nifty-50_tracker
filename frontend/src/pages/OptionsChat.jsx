import { useEffect, useRef, useState } from "react";
import { day as dayName, useData } from "../lib.js";

/** A chat about the saved options. The server works out each answer; this only shows it. */
export default function OptionsChat({ day, expiry }) {
  const [open, setOpen] = useState(false), [log, setLog] = useState([]), [text, setText] = useState(""), [busy, setBusy] = useState(false);
  const previous = useRef(null);  // how the last question was read, so that "and for puts?" works
  const end = useRef(null), input = useRef(null), opener = useRef(null);
  const start = useData(open && "/api/options/chat");

  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [log, busy]);
  useEffect(() => { if (open) input.current?.focus(); }, [open]);
  const close = () => { setOpen(false); opener.current?.focus(); };

  async function ask(question) {
    const asked = question.trim();
    if (!asked || busy) return;
    setText("");
    setBusy(true);
    setLog((l) => [...l, { mine: true, text: asked }]);
    let reply;
    try {
      const r = await fetch("/api/options/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: asked, day, expiry: expiry || null, previous: previous.current }) });
      if (!r.ok) throw new Error(r.statusText);
      reply = await r.json();
      previous.current = reply.query ?? previous.current;
    } catch {
      reply = { text: "I couldn't reach the app. Please try again." };
    }
    setLog((l) => [...l, reply]);
    setBusy(false);
    input.current?.focus();
  }

  return (
    <>
      <button ref={opener} aria-expanded={open} onClick={() => (open ? close() : setOpen(true))}
        className={`fixed right-4 bottom-4 z-20 cursor-pointer rounded-full bg-text px-5 py-3 text-sm font-semibold text-page shadow-lg ${open ? "max-sm:hidden" : ""}`}>
        {open ? "Close chat" : "Ask about options"}
      </button>
      {open && (
        <section role="dialog" aria-label="Options assistant" onKeyDown={(e) => e.key === "Escape" && close()}
          className="fixed inset-x-0 bottom-0 z-20 flex h-[85dvh] flex-col rounded-t-xl border border-line bg-card shadow-2xl sm:inset-x-auto sm:right-4 sm:bottom-20 sm:h-[min(40rem,calc(100dvh-7rem))] sm:w-[27rem] sm:rounded-xl">
          <header className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
            <div>
              <h2 className="font-semibold">Options assistant</h2>
              <p className="text-sm text-muted">Asking about {dayName(day)}, {expiry ? `expiry ${dayName(expiry)}` : "nearest expiry"}</p>
            </div>
            <button aria-label="Close chat" onClick={close} className="cursor-pointer rounded px-2 text-xl leading-7 text-muted hover:bg-page">×</button>
          </header>
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4" aria-live="polite">
            <Reply reply={{ text: "Ask me about the saved NIFTY options: Greeks, decay, prices, volume or open interest. Pick a question, or type your own.", menu: start.data?.menu }} ask={ask} busy={busy} />
            {log.map((m, i) => (m.mine
              ? <p key={i} className="ml-auto w-fit max-w-[85%] rounded-lg bg-text px-3 py-2 text-sm text-page [overflow-wrap:anywhere]">{m.text}</p>
              : <Reply key={i} reply={m} ask={ask} busy={busy} />))}
            {busy && <p className="text-sm text-muted">Working it out…</p>}
            <div ref={end} />
          </div>
          <form className="flex gap-2 border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); ask(text); }}>
            <input ref={input} value={text} onChange={(e) => setText(e.target.value)} maxLength={300} aria-label="Your question" placeholder="When was the highest gamma?"
              className="min-w-0 flex-1 rounded border border-line bg-page px-3 py-2 text-base sm:text-sm" />
            <button disabled={busy || !text.trim()} className="cursor-pointer rounded bg-text px-4 text-sm font-semibold text-page disabled:cursor-default disabled:opacity-40">Ask</button>
          </form>
        </section>
      )}
    </>
  );
}

function Reply({ reply: r, ask, busy }) {
  return (
    <div className="space-y-3 rounded-lg bg-page p-3 text-sm">
      {r.about && <p className="text-xs text-muted">{r.about}</p>}
      <p>{r.text}</p>
      {r.table && (
        <div className="max-h-64 overflow-auto rounded border border-line bg-card">
          <table className="w-full text-xs tabular-nums">
            <thead className="sticky top-0 bg-card">
              <tr>{r.table.columns.map((c, i) => <th key={i} className={`px-2 py-1.5 align-bottom font-medium text-muted ${i ? "text-right" : "text-left"}`}>{c}</th>)}</tr>
            </thead>
            <tbody>
              {r.table.rows.map((row, i) => (
                <tr key={i} className="border-t border-line">{row.map((v, j) => <td key={j} className={`whitespace-nowrap px-2 py-1.5 ${j ? "text-right" : "text-left"}`}>{v}</td>)}</tr>))}
            </tbody>
          </table>
        </div>
      )}
      {r.note && <p className="text-xs text-muted">{r.note}</p>}
      {r.menu?.map((group) => (
        <div key={group.title}>
          <h3 className="mb-1.5 text-xs text-muted">{group.title}</h3>
          <div className="flex flex-wrap gap-1.5">
            {group.items.map(([label, question]) => (
              <button key={label} disabled={busy} onClick={() => ask(question)} className="cursor-pointer rounded-full border border-line bg-card px-3 py-1 hover:border-muted disabled:opacity-50">{label}</button>))}
          </div>
        </div>
      ))}
    </div>
  );
}
