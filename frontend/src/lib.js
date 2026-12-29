import { useEffect, useState, useSyncExternalStore } from "react";

// Reading from the API

export function useData(url) {
  const [state, setState] = useState({ url: null });
  useEffect(() => {
    if (!url) return;
    const stop = new AbortController();  // drops a slow answer when the page asks for something else
    fetch(url, { signal: stop.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject(Object.assign(new Error(r.statusText), { status: r.status }))))
      .then((data) => setState({ url, data }))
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
export const moment = (iso) => `${day(iso)}, ${clock(iso)}`;

// The chart library shows UTC, so times are moved by 5:30 to read as Indian time.
const INDIA = 5.5 * 3600;
export const chartTime = (when) => (typeof when === "number" ? when : Date.parse(when) / 1000) + INDIA;

// Colours

const dark = window.matchMedia("(prefers-color-scheme: dark)");
export const useDark = () =>
  useSyncExternalStore((changed) => (dark.addEventListener("change", changed), () => dark.removeEventListener("change", changed)), () => dark.matches);
export const colour = (name) => getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
