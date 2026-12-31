"""The Excel reports about options only: one for each day, and one for each week that ends at an expiry.

Each trading day has its own sheet of charts. The daily report also holds the earlier days of its week,
so the one made on expiry day shows the whole week.
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from .config import IST, MarketCalendar
from .options import day_report, day_summary, nearest_expiries, week_days, week_of, week_reports
from .reports import missing_options, save
from .workbook import COLOURS, DOWN, UP, Workbook

PRICES = "All Prices"  # every chart takes its numbers from this sheet
# heading, key of the value, number format
COLUMNS = [("Day", None, "dd mmm yyyy"), ("Time (IST)", None, "@"), ("Option", None, None), ("Strike", None, "#,##0"),
           ("NIFTY", "spot", "#,##0.00"), ("Premium", "premium", "0.00"), ("IV %", "iv", "0.0"), ("Delta", "delta", "0.00"),
           ("Gamma", "gamma", "0.00000"), ("Theta", "theta", "0.0"), ("Vega", "vega", "0.00"), ("Volume so far", "volume", "#,##0"),
           ("Open interest", "oi", "#,##0"), ("Greeks from", None, None)]
PLACE = {key: n for n, (_, key, _) in enumerate(COLUMNS) if key}
FORMAT = {key: number for _, key, number in COLUMNS if key}
CHARTS = [("Premium", "premium"), ("Implied volatility %", "iv"), ("Theta, rupees per day", "theta"), ("Gamma", "gamma"),
          ("Vega, rupees per point of IV", "vega"), ("Delta", "delta"), ("Open interest", "oi"), ("Volume so far", "volume")]


def create_options(db, conf: dict, cal: MarketCalendar, day: date, now: datetime | None = None) -> Path:
    """Write the options report for one day and return its path."""
    now = now or datetime.now(IST)
    today = day_report(db, day, conf, cal)
    if not today:
        raise ValueError(f"No options were recorded on {day}.")
    before = [r for r in week_reports(db, today["expiry"], conf, cal, day) if r["day"] != day]
    absent = not_recorded(db, today["expiry"], conf, cal, day)
    missing = missing_options(today, day, cal)
    return save(OptionsReport([*before, today], absent, missing, cal, now, day), f"nifty-options-{day}", final=not missing)


def create_options_week(db, conf: dict, cal: MarketCalendar, expiry: date, now: datetime | None = None) -> Path:
    """Write the options report for the week that ends at `expiry` and return its path."""
    now = now or datetime.now(IST)
    days = week_reports(db, expiry, conf, cal)
    if not days:
        raise ValueError(f"No options were recorded in the week to {expiry}.")
    absent = not_recorded(db, expiry, conf, cal, min(expiry, now.date()))
    over = now.date() > expiry or (days[-1]["day"] == expiry and not missing_options(days[-1], expiry, cal))
    return save(OptionsReport(days, absent, [] if over else ["the days up to expiry"], cal, now), f"nifty-options-week-{expiry}", final=over)


def not_recorded(db, expiry: date, conf: dict, cal: MarketCalendar, last: date) -> list[date]:
    nearest = nearest_expiries(db)
    return [d for d in week_days(expiry, nearest, conf, cal) if d not in nearest and d <= last and cal.session_kind(d) == "full"]


def sheet_name(day: date) -> str:
    return f"{day:%a %d %b}"


def peaks(contracts: list[dict]) -> list[tuple[str, dict, dict, str]]:
    """The extremes of the day: what it is, the option, the moment and the value's key."""
    out = []
    for title, key, choose in (("Highest gamma", "gamma", max), ("Fastest time decay (theta)", "theta", min), ("Highest vega", "vega", max),
                               ("Highest IV %", "iv", max), ("Lowest IV %", "iv", min), ("Highest premium", "premium", max),
                               ("Lowest premium", "premium", min), ("Highest open interest", "oi", max)):
        known = [(c, p) for c in contracts for p in c["points"] if p[key] is not None]
        if known:
            contract, point = choose(known, key=lambda x: x[1][key])
            out.append((title, contract, point, key))
    return out


