from datetime import date, datetime

import pytest

from nifty_app.config import IST, market_calendar, settings
from nifty_app.daily import write_reports
from nifty_app.options import week_days, week_of
from nifty_app.options_report import PRICES, create_options, create_options_week, peaks
from nifty_app.reports import saved
from nifty_app.week_report import create_week
from tests.test_options import drift, record
from tests.test_reports import CONF, RULES, cells, fill, open_report

CAL = market_calendar()
WEEK = [date(2026, 12, d) for d in (16, 17, 18, 21, 22)]  # Wednesday to the expiry on Tuesday
EXPIRY = WEEK[-1]
AFTER = datetime(2026, 12, 22, 15, 32, tzinfo=IST)


def record_week(db, days=WEEK, last_hours=26):
    for n, day in enumerate(days):
        record(db, day, drift(25000.0, n)[:last_hours if day == days[-1] else 26])


def at_close(day):
    return datetime(day.year, day.month, day.day, 15, 32, tzinfo=IST)


# Which days belong together

def test_a_week_runs_from_the_day_after_one_expiry_to_the_next():
    assert week_days(EXPIRY, {}, settings(), CAL) == WEEK
    assert week_days(date(2026, 11, 23), {}, settings(), CAL)[-1] == date(2026, 11, 23)  # the 24th is a holiday
    assert week_days(date(2026, 12, 1), {}, settings(), CAL)[0] == date(2026, 11, 25)    # so the next week begins after it


def test_the_recorded_expiry_wins_over_the_weekday_rule():
    monday = date(2026, 12, 21)
    assert week_of(monday, {}, settings(), CAL) == EXPIRY
    assert week_of(monday, {monday: monday}, settings(), CAL) == monday


# Options, day by day

def test_the_daily_report_holds_every_day_of_the_week_so_far(db):
    record_week(db)
    book = open_report(create_options(db, CONF, CAL, WEEK[2], at_close(WEEK[2])))
    assert book.sheetnames == ["Summary", "Fri 18 Dec", "Thu 17 Dec", "Wed 16 Dec", PRICES]  # later days stay out
    for name in book.sheetnames[1:-1]:
        assert len(book[name]._charts) == 16  # eight measures, for calls and for puts
        assert not [v for v in cells(book[name]) if isinstance(v, str) and v.startswith("#")]
    assert "FINAL" in book["Summary"]["A2"].value and "18 Dec 2026" in book["Summary"]["A2"].value


def test_each_chart_shows_the_prices_of_its_own_day(db):
    record_week(db)
    book = open_report(create_options(db, CONF, CAL, EXPIRY, AFTER))
    prices = book[PRICES]
    for sheet, day in (("Wed 16 Dec", WEEK[0]), ("Tue 22 Dec", EXPIRY)):
        for series in book[sheet]._charts[0].series:
            first, last = (int(x.split("$")[-1]) for x in series.val.numRef.f.split("!")[1].split(":"))
            assert last - first == 25
            assert {prices.cell(r, 1).value.date() for r in range(first, last + 1)} == {day}
            assert len({prices.cell(r, 3).value for r in range(first, last + 1)}) == 1
            assert (prices.cell(first, 2).value, prices.cell(last, 2).value) == ("09:15", "15:30")


def test_peaks_are_the_extremes():
    def option(label, *gammas):
        return {"label": label, "strike": 1, "points": [dict.fromkeys(("theta", "vega", "iv", "premium", "oi")) | {"gamma": g} for g in gammas]}
    [(title, contract, point, key)] = peaks([option("ATM CE", 0.1, None), option("ATM PE", 0.2, 0.3)])
    assert (title, contract["label"], point["gamma"], key) == ("Highest gamma", "ATM PE", 0.3, "gamma")
    assert peaks([option("ATM CE", None)]) == []


def test_an_unfinished_day_is_provisional_and_then_replaced(db):
    record_week(db, last_hours=25)
    path = create_options(db, CONF, CAL, EXPIRY, AFTER.replace(minute=16))
    assert path.name == "nifty-options-2026-12-22-provisional.xlsx"
    assert "option prices after 15:15" in open_report(path)["Summary"]["A5"].value
    record(db, EXPIRY, [None] * 25 + [25010.0], skip={f"{9 + (15 + 15 * n) // 60:02}:{(15 + 15 * n) % 60:02}" for n in range(25)})
    create_options(db, CONF, CAL, EXPIRY, AFTER)
    assert [r["name"] for r in saved()] == ["nifty-options-2026-12-22-final.xlsx"]


def test_no_options_no_report(db):
    with pytest.raises(ValueError):
        create_options(db, CONF, CAL, EXPIRY, AFTER)
    with pytest.raises(ValueError):
        create_options_week(db, CONF, CAL, EXPIRY, AFTER)
    with pytest.raises(ValueError):
        create_week(db, CONF, RULES, CAL, EXPIRY, AFTER)


# The weeks

def test_the_options_week_names_days_that_are_missing(db):
    record_week(db, [WEEK[0], WEEK[2]])
    path = create_options_week(db, CONF, CAL, EXPIRY, at_close(WEEK[2]))
    book = open_report(path)
    assert path.name == "nifty-options-week-2026-12-22-provisional.xlsx"
    assert book.sheetnames == ["Summary", "Wed 16 Dec", "Fri 18 Dec", PRICES]
    text = book["Summary"]["A5"].value
    assert "SO FAR" in text and "Not recorded: Thu 17 Dec." in text


def test_the_nifty_week_matches_the_candles(db):
    _, daily = fill(db)
    path = create_week(db, CONF, RULES, CAL, EXPIRY, AFTER)
    book = open_report(path)
    assert path.name == "nifty-week-2026-12-22-final.xlsx" and len(book["Weekly Summary"]._charts) == 4
    rows = list(book["Weekly Summary"].iter_rows(values_only=True))
    total = next(r for r in rows if r[0] == "Whole week")
    bars = daily[-5:]
    assert total[1:6] == pytest.approx((daily[-6].close, bars[0].open, max(b.high for b in bars), min(b.low for b in bars), bars[-1].close))
    assert [r[0] for r in rows if r[0] in {f"{d:%a %d %b}" for d in WEEK}] == [f"{d:%a %d %b}" for d in WEEK]
    times = [v for v in cells(book["100 MA Analysis"]) if isinstance(v, datetime)]
    assert {t.date() for t in times} == set(WEEK)


def test_the_nifty_week_is_open_until_the_expiry_day_is_complete(db):
    fill(db, hours_today=6)
    path = create_week(db, CONF, RULES, CAL, EXPIRY, AFTER.replace(minute=16))
    assert "provisional" in path.name and "SO FAR" in open_report(path)["Weekly Summary"]["A5"].value
    fill(db)
    create_week(db, CONF, RULES, CAL, EXPIRY, AFTER)
    assert [r["kind"] for r in saved()] == ["final"]


def test_all_reports_are_written_once(db):
    fill(db)
    record_week(db)
    names = write_reports(db, CONF, RULES, CAL, WEEK, AFTER)
    assert len(names) == 5 + 5 + 2 and all("final" in n for n in names)
    assert {(r["subject"], r["period"]) for r in saved()} == {("nifty", "day"), ("options", "day"), ("nifty", "week"), ("options", "week")}
    assert write_reports(db, CONF, RULES, CAL, WEEK, AFTER) == []
    assert len(write_reports(db, CONF, RULES, CAL, [EXPIRY], AFTER, again=True)) == 4
