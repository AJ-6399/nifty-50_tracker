import { useState } from "react";
import { Link } from "react-router-dom";
import { num } from "../lib.js";
import { useSession } from "../session.jsx";
import { Brand } from "../shell.jsx";

// An example option, priced with the Black-Scholes formula in the browser. No market data is used here.

const SPOT = 25000, IV = 0.13, RATE = 0.06, DAYS = 7;
const bell = (x) => Math.exp((-x * x) / 2) / Math.sqrt(2 * Math.PI);
function below(x) {  // the share of a normal distribution below x (Abramowitz and Stegun 26.2.17)
  const t = 1 / (1 + 0.2316419 * Math.abs(x));
  const tail = bell(x) * t * (0.31938153 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
  return x > 0 ? 1 - tail : tail;
}
function call(strike, days) {
  if (days <= 0) return { premium: Math.max(0, SPOT - strike), theta: 0 };
  const years = days / 365, wide = IV * Math.sqrt(years), kept = strike * Math.exp(-RATE * years);
  const a = (Math.log(SPOT / strike) + RATE * years) / wide + wide / 2, b = a - wide;
  return { premium: SPOT * below(a) - kept * below(b), theta: -(SPOT * bell(a) * IV / (2 * Math.sqrt(years)) + RATE * kept * below(b)) / 365 };
}

const W = 520, H = 250, LEFT = 40, BASE = 215, TOP = 20;
const STRIKES = [[25000, "25,000, at the money"], [25100, "25,100"], [25200, "25,200"]];
const MOST = 200, x = (days) => LEFT + ((DAYS - days) / DAYS) * (W - LEFT - 12), y = (rupees) => BASE - (rupees / MOST) * (BASE - TOP);

function Decay() {
  const [strike, setStrike] = useState(25000), [days, setDays] = useState(3);
  const now = call(strike, days), start = call(strike, DAYS).premium, steps = Array.from({ length: 141 }, (_, i) => DAYS * (1 - i / 140) ** 2);
  const path = (from) => [from, ...steps.filter((d) => d < from)].map((d, i) => `${i ? "L" : "M"}${x(d).toFixed(1)},${y(call(strike, d).premium).toFixed(1)}`).join("");
  return (
    <figure className="rounded-2xl border border-ink-line bg-ink-2 p-5 sm:p-6">
      <figcaption className="font-semibold">Watch a week of time decay</figcaption>
      <div role="group" aria-label="Strike" className="mt-3 flex flex-wrap gap-2 text-sm">
        {STRIKES.map(([k, name]) => <button key={k} aria-pressed={k === strike} onClick={() => setStrike(k)}
          className={`rounded-full border px-3 py-1 ${k === strike ? "border-gold text-gold" : "border-ink-line text-ink-muted hover:text-ink-text"}`}>{name}</button>)}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="mt-3 w-full" role="img" aria-label={`The premium of a ${num(strike, 0)} call falls from ${num(start, 0)} rupees to zero in the seven days before expiry.`}>
        {[0, 50, 100, 150, 200].map((v) => <g key={v}><line x1={LEFT} x2={W - 12} y1={y(v)} y2={y(v)} stroke="var(--ink-line)" /><text x={LEFT - 8} y={y(v) + 4} textAnchor="end" fontSize="12" fill="var(--ink-muted)">{v}</text></g>)}
        {[7, 5, 3, 1].map((d) => <text key={d} x={x(d)} y={H - 14} textAnchor={d === 7 ? "start" : "middle"} fontSize="12" fill="var(--ink-muted)">{d} {d === 1 ? "day" : "days"}</text>)}
        <path d={path(DAYS)} fill="none" stroke="var(--ink-muted)" strokeWidth="2" strokeOpacity=".6" />
        <path d={`${path(DAYS)}L${W - 12},${BASE}L${LEFT},${BASE}Z`} fill="var(--gold)" fillOpacity=".12" clipPath="url(#left)" />
        <clipPath id="left"><rect x={x(days)} y="0" width={W} height={H} /></clipPath>
        <path d={path(days)} fill="none" stroke="var(--gold)" strokeWidth="2.5" />
        <line x1={x(days)} x2={x(days)} y1={TOP} y2={BASE} stroke="var(--gold)" strokeOpacity=".5" />
        <circle cx={x(days)} cy={y(now.premium)} r="6" fill="var(--gold)" stroke="var(--ink-2)" strokeWidth="2" />
      </svg>
      <div style={{ paddingLeft: `${(100 * LEFT) / W - 2}%` }}>
        <input type="range" className="days" min="0" max={DAYS} step="0.25" value={DAYS - days} onChange={(e) => setDays(DAYS - e.target.value)} aria-label="Move towards expiry" aria-valuetext={`${days} days left`} />
      </div>
      <dl className="mt-2 grid grid-cols-3 gap-3">
        {[["Days left", num(days, 2)], ["Premium", `₹${num(now.premium, 1)}`], ["Loses per day", days ? `₹${num(-now.theta, 1)}` : "–"]].map(([name, value]) => (
          <div key={name}><dt className="text-sm text-ink-muted">{name}</dt><dd className="wide text-xl font-semibold tabular-nums sm:text-2xl">{value}</dd></div>))}
      </dl>
      <p className="mt-3 text-sm text-ink-muted">A made-up example: NIFTY stays at 25,000 and volatility at 13%. It isn't market data.</p>
    </figure>
  );
}

const PARTS = [
  ["Options and their Greeks", "Premium, theta, gamma, vega, implied volatility and open interest for the at-the-money strike and three strikes on each side, every 15 minutes. See which contract decayed most, and whether time, volatility or NIFTY itself moved the premium."],
  ["Three strategies, tested on three years", "Round numbers with the 100-hour average, head and shoulders and flags, and the previous day's high and low. Every signal is drawn on the hourly chart with its result."],
  ["A comparison with chance", "Each success rate stands beside the rate of simply entering at every hour. A strategy is called better only when luck can't easily explain the difference."],
  ["Excel reports", "One workbook for NIFTY and one for its options, for each trading day and each expiry week, with their charts."],
  ["Questions about options", "Ask when gamma was highest or which option decayed most, and get the answer from the saved prices."],
];
const DAY = [["15:15", "The day is fetched", "One download brings the whole day's prices."], ["15:31", "The reports are finished", "After the close, the last candle is added and the final Excel files are written."], ["Evening", "You look at it", "Log in from a phone or computer and go through the day."]];

export default function Home() {
  const { user } = useSession();
  const enter = <Link to={user ? "/" : "/login"} className="inline-block rounded-lg bg-gold px-5 py-2.5 font-semibold text-ink transition hover:brightness-105">{user ? "Open the dashboard" : "Log in"}</Link>;
  return (
    <>
      <div className="on-ink bg-ink text-ink-text">
        <header className="mx-auto flex max-w-6xl items-center justify-between px-5 py-5"><Brand />{enter}</header>
        <section className="mx-auto grid max-w-6xl items-center gap-10 px-5 pb-16 pt-8 lg:grid-cols-[1fr_1.05fr] lg:gap-14 lg:pb-24 lg:pt-14">
          <div>
            <h1 className="wide text-balance text-4xl font-bold leading-[1.08] sm:text-5xl">NIFTY 50, measured after every close.</h1>
            <p className="mt-5 max-w-lg text-lg text-ink-muted">This site records how NIFTY and its options moved through the day, tests three trading strategies on three years of prices, and puts the results in charts and Excel reports.</p>
            <p className="mt-4 max-w-lg text-ink-muted">The data is private, so you need an account to see it.</p>
          </div>
          <Decay />
        </section>
      </div>
      <main className="mx-auto max-w-6xl px-5 py-16">
        <section>
          <h2 className="wide text-2xl font-bold sm:text-3xl">What you can look at</h2>
          <dl className="mt-8 grid gap-x-14 gap-y-9 md:grid-cols-2 lg:grid-cols-6 [&>*]:lg:col-span-2 [&>:nth-child(-n+2)]:lg:col-span-3">
            {PARTS.map(([name, text]) => <div key={name}><dt className="text-lg font-semibold">{name}</dt><dd className="mt-2 max-w-prose text-muted">{text}</dd></div>)}
          </dl>
        </section>
        <section className="mt-16 rounded-2xl border border-line bg-card p-6 sm:p-8">
          <h2 className="wide text-2xl font-bold sm:text-3xl">A trading day here</h2>
          <ol className="mt-7 grid gap-8 md:grid-cols-3">
            {DAY.map(([time, name, text]) => <li key={time}><div className="wide text-xl font-semibold text-action">{time}</div><h3 className="mt-1 font-semibold">{name}</h3><p className="mt-1 text-muted">{text}</p></li>)}
          </ol>
          <p className="mt-6 text-sm text-muted">Times are Indian Standard Time.</p>
        </section>
      </main>
      <footer className="border-t border-line"><p className="mx-auto max-w-6xl px-5 py-8 text-sm text-muted">This site only studies market data. It places no orders and gives no investment advice.</p></footer>
    </>
  );
}
