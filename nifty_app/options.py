"""Analyse the recorded options: selection, movement through the day, and the expiry week."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select

from .config import IST, MarketCalendar
from .db import OptionContract, OptionSnapshot
from .expiry import expiry_moment, scheduled_expiry, years_left
from .pricing import greeks, implied_forward
from .recorder import slots

GREEKS = ("iv", "delta", "gamma", "theta", "vega")


# Reading

def recorded_days(db) -> list[date]:
    day = func.date(func.timezone("Asia/Kolkata", OptionSnapshot.slot))
    return list(db.scalars(select(day).distinct().order_by(day.desc())))


def recorded_expiries(db) -> list[date]:
    return list(db.scalars(select(OptionContract.expiry).join(OptionSnapshot).distinct()
                           .order_by(OptionContract.expiry.desc())))


def nearest_expiries(db) -> dict[date, date]:
    """The nearest expiry that was recorded on each day."""
    day = func.date(func.timezone("Asia/Kolkata", OptionSnapshot.slot))
    return dict(db.execute(select(day, func.min(OptionContract.expiry)).join(OptionContract).group_by(day)).all())


def load_chain(db, day: date, expiry: date | None = None) -> tuple[date, dict[datetime, list[dict]]] | None:
    """Everything saved on one day for one expiry (the nearest by default), grouped by time."""
    begin = datetime.combine(day, time(0), IST)
    query = (select(OptionSnapshot, OptionContract).join(OptionContract)
             .where(OptionSnapshot.slot >= begin, OptionSnapshot.slot < begin + timedelta(days=1)))
    rows = [r for r in db.execute(query) if expiry in (None, r.OptionContract.expiry)]
    if not rows:
        return None
    expiry = expiry or min(r.OptionContract.expiry for r in rows)
    chain = defaultdict(list)
    for snap, contract in rows:
        if contract.expiry == expiry:
            chain[snap.slot.astimezone(IST)].append({
                "strike": float(contract.strike), "right": contract.right, "time": snap.captured_at,
                "spot": snap.spot, "premium": snap.ltp, "bid": snap.bid, "ask": snap.ask,
                "volume": snap.volume, "oi": snap.oi,
                "provider": {g: getattr(snap, g) for g in GREEKS} if snap.greeks_source else None})
    return expiry, dict(sorted(chain.items()))


# Choosing contracts

def pick(strikes: list[float], spot: float, each_side: int) -> dict[tuple[float, str], str]:
    """The at-the-money strike and the nearest out-of-the-money calls and puts, with a label for each."""
    atm = min(strikes, key=lambda k: abs(k - spot))
    calls = [k for k in sorted(strikes) if k > max(atm, spot)][:each_side]                # calls: above the price
    puts = [k for k in sorted(strikes, reverse=True) if k < min(atm, spot)][:each_side]   # puts: below the price
    return {(atm, "CE"): "ATM CE", (atm, "PE"): "ATM PE",
            **{(k, "CE"): f"OTM{n} CE" for n, k in enumerate(calls, 1)},
            **{(k, "PE"): f"OTM{n} PE" for n, k in enumerate(puts, 1)}}


# Greeks

def fair_price(row: dict) -> float:
    """Halfway between bid and ask, because the last trade may be old."""
    return (row["bid"] + row["ask"]) / 2 if row["bid"] and row["ask"] else row["premium"]


def add_greeks(rows: list[dict], wanted: set[tuple[float, str]], expiry: date, rate: float,
               cal: MarketCalendar) -> list[dict]:
    """Add model estimates to the wanted contracts of one moment."""
    prices = {(r["strike"], r["right"]): fair_price(r) for r in rows}
    pairs = {k: (prices[k, "CE"], prices[k, "PE"]) for k, side in prices if side == "CE" and (k, "PE") in prices}
    out = []
    for r in rows:
        if (r["strike"], r["right"]) not in wanted:
            continue
        years = years_left(r["time"], expiry, cal)
        model = None
        if years > 0:
            forward = implied_forward(r["spot"], years, rate, pairs)
            model = greeks(prices[r["strike"], r["right"]], r["spot"], forward, r["strike"], years, rate, r["right"])
        out.append(r | {"days_left": years * 365, "model": asdict(model) if model else None})
    return out


def use_one_source(points: list[dict]) -> list[dict]:
    """Fill the Greeks from one source for the whole day, so that a change of source can't look like
    a change in the market. The provider's are used only when it sent them for every time."""
    source = "provider" if all(p["provider"] for p in points) else "model"
    return [p | (p[source] or dict.fromkeys(GREEKS)) | {"greeks_source": source if p[source] else None} for p in points]


