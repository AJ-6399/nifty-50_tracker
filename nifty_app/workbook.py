"""What every Excel report is built from: styles, tables and charts."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import xlsxwriter

from .config import IST

UP, DOWN, NEUTRAL = "#D5F2EC", "#FBDADA", "#FFF0C7"               # cell colours
COLOURS = {"ATM": "#257DE0", "OTM1": "#F47230", "OTM2": "#00B894", "OTM3": "#F2A600"}  # one for each distance


class Workbook:
    """A report inherits from this and adds its own sheets."""
    subtitle = ""  # the second line of every sheet

    def open(self, path: Path) -> None:
        # Text such as "=1+1" must stay text, and an empty number must not break the file.
        self.book = xlsxwriter.Workbook(path, {"strings_to_formulas": False, "nan_inf_to_errors": True, "in_memory": True})
        self.styles = {}

    def describe(self, period: str, status: str, now: datetime) -> None:
        self.subtitle = f"{period}  |  {status}  |  created {now.astimezone(IST):%d %b %Y %H:%M} IST"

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
        sheet.write(1, 0, self.subtitle, self.style(font_color="#555555"))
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
            if dates == "dd mmm":  # one label for each day, which has seven hourly candles
                axis |= {"interval_unit": 7, "interval_tick": 7}
        chart.set_x_axis(axis)
        chart.set_y_axis({"num_font": {"size": 9}, "num_format": number, "major_gridlines": grid, "line": {"none": True},
                          **({"min": 0} if start_at_zero else {})})
        chart.set_legend({"position": "bottom"} if legend else {"none": True})

    def banner(self, sheet, row: int, text: str, good: bool) -> int:
        """One wide line that says whether the data is complete."""
        sheet.merge_range(row, 0, row, 7, text, self.style(bold=True, bg_color=UP if good else NEUTRAL, border=1, border_color="#CCCCCC",
                                                           text_wrap=True, valign="vcenter"))
        sheet.set_row(row, 20 * (1 + len(text) // 100))
        return row + 2

    def signs(self, sheet, begin: int, end: int, column: int) -> None:
        """Conditional formatting: green above zero, red below."""
        for sign, colour in ((">", UP), ("<", DOWN)):
            sheet.conditional_format(begin, column, end, column, {"type": "cell", "criteria": sign, "value": 0,
                                                                  "format": self.book.add_format({"bg_color": colour})})

    # Parts that both options reports use

    def option_changes(self, sheet, row: int, contracts: list[dict]) -> int:
        """The first and last values of the day for each option, and where the Greeks came from."""
        heads = [f"{g} {when}" for g in ("Theta", "Vega", "Gamma", "IV %") for when in ("first", "last")]
        begin = row + 1
        row = self.table(sheet, row, ["Option", "Strike", "Premium first", "Premium last", "Premium change %", *heads], [
            [c["label"], c["strike"], *(c["change"][k] for k in ("premium_first", "premium_last", "premium_percent")),
             *(c["change"][f"{g}_{when}"] for g in ("theta", "vega", "gamma", "iv") for when in ("first", "last"))] for c in contracts],
            [None, "#,##0", "0.00", "0.00", "+0.0;-0.0;0.0", "0.0", "0.0", "0.00", "0.00", "0.00000", "0.00000", "0.0", "0.0"])
        self.signs(sheet, begin, begin + len(contracts) - 1, 4)
        sources = {p["greeks_source"] for c in contracts for p in c["points"]} - {None}
        sheet.write(row - 1, 0, "Greeks: " + {frozenset(["model"]): "estimated by the app's pricing model.", frozenset(["provider"]): "from the data provider."}
                    .get(frozenset(sources), "from more than one source; see the last column of the prices."), self.style(italic=True))
        return row + 1
