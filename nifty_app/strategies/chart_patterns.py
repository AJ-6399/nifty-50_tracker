"""Strategy 2: head and shoulders, and flags, found by fixed measurements.

The bearish head and shoulders and the bullish flag are written once. Turning the chart
upside down (mirror) finds their opposites with the same code.
"""
from __future__ import annotations

from .base import Pattern, Series, Signal


def find(s: Series, rules: dict, previous_day: dict) -> tuple[list[Signal], list[Pattern]]:
    signals, patterns = [], []
    flipped = mirror(s)
    for chart, sign, detect, kind in (
        (s, +1, head_and_shoulders, "head_and_shoulders"),
        (flipped, -1, head_and_shoulders, "inverse_head_and_shoulders"),
        (s, +1, flags, "bullish_flag"),
        (flipped, -1, flags, "bearish_flag"),
    ):
        for pattern, signal in detect(chart, rules):
            pattern.kind = kind
            patterns.append(pattern)
            if signal:
                signal.kind = kind
                signal.direction *= sign     # a fall on the mirrored chart is a rise on the real one
                signal.level *= sign         # mirrored prices are negative
                signal.details["bars_to_form"] = signal.i - pattern.start
                signals.append(signal)
    return signals, patterns


def mirror(s: Series) -> Series:
    """The chart upside down: highs become lows and rises become falls."""
    return Series(ts=s.ts, open=[-x for x in s.open], high=[-x for x in s.low], low=[-x for x in s.high],
                  close=[-x for x in s.close], volume=s.volume,
                  ma=[None if x is None else -x for x in s.ma], params=s.params)


def pivots(s: Series, k: int) -> list[tuple[int, int, float]]:
    """Turning points as (candle, +1 peak or -1 trough, price), alternating.

    A turning point at candle j is only certain k candles later, so callers must wait until j + k.
    """
    out: list[tuple[int, int, float]] = []
    for j in range(k, len(s) - k):
        around = range(j - k, j + k + 1)
        for side, prices in ((+1, s.high), (-1, s.low)):
            best = max if side > 0 else min
            extreme = best(prices[x] for x in around)
            if prices[j] == extreme and all(prices[x] != extreme for x in range(j - k, j)):
                out.append((j, side, prices[j]))
    return out


def head_and_shoulders(s: Series, rules: dict):
    k, r = rules["pivot_bars"], rules["head_and_shoulders"]
    points: list[tuple[int, int, float]] = []  # alternating turning points known so far
    used: set[int] = set()                     # heads already counted
    for j, side, price in pivots(s, k):
        if points and points[-1][1] == side:   # two peaks in a row: keep the higher one
            if (price - points[-1][2]) * side <= 0:
                continue
            points[-1] = (j, side, price)
        else:
            points.append((j, side, price))
        if side < 0 or len(points) < 5:        # a right shoulder is a peak with four points before it
            continue
        (a, _, left), (b, _, dip1), (c, _, head), (d, _, dip2), (e, _, right) = points[-5:]

        height = head - (dip1 + dip2) / 2      # from the neckline up to the head
        margin = abs(head) * r["head_min_percent"] / 100
        sides = (c - a, e - c)                 # how long each half took
        if (head - max(left, right) < margin
                or min(left, right) <= max(dip1, dip2)
                or abs(left - right) > r["shoulder_tolerance"] * height
                or abs(dip1 - dip2) > r["neckline_tolerance"] * height
                or max(sides) > r["max_side_ratio"] * min(sides)
                or e - a > r["max_bars"]
                or c in used):
            continue
        used.add(c)
        slope = (dip2 - dip1) / (d - b)        # the neckline joins the two dips
        known = e + k                          # the right shoulder is certain only now
        pattern, signal = Pattern("", start=a, formed=known), None
        for i in range(known, min(len(s), e + r["max_wait_bars"] + 1)):
            neckline = dip1 + slope * (i - b)
            if max(s.close[e:i + 1]) > right:  # closed above the right shoulder: the idea is wrong
                pattern.status, pattern.resolved = "failed", i
                break
            if s.close[i] < neckline:          # closed below the neckline: confirmed
                pattern.status, pattern.resolved = "confirmed", i
                near = s.params["near_ma_percent"]
                ma = s.ma[i]
                signal = Signal(i, "", -1, neckline, {"height": round(height, 2), "neckline_near_ma": (
                    ma is not None and abs(neckline / ma - 1) * 100 <= near)})
                break
        else:
            if e + r["max_wait_bars"] < len(s):  # time ran out without a break
                pattern.status, pattern.resolved = "failed", e + r["max_wait_bars"]
        yield pattern, signal


def flags(s: Series, rules: dict):
    r, i = rules["flag"], rules["flag"]["pole_bars"]
    while i < len(s):
        window = range(i - r["pole_bars"], i + 1)
        base = min(window, key=lambda x: s.low[x])   # where the first move began
        pole = s.high[i] - s.low[base]
        tip = s.high[i] == max(s.high[x] for x in window)
        if not tip or pole < abs(s.low[base]) * r["pole_percent"] / 100:
            i += 1
            continue
        formed = i + r["min_bars"]
        floor = s.high[i] - r["max_retrace"] * pole  # falling below this gives back too much
        if formed >= len(s) or any(s.high[m] > s.high[i] or s.close[m] < floor for m in range(i + 1, formed + 1)):
            i += 1                                   # no pause after the move, so not a flag
            continue
        pattern, signal = Pattern("", start=base, formed=formed), None
        m = formed + 1
        while m < len(s):
            upper, lower, slope = channel(s, i + 1, m)      # drawn from earlier candles only
            if m - i > r["max_bars"] or s.close[m] < floor:  # too long, or gave back too much
                pattern.status, pattern.resolved = "failed", m
                break
            narrow = upper - lower <= r["max_width"] * pole
            if s.close[m] > upper:
                if narrow and slope <= 0:                   # a flag leans sideways or against the move
                    pattern.status, pattern.resolved = "confirmed", m
                    signal = Signal(m, "", +1, upper, {"height": round(pole, 2)})
                else:
                    pattern.status, pattern.resolved = "failed", m
                break
            m += 1
        yield pattern, signal
        i = (pattern.resolved or len(s)) + 1                # don't count the same move twice


def channel(s: Series, first: int, m: int) -> tuple[float, float, float]:
    """Two parallel lines around candles first..m-1, extended to candle m: (upper, lower, slope)."""
    xs = range(first, m)
    mean_x, mean_y = sum(xs) / len(xs), sum(s.close[x] for x in xs) / len(xs)
    spread = sum((x - mean_x) ** 2 for x in xs)
    slope = sum((x - mean_x) * (s.close[x] - mean_y) for x in xs) / spread  # least-squares line
    line = [mean_y + slope * (x - mean_x) for x in xs]
    middle = mean_y + slope * (m - mean_x)
    return (middle + max(s.high[x] - y for x, y in zip(xs, line)),   # moved up to touch the highest candle
            middle + min(s.low[x] - y for x, y in zip(xs, line)), slope)
