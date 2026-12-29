"""Building blocks that all strategies share.

One rule keeps the results honest: a signal at candle i may only use candles 0 to i.
Looking at later candles ("look-ahead bias") would make any strategy seem profitable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from ..config import IST


@dataclass
class Series:
    """Hourly candles as parallel lists: close[5] and high[5] belong to the same hour."""
    ts: list[datetime]
    open: list[float]
    high: list[float]
    low: list[float]
    close: list[float]
    volume: list[float | None]
    ma: list[float | None] = field(default_factory=list)      # 100-period moving average
    params: dict = field(default_factory=dict)                # the "common" settings

    def __len__(self) -> int:
        return len(self.ts)

    def day(self, i: int) -> date:
        return self.ts[i].astimezone(IST).date()

    def volume_ratio(self, i: int) -> float | None:
        """Volume of candle i compared with the average of the candles before it."""
        n = self.params["volume_period"]
        before = [v for v in self.volume[max(0, i - n):i] if v is not None]
        if self.volume[i] is None or len(before) < n or not sum(before):
            return None  # not enough data to say
        return self.volume[i] / (sum(before) / len(before))

    def ma_context(self, i: int) -> dict:
        """Where the price stands against the 100 MA when the signal appears."""
        ma, back = self.ma[i], i - self.params["ma_slope_bars"]
        if ma is None:
            return {}
        earlier = self.ma[back] if back >= 0 else None
        return {
            "ma": round(ma, 2),
            "price_vs_ma": "above" if self.close[i] > ma else "below",
            "ma_trend": None if earlier is None else "rising" if ma > earlier else "falling",
            "near_ma": abs(self.close[i] / ma - 1) * 100 <= self.params["near_ma_percent"],
        }


@dataclass
class Signal:
    i: int            # the candle whose close completed the signal
    kind: str         # for example breakout or recovery
    direction: int    # +1 expects a rise, -1 expects a fall
    level: float      # the price level that the signal is about
    details: dict = field(default_factory=dict)


@dataclass
class Pattern:
    """A chart formation, whether or not it led to a signal."""
    kind: str
    start: int                    # first candle of the formation
    formed: int                   # candle at which it could first be recognised
    resolved: int | None = None   # candle at which it was confirmed or failed
    status: str = "open"          # open, confirmed or failed


def moving_average(values: list[float], period: int, kind: str = "sma") -> list[float | None]:
    if kind not in ("sma", "ema"):
        raise ValueError(f"ma_type must be sma or ema, not {kind}")
    out: list[float | None] = [None] * len(values)  # empty until there are enough candles
    if len(values) < period:
        return out
    total = sum(values[:period])
    out[period - 1] = total / period                # the first value is a plain average for both kinds
    weight = 2 / (period + 1)                       # EMA: newer prices count for more
    for i in range(period, len(values)):
        if kind == "sma":
            total += values[i] - values[i - period]  # add the newest, drop the oldest
            out[i] = total / period
        else:
            out[i] = values[i] * weight + out[i - 1] * (1 - weight)
    return out
