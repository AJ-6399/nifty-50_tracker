"""Run the strategies over the stored candles and measure what happened after each signal.

Three questions are kept apart:
1. Detection:  did the pattern or level event appear?        -> a Signal
2. Validation: did the level hold, did price reach target?   -> judge()
3. Trading:    what would a trade have earned after costs?   -> judge(), "net_percent"
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date, datetime

from sqlalchemy import select

from .config import IST, MarketCalendar
from .db import BacktestRun, BacktestSignal, Candle, Instrument
from .loader import history_start
from .quality import check
from .strategies import STRATEGIES
from .strategies.base import Pattern, Series, Signal, moving_average


class DataNotReady(Exception):
    """The candles have gaps, so results could be wrong."""


# Judging one signal

def judge(s: Series, i: int, direction: int, level: float, rules: dict) -> dict:
    """Follow the price after signal candle i. The entry is the next candle's opening price,
    because the signal is known only when candle i has closed."""
    first, last = i + 1, i + rules["window_bars"]
    if last >= len(s):
        return {"result": "open"}  # the future isn't known yet, so it isn't counted
    entry = s.open[first]
    target = entry * (1 + direction * rules["target_percent"] / 100)
    stop = entry * (1 - direction * rules["stop_percent"] / 100)

    result, ended_by, leave, end = "failed", "time", s.close[last], last
    for x in range(first, last + 1):
        best, worst = (s.high[x], s.low[x]) if direction > 0 else (s.low[x], s.high[x])
        if (worst - stop) * direction <= 0:       # checked first: if one candle hits both, assume the loss
            gapped = (s.open[x] - stop) * direction < 0
            ended_by, leave, end = "stop", s.open[x] if gapped else stop, x  # a gap fills at the worse price
            break
        if (best - target) * direction >= 0:
            result, ended_by, leave, end = "success", "target", target, x
            break

    def move(price: float) -> float:              # percent, positive when it went the expected way
        return (price / entry - 1) * direction * 100

    window = range(first, last + 1)
    highest, lowest = max(s.high[x] for x in window), min(s.low[x] for x in window)
    held = all((s.close[x] - level) * direction > 0 for x in range(first, first + rules["hold_bars"]))
    return {
        "result": result, "ended_by": ended_by, "bars": end - i, "level_held": held, "entry": entry, "exit": leave,
        "move_percent": move(s.close[last]),                                         # at the end of the window
        "best_percent": max(0.0, move(highest if direction > 0 else lowest)),        # maximum favourable excursion
        "worst_percent": min(0.0, move(lowest if direction > 0 else highest)),       # maximum adverse excursion
        "net_percent": move(leave) - rules["cost_percent"],                          # the trade, after costs
    }


def baseline(s: Series, start: int, rules: dict) -> dict[int, float | None]:
    """Success rate of entering after every single candle, up (+1) and down (-1).

    A strategy is only interesting if it beats this, because some targets are reached by chance.
    """
    out = {}
    for direction in (+1, -1):
        results = [judge(s, i, direction, s.close[i], rules)["result"] for i in range(start, len(s))]
        done = [r for r in results if r != "open"]
        out[direction] = 100 * done.count("success") / len(done) if done else None
    return out


# Statistics

def _mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _rate(flags) -> float | None:
    flags = [f for f in flags if f is not None]
    return 100 * sum(flags) / len(flags) if flags else None


def summarise(rows: list[dict], chance: dict[int, float | None]) -> list[dict]:
    """One line for all signals, then one for each kind."""
    groups = defaultdict(list)
    for r in rows:
        groups["all"].append(r)
        groups[r["kind"]].append(r)
    out = []
    for kind, group in sorted(groups.items(), key=lambda g: (g[0] != "all", g[0])):
        done = [r for r in group if r["result"] != "open"]
        won = [r["net_percent"] for r in done if r["net_percent"] > 0]
        lost = [r["net_percent"] for r in done if r["net_percent"] <= 0]
        out.append({
            "kind": kind,
            "signals": len(done),
            "still_open": len(group) - len(done),
            "successful": sum(r["result"] == "success" for r in done),
            "failed": sum(r["result"] == "failed" for r in done),
            "success_rate": _rate(r["result"] == "success" for r in done),
            "chance_rate": _mean(chance[r["direction"]] for r in done),
            "level_held_rate": _rate(r["level_held"] for r in done),
            "average_move": _mean(r["move_percent"] for r in done),
            "average_best": _mean(r["best_percent"] for r in done),
            "average_worst": _mean(r["worst_percent"] for r in done),
            "average_bars": _mean(r["bars"] for r in done),
            "volume_confirmed_rate": _rate(r["volume_confirmed"] for r in done),
            "success_rate_with_volume": _rate(r["result"] == "success" for r in done if r["volume_confirmed"]),
            "success_rate_without_volume": _rate(r["result"] == "success" for r in done if r["volume_confirmed"] is False),
            "average_net": _mean(r["net_percent"] for r in done),
            "average_win": _mean(won),
            "average_loss": _mean(lost),
        })
    return out


def count_patterns(patterns: list[Pattern], rows: list[dict]) -> list[dict]:
    out = []
    for kind in sorted({p.kind for p in patterns}):
        found = [p for p in patterns if p.kind == kind]
        out.append({"kind": kind, "found": len(found),
                    **{status: sum(p.status == status for p in found) for status in ("confirmed", "failed", "open")},
                    "average_bars_to_form": _mean(r["bars_to_form"] for r in rows if r["kind"] == kind)})
    return out


# Loading and running

def load_series(db, conf: dict, common: dict) -> Series:
    def candles(code: str) -> list[Candle]:
        return list(db.scalars(select(Candle).join(Instrument).where(
            Instrument.code == code, Candle.timeframe == "1h").order_by(Candle.ts)))
    price = candles(conf["price_instrument"])
    volume = {c.ts: c.volume for c in candles(conf["volume_instrument"])}  # matched by time
    s = Series(ts=[c.ts for c in price], open=[c.open for c in price], high=[c.high for c in price],
               low=[c.low for c in price], close=[c.close for c in price],
               volume=[volume.get(c.ts) for c in price], params=common)
    s.ma = moving_average(s.close, common["ma_period"], common["ma_type"])
    return s


def previous_day_ranges(db, code: str, cal: MarketCalendar) -> dict[date, tuple[float, float]]:
    """For each trading day, the high and low of the last full trading day before it."""
    out, before = {}, None
    for c in db.scalars(select(Candle).join(Instrument).where(
            Instrument.code == code, Candle.timeframe == "1d").order_by(Candle.ts)):
        day = c.ts.astimezone(IST).date()
        if before:
            out[day] = before
        if cal.session_kind(day) != "short":  # a one-hour Muhurat session has no useful range
            before = (c.high, c.low)
    return out


def evaluate(name: str, s: Series, days: dict, rules: dict, start: int,
             chance: dict[int, float | None]) -> tuple[list[dict], list[dict], list[dict]]:
    """Returns (signals, summary, patterns). `start` skips candles that only warm up the average."""
    signals, patterns = STRATEGIES[name][1](s, rules[name], days)
    rows = []
    for x in sorted((x for x in signals if x.i >= start), key=lambda x: (x.i, x.kind, x.level)):
        ratio = s.volume_ratio(x.i)
        rows.append({
            "i": x.i, "ts": s.ts[x.i], "kind": x.kind, "direction": x.direction, "level": x.level,
            "volume_ratio": ratio,
            "volume_confirmed": None if ratio is None else ratio > rules["common"]["min_volume_ratio"],
            **s.ma_context(x.i), **x.details, **judge(s, x.i, x.direction, x.level, rules["outcome"])})
    found = count_patterns([p for p in patterns if p.formed >= start], rows)
    return rows, summarise(rows, chance), found


def fingerprint(s: Series, days: dict) -> str:
    """Changes if any candle changes, so two results can be compared fairly."""
    data = [[t.isoformat() for t in s.ts], s.open, s.high, s.low, s.close, s.volume,
            [[d.isoformat(), *r] for d, r in days.items()]]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def run(db, conf: dict, rules: dict, cal: MarketCalendar, names: list[str] | None = None,
        now: datetime | None = None, allow_gaps: bool = False) -> list[BacktestRun]:
    now = now or datetime.now(IST)
    gaps = [i for i in check(db, conf, cal, now) if i.is_error]
    if any(i.kind == "no_data" for i in gaps):
        raise DataNotReady("Some candles are missing completely. Run load-history first.")
    if gaps and not allow_gaps:
        raise DataNotReady(f"The candles have {len(gaps)} gaps. Run data-check to see them, "
                           "or add --allow-gaps to run anyway.")
    s = load_series(db, conf, rules["common"])
    days = previous_day_ranges(db, conf["price_instrument"], cal)
    begin = history_start(conf | {"history": conf["history"] | {"warmup_days": 0}}, now)
    start = next((i for i, t in enumerate(s.ts) if t >= begin and s.ma[i] is not None), len(s))
    if start == len(s):
        raise DataNotReady(f"There are too few candles for a {rules['common']['ma_period']}-period average.")
    chance, mark = baseline(s, start, rules["outcome"]), fingerprint(s, days)

    runs = []
    for name in names or [n for n in STRATEGIES if rules[n]["enabled"]]:
        rows, summary, found = evaluate(name, s, days, rules, start, chance)
        record = BacktestRun(strategy=name, period_start=s.day(start), period_end=s.day(len(s) - 1),
                             rules={k: rules[k] for k in ("common", "outcome", name)}, data_hash=mark,
                             gaps=len(gaps), summary=summary, patterns=found)
        db.add(record)
        db.flush()  # gives the run its id
        columns = ("ts", "kind", "direction", "level", "result")
        db.add_all(BacktestSignal(run_id=record.id, number=n, **{k: r[k] for k in columns},
                                  details={k: v for k, v in r.items() if k not in (*columns, "i")})
                   for n, r in enumerate(rows, 1))
        runs.append(record)
    db.commit()
    return runs


def refresh(db, conf: dict, rules: dict, cal: MarketCalendar, now: datetime) -> list[BacktestRun]:
    """Run again only the strategies whose candles or rules have changed since their last run.
    Gaps are allowed here, and the results say how many there were."""
    s = load_series(db, conf, rules["common"])
    mark = fingerprint(s, previous_day_ranges(db, conf["price_instrument"], cal))
    changed = []
    for name in (n for n in STRATEGIES if rules[n]["enabled"]):
        last = db.scalar(select(BacktestRun).where(BacktestRun.strategy == name).order_by(BacktestRun.id.desc()).limit(1))
        if not last or last.data_hash != mark or last.rules != {k: rules[k] for k in ("common", "outcome", name)}:
            changed.append(name)
    return run(db, conf, rules, cal, changed, now, allow_gaps=True) if changed else []
