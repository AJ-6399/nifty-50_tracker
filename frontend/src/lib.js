import { useEffect, useState, useSyncExternalStore } from "react";

// Reading from the API

const FRESH = 60_000;           // an answer is used again for a minute, so going back to a page is instant
const answers = new Map();      // address -> {data, at}
let onLoggedOut = () => {};
export const whenLoggedOut = (action) => { onLoggedOut = action; };
export const forgetAnswers = () => answers.clear();

/** Sends a request. A failed one throws an error with the server's explanation. */
export async function send(method, url, body, signal) {
  const r = await fetch(url, { method, signal, headers: body && { "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  const answer = await r.json().catch(() => null);
  if (r.ok) return answer;
  if (r.status === 401 && url !== "/api/session") onLoggedOut();  // the login has ended
  const detail = typeof answer?.detail === "string" ? answer.detail : "The server could not do this. Try again in a moment.";
  throw Object.assign(new Error(detail), { status: r.status });
}

export function useData(url) {
  const kept = answers.get(url), fresh = kept && Date.now() - kept.at < FRESH;
  const [state, setState] = useState(fresh ? { url, data: kept.data } : { url: null });
  useEffect(() => {
    if (!url || state.url === url) return;
    if (fresh) return setState({ url, data: kept.data });
    const stop = new AbortController();  // drops a slow answer when the page asks for something else
    send("GET", url, undefined, stop.signal)
      .then((data) => { if (!stop.signal.aborted) { answers.set(url, { data, at: Date.now() }); setState({ url, data }); } })
      .catch((error) => { if (!stop.signal.aborted) setState({ url, error }); });
    return () => stop.abort();
  }, [url]);
  return state.url === url ? state : {};  // never show an old answer for a new question
}

// Showing values

const locale = "en-IN";
export const num = (v, digits = 2) =>
  v == null ? "–" : (+v.toFixed(digits) + 0).toLocaleString(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const pct = (v, digits = 1) => (v == null ? "–" : `${num(v, digits)}%`);
export const signed = (v, digits = 2) => (v == null ? "–" : `${v > 0 ? "+" : ""}${num(v, digits)}`);
export const words = (kind) =>
  kind.replaceAll("_", " ").replace(/\bma\b/, "MA").replace(/^./, (c) => c.toUpperCase());

// The API sends Indian time with its zone, for example 2026-12-29T09:15:00+05:30.
export const clock = (iso) => iso.slice(11, 16);
export const day = (iso) =>
  new Date(`${iso.slice(0, 10)}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
export const shortDay = (iso) => day(iso).slice(0, -5);  // without the year, for the last few days
export const shortMoment = (iso) => `${shortDay(iso)}, ${clock(iso)}`;
export const moment = (iso) => `${day(iso)}, ${clock(iso)}`;

// The chart library shows UTC, so times are moved by 5:30 to read as Indian time.
const INDIA = 5.5 * 3600;
export const chartTime = (when) => (typeof when === "number" ? when : Date.parse(when) / 1000) + INDIA;

// Theme and colours

const root = document.documentElement, watching = new Set();
export function switchTheme() {
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("theme", root.dataset.theme);
  watching.forEach((changed) => changed());
}
export const useDark = () =>
  useSyncExternalStore((changed) => (watching.add(changed), () => watching.delete(changed)), () => root.dataset.theme === "dark");
export const colour = (name) => getComputedStyle(root).getPropertyValue(`--${name}`).trim();
