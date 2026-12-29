from datetime import date, datetime, timedelta

import openpyxl
import pytest
from fastapi.testclient import TestClient

from nifty_app import db as database
from nifty_app.backtest import refresh, run
from nifty_app.config import IST, market_calendar, settings, strategy_rules
from nifty_app.db import OptionSnapshot
from nifty_app.loader import instrument_id, store
from nifty_app.overview import overview, verdict
from nifty_app.providers.base import Bar
from nifty_app.quality import expected_hours
from nifty_app.reports import create, saved
from nifty_app.web.app import app
from tests.test_backtest import walk
from tests.test_options import drift, record

CAL, RULES = market_calendar(), strategy_rules()
CONF = settings() | {"history": {"years": 0, "warmup_days": 60, "timeframes": ["1h", "1d"]}}
DAY = date(2026, 12, 22)  # a Tuesday, and an expiry day
NOW = datetime(2026, 12, 22, 15, 32, tzinfo=IST)
NO_CHART = ("Historical Performance", "Pattern Recognition")  # the test period is too short to contain patterns
SHEETS = ["Daily Summary", "Round Level Analysis", "100 MA Analysis", "Pattern Recognition", "Previous Day Levels",
          "Options CE", "Options PE", "Greeks Comparison", "Historical Performance", "Strategy Comparison"]


def fill(db, hours_today=7):
    """Five months of candles that end on DAY near 25,000."""
    days = [d for n in range(150, -1, -1) if CAL.session_kind(d := DAY - timedelta(days=n)) == "full"]
    prices = walk(len(days) * 7 + 1)
    prices = [p * 25000 / prices[-1] for p in prices]
    hourly, daily = [], []
    for n, day in enumerate(days):
        bars = []
        for h, clock in enumerate(expected_hours(CAL)[:hours_today if day == DAY else 7]):
            a, b = round(prices[n * 7 + h], 2), round(prices[n * 7 + h + 1], 2)
            bars.append(Bar(datetime.combine(day, datetime.strptime(clock, "%H:%M").time(), IST), a, max(a, b) + 9, min(a, b) - 9, b, 1000 + 10 * h))
        hourly += bars
        if len(bars) == 7:
            daily.append(Bar(datetime.combine(day, datetime.min.time(), IST), bars[0].open, max(b.high for b in bars), min(b.low for b in bars), bars[-1].close, 9000))
    for code in CONF["instruments"]:
        inst = instrument_id(db, code)
        store(db, inst, "1h", hourly, "test")
        store(db, inst, "1d", daily, "test")
    db.commit()
    return hourly, daily


@pytest.fixture
def full(db):
    fill(db)
    record(db, DAY - timedelta(days=1), drift(25000.0, 2))
    record(db, DAY, drift(25000.0, 1))
    run(db, CONF, RULES, CAL, now=NOW, allow_gaps=True)
    return db


def open_report(path):
    return openpyxl.load_workbook(path)


def cells(sheet):
    return [c.value for row in sheet.iter_rows() for c in row if c.value is not None]


# The Excel file

def test_final_report_has_the_ten_sheets_with_charts(full):
    book = open_report(create(full, CONF, RULES, CAL, now=NOW))
    assert book.sheetnames == SHEETS
    assert "FINAL" in book["Daily Summary"]["A2"].value and "22 Dec 2026" in book["Daily Summary"]["A2"].value
    for name in SHEETS:
        assert len(book[name]._charts) >= (0 if name in NO_CHART else 1), name
        assert not [v for v in cells(book[name]) if isinstance(v, str) and v.startswith("#")], name  # no Excel errors
    assert len(book["Daily Summary"]._charts) == 2 and len(book["Greeks Comparison"]._charts) == 4


def test_options_sheets_hold_every_observation(full):
    book = open_report(create(full, CONF, RULES, CAL, now=NOW))
    for right in ("CE", "PE"):
        rows = [r for r in book[f"Options {right}"].iter_rows(min_row=6, values_only=True) if r[0]]
        assert len(rows) == 4 * 26 and {r[2] for r in rows} == {f"{x} {right}" for x in ("ATM", "OTM1", "OTM2", "OTM3")}
        assert rows[0][0] == "09:15" and rows[25][0] == "15:30"
        assert {r[12] for r in rows} == {"model", "none"}  # at 15:30 the contracts have expired


def test_numbers_match_the_stored_backtest(full):
    book = open_report(create(full, CONF, RULES, CAL, now=NOW))
    [stored] = run(full, CONF, RULES, CAL, ["previous_day"], NOW, allow_gaps=True)
    rows = {r[0]: r for r in book["Strategy Comparison"].iter_rows(min_row=5, max_row=8, values_only=True)}
    line, total = rows["Previous day high and low"], stored.summary[0]
    assert (line[1], line[2]) == (total["signals"], pytest.approx(total["success_rate"]))


