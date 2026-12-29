"""How price behaves around a level. Used for round numbers, the 100 MA and the previous day's range."""
from __future__ import annotations

from collections.abc import Callable

from .base import Series, Signal


def level_signals(s: Series, name: str, level_at: Callable[[int], float | None], rules: dict,
                  start: int = 1, stop: int | None = None) -> list[Signal]:
    """Follow one level from candle `start` up to `stop` and name what happens at it.

    breakout / breakdown             the hour closes on the other side of the level
    failed_breakout / recovery       it closes back again soon afterwards
    support / resistance             price touches the level but closes back on its own side
    new_support / new_resistance     the same, after the level was broken from the other side
    """
    out: list[Signal] = []
    touch = rules["touch_percent"] / 100
    last_cross: tuple[int, int] | None = None  # (candle, +1 up or -1 down)
    last_touch = {+1: -10**9, -1: -10**9}      # when each kind of touch was last counted

    def add(i: int, kind: str, direction: int, level: float) -> None:
        out.append(Signal(i, kind, direction, level, {"level_name": name}))

    for i in range(max(start, 1), len(s) if stop is None else stop):
        level = level_at(i)
        before = level_at(i - 1) if i > start else level  # a moving level had another value an hour ago
        if level is None or before is None:
            continue
        was_above, is_above = s.close[i - 1] > before, s.close[i] > level
        recent = last_cross is not None and i - last_cross[0] <= rules["reversal_bars"]

        if is_above and not was_above:      # closed above: a cross upwards
            add(i, "recovery" if recent and last_cross[1] < 0 else "breakout", +1, level)
            last_cross = (i, +1)
        elif was_above and not is_above:    # closed below: a cross downwards
            add(i, "failed_breakout" if recent and last_cross[1] > 0 else "breakdown", -1, level)
            last_cross = (i, -1)
        else:
            side = +1 if is_above else -1   # +1: the level is below the price, so it may be support
            touched = s.low[i] <= level * (1 + touch) if side > 0 else s.high[i] >= level * (1 - touch)
            if touched and i - last_touch[side] > rules["cooldown_bars"]:
                flipped = (last_cross is not None and last_cross[1] == side
                           and i - last_cross[0] <= rules["flip_bars"])
                kind = "support" if side > 0 else "resistance"
                add(i, f"new_{kind}" if flipped else kind, side, level)
                last_touch[side] = i
    return out
