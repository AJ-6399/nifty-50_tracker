import { words } from "./lib.js";

export function Title({ children, note }) {
  return (
    <header className="mb-6">
      <h1 className="text-2xl font-semibold">{children}</h1>
      {note && <p className="mt-1 max-w-3xl text-muted">{note}</p>}
    </header>
  );
}

export function Card({ title, note, children, className = "" }) {
  return (
    <section className={`min-w-0 rounded-lg border border-line bg-card p-4 ${className}`}>
      {title && <h2 className="font-semibold">{title}</h2>}
      {note && <p className="mt-1 max-w-3xl text-sm text-muted">{note}</p>}
      <div className={title ? "mt-3" : ""}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, note, tone }) {
  const tones = { up: "text-up", down: "text-down" };
  return (
    <div className="rounded-lg border border-line bg-card p-4">
      <div className="text-sm text-muted">{label}</div>
      <div className="mt-1 text-xl font-semibold">{value}</div>
      {note && <div className={`mt-1 text-sm ${tones[tone] ?? "text-muted"}`}>{note}</div>}
    </div>
  );
}

/** columns: [heading, row => cell, "text" for left-aligned words] */
export function Table({ columns, rows, empty = "None.", strong, onPick, picked, tall }) {
  if (!rows.length) return <p className="text-sm text-muted">{empty}</p>;
  const side = (c, i) => (i === 0 || c[2] === "text" ? "text-left" : "text-right");
  return (
    <div className={`overflow-auto ${tall ? "max-h-[30rem]" : ""}`}>
      <table className="w-full text-sm tabular-nums">
        <thead className="sticky top-0 bg-card">
          <tr>{columns.map((c, i) => <th key={c[0]} className={`border-b border-line px-2 py-2 align-bottom font-medium text-muted ${side(c, i)}`}>{c[0]}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, r) => (
            <tr key={r} className={`border-b border-line last:border-0 ${strong?.(row) ? "font-semibold" : ""} ${picked?.(row) ? "bg-page" : ""}`}>
              {columns.map((c, i) => (
                <td key={c[0]} className={`whitespace-nowrap px-2 py-1.5 ${side(c, i)}`}>
                  {i === 0 && onPick ? <button className="cursor-pointer text-c1 underline-offset-2 hover:underline" onClick={() => onPick(row)}>{c[1](row)}</button> : c[1](row)}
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
      <select className="rounded border border-line bg-card px-2 py-1" value={value} onChange={(e) => onChange(e.target.value)}>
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
  if (!error) return <p className="text-muted">Loading…</p>;
  return <p>Could not read the data. See what is wrong with: <code>docker compose ps</code></p>;
}

export function Command({ children }) {
  return <code className="rounded bg-page px-1.5 py-0.5 text-sm">{children}</code>;
}
