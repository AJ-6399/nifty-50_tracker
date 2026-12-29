"""The daily Excel report. It says on its first page whether the day's data was complete."""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

import xlsxwriter

from .backtest import load_series, previous_day_ranges
from .config import IST, ROOT, MarketCalendar, env
from .options import day_report, expiry_week, recorded_days
from .overview import latest_runs, market, patterns_since, signals_since, until, verdict
from .strategies import STRATEGIES

UP, DOWN, NEUTRAL = "#D5F2EC", "#FBDADA", "#FFF0C7"               # cell colours
COLOURS = {"ATM": "#257DE0", "OTM1": "#F47230", "OTM2": "#00B894", "OTM3": "#F2A600"}  # one for each distance
NAME = re.compile(r"nifty-(\d{4}-\d{2}-\d{2})-(final|provisional)\.xlsx")


def folder() -> Path:
    path = Path(env("NIFTY_REPORTS_DIR") or ROOT / "reports")
    path.mkdir(parents=True, exist_ok=True)
    return path


def saved() -> list[dict]:
    """Reports on disk, newest first."""
    out = []
    for f in folder().glob("nifty-*.xlsx"):
        if m := NAME.fullmatch(f.name):
            out.append({"name": f.name, "day": m[1], "kind": m[2], "size": f.stat().st_size,
                        "created": datetime.fromtimestamp(f.stat().st_mtime, IST)})
    return sorted(out, key=lambda r: (r["day"], r["created"]), reverse=True)


def words(kind: str) -> str:
    text = kind.replace("_", " ").capitalize()
    return re.sub(r"\bma\b", "MA", text, flags=re.I)


def missing_data(s, options: dict | None, day: date, cal: MarketCalendar) -> list[str]:
    """What a final report still needs. Empty means that the day is complete."""
    if cal.session_kind(day) != "full":
        return []
    hours = [s.ts[i].astimezone(IST).strftime("%H:%M") for i in range(len(s)) if s.day(i) == day]
    out = []
    if "15:15" not in hours:
        out.append(f"hourly candles after {hours[-1]}" if hours else "all hourly candles")
    if not options:
        out.append("option prices")
    elif options["times"][-1].strftime("%H:%M") < cal.close.strftime("%H:%M"):
        out.append(f"option prices after {options['times'][-1]:%H:%M}")
    elif options["missing_times"]:
        out.append(f"option prices at {len(options['missing_times'])} times")
    return out


def create(db, conf: dict, rules: dict, cal: MarketCalendar, day: date | None = None,
           now: datetime | None = None) -> Path:
    """Write the report for one day, the latest by default, and return its path."""
    now = now or datetime.now(IST)
    s = load_series(db, conf, rules["common"])
    known = [s.day(len(s) - 1)] if len(s) else []
    day = day or max(known + recorded_days(db)[:1], default=None)
    s = until(s, day) if day else s
    if not len(s):
        raise ValueError("There are no candles for a report. Run load-history first.")
    options = day_report(db, day, conf, cal)
    if s.day(len(s) - 1) != day and not options:
        raise ValueError(f"Nothing is stored for {day}.")
    missing = missing_data(s, options, day, cal)
    kind = "provisional" if missing else "final"
    path = folder() / f"nifty-{day}-{kind}.xlsx"
    part = path.with_suffix(".part")  # renamed at the end, so nobody downloads half a report
    Report(db, conf, rules, cal, s, day, options, missing, now).write(part)
    part.replace(path)
    if kind == "final":
        (folder() / f"nifty-{day}-provisional.xlsx").unlink(missing_ok=True)  # replaced by the final one
    return path


