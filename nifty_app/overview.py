"""What the market looks like now: price, trend, key levels, recent signals and the options market."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import func, select

from .backtest import evaluate, load_series, previous_day_ranges
from .config import IST, MarketCalendar
from .db import BacktestRun, Candle, Instrument, OptionSnapshot
from .options import countdown, day_report, recorded_days
from .strategies import STRATEGIES
from .strategies.base import Series

FEW_SIGNALS = 30       # with fewer, a success rate says little
CLEAR_DIFFERENCE = 3   # standard errors; strict, because many kinds of signal are compared at once


def verdict(row: dict) -> str:
    """Is a success rate better than chance, or could luck explain the difference?"""
    n, rate, chance = row["signals"], row["success_rate"], row["chance_rate"]
    if n < FEW_SIGNALS or rate is None or chance is None:
        return "too few signals"
    error = (chance * (100 - chance) / n) ** 0.5  # how far luck alone usually moves the rate
    if not error or abs(rate - chance) < CLEAR_DIFFERENCE * error:
        return "could be luck"
    return "above chance" if rate > chance else "below chance"


def latest_runs(db) -> list[BacktestRun]:
    """The newest backtest of each strategy, in the usual order."""
    newest = db.scalars(select(BacktestRun).where(BacktestRun.id.in_(
        select(func.max(BacktestRun.id)).group_by(BacktestRun.strategy)))).all()
    order = list(STRATEGIES)
    return sorted((r for r in newest if r.strategy in order), key=lambda r: order.index(r.strategy))


def until(s: Series, day: date) -> Series:
    """The candles up to the end of `day`, so a report on an older day can't see what came later."""
    n = sum(s.day(i) <= day for i in range(len(s)))
    return Series(s.ts[:n], s.open[:n], s.high[:n], s.low[:n], s.close[:n], s.volume[:n], s.ma[:n], s.params)


def signals_since(s: Series, days: dict, rules: dict, first: int) -> list[dict]:
    """Signals of all enabled strategies from candle `first` on, newest first."""
    out = []
    for name in (n for n in STRATEGIES if rules[n]["enabled"]):
        rows, _, _ = evaluate(name, s, days, rules, first, {+1: None, -1: None})
        out += [r | {"strategy": name} for r in rows]
    return sorted(out, key=lambda r: r["i"], reverse=True)


def patterns_since(s: Series, rules: dict, first: int) -> list[dict]:
    """Chart patterns that are still forming, or that finished recently, newest first."""
    if not rules["chart_patterns"]["enabled"]:
        return []
    _, found = STRATEGIES["chart_patterns"][1](s, rules["chart_patterns"], {})
    recent = [p for p in found if p.status == "open" or p.resolved >= first]
    return [{"kind": p.kind, "status": p.status, "started": s.ts[p.start], "recognised": s.ts[p.formed],
             "finished": None if p.resolved is None else s.ts[p.resolved]}
            for p in sorted(recent, key=lambda p: p.formed, reverse=True)]


def market(db, s: Series, conf: dict, rules: dict, day: date | None = None) -> dict:
    """Price, change, trend and levels on the last day of `s`."""
    last = len(s) - 1
    day = day or s.day(last)
    price, at = s.close[last], s.ts[last] + timedelta(hours=1)
    at = min(at, datetime.combine(s.day(last), datetime.min.time(), IST) + timedelta(hours=15, minutes=30))
    end_of_day = datetime.combine(day, datetime.min.time(), IST) + timedelta(days=1)
    newer = db.execute(select(OptionSnapshot.captured_at, OptionSnapshot.spot)  # may be newer than the last full hour
                       .where(OptionSnapshot.captured_at > at, OptionSnapshot.captured_at < end_of_day)
                       .order_by(OptionSnapshot.captured_at.desc()).limit(1)).first()
    if newer:
        at, price = newer
    today = at.astimezone(IST).date()
    before = db.scalar(select(Candle).join(Instrument).where(
        Instrument.code == conf["price_instrument"], Candle.timeframe == "1d",
        Candle.ts < datetime.combine(today, datetime.min.time(), IST)).order_by(Candle.ts.desc()).limit(1))
    context, levels = s.ma_context(last), sorted(rules["round_levels"]["levels"])
    above = price > context["ma"] if context else None
    rising = {"rising": True, "falling": False}.get(context.get("ma_trend"))
    trend = "up" if above and rising else "down" if above is False and rising is False else "mixed"
    return {
        "price": price, "time": at.astimezone(IST), "day": today,
        "change": None if before is None else price - before.close,
        "change_percent": None if before is None else (price / before.close - 1) * 100,
        "previous_day": None if before is None else {"day": before.ts.astimezone(IST).date(), "high": before.high,
                                                     "low": before.low, "close": before.close},
        "ma": context.get("ma"), "ma_trend": context.get("ma_trend"), "trend": trend if context else None,
        "levels_above": [k for k in levels if k > price][:2], "levels_below": [k for k in levels if k <= price][-2:],
    }


def options_summary(db, conf: dict, cal: MarketCalendar) -> dict | None:
    """The nearest expiry at the last recorded moment."""
    days = recorded_days(db)
    report = day_report(db, days[0], conf, cal) if days else None
    if not report:
        return None
    contracts = []
    for c in report["contracts"]:
        p = c["points"][-1]
        contracts.append({"label": c["label"], "strike": c["strike"], "right": c["right"], "time": p["slot"],
                          "change_percent": c["change"]["premium_percent"], **{k: p[k] for k in (
                              "premium", "iv", "theta", "vega", "gamma", "oi", "volume", "greeks_source")}})
    return {"day": report["day"], "expiry": report["expiry"], "hours_to_expiry": countdown(report["expiry"], cal),
            "sideways": report["sideways"], "contracts": contracts}


def overview(db, conf: dict, rules: dict, cal: MarketCalendar) -> dict:
    """Everything on the main dashboard."""
    s = load_series(db, conf, rules["common"])
    out = {"market": None, "signals": [], "patterns": [], "options": options_summary(db, conf, cal), "strategies": [
        {"strategy": r.strategy, "title": STRATEGIES[r.strategy][0], "start": r.period_start, "end": r.period_end,
         "all": (r.summary[0] | {"verdict": verdict(r.summary[0])}) if r.summary else None} for r in latest_runs(db)]}
    if len(s):
        week_ago = max(0, len(s) - 35)  # five days of seven hourly candles
        days = previous_day_ranges(db, conf["price_instrument"], cal)
        out["market"] = market(db, s, conf, rules)
        out["signals"] = [{k: r.get(k) for k in ("ts", "strategy", "kind", "direction", "level", "volume_ratio", "result")}
                          for r in signals_since(s, days, rules, week_ago)]
        out["patterns"] = patterns_since(s, rules, week_ago)
        for row in (*out["signals"], *out["patterns"]):
            row |= {k: v.astimezone(IST) for k, v in row.items() if isinstance(v, datetime)}
    return out
