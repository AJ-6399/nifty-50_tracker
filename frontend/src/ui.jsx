import { words } from "./lib.js";

export function Title({ children, note, side }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="wide text-2xl font-bold sm:text-3xl">{children}</h1>
        {note && <p className="mt-1.5 max-w-3xl text-muted">{note}</p>}
      </div>
      {side}
    </header>
  );
}

/** side: controls that belong to the card, such as a filter */
export function Card({ title, note, side, children, className = "" }) {
  return (
    <section className={`min-w-0 rounded-xl border border-line bg-card p-4 sm:p-5 ${className}`}>
      {(title || side) && <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        {title && <h2 className="text-base font-semibold">{title}</h2>}
        {side}
      </div>}
      {note && <p className="mt-1 max-w-3xl text-sm text-muted">{note}</p>}
      <div className={title || side ? "mt-4" : ""}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, note, tone }) {
  const tones = { up: "text-up", down: "text-down" };
  return (
    <div className="rounded-xl border border-line bg-card p-4 sm:p-5">
      <div className="text-sm text-muted">{label}</div>
      <div className="wide mt-1 text-2xl font-semibold">{value}</div>
      {note && <div className={`mt-1 text-sm ${tones[tone] ?? "text-muted"}`}>{note}</div>}
    </div>
  );
}

/** One choice out of a few, all in view. options: [value, text] */
export function Segments({ label, value, onChange, options }) {
  return (
    <div role="group" aria-label={label} className="inline-flex max-w-full overflow-x-auto rounded-lg bg-page p-0.5 text-sm">
      {options.map(([v, text]) => (
        <button key={v} type="button" aria-pressed={v === value} onClick={() => onChange(v)}
          className={`whitespace-nowrap rounded-md px-3 py-1.5 transition-colors ${v === value ? "bg-card font-semibold text-text shadow-sm ring-1 ring-line" : "text-muted hover:text-text"}`}>{text}</button>
      ))}
    </div>
  );
}

/** Switches one line or layer on and off. */
export function Toggle({ on, onChange, colour, dashed, children }) {
  return (
    <button type="button" aria-pressed={on} onClick={() => onChange(!on)}
      className={`inline-flex items-center gap-2 whitespace-nowrap rounded-full border px-3 py-1 text-sm transition-colors ${on ? "border-muted bg-page text-text" : "border-line text-muted hover:text-text"}`}>
      {colour && <span className="w-4 border-t-2" style={{ borderColor: `var(--${on ? colour : "neutral"})`, borderStyle: dashed ? "dashed" : "solid" }} />}
      {children}
    </button>
  );
}

export function Button({ quiet, danger, className = "", ...rest }) {
  const looks = danger ? "border border-line text-down hover:border-down" : quiet ? "border border-line hover:border-muted" : "bg-gold text-ink hover:brightness-105";
  return <button type="button" className={`rounded-lg px-4 py-2 text-sm font-semibold transition disabled:opacity-60 ${looks} ${className}`} {...rest} />;
}

export function Field({ label, note, ...rest }) {
  return (
    <label className="block text-sm">
      <span className="font-medium">{label}</span>
      <input className="mt-1.5 block w-full rounded-lg border border-line bg-page px-3 py-2.5 text-base text-text" {...rest} />
      {note && <span className="mt-1 block text-muted">{note}</span>}
    </label>
  );
}

const VERDICT = { "above chance": ["▲", "text-up"], "below chance": ["▼", "text-down"] };
export function Verdict({ value }) {
  const [sign, tone] = VERDICT[value] ?? ["", "text-muted"];
  return <span className={`whitespace-nowrap ${tone}`}>{sign} {value}</span>;
}

/** columns: [heading, row => cell, "text" for left-aligned words] */
export function Table({ columns, rows, empty = "None.", strong, onPick, picked, tall }) {
  if (!rows.length) return <p className="text-sm text-muted">{empty}</p>;
  const side = (c, i) => (i === 0 || c[2] === "text" ? "text-left" : "text-right");
  return (
    <div className={`overflow-auto ${tall ? "max-h-[26rem]" : ""}`}>
      <table className="w-full text-sm tabular-nums">
        <thead className="sticky top-0 bg-card">
          <tr>{columns.map((c, i) => <th key={c[0]} className={`border-b border-line px-2 pb-2 pt-1 align-bottom font-medium text-muted ${side(c, i)}`}>{c[0]}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, r) => (
            <tr key={r} className={`border-b border-line last:border-0 ${strong?.(row) ? "font-semibold" : ""} ${picked?.(row) ? "bg-page" : "hover:bg-page/60"}`}>
              {columns.map((c, i) => (
                <td key={c[0]} className={`whitespace-nowrap px-2 py-2 ${side(c, i)}`}>
                  {i === 0 && onPick ? <button className="cursor-pointer text-action underline-offset-2 hover:underline" onClick={() => onPick(row)}>{c[1](row)}</button> : c[1](row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Expects({ direction }) {
  return direction > 0 ? <span className="text-up">▲ rise</span> : <span className="text-down">▼ fall</span>;
}

export function Result({ value }) {
  const look = { success: ["✓", "text-up"], failed: ["✕", "text-down"], confirmed: ["✓", "text-up"] }[value] ?? ["…", "text-muted"];
  return <span className={look[1]}>{look[0]} {value}</span>;
}

export function Choice({ label, value, onChange, options }) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-muted">{label}</span>
      <select className="rounded-lg border border-line bg-card px-2.5 py-1.5" value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
      </select>
    </label>
  );
}

export function Legend({ items }) {
  return (
    <ul className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
      {items.map(([name, colour]) => <li key={name} className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: `var(--${colour})` }} />{name}</li>)}
    </ul>
  );
}

/** Horizontal bars. Each row has parts drawn end to end, and may have a mark such as the chance rate. */
export function Bars({ rows, parts, max, mark, value }) {
  const top = max ?? Math.max(1, ...rows.map((r) => parts.reduce((sum, p) => sum + p.of(r), 0)));
  return (
    <div className="grid grid-cols-[minmax(7rem,auto)_1fr_auto] items-center gap-x-3 gap-y-2 text-sm">
      {rows.map((r) => (
        <div key={r.kind ?? r.name} className="contents">
          <span>{r.name ?? words(r.kind)}</span>
          <div className="relative flex h-4 gap-0.5" title={parts.map((p) => `${p.name}: ${p.show ? p.show(r) : p.of(r)}`).concat(mark ? [`${mark.name}: ${mark.show(r)}`] : []).join("\n")}>
            {parts.map((p) => p.of(r) > 0 && <div key={p.name} className="last:rounded-r" style={{ width: `${(100 * p.of(r)) / top}%`, background: `var(--${p.colour})` }} />)}
            {mark && mark.of(r) != null && <div className="absolute -inset-y-1 w-0.5 bg-text" style={{ left: `${(100 * mark.of(r)) / top}%` }} />}
          </div>
          <span className="text-right tabular-nums text-muted">{value(r)}</span>
        </div>
      ))}
    </div>
  );
}

/** Shows what is happening while data loads or when it can't be read. */
export function Waiting({ error }) {
  if (!error) return <div role="status" className="h-24 animate-pulse rounded-xl bg-line/60"><span className="sr-only">Loading</span></div>;
  if (error.status === 403) return <p>Only an admin can open this.</p>;
  return <p>The data could not be read. An admin can see what is wrong with: <Command>docker compose ps</Command></p>;
}

export function Command({ children }) {
  return <code className="rounded bg-page px-1.5 py-0.5 text-sm">{children}</code>;
}
