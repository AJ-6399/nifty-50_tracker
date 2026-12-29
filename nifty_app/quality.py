"""Compare the stored candles with the days and hours that the market was open."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select

from .config import IST, MarketCalendar
from .db import Candle, Instrument
from .loader import history_start

ERRORS = {"no_data", "missing_day", "missing_hours"}  # these fail the check; the other kinds are notes
MEANING = {
    "no_data": "nothing stored",
    "missing_day": "market was open but there is no candle",
    "missing_hours": "some hourly candles are missing",
    "unexpected_day": "candles on a day the calendar calls closed",
    "calendar_missing_year": "no holiday list for this year in market_calendar.yaml",
    "daily_hourly_differ": "daily high/low is more than 0.2% away from the hourly candles",
    "zero_volume": "a traded instrument shows no volume all day",
}


@dataclass(frozen=True)  # a small record type without boilerplate
class Issue:
    instrument: str
    timeframe: str
    day: date | None
    kind: str
    detail: str = ""

    @property
    def is_error(self) -> bool:  # a property reads like a value: issue.is_error
        return self.kind in ERRORS


def expected_hours(cal: MarketCalendar) -> list[str]:
    t, close = (datetime.combine(date.min, x) for x in (cal.open, cal.close))
    out = []
    while t < close:  # 09:15, 10:15 and so on, seven in a normal day
        out.append(t.strftime("%H:%M"))
        t += timedelta(hours=1)
    return out


def last_finished_day(now: datetime, cal: MarketCalendar) -> date:
    now = now.astimezone(IST)
    return now.date() if now.time() >= cal.close else now.date() - timedelta(days=1)  # before the close, yesterday is the last complete day


def check(db, conf: dict, cal: MarketCalendar, now: datetime | None = None) -> list[Issue]:
    now = now or datetime.now(IST)
    first, last = history_start(conf, now).date(), last_finished_day(now, cal)
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]  # every calendar day in the period
    issues = [Issue("", "", date(y, 1, 1), "calendar_missing_year", str(y))
              for y in sorted({d.year for d in days} - cal.years)]  # without a holiday list, holidays would look like gaps
    for code, spec in conf["instruments"].items():
        by_tf: dict[str, dict[date, list[Candle]]] = {}
        for tf in conf["history"]["timeframes"]:
            stored = defaultdict(list)  # a dictionary that starts each new key with an empty list
            for c in db.scalars(select(Candle).join(Instrument).where(
                    Instrument.code == code, Candle.timeframe == tf).order_by(Candle.ts)):
                stored[c.ts.astimezone(IST).date()].append(c)  # group candles by Indian date
            by_tf[tf] = stored
            if not stored:  # nothing at all, so report once, not once for each day
                issues.append(Issue(code, tf, None, "no_data"))
                continue
            issues += _check_days(code, tf, stored, days, cal)
            if spec["has_volume"]:  # the index has none, so only check traded instruments
                issues += [Issue(code, tf, d, "zero_volume") for d, cs in stored.items()
                           if not sum(c.volume or 0 for c in cs)]
        issues += _compare(code, by_tf.get("1d", {}), by_tf.get("1h", {}))
    return issues


def _check_days(code, tf, stored, days, cal):
    hours = expected_hours(cal)
    for day in days:
        kind, candles = cal.session_kind(day), stored.get(day, [])  # what should be there, and what is there
        if kind is None:  # market closed
            if candles:
                yield Issue(code, tf, day, "unexpected_day")
        elif not candles:  # open, but nothing stored
            yield Issue(code, tf, day, "missing_day")
        elif tf == "1h" and kind == "full":  # short sessions have no fixed number of hours
            have = {c.ts.astimezone(IST).strftime("%H:%M") for c in candles}
            if lost := [h for h in hours if h not in have]:  # := assigns and tests in one step
                yield Issue(code, tf, day, "missing_hours", ", ".join(lost))


def _compare(code, daily, hourly):
    for day in sorted(daily.keys() & hourly.keys()):  # & keeps days present in both
        d, hs = daily[day][0], hourly[day]
        high, low = max(h.high for h in hs), min(h.low for h in hs)  # the day's range, rebuilt from hourly candles
        if abs(d.high / high - 1) > 0.002 or abs(d.low / low - 1) > 0.002:  # 0.002 is 0.2%
            yield Issue(code, "1d", day, "daily_hourly_differ",
                        f"daily {d.low:g}-{d.high:g}, hourly {low:g}-{high:g}")


def summary(issues: list[Issue]) -> dict:
    counts = Counter(i.kind for i in issues)  # counts how often each kind appears
    return {"passed": not any(i.is_error for i in issues),
            "counts": {k: {"count": n, "meaning": MEANING[k], "error": k in ERRORS}
                       for k, n in counts.items()}}
