"""The expected expiry day. The exchange's own contract list always wins; this rule only checks it."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .config import IST, MarketCalendar

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def scheduled_expiry(day: date, weekday: str, cal: MarketCalendar) -> date:
    """The first weekly expiry on or after `day`. On a holiday it moves to the trading day before."""
    target = WEEKDAYS.index(weekday.lower())
    usual = day + timedelta(days=(target - day.weekday()) % 7)
    while True:
        moved = usual
        while cal.session_kind(moved) != "full":  # step back over holidays and weekends
            moved -= timedelta(days=1)
        if moved >= day:
            return moved
        usual += timedelta(days=7)                # this week's expiry had already moved before `day`


def expiry_moment(expiry: date, cal: MarketCalendar) -> datetime:
    return datetime.combine(expiry, cal.close, IST)


def years_left(now: datetime, expiry: date, cal: MarketCalendar) -> float:
    return max(0.0, (expiry_moment(expiry, cal) - now).total_seconds() / (365 * 86400))