# One day

def day_report(db, day: date, conf: dict, cal: MarketCalendar, expiry: date | None = None) -> dict | None:
    """How the selected options moved through one session."""
    loaded = load_chain(db, day, expiry)
    if not loaded:
        return None
    expiry, chain = loaded
    opt, times = conf["options"], list(chain)
    opening = chain[times[0]]
    # Chosen once, from the first prices of the day, so that the same contracts are followed all day.
    labels = pick(sorted({r["strike"] for r in opening}), opening[0]["spot"], opt["compare_strikes"])
    contracts = {key: [] for key in labels}
    for slot, rows in chain.items():
        for r in add_greeks(rows, set(labels), expiry, opt["risk_free_percent"] / 100, cal):
            contracts[r["strike"], r["right"]].append({"slot": slot, **r})
    contracts = {key: use_one_source(points) for key, points in contracts.items()}
    spots = [rows[0]["spot"] for rows in chain.values()]
    planned = slots(day, cal, opt["interval_minutes"]) if cal.session_kind(day) == "full" else times
    expected = scheduled_expiry(day, opt["expiry_weekday"], cal)
    return {
        "day": day, "expiry": expiry, "expected_expiry": expected,
        "days_to_expiry": (expiry - day).days,
        "spot_first": spots[0], "spot_last": spots[-1], "spot_low": min(spots), "spot_high": max(spots),
        "sideways": is_sideways(spots, opt["sideways"]),
        "times": times, "missing_times": [t for t in planned if t not in chain and t <= datetime.now(IST)],
        "contracts": [{"label": labels[key], "strike": key[0], "right": key[1],
                       "change": session_change(points), "points": points}
                      for key, points in contracts.items() if points],
        "model_check": model_check(p for points in contracts.values() for p in points),
    }


def is_sideways(spots: list[float], limits: dict) -> bool:
    change = abs(spots[-1] / spots[0] - 1) * 100
    spread = (max(spots) / min(spots) - 1) * 100
    return len(spots) > 1 and change <= limits["change_percent"] and spread <= limits["range_percent"]


def session_change(points: list[dict]) -> dict:
    """First and last values, and what moved the premium in between.

    Each 15-minute step is split with the Greeks at its start: index move (delta and gamma),
    passing time (theta) and volatility (vega). "other" is what the Greeks don't explain.
    """
    first, last = points[0], points[-1]
    out = {"premium_first": first["premium"], "premium_last": last["premium"],
           "premium_percent": (last["premium"] / first["premium"] - 1) * 100 if first["premium"] else None}
    known = [p for p in points if p["greeks_source"]] or [first]  # at expiry the last moment has none
    for g in GREEKS:
        out[f"{g}_first"], out[f"{g}_last"] = known[0][g], known[-1][g]
    parts = dict.fromkeys(("index", "time", "volatility", "other"), 0.0)
    for a, b in zip(points, points[1:]):
        if not (a["greeks_source"] and b["greeks_source"]):
            parts["other"] += b["premium"] - a["premium"]  # without Greeks a step can't be split
            continue
        move, days = b["spot"] - a["spot"], (b["time"] - a["time"]).total_seconds() / 86400
        steps = {"index": a["delta"] * move + a["gamma"] * move ** 2 / 2,
                 "time": a["theta"] * days, "volatility": a["vega"] * (b["iv"] - a["iv"])}
        steps["other"] = b["premium"] - a["premium"] - sum(steps.values())
        for name, value in steps.items():
            parts[name] += value
    return out | {"moved_by": parts if len(known) > 1 else None}