class OptionsReport(Workbook):
    def __init__(self, days: list[dict], absent: list[date], missing: list[str], cal: MarketCalendar, now: datetime, day: date | None = None):
        """`days` runs from the oldest to the newest. With `day` this is a daily report, and without it a weekly one."""
        self.days, self.absent, self.missing, self.cal, self.day, self.expiry = days, absent, missing, cal, day, days[-1]["expiry"]
        period = f"{day:%d %b %Y}" if day else f"Week to expiry on {self.expiry:%d %b %Y}"
        self.describe(period, ("PROVISIONAL" if day else "WEEK SO FAR") if missing else "FINAL", now)

    def write(self, path: Path) -> None:
        self.open(path)
        shown = self.days[::-1] if self.day else self.days  # a daily report starts with its own day
        summary = self.book.add_worksheet("Summary")
        sheets = [(self.book.add_worksheet(sheet_name(r["day"])), r) for r in shown]
        self.prices(self.book.add_worksheet(PRICES))  # first, because the charts need to know the rows
        for sheet, report in sheets:
            self.one_day(sheet, report)
        self.summary(summary)
        self.book.close()

    def prices(self, sheet) -> None:
        row = self.start(sheet, "All prices", "Every recorded moment of the options in this report. Use the arrows in the headings to filter.", (13, 11, 11, 9))
        rows, self.rows = [], {}
        for report in self.days:
            for c in report["contracts"]:
                begin = row + 1 + len(rows)
                rows += [[report["day"], f"{p['slot']:%H:%M}", c["label"], c["strike"], *(p[key] for key in PLACE), p["greeks_source"] or "none"]
                         for p in c["points"]]
                self.rows[report["day"], c["label"]] = (begin, row + len(rows))
        self.table(sheet, row, [name for name, _, _ in COLUMNS], rows, [number for _, _, number in COLUMNS])
        sheet.freeze_panes(row + 1, 0)
        sheet.autofilter(row, 0, row + len(rows), len(COLUMNS) - 1)

    # One day

    def one_day(self, sheet, report: dict) -> None:
        left = report["days_to_expiry"]
        row = self.start(sheet, f"Options on {report['day']:%A %d %b %Y}",
                         f"Expiry {report['expiry']:%d %b %Y}, {'the last day' if not left else '1 day left' if left == 1 else f'{left} days left'}. "
                         "The options are chosen from the first prices of the day and followed until the close.", (26, 11))
        gaps = missing_options(report, report["day"], self.cal)
        if gaps:
            row = self.banner(sheet, row, "Still missing: " + "; ".join(gaps) + ".", good=False)
        change = (report["spot_last"] / report["spot_first"] - 1) * 100
        row = self.table(sheet, row, ["NIFTY", "First", "Last", "Change %", "Lowest", "Highest", "Sideways day"], [
            ["At the recorded times", report["spot_first"], report["spot_last"], change, report["spot_low"], report["spot_high"],
             "yes" if report["sideways"] else "no"]], [None, "#,##0.00", "#,##0.00", "+0.00;-0.00;0.00", "#,##0.00", "#,##0.00", None])
        self.signs(sheet, row - 2, row - 2, 3)
        row = self.heading(sheet, row, "First and last values")
        row = self.option_changes(sheet, row, report["contracts"])
        row = self.heading(sheet, row, "Peaks of the day")
        row = self.peak_table(sheet, row, report["contracts"])
        row = self.heading(sheet, row, "Through the day, with calls on the left and puts on the right")
        labels = [c["label"] for c in report["contracts"]]
        for n, (title, key) in enumerate(CHARTS):
            for column, right, name in ((0, "CE", "calls"), (7, "PE", "puts")):
                self.lines(sheet, (row + 1 + n * 15, column), f"{title}: {name}", key, report["day"], [x for x in labels if x.endswith(right)])

    def peak_table(self, sheet, row: int, contracts: list[dict]) -> int:
        found = peaks(contracts)
        end = self.table(sheet, row, ["Measure", "Option", "Strike", "Time (IST)", "Value", "NIFTY then"], [
            [title, c["label"], c["strike"], f"{p['slot']:%H:%M}", p[key], p["spot"]] for title, c, p, key in found],
            [None, None, "#,##0", "@", "0.00", "#,##0.00"])
        for n, (_, _, p, key) in enumerate(found, row + 1):  # each measure has its own number of decimals
            sheet.write(n, 4, p[key], self.style(num_format=FORMAT[key], align="right"))
        return end

    def lines(self, sheet, cell, title: str, key: str, day: date, labels: list[str]) -> None:
        series = []
        for label in labels:
            begin, end = self.rows[day, label]
            series.append({"name": label, "categories": [PRICES, begin, 1, end, 1], "values": [PRICES, begin, PLACE[key], end, PLACE[key]],
                           "line": {"color": COLOURS[label.split()[0]], "width": 2}})
        if series:
            self.chart(sheet, cell, title, series, size=(640, 290), number=FORMAT[key])

    # The summary, which compares the days

    def summary(self, sheet) -> None:
        title = "NIFTY options daily report" if self.day else "NIFTY options weekly report"
        row = self.start(sheet, title, f"Options that expire on {self.expiry:%A %d %b %Y}.", (26, 10))
        if not self.missing:
            text = "FINAL: the day's option prices are complete." if self.day else "FINAL: the week is over."
        elif self.day:
            text = "PROVISIONAL: made before the day's data was complete. Still missing: " + "; ".join(self.missing) + "."
        else:
            text = f"THE WEEK SO FAR: it ends on {self.expiry:%d %b %Y}, and days are added until then."
        if self.absent:
            text += " Not recorded: " + ", ".join(sheet_name(d) for d in self.absent) + "."
        row = self.banner(sheet, row, text, good=not self.missing and not self.absent)
        row = self.heading(sheet, row, "The days of this expiry week. Click a day to see its charts.")
        begin, lines = row + 1, [day_summary(r) for r in self.days]
        heads = ["Day", "Days left", "NIFTY first", "NIFTY last", "Sideways"]
        measures = (("premium", "premium", "0.00"), ("premium change %", "premium_change_percent", "+0.0;-0.0;0.0"), ("IV %", "iv", "0.0"),
                    ("theta", "theta", "0.0"), ("theta share %", "theta_percent", "0.0"), ("gamma", "gamma", "0.00000"), ("vega", "vega", "0.00"))
        pairs = [(name, key, number, group) for name, key, number in measures for group in ("atm", "otm")]
        row = self.table(sheet, row, heads + [f"{group.upper()} {name}" for name, _, _, group in pairs], [
            [sheet_name(d["day"]), d["days_to_expiry"], d["spot_first"], d["spot_last"], "yes" if d["sideways"] else "no",
             *(d[group][key] for _, key, _, group in pairs)] for d in lines],
            [None, "0", "#,##0.00", "#,##0.00", None, *(number for _, _, number, _ in pairs)])
        end = begin + len(lines) - 1
        for n, d in enumerate(lines, begin):
            name = sheet_name(d["day"])
            sheet.write_url(n, 0, f"internal:'{name}'!A1", self.style(font_color="#257DE0", underline=1), name)
        for column in (7, 8):
            self.signs(sheet, begin, end, column)
        sheet.write(row - 1, 0, "Averages of the day. ATM is the at-the-money call and put, OTM the nearest calls and puts beyond it. "
                                "Theta share is the part of the premium lost per day.", self.style(italic=True))
        row = self.heading(sheet, row + 1, f"Peaks on {self.days[-1]['day']:%A %d %b}" if self.day else "Peaks of the week")
        if self.day:
            row = self.peak_table(sheet, row, self.days[-1]["contracts"])
        else:
            row = self.week_peaks(sheet, row)
        if len(self.days) > 1:  # a single day has nothing to compare
            row = self.heading(sheet, row, "Day against day")
            for n, (name, key, number) in enumerate(measures):
                first = len(heads) + 2 * n
                self.chart(sheet, (row + 1 + n // 2 * 15, n % 2 * 7), f"Average {name}" if key != "premium_change_percent" else "Premium change %", [
                    {"name": label, "categories": ["Summary", begin, 0, end, 0], "values": ["Summary", begin, c, end, c],
                     "fill": {"color": colour}, "gap": 80}
                    for label, c, colour in (("At the money", first, COLOURS["ATM"]), ("Out of the money", first + 1, COLOURS["OTM1"]))],
                    kind="column", size=(640, 290), number=number)

    def week_peaks(self, sheet, row: int) -> int:
        """The extremes of the whole week, with the day on which each happened."""
        days = {id(p): r["day"] for r in self.days for c in r["contracts"] for p in c["points"]}
        found = peaks([c for r in self.days for c in r["contracts"]])
        end = self.table(sheet, row, ["Measure", "Option", "Strike", "Day", "Time (IST)", "Value", "NIFTY then"], [
            [title, c["label"], c["strike"], sheet_name(days[id(p)]), f"{p['slot']:%H:%M}", p[key], p["spot"]] for title, c, p, key in found],
            [None, None, "#,##0", None, "@", "0.00", "#,##0.00"])
        for n, (_, _, p, key) in enumerate(found, row + 1):
            sheet.write(n, 5, p[key], self.style(num_format=FORMAT[key], align="right"))
        return end