def test_report_is_provisional_until_the_day_is_complete(db):
    fill(db, hours_today=6)
    record(db, DAY, drift(25000.0, 1)[:25])  # up to 15:15
    path = create(db, CONF, RULES, CAL, now=NOW.replace(hour=15, minute=16))
    first = open_report(path)["Daily Summary"]
    assert path.name == "nifty-2026-12-22-provisional.xlsx" and "PROVISIONAL" in first["A2"].value
    assert "hourly candles after 14:15" in first["A5"].value and "option prices after 15:15" in first["A5"].value
    assert "There is no backtest yet." in cells(open_report(path)["Historical Performance"])
    fill(db)
    record(db, DAY, [None] * 25 + [25010.0], skip={f"{9 + (15 + 15 * n) // 60:02}:{(15 + 15 * n) % 60:02}" for n in range(25)})
    assert create(db, CONF, RULES, CAL, now=NOW).name == "nifty-2026-12-22-final.xlsx"
    assert [r["kind"] for r in saved()] == ["final"]  # the provisional one was replaced


def test_missing_options_keep_the_report_provisional(db):
    fill(db)
    path = create(db, CONF, RULES, CAL, now=NOW)
    assert "option prices" in open_report(path)["Daily Summary"]["A5"].value and "provisional" in path.name


def test_a_report_on_an_older_day_ignores_later_candles(full):
    day = DAY - timedelta(days=1)
    book = open_report(create(full, CONF, RULES, CAL, day=day, now=NOW))
    times = [v for v in cells(book["100 MA Analysis"]) if isinstance(v, datetime)]
    assert max(times).date() == day
    assert "21 Dec 2026 15:30" in cells(book["Daily Summary"])


def test_nothing_to_report(db):
    with pytest.raises(ValueError):
        create(db, CONF, RULES, CAL, now=NOW)
    fill(db)
    with pytest.raises(ValueError):
        create(db, CONF, RULES, CAL, day=date(2026, 12, 20), now=NOW)  # a Sunday


# Backtest refresh, verdict and overview

def test_refresh_runs_only_after_a_change(full):
    assert refresh(full, CONF, RULES, CAL, NOW) == []
    changed = RULES | {"previous_day": RULES["previous_day"] | {"cooldown_bars": 3}}
    assert [r.strategy for r in refresh(full, CONF, changed, CAL, NOW)] == ["previous_day"]


@pytest.mark.parametrize("signals, rate, expected", [
    (20, 90, "too few signals"), (100, 50, "could be luck"), (1000, 50, "above chance"), (1000, 30, "below chance"), (0, None, "too few signals")])
def test_verdict(signals, rate, expected):
    assert verdict({"signals": signals, "success_rate": rate, "chance_rate": 40}) == expected


def test_overview_matches_the_candles(db):
    hourly, daily = fill(db)
    m = overview(db, CONF, RULES, CAL)["market"]
    assert (m["price"], m["time"]) == (hourly[-1].close, NOW.replace(minute=30))
    assert m["change"] == pytest.approx(hourly[-1].close - daily[-2].close)
    assert (m["previous_day"]["high"], m["previous_day"]["low"]) == (daily[-2].high, daily[-2].low)
    assert m["ma"] == pytest.approx(sum(b.close for b in hourly[-100:]) / 100, abs=0.01)
    assert m["levels_below"][-1] <= m["price"] < m["levels_above"][0]


def test_overview_uses_a_newer_option_quote(db):
    fill(db, hours_today=5)  # last close at 14:15
    record(db, DAY, drift(25000.0, 1)[:25])
    m = overview(db, CONF, RULES, CAL)["market"]
    newest = db.query(OptionSnapshot).order_by(OptionSnapshot.captured_at.desc()).first()
    assert (m["price"], f"{m['time']:%H:%M}") == (newest.spot, "15:15")


# The web API

@pytest.fixture
def web(db, monkeypatch):
    from contextlib import nullcontext
    monkeypatch.setattr(database, "session", lambda: nullcontext(db))
    return TestClient(app)


def test_pages_work_without_data(web):
    assert web.get("/api/overview").json()["market"] is None
    assert web.get("/api/chart").json()["time"] == [] and web.get("/api/reports").json() == []
    assert web.get("/api/nothing").status_code == 404


def test_api_with_data(web, full):
    chart = web.get("/api/chart").json()
    assert len({len(v) for k, v in chart.items() if k != "volume_of"}) == 1 and chart["ma"][98] is None and chart["ma"][99]
    assert {r["strategy"] for r in web.get("/api/backtests").json()} == {"round_levels", "chart_patterns", "previous_day"}
    assert len(web.get("/api/overview").json()["options"]["contracts"]) == 8


def test_only_reports_can_be_downloaded(web, full, tmp_path):
    name = create(full, CONF, RULES, CAL, now=NOW).name
    answer = web.get(f"/api/reports/{name}")
    assert answer.status_code == 200 and answer.content[:2] == b"PK"  # an Excel file is a zip archive
    for bad in ("..%2f..%2f.env", "nifty-2020-01-01-final.xlsx", "nifty-2026-12-22-final.part"):
        assert web.get(f"/api/reports/{bad}").status_code == 404