def model_check(points) -> dict | None:
    """How far the model is from the provider, where both exist. Large gaps mean one needs a closer look."""
    both = [(p["model"], p["provider"]) for p in points if p["model"] and p["provider"]]
    if not both:
        return None
    return {"compared": len(both), **{g: sum(abs(m[g] - q[g]) for m, q in both) / len(both) for g in GREEKS}}


# The week up to expiry

def week_of(day: date, nearest: dict[date, date], conf: dict, cal: MarketCalendar) -> date:
    """The expiry that ends the week of `day`: the nearest one recorded, or else the one the weekday rule expects."""
    recorded = nearest.get(day)
    if recorded and (recorded - day).days < 7:
        return recorded
    return scheduled_expiry(day, conf["options"]["expiry_weekday"], cal)


def week_days(expiry: date, nearest: dict[date, date], conf: dict, cal: MarketCalendar) -> list[date]:
    """The trading days of the week that ends at `expiry`. An expiry that a holiday moved can make a week shorter or longer."""
    days = (expiry - timedelta(days=n) for n in range(9, -1, -1))
    return [d for d in days if (cal.session_kind(d) or d in nearest) and week_of(d, nearest, conf, cal) == expiry]


def week_reports(db, expiry: date, conf: dict, cal: MarketCalendar, last: date | None = None) -> list[dict]:
    """The report of each recorded day of the week up to `last`, following the options of that expiry only."""
    nearest = nearest_expiries(db)
    days = [d for d in week_days(expiry, nearest, conf, cal) if d in nearest and (last is None or d <= last)]
    return [r for d in days if (r := day_report(db, d, conf, cal, expiry))]


def day_summary(report: dict) -> dict:
    """One line for the comparison of days: averages at the money and out of the money."""
    return {k: report[k] for k in ("day", "days_to_expiry", "sideways", "spot_first", "spot_last")} | {
        name: day_average([c for c in report["contracts"] if c["label"].startswith(name.upper())]) for name in ("atm", "otm")}


def expiry_week(db, expiry: date, conf: dict, cal: MarketCalendar) -> list[dict]:
    """One line for each recorded day of the week that ends at `expiry`."""
    return [day_summary(r) for r in week_reports(db, expiry, conf, cal)]


def day_average(contracts: list[dict]) -> dict:
    """Averages over the day. Theta is also given as a share of the premium, so that
    cheap and expensive options can be compared. On the last day only the hours left count."""
    points = [p for c in contracts for p in c["points"]]

    def mean(values):
        values = [v for v in values if v is not None]
        return sum(values) / len(values) if values else None

    first = sum(c["change"]["premium_first"] for c in contracts)
    last = sum(c["change"]["premium_last"] for c in contracts)
    return {
        **{g: mean(p[g] for p in points) for g in ("iv", "gamma", "theta", "vega")},
        "premium": mean(p["premium"] for p in points),
        "theta_percent": mean(100 * p["theta"] * min(1, p["days_left"]) / p["premium"] for p in points
                              if p["theta"] is not None and p["premium"]),
        "premium_change_percent": (last / first - 1) * 100 if first else None,  # calls and puts together
        "sources": sorted({p["greeks_source"] for p in points if p["greeks_source"]}),
    }


def countdown(expiry: date, cal: MarketCalendar, now: datetime | None = None) -> float:
    """Hours until the contracts expire."""
    left = expiry_moment(expiry, cal) - (now or datetime.now(IST))
    return max(0.0, left.total_seconds() / 3600)
