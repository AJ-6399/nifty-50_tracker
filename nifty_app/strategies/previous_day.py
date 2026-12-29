"""Strategy 3: the previous trading day's high and low."""
from __future__ import annotations

from .base import Pattern, Series, Signal
from .levels import level_signals


def find(s: Series, rules: dict, previous_day: dict) -> tuple[list[Signal], list[Pattern]]:
    """`previous_day` gives (high, low) of the trading day before each date."""
    signals: list[Signal] = []
    first = 0
    while first < len(s):
        day, end = s.day(first), first + 1
        while end < len(s) and s.day(end) == day:  # find where this day ends
            end += 1
        if day in previous_day:
            for name, level in zip(("high", "low"), previous_day[day]):
                # Starting fresh each day keeps yesterday's levels out of today's results.
                for signal in level_signals(s, f"previous day {name}", lambda i, v=level: v, rules, first, end):
                    signal.kind = f"{name}_{signal.kind}"
                    signal.details |= _ma_rejection(s, signal)
                    signals.append(signal)
        first = end
    return signals, []


def _ma_rejection(s: Series, signal: Signal) -> dict:
    """Was the 100 MA beside the level, and did price turn away from it in the same hour?"""
    ma, i = s.ma[signal.i], signal.i
    if ma is None or abs(ma / signal.level - 1) * 100 > s.params["near_ma_percent"]:
        return {"ma_rejection": False}
    crossed_and_back = s.low[i] <= ma <= s.high[i] and (s.close[i] > ma) == (s.close[i - 1] > ma)
    return {"ma_rejection": crossed_and_back}