class Report:
    def __init__(self, db, conf, rules, cal, s, day, options, missing, now):
        self.conf, self.rules, self.s, self.day, self.options, self.missing, self.now = conf, rules, s, day, options, missing, now
        ranges = previous_day_ranges(db, conf["price_instrument"], cal)
        self.first = next((i for i in range(len(s)) if s.day(i) == day), len(s))  # the day's first candle
        self.signals = signals_since(s, ranges, rules, max(0, len(s) - 35))
        self.patterns = patterns_since(s, rules, max(0, len(s) - 35))
        self.market = market(db, s, conf, rules, day)
        self.runs = {r.strategy: r for r in latest_runs(db)}
        self.week = expiry_week(db, options["expiry"], conf, cal) if options else []

    def write(self, path: Path) -> None:
        # Text such as "=1+1" must stay text, and an empty number must not break the file.
        self.book = xlsxwriter.Workbook(path, {"strings_to_formulas": False, "nan_inf_to_errors": True, "in_memory": True})
        self.styles, self.option_rows = {}, {}
        names = ("Daily Summary", "Round Level Analysis", "100 MA Analysis", "Pattern Recognition", "Previous Day Levels",
                 "Options CE", "Options PE", "Greeks Comparison", "Historical Performance", "Strategy Comparison")
        sheets = {n: self.book.add_worksheet(n) for n in names}
        self.moving_average(sheets["100 MA Analysis"])  # first, because other sheets chart its candles
        self.round_levels(sheets["Round Level Analysis"])
        self.chart_patterns(sheets["Pattern Recognition"])
        self.previous_day(sheets["Previous Day Levels"])
        self.contracts(sheets["Options CE"], "CE")
        self.contracts(sheets["Options PE"], "PE")
        self.greeks(sheets["Greeks Comparison"])
        self.history(sheets["Historical Performance"])
        self.comparison(sheets["Strategy Comparison"])
        self.summary(sheets["Daily Summary"])
        self.book.close()

    # Building blocks

    def style(self, **options):
        key = tuple(sorted(options.items()))
        if key not in self.styles:
            self.styles[key] = self.book.add_format({"font_name": "Arial", "font_size": 10, **options})
        return self.styles[key]

    def start(self, sheet, title: str, note: str = "", widths=(24,)) -> int:
        sheet.hide_gridlines(2)
        sheet.set_column(0, 30, 13)
        for i, w in enumerate(widths):
            sheet.set_column(i, i, w)
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        sheet.write(0, 0, title, self.style(bold=True, font_size=16))
        status = "PROVISIONAL" if self.missing else "FINAL"
        sheet.write(1, 0, f"{self.day:%d %b %Y}  |  {status}  |  created {self.now.astimezone(IST):%d %b %Y %H:%M} IST",
                    self.style(font_color="#555555"))
        if note:
            sheet.write(2, 0, note, self.style(font_color="#555555", italic=True))
        return 4

    def heading(self, sheet, row: int, text: str) -> int:
        sheet.write(row, 0, text, self.style(bold=True, font_size=12))
        return row + 1

    def table(self, sheet, row: int, heads: list[str], rows: list[list], formats: list[str | None], fills=None) -> int:
        """Write a table and return the first free row, after a blank one. `fills` colours whole rows."""
        def side(c):  # numbers on the right, text on the left with a small gap
            return {"align": "right"} if formats[c] else {"indent": 1} if c else {}
        sheet.set_row(row, 28)
        for c, text in enumerate(heads):
            sheet.write(row, c, text, self.style(bold=True, bg_color="#E8EDF3", bottom=1, text_wrap=True, valign="top", **side(c)))
        for r, values in enumerate(rows, row + 1):
            fill = {"bg_color": fills[r - row - 1]} if fills and fills[r - row - 1] else {}
            for c, value in enumerate(values):
                number = {"num_format": formats[c]} if formats[c] else {}
                if isinstance(value, datetime):
                    value = value.astimezone(IST).replace(tzinfo=None)  # Excel has no time zones
                sheet.write(r, c, value, self.style(**number, **fill, **side(c)))  # an unknown value stays empty, also in charts
        if not rows:
            sheet.write(row + 1, 0, "None", self.style(font_color="#555555"))
        return row + max(1, len(rows)) + 2

    def chart(self, sheet, cell: tuple[int, int], title: str, series: list[dict], kind: str = "line", size=(720, 300),
              number: str = "General", dates: str | None = None, start_at_zero: bool = False, **options) -> None:
        chart = self.book.add_chart({"type": kind, **options})
        for one in series:
            chart.add_series(one)
        self.finish(chart, title, number, dates, legend=len(series) > 1, flat=kind == "bar", start_at_zero=start_at_zero)
        chart.set_size({"width": size[0], "height": size[1]})
        sheet.insert_chart(*cell, chart)

    def finish(self, chart, title: str, number: str, dates: str | None, legend: bool = True, flat: bool = False,
               start_at_zero: bool = False) -> None:
        chart.set_title({"name": title, "name_font": {"size": 12, "bold": True}, "overlay": False})
        grid = {"visible": True, "line": {"color": "#E6E6E6"}}
        if flat:  # horizontal bars: the names are on the vertical axis, with the first one on top
            chart.set_x_axis({"num_font": {"size": 9}, "major_gridlines": grid, "line": {"none": True}})
            chart.set_y_axis({"num_font": {"size": 9}, "reverse": True, "line": {"color": "#BFBFBF"}, "major_gridlines": {"visible": False}})
            chart.set_legend({"position": "bottom"})
            return
        axis = {"num_font": {"size": 9}, "line": {"color": "#BFBFBF"}, "label_position": "low"}
        if dates:  # as text, so that nights and weekends leave no holes
            axis |= {"text_axis": True, "num_format": dates}
        chart.set_x_axis(axis)
        chart.set_y_axis({"num_font": {"size": 9}, "num_format": number, "major_gridlines": grid, "line": {"none": True},
                          **({"min": 0} if start_at_zero else {})})
        chart.set_legend({"position": "bottom"} if legend else {"none": True})

    def signal_table(self, sheet, row: int, rows: list[dict]) -> int:
        return self.table(sheet, row, ["Signal", "Time (IST)", "Expects", "Level", "Volume ratio", "Against 100 MA", "Result so far"], [
            [words(r["kind"]), r["ts"], "Rise" if r["direction"] > 0 else "Fall", r["level"], r["volume_ratio"],
             r.get("price_vs_ma"), r["result"]] for r in rows],
            [None, "dd mmm hh:mm", None, "#,##0.00", "0.00", None, None], [UP if r["direction"] > 0 else DOWN for r in rows])

    def statistics(self, sheet, row: int, strategy: str, wanted=lambda kind: True, chart: bool = True) -> int:
        run = self.runs.get(strategy)
        rows = [k for k in run.summary if k["kind"] != "all" and wanted(k["kind"])] if run else []
        if not rows:
            sheet.write(row, 0, "There is no backtest yet, or it found no signals.", self.style())
            return row + 2
        begin = row + 1
        end = begin + len(rows) - 1
        next_row = self.table(sheet, row, ["Signal", "Count", "Successful", "Failed", "Success %", "By chance %", "Volume confirmed %",
                                           "Average move %", "Hours to result", "Trade after costs %", "Compared with chance"],
                              [[words(k["kind"]), k["signals"], k["successful"], k["failed"], k["success_rate"], k["chance_rate"],
                                k["volume_confirmed_rate"], k["average_move"], k["average_bars"], k["average_net"], verdict(k)] for k in rows],
                              [None, "0", "0", "0", "0.0", "0.0", "0.0", "0.00", "0.0", "0.00", None])
        self.highlight(sheet, begin, end, 9, 10)
        if not chart:
            return next_row
        name = sheet.get_name()
        self.chart(sheet, (next_row, 0), "Successful and failed signals", [
            {"name": label, "categories": [name, begin, 0, end, 0], "values": [name, begin, c, end, c], "fill": {"color": colour}, "gap": 60}
            for label, c, colour in (("Successful", 2, "#257DE0"), ("Failed", 3, "#F47230"))],
            kind="bar", subtype="stacked", size=(720, 160 + 26 * len(rows)))
        return next_row + (160 + 26 * len(rows)) // 20 + 2

    def highlight(self, sheet, begin: int, end: int, net: int, compared: int) -> None:
        """Conditional formatting: Excel recolours these cells if a value is edited."""
        for sign, colour in ((">", UP), ("<", DOWN)):
            sheet.conditional_format(begin, net, end, net, {"type": "cell", "criteria": sign, "value": 0,
                                                            "format": self.book.add_format({"bg_color": colour})})
        for text, colour in (("above", UP), ("below", DOWN)):
            sheet.conditional_format(begin, compared, end, compared, {"type": "text", "criteria": "containing", "value": text,
                                                                      "format": self.book.add_format({"bg_color": colour})})

    def today(self, *strategies: str, wanted=lambda kind: True) -> list[dict]:
        return [r for r in self.signals if r["i"] >= self.first and r["strategy"] in strategies and wanted(r["kind"])]

    # The ten sheets

    def summary(self, sheet) -> None:
        m, row = self.market, self.start(sheet, "NIFTY 50 daily summary", widths=(26, 16))
        text = ("PROVISIONAL: made before the day's data was complete. Still missing: " + "; ".join(self.missing) + "."
                if self.missing else "FINAL: the day's data is complete.")
        sheet.merge_range(row, 0, row, 7, text, self.style(bold=True, bg_color=NEUTRAL if self.missing else UP, border=1, border_color="#CCCCCC"))
        row = self.heading(sheet, row + 2, "Market")
        before = m["previous_day"] or {}
        change = m["change_percent"]
        colour = {"up": UP, "down": DOWN}.get(m["trend"], NEUTRAL)
        price, plain = {"num_format": "#,##0.00", "align": "right"}, {"align": "right"}
        for label, value, style in (
            ("NIFTY 50", m["price"], price),
            ("Price time (IST)", f"{m['time']:%d %b %Y %H:%M}", plain),
            ("Change from previous close %", change, {"num_format": "+0.00;-0.00;0.00", "align": "right", "bg_color": UP if (change or 0) >= 0 else DOWN}),
            ("Trend", {"up": "Up (bullish)", "down": "Down (bearish)"}.get(m["trend"], "Mixed"), {"align": "right", "bg_color": colour}),
            ("100 MA, hourly", m["ma"], price),
            ("Previous day high", before.get("high"), price),
            ("Previous day low", before.get("low"), price),
            ("Round levels above", ", ".join(f"{k:,}" for k in m["levels_above"]) or None, plain),
            ("Round levels below", ", ".join(f"{k:,}" for k in reversed(m["levels_below"])) or None, plain),
        ):
            sheet.write(row, 0, label, self.style())
            sheet.write(row, 1, "–" if value is None else value, self.style(**style))
            row += 1
        if self.options:
            o = self.options
            sheet.write(row, 0, "Options expiry", self.style())
            sheet.write(row, 1, f"{o['expiry']:%d %b %Y}", self.style(align="right"))
            row += 1
        self.candles(sheet, (6, 3))
        row = self.heading(sheet, max(row, 44) + 1, "Signals today")
        row = self.signal_table(sheet, row, self.today(*STRATEGIES))
        row = self.heading(sheet, row, "Strategies over the backtest period")
        self.strategy_rows(sheet, row)

    def candles(self, sheet, cell: tuple[int, int]) -> None:
        """Hourly candles with the moving average, and the volume below them. The data is on the 100 MA sheet."""
        name, (begin, end) = "100 MA Analysis", self.candle_rows
        times = [name, begin, 0, end, 0]
        chart, line = self.book.add_chart({"type": "stock"}), self.book.add_chart({"type": "line"})
        for label, c in (("Open", 1), ("High", 2), ("Low", 3), ("Close", 4)):
            chart.add_series({"name": label, "categories": times, "values": [name, begin, c, end, c], "line": {"none": True}, "marker": {"type": "none"}})
        chart.set_up_down_bars({"up": {"fill": {"color": "#00B894"}, "border": {"color": "#00806A"}},
                                "down": {"fill": {"color": "#EC4647"}, "border": {"color": "#B02F30"}}})
        chart.set_high_low_lines({"line": {"color": "#666666"}})
        line.add_series({"name": "100 MA", "categories": times, "values": [name, begin, 5, end, 5], "line": {"color": "#257DE0", "width": 2}})
        chart.combine(line)
        self.finish(chart, "Hourly candles and the 100 MA", "#,##0", "dd mmm")
        chart.set_legend({"position": "bottom", "delete_series": [0, 1, 2, 3]})
        shown = [v for i in range(len(self.s) - (end - begin + 1), len(self.s)) for v in (self.s.low[i], self.s.high[i], self.s.ma[i]) if v]
        low, high = min(shown), max(shown)
        chart.set_y_axis({"min": int(low / 50) * 50, "max": int(high / 50 + 1) * 50, "num_format": "#,##0", "num_font": {"size": 9},
                          "major_gridlines": {"visible": True, "line": {"color": "#E6E6E6"}}, "line": {"none": True}})
        chart.set_size({"width": 860, "height": 420})
        sheet.insert_chart(*cell, chart)
        self.chart(sheet, (cell[0] + 22, cell[1]), f"Hourly volume of {self.conf['volume_instrument']}", [
            {"name": "Volume", "categories": times, "values": [name, begin, 6, end, 6], "fill": {"color": "#8FA3B8"}, "gap": 40}],
            kind="column", size=(860, 260), number="#,##0", dates="dd mmm")

    def moving_average(self, sheet) -> None:
        s, row = self.s, self.start(sheet, "100 MA analysis", "The average of the last 100 hourly closes.", widths=(26,))
        m = self.market
        row = self.heading(sheet, row, "Now")
        if m["ma"]:
            sheet.write(row, 0, f"NIFTY is {abs(m['price'] / m['ma'] - 1) * 100:.2f}% {'above' if m['price'] > m['ma'] else 'below'} the 100 MA, "
                                f"which is {m['ma_trend'] or 'too new to have a direction'}.", self.style())
        row = self.heading(sheet, row + 2, "Signals today")
        row = self.signal_table(sheet, row, self.today("round_levels", wanted=lambda k: k.startswith("ma_")))
        row = self.heading(sheet, row, "Backtest")
        row = self.statistics(sheet, row, "round_levels", lambda k: k.startswith("ma_"))
        row = self.heading(sheet, row, "Hourly candles, last 10 trading days")
        shown = range(max(0, len(s) - 70), len(s))
        self.candle_rows = (row + 1, row + len(shown))
        self.table(sheet, row, ["Hour starting (IST)", "Open", "High", "Low", "Close", "100 MA", "Volume", "Close against MA %"], [
            [s.ts[i], s.open[i], s.high[i], s.low[i], s.close[i], s.ma[i], s.volume[i],
             (s.close[i] / s.ma[i] - 1) * 100 if s.ma[i] else None] for i in shown],
            ["dd mmm hh:mm", *["#,##0.00"] * 5, "#,##0", "+0.00;-0.00;0.00"])
        begin, end = self.candle_rows
        for sign, colour in ((">", UP), ("<", DOWN)):
            sheet.conditional_format(begin, 7, end, 7, {"type": "cell", "criteria": sign, "value": 0,
                                                        "format": self.book.add_format({"bg_color": colour})})
        name = sheet.get_name()
        self.chart(sheet, (row, 9), "Close and 100 MA", [
            {"name": label, "categories": [name, begin, 0, end, 0], "values": [name, begin, c, end, c], "line": {"color": colour, "width": 2}}
            for label, c, colour in (("Close", 4, "#F47230"), ("100 MA", 5, "#257DE0"))], number="#,##0", dates="dd mmm")

    def round_levels(self, sheet) -> None:
        def wanted(kind):
            return not kind.startswith("ma_")
        row = self.heading(sheet, self.start(sheet, "Round level analysis", "Breakouts, breakdowns and recoveries at the levels in the settings."), "Signals today")
        row = self.signal_table(sheet, row, self.today("round_levels", wanted=wanted))
        row = self.heading(sheet, row, "Signals of the last five trading days")
        row = self.signal_table(sheet, row, [r for r in self.signals if r["strategy"] == "round_levels" and wanted(r["kind"])])
        row = self.heading(sheet, row, "Backtest")
        self.statistics(sheet, row, "round_levels", wanted)

    def chart_patterns(self, sheet) -> None:
        row = self.heading(sheet, self.start(sheet, "Pattern recognition", "Head and shoulders and flags, found by fixed measurements.", (30, 16)),
                           "Patterns forming now, or finished in the last five trading days")
        row = self.table(sheet, row, ["Pattern", "Status", "Started", "Recognised", "Finished"], [
            [words(p["kind"]), p["status"], p["started"], p["recognised"], p["finished"]] for p in self.patterns],
            [None, None, *["dd mmm hh:mm"] * 3], [{"confirmed": UP, "failed": DOWN}.get(p["status"], NEUTRAL) for p in self.patterns])
        run = self.runs.get("chart_patterns")
        if run and run.patterns:
            row = self.heading(sheet, row, "Patterns in the backtest")
            row = self.table(sheet, row, ["Pattern", "Found", "Confirmed", "Failed", "Still open", "Hours to form"], [
                [words(p["kind"]), p["found"], p["confirmed"], p["failed"], p["open"], p["average_bars_to_form"]] for p in run.patterns],
                [None, "0", "0", "0", "0", "0.0"])
        row = self.heading(sheet, row, "What happened after confirmed patterns")
        self.statistics(sheet, row, "chart_patterns")

    def previous_day(self, sheet) -> None:
        row = self.start(sheet, "Previous day levels", "How price behaved at the high and low of the trading day before.")
        s, before, hours = self.s, self.market["previous_day"], range(self.first, len(self.s))
        if before and len(hours):
            row = self.heading(sheet, row, f"Today's hourly closes against {before['day']:%d %b}")
            begin, end = row + 1, row + len(hours)
            self.chart(sheet, (row, 9), "Today and the previous day's range", [
                {"name": label, "categories": [sheet.get_name(), begin, 0, end, 0], "values": [sheet.get_name(), begin, c, end, c],
                 "line": {"color": colour, "width": 2}}
                for label, c, colour in (("Close", 1, "#257DE0"), ("Previous high", 2, "#00B894"), ("Previous low", 3, "#F47230"))],
                number="#,##0", dates="hh:mm")
            row = self.table(sheet, row, ["Hour starting (IST)", "Close", "Previous high", "Previous low"],
                             [[s.ts[i], s.close[i], before["high"], before["low"]] for i in hours], ["hh:mm", *["#,##0.00"] * 3])
        row = self.heading(sheet, row, "Signals today")
        row = self.signal_table(sheet, row, self.today("previous_day"))
        row = self.heading(sheet, max(row, 22), "Backtest")
        self.statistics(sheet, row, "previous_day")

    def contracts(self, sheet, right: str) -> None:
        title = "call" if right == "CE" else "put"
        row = self.start(sheet, f"Options {right}", f"The at-the-money {title} and the nearest out-of-the-money {title}s, every 15 minutes.", (12, 10, 14))
        if not self.options:
            sheet.write(row, 0, "No options were recorded for this day.", self.style())
            return
        chosen = [c for c in self.options["contracts"] if c["right"] == right]
        rows = []
        for c in chosen:
            begin = row + 1 + len(rows)
            rows += [[f"{p['slot']:%H:%M}", c["strike"], c["label"], p["spot"], p["premium"], p["iv"], p["theta"], p["vega"], p["gamma"],
                      p["delta"], p["volume"], p["oi"], p["greeks_source"] or "none"] for p in c["points"]]
            self.option_rows[c["label"]] = (sheet.get_name(), begin, row + len(rows))
        self.table(sheet, row, ["Time (IST)", "Strike", "Option", "NIFTY", "Premium", "IV %", "Theta", "Vega", "Gamma", "Delta", "Volume",
                                "Open interest", "Greeks from"], rows,
                   ["@", "#,##0", None, "#,##0.00", "0.00", "0.0", "0.0", "0.00", "0.00000", "0.00", "#,##0", "#,##0", None])
        sheet.freeze_panes(row + 1, 0)
        sheet.autofilter(row, 0, row + len(rows), 12)
        for n, (label, column) in enumerate((("Premium", 4), ("Implied volatility %", 5), ("Volume so far", 10))):
            self.option_chart(sheet, (row + n * 16, 14), f"{label}, {right}", column, [c["label"] for c in chosen])

    def option_chart(self, sheet, cell, title: str, column: int, labels: list[str]) -> None:
        series = []
        for label in labels:
            if label in self.option_rows:
                name, begin, end = self.option_rows[label]
                line = {"color": COLOURS[label.split()[0]], "width": 2, **({"dash_type": "dash"} if label.endswith("PE") else {})}
                series.append({"name": label, "categories": [name, begin, 0, end, 0], "values": [name, begin, column, end, column], "line": line})
        if series:
            self.chart(sheet, cell, title, series)

    def greeks(self, sheet) -> None:
        row = self.start(sheet, "Greeks comparison", "Solid lines are calls and dashed lines are puts. Theta is rupees lost per day; vega is rupees "
                                                     "per point of IV.", (14, 10))
        if not self.options:
            sheet.write(row, 0, "No options were recorded for this day.", self.style())
            return
        contracts = self.options["contracts"]
        row = self.heading(sheet, row, "First and last values of the day")
        heads = [f"{g} {when}" for g in ("Theta", "Vega", "Gamma", "IV %") for when in ("first", "last")]
        begin = row + 1
        row = self.table(sheet, row, ["Option", "Strike", "Premium first", "Premium last", "Premium change %", *heads], [
            [c["label"], c["strike"], *(c["change"][k] for k in ("premium_first", "premium_last", "premium_percent")),
             *(c["change"][f"{g}_{when}"] for g in ("theta", "vega", "gamma", "iv") for when in ("first", "last"))] for c in contracts],
            [None, "#,##0", "0.00", "0.00", "+0.0;-0.0;0.0", "0.0", "0.0", "0.00", "0.00", "0.00000", "0.00000", "0.0", "0.0"])
        for sign, colour in ((">", UP), ("<", DOWN)):
            sheet.conditional_format(begin, 4, begin + len(contracts) - 1, 4, {"type": "cell", "criteria": sign, "value": 0,
                                                                               "format": self.book.add_format({"bg_color": colour})})
        sources = {p["greeks_source"] for c in contracts for p in c["points"]} - {None}
        sheet.write(row - 1, 0, "Greeks: " + {frozenset(["model"]): "estimated by the app's pricing model.", frozenset(["provider"]): "from the data provider."}
                    .get(frozenset(sources), "from more than one source; see the last column of the options sheets."), self.style(italic=True))
        row = self.heading(sheet, row + 1, f"Week to expiry on {self.options['expiry']:%d %b %Y}: daily averages")
        row = self.table(sheet, row, ["Day", "Days left", "Sideways", "ATM theta", "OTM theta", "ATM theta share %", "OTM theta share %", "ATM vega",
                                      "OTM vega", "ATM gamma", "OTM gamma", "ATM premium change %", "OTM premium change %"], [
            [f"{d['day']:%d %b}", d["days_to_expiry"], "yes" if d["sideways"] else "no", d["atm"]["theta"], d["otm"]["theta"], d["atm"]["theta_percent"],
             d["otm"]["theta_percent"], d["atm"]["vega"], d["otm"]["vega"], d["atm"]["gamma"], d["otm"]["gamma"],
             d["atm"]["premium_change_percent"], d["otm"]["premium_change_percent"]] for d in self.week],
            [None, "0", None, "0.0", "0.0", "0.0", "0.0", "0.00", "0.00", "0.00000", "0.00000", "0.0", "0.0"])
        labels = [c["label"] for c in contracts]
        for n, (title, column) in enumerate((("Theta", 6), ("Vega", 7), ("Gamma", 8), ("Premium", 4))):
            self.option_chart(sheet, (row + n // 2 * 16, n % 2 * 8), title, column, labels)

    def history(self, sheet) -> None:
        periods = {f"{r.period_start:%d %b %Y} to {r.period_end:%d %b %Y}" for r in self.runs.values()}
        row = self.start(sheet, "Historical performance", "Backtest from " + "; ".join(sorted(periods)) if periods else "", (30,))
        for name, run in self.runs.items():
            o = run.rules["outcome"]
            row = self.heading(sheet, row, STRATEGIES[name][0])
            sheet.write(row, 0, f"Target {o['target_percent']}%, stop {o['stop_percent']}%, window {o['window_bars']} hours, costs {o['cost_percent']}%."
                        + (f" The candles had {run.gaps} gaps." if run.gaps else ""), self.style(font_color="#555555"))
            begin = row + 2
            fields = ("signals", "successful", "failed", "success_rate", "chance_rate", "average_move", "average_best", "average_worst",
                      "average_bars", "volume_confirmed_rate", "success_rate_with_volume", "average_net")
            row = self.table(sheet, row + 1, ["Signal", "Total", "Successful", "Failed", "Success %", "By chance %", "Average move %", "Best move %",
                                              "Worst move %", "Hours to result", "Volume confirmed %", "Success with volume %", "Trade after costs %",
                                              "Compared with chance"],
                             [[words(k["kind"]), *(k[f] for f in fields), verdict(k)] for k in run.summary],
                             [None, "0", "0", "0", "0.0", "0.0", "0.00", "0.00", "0.00", "0.0", "0.0", "0.0", "0.00", None])
            if run.summary:
                self.highlight(sheet, begin, begin + len(run.summary) - 1, 12, 13)
        if not self.runs:
            sheet.write(row, 0, "There is no backtest yet.", self.style())

    def strategy_rows(self, sheet, row: int) -> int:
        rows = [(STRATEGIES[n][0], r.summary[0]) for n, r in self.runs.items() if r.summary]
        end = self.table(sheet, row, ["Strategy", "Signals", "Success %", "By chance %", "Average move %", "Best move %", "Worst move %", "Hours to result",
                                      "Trade after costs %", "Compared with chance"],
                         [[title, k["signals"], k["success_rate"], k["chance_rate"], k["average_move"], k["average_best"], k["average_worst"],
                           k["average_bars"], k["average_net"], verdict(k)] for title, k in rows],
                         [None, "0", "0.0", "0.0", "0.00", "0.00", "0.00", "0.0", "0.00", None])
        if rows:
            self.highlight(sheet, row + 1, row + len(rows), 8, 9)
        return end

    def comparison(self, sheet) -> None:
        row = self.start(sheet, "Strategy comparison", "\"By chance\" is the success rate of entering at every hour. A useful strategy must beat it.", (30,))
        count = sum(bool(r.summary) for r in self.runs.values())
        begin, end, name = row + 1, row + count, sheet.get_name()
        row = self.strategy_rows(sheet, row)
        if not count:
            return
        self.chart(sheet, (row, 0), "Success rate against chance, %", [
            {"name": label, "categories": [name, begin, 0, end, 0], "values": [name, begin, c, end, c], "fill": {"color": colour}, "gap": 80}
            for label, c, colour in (("Success", 2, "#257DE0"), ("By chance", 3, "#A9B4C0"))], kind="column", size=(560, 320), number="0", start_at_zero=True)
        self.chart(sheet, (row, 7), "Average trade after costs, %", [
            {"name": "Trade after costs", "categories": [name, begin, 0, end, 0], "values": [name, begin, 8, end, 8],
             "fill": {"color": "#257DE0"}, "gap": 80}], kind="column", size=(560, 320), number="0.00")
