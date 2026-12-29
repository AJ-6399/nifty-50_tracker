"""Strategy 1: round numbers such as 25,000, and the 100 moving average."""
from __future__ import annotations

from .base import Pattern, Series, Signal
from .levels import level_signals


def find(s: Series, rules: dict, previous_day: dict) -> tuple[list[Signal], list[Pattern]]:
    signals: list[Signal] = []
    for level in rules["levels"]:
        signals += level_signals(s, f"{level:,}", lambda i, value=float(level): value, rules)
    if rules["include_ma"]:
        for signal in level_signals(s, "100 MA", lambda i: s.ma[i], rules):
            signal.kind = f"ma_{signal.kind}"  # kept apart from round numbers in the results
            signals.append(signal)
    return signals, []
