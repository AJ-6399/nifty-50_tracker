"""The weekly Excel report about NIFTY. The week ends at the options expiry, so it covers the same days as the options report."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from .backtest import load_series
from .config import IST, MarketCalendar
from .db import Candle, Instrument
from .options import nearest_expiries, week_days
from .overview import until
from .reports import Report, missing_candles, save
from .strategies import STRATEGIES


def create_week(db, conf: dict, rules: dict, cal: MarketCalendar, expiry: date, now: datetime | None = None) -> Path:
    """Write the report for the week that ends at `expiry` and return its path."""
    now = now or datetime.now(IST)
    s = until(load_series(db, conf, rules["common"]), expiry)
    days = week_days(expiry, nearest_expiries(db), conf, cal)
    stored = sorted({s.day(i) for i in range(len(s))} & set(days))
    if not stored:
        raise ValueError(f"There are no candles for the week to {expiry}.")
    absent = [d for d in days if d not in stored and d <= now.date() and cal.session_kind(d) == "full"]
    over = now.date() > expiry or (stored[-1] == expiry and not missing_candles(s, expiry, cal))
    report = WeekReport(db, conf, rules, cal, s, stored[-1], None, [] if over else ["the days up to expiry"], now, stored[0])
    report.fill(db, expiry, stored, absent, now)
    return save(report, f"nifty-week-{expiry}", final=over)


class WeekReport(Report):
    when, shown = "this week", "this week"

    def fill(self, db, expiry: date, days: list[date], absent: list[date], now: datetime) -> None:
        self.expiry, self.absent, self.chart_from = expiry, absent, self.first
        self.describe(f"Week to expiry on {expiry:%d %b %Y}", "WEEK SO FAR" if self.missing else "FINAL", now)
        begin = datetime.combine(days[0], datetime.min.time(), IST)
        daily = select(Candle).join(Instrument).where(Instrument.code == self.conf["price_instrument"], Candle.timeframe == "1d")
        official = {c.ts.astimezone(IST).date(): c for c in db.scalars(
            daily.where(Candle.ts >= begin, Candle.ts < datetime.combine(expiry + timedelta(days=1), datetime.min.time(), IST)))}
        before = db.scalar(daily.where(Candle.ts < begin).order_by(Candle.ts.desc()).limit(1))
        self.close_before = close = before.close if before else None
        s, self.days = self.s, []
        for day in days:
            hours = [i for i in range(self.first, len(s)) if s.day(i) == day]
            c = official.get(day)  # the exchange's own daily candle, or the hours so far when there is none yet
            row = {"day": day, "open": c.open if c else s.open[hours[0]], "high": c.high if c else max(s.high[i] for i in hours),
                   "low": c.low if c else min(s.low[i] for i in hours), "close": c.close if c else s.close[hours[-1]],
                   "volume": sum(s.volume[i] or 0 for i in hours), "signals": sum(r["i"] in hours for r in self.signals)}
            row["change"] = (row["close"] / close - 1) * 100 if close else None
            row["range"] = (row["high"] / row["low"] - 1) * 100
            close = row["close"]
            self.days.append(row)

    def sheets(self) -> dict:
        return {"Weekly Summary": self.summary, "Round Level Analysis": self.round_levels, "100 MA Analysis": self.moving_average,
                "Pattern Recognition": self.chart_patterns, "Previous Day Levels": self.previous_day,
                "Historical Performance": self.history, "Strategy Comparison": self.comparison}

    def summary(self, sheet) -> None:
        row = self.start(sheet, "NIFTY 50 weekly summary", f"{self.days[0]['day']:%a %d %b} to {self.days[-1]['day']:%a %d %b %Y}", (26, 12))
        text = (f"THE WEEK SO FAR: it ends on {self.expiry:%d %b %Y}, and days are added until then." if self.missing else "FINAL: the week is over.")
        if self.absent:
            text += " No candles for: " + ", ".join(f"{d:%a %d %b}" for d in self.absent) + "."
        row = self.banner(sheet, row, text, good=not self.missing and not self.absent)
        high, low, last = max(d["high"] for d in self.days), min(d["low"] for d in self.days), self.days[-1]["close"]
        money, change = "#,##0.00", "+0.00;-0.00;0.00"
        row = self.heading(sheet, row, "The week")
        self.table(sheet, row, ["NIFTY 50", "Close before", "Open", "High", "Low", "Close", "Change", "Change %", "Range %", "Signals"], [
            ["Whole week", self.close_before, self.days[0]["open"], high, low, last, last - self.close_before if self.close_before else None,
             (last / self.close_before - 1) * 100 if self.close_before else None, (high / low - 1) * 100, sum(d["signals"] for d in self.days)]],
            [None, *[money] * 5, change, change, "0.00", "0"])
        self.signs(sheet, row + 1, row + 1, 6)
        self.signs(sheet, row + 1, row + 1, 7)
        row = self.heading(sheet, row + 3, "Day by day")
        begin, end, name = row + 1, row + len(self.days), sheet.get_name()
        row = self.table(sheet, row, ["Day", "Open", "High", "Low", "Close", "Change %", "Range %", f"Volume of {self.conf['volume_instrument']}", "Signals"], [
            [f"{d['day']:%a %d %b}", *(d[k] for k in ("open", "high", "low", "close", "change", "range", "volume", "signals"))] for d in self.days],
            [None, *[money] * 4, change, "0.00", "#,##0", "0"])
        self.signs(sheet, begin, end, 5)
        self.candles(sheet, (row, 0))
        for n, (title, column, colour, number) in enumerate((("Change of each day, %", 5, "#257DE0", "0.00"), ("Range of each day, %", 6, "#F47230", "0.00"))):
            self.chart(sheet, (row + n * 18, 9), title, [{"name": title, "categories": [name, begin, 0, end, 0], "values": [name, begin, column, end, column],
                                                         "fill": {"color": colour}, "gap": 80}], kind="column", size=(480, 340), number=number)
        row = self.heading(sheet, row + 37, "Signals this week")
        row = self.signal_table(sheet, row, self.today(*STRATEGIES))
        row = self.heading(sheet, row, "Strategies over the backtest period")
        self.strategy_rows(sheet, row)

    def previous_day(self, sheet) -> None:
        """Every hour of the week beside the range of the day before it."""
        row = self.start(sheet, "Previous day levels", "How price behaved at the high and low of the trading day before.")
        s, name = self.s, sheet.get_name()
        row = self.heading(sheet, row, "Signals this week")
        row = self.signal_table(sheet, row, self.today("previous_day"))
        row = self.heading(sheet, row, "Backtest")
        row = self.statistics(sheet, row, "previous_day")
        row = self.heading(sheet, row, "Hourly closes against the previous day's range")
        hours = range(self.first, len(s))
        begin, end = row + 1, row + len(hours)
        self.table(sheet, row, ["Hour starting (IST)", "Close", "Previous high", "Previous low"], [
            [s.ts[i], s.close[i], *self.ranges.get(s.day(i), (None, None))] for i in hours], ["dd mmm hh:mm", *["#,##0.00"] * 3])
        self.chart(sheet, (row, 5), "The week and each previous day's range", [
            {"name": label, "categories": [name, begin, 0, end, 0], "values": [name, begin, c, end, c], "line": {"color": colour, "width": 2}}
            for label, c, colour in (("Close", 1, "#257DE0"), ("Previous high", 2, "#00B894"), ("Previous low", 3, "#F47230"))],
            size=(860, 340), number="#,##0", dates="dd mmm")
