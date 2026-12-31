import json
from collections import Counter
from contextlib import nullcontext
from datetime import date, datetime, time, timedelta
from functools import cache

import httpx
import pytest
from sqlalchemy import func, select

from nifty_app.config import IST, market_calendar, settings, strategy_rules
from nifty_app.daily import DailyJob
from nifty_app.db import Candle, FetchRun, OptionContract, OptionSnapshot
from nifty_app.options import day_report
from nifty_app.providers.angel_one import AngelOneProvider
from nifty_app.providers.base import Bar
from nifty_app.recorder import at_slots, choose, slots
from nifty_app.reports import saved
from nifty_app.status import option_days

CAL, CONF, RULES = market_calendar(), settings(), strategy_rules()
CRED = {"ANGEL_API_KEY": "key", "ANGEL_CLIENT_CODE": "A1", "ANGEL_PIN": "1234", "ANGEL_TOTP_SECRET": "JBSWY3DPEHPK3PXP" * 2}
CONF = CONF | {"history": CONF["history"] | {"years": 0, "warmup_days": 10}}  # little to download, so tests are quick
EXPIRIES = ["29DEC2026", "05JAN2027", "12JAN2027"]
MINUTES = {"FIFTEEN_MINUTE": 15, "ONE_HOUR": 60}
MONDAY, TUESDAY = date(2026, 12, 28), date(2026, 12, 29)  # Tuesday is an expiry day


@cache
def at(day, clock):
    return datetime.combine(day, time.fromisoformat(clock), IST)


class FakeAngel:
    """Answers in Angel One's format. NIFTY rises 1 point a minute from 26,000 each morning."""

    def __init__(self, now):
        self.now, self.pin_ok, self.logins, self.calls = now, True, 0, []
        self.dormant, self.broken, self.candle_delay, self.oi_down, self.greeks_down = False, 0, timedelta(0), False, False
        self.greeks_expiry = None
        self.contracts = {}
        for e in EXPIRIES:
            for k in range(25000, 27501, 50):
                for r in ("CE", "PE"):
                    token = str(40000 + len(self.contracts))
                    self.contracts[token] = dict(token=token, symbol=f"NIFTY{e[:5]}{e[-2:]}{k}{r}", name="NIFTY", expiry=e, strike=f"{k * 100}.000000",
                                                 lotsize="65", instrumenttype="OPTIDX", exch_seg="NFO")

    def index(self, t):
        return 26000 + (t - at(t.date(), "09:15")).total_seconds() / 60

    @cache
    def value(self, token, t):
        if token not in self.contracts:
            return self.index(t)
        c = self.contracts[token]
        gap = (self.index(t) - float(c["strike"]) / 100) * (1 if c["symbol"].endswith("CE") else -1)
        return max(gap, 0) + 80

    def __call__(self, request):
        path = request.url.path
        ok = lambda data: httpx.Response(200, json={"status": True, "data": data})
        if path.endswith("ScripMaster.json"):
            assert not request.headers["x-privatekey"]  # the key is not sent to the public file
            other = dict(token="1", symbol="BANKNIFTY29DEC2650000CE", name="BANKNIFTY", expiry="29DEC2026", strike="5000000.0",
                         lotsize="30", instrumenttype="OPTIDX", exch_seg="NFO")
            live = [c for c in self.contracts.values() if datetime.strptime(c["expiry"].title(), "%d%b%Y").date() >= self.now.date()]
            return httpx.Response(200, json=[other, *live])
        body = json.loads(request.content)
        if path.endswith("loginByPassword"):
            self.logins += 1
            return ok({"jwtToken": "j"}) if self.pin_ok else httpx.Response(200, json={"status": False, "message": "Invalid PIN"})
        self.calls.append((self.now, path.rsplit("/", 1)[-1], body))
        if self.dormant:
            return httpx.Response(200, json={"status": False, "message": "Your demat account is dormant", "errorcode": "AB2000"})
        if path.endswith("searchScrip"):
            return ok([{"tradingsymbol": "NIFTYBEES-EQ", "symboltoken": "10576"}])
        if path.endswith("optionGreek"):
            if self.greeks_down:
                return httpx.Response(200, json={"status": False, "message": "No Data Available", "errorcode": "AB9019"})
            return ok([dict(expiry=self.greeks_expiry or body["expirydate"], strikePrice=f"{k}.0", optionType=r, delta="0.49", gamma="0.0008",
                            theta="-14.2", vega="12.1", impliedVolatility="13.4") for k in range(25000, 27501, 50) for r in ("CE", "PE")])
        if path.endswith("quote/"):
            [(_, tokens)] = body["exchangeTokens"].items()
            assert len(tokens) <= 50
            feed = min(self.now, at(self.now.date(), "15:30"))
            return ok({"fetched": [dict(symbolToken=t, ltp=self.value(t, feed), tradeVolume=5000, opnInterest=7000, exchFeedTime=feed.strftime("%d-%b-%Y %H:%M:%S"),
                                        depth={"buy": [{"price": 79.9}], "sell": [{"price": 0}]}) for t in tokens]})
        if self.broken and body["symboltoken"] in self.contracts:
            self.broken -= 1
            return httpx.Response(500, text="down")
        bars = self.bars(body)
        if path.endswith("getOIData"):
            return ok([] if self.oi_down else [{"time": b[0], "oi": 1000 + i} for i, b in enumerate(bars)])
        return ok(bars or None)

    def bars(self, body):
        start, end = (datetime.strptime(body[k], "%Y-%m-%d %H:%M").replace(tzinfo=IST) for k in ("fromdate", "todate"))
        out, day, token = [], start.date(), body["symboltoken"]
        while day <= end.date():
            if CAL.session_kind(day):
                if body["interval"] == "ONE_DAY":
                    out.append([at(day, "00:00").isoformat(), 26000, 26375, 26000, 26375, 9000])
                else:
                    t, step, close = at(day, "09:15"), timedelta(minutes=MINUTES[body["interval"]]), at(day, "15:30")
                    while t < close:
                        a, b = self.value(token, t), self.value(token, min(t + step, close))
                        if t <= end and min(t + step, close) + self.candle_delay <= self.now:
                            out.append([t.isoformat(), a, max(a, b), min(a, b), b, 100])
                        t += step
            day += timedelta(days=1)
        return out


def build(db, now):
    fake = FakeAngel(now)
    provider = AngelOneProvider(CONF["angel_one"], CRED, httpx.MockTransport(fake), sleep=lambda s: None)

    def sleep(seconds):
        fake.now += timedelta(seconds=seconds)
    return fake, DailyJob(provider, CONF, RULES, CAL, lambda: nullcontext(db), now=lambda: fake.now, sleep=sleep)


class Stop(Exception):
    pass


def run_until(fake, job, end):
    sleep = job.sleep

    def stop(seconds):
        if fake.now >= end:
            raise Stop
        sleep(seconds)
    job.sleep = stop
    with pytest.raises(Stop):
        job.run_forever()
    job.sleep = sleep


def saved_times(db, day, source=None):
    q = select(OptionSnapshot.slot).distinct().order_by(OptionSnapshot.slot).where(
        OptionSnapshot.slot.between(at(day, "00:00"), at(day, "23:59")))
    return [f"{t.astimezone(IST):%H:%M}" for t in db.scalars(q.where(OptionSnapshot.source == source) if source else q)]


# Candles to fixed times

def test_candles_become_prices_at_fixed_times():
    bars = [Bar(at(MONDAY, "09:15"), 100, 105, 99, 104, 10), Bar(at(MONDAY, "09:30"), 104, 110, 103, 108, 20)]
    assert at_slots(bars, timedelta(minutes=15), CAL) == {
        at(MONDAY, "09:15"): (100, 0), at(MONDAY, "09:30"): (104, 10), at(MONDAY, "09:45"): (108, 30)}


def test_strikes_cover_the_whole_range_of_the_day(db):
    fake, job = build(db, at(MONDAY, "16:00"))
    chosen = choose(job.provider.option_contracts("NIFTY"), 26000, 26375, MONDAY, 2, 5)
    assert {c.expiry for c in chosen} == {TUESDAY, date(2027, 1, 5)}
    assert (min(c.strike for c in chosen), max(c.strike for c in chosen)) in [(25750, 26600), (25750, 26650)]


# One fetch

def test_one_fetch_near_the_close_covers_the_whole_day(db):
    fake, job = build(db, at(MONDAY, "15:31"))
    report = job.run()
    assert saved_times(db, MONDAY) == [f"{s:%H:%M}" for s in slots(MONDAY, CAL, 15)]
    assert saved_times(db, MONDAY, "live") == ["15:30"]
    assert report[0].startswith("Now: ") and "with Greeks" in report[0]
    c = db.scalar(select(OptionContract).where(OptionContract.expiry == TUESDAY, OptionContract.strike == 26000, OptionContract.right == "CE"))
    row = db.scalar(select(OptionSnapshot).where(OptionSnapshot.contract_id == c.id, OptionSnapshot.slot == at(MONDAY, "10:00")))
    assert (row.spot, row.ltp, row.volume, row.greeks_source, row.source) == (26045, 125, 300, None, "candle") and row.oi >= 1000
    assert db.scalar(select(func.count()).select_from(Candle)) > 50  # the hourly and daily candles came too


def test_first_fetch_also_brings_the_earlier_days(db):
    fake, job = build(db, at(MONDAY, "15:31"))
    job.run()
    assert [str(d["day"]) for d in option_days(db)] == ["2026-12-28", "2026-12-24", "2026-12-23", "2026-12-22", "2026-12-21"]


def test_day_report_uses_estimates_from_the_fetched_prices(db):
    fake, job = build(db, at(MONDAY, "15:31"))
    job.run()
    r = day_report(db, MONDAY, CONF, CAL)
    assert r["missing_times"] == [] and len(r["contracts"]) == 8
    assert {p["greeks_source"] for c in r["contracts"] for p in c["points"]} <= {"model", None}
    assert r["model_check"]["compared"] >= 1  # the live values at the close are compared with the estimates


def test_open_interest_and_greeks_are_optional(db):
    fake, job = build(db, at(MONDAY, "15:31"))
    fake.oi_down = fake.greeks_down = True
    job.run()
    assert len(saved_times(db, MONDAY)) == 26


def test_greeks_of_another_expiry_are_not_used(db):
    fake, job = build(db, at(MONDAY, "15:31"))
    fake.greeks_expiry = "05JAN2027"
    job.run()
    got = db.scalars(select(OptionContract.expiry).join(OptionSnapshot).where(OptionSnapshot.greeks_source == "provider").distinct())
    assert list(got) == [date(2027, 1, 5)]


def test_live_prices_are_not_replaced_and_a_repeat_changes_nothing(db):
    fake, job = build(db, at(MONDAY, "15:15:20"))
    job.run()
    fake.now = at(MONDAY, "15:31")
    job.run()
    assert saved_times(db, MONDAY, "live") == ["15:15", "15:30"]
    count = db.scalar(select(func.count()).select_from(OptionSnapshot))
    fake.now = at(MONDAY, "17:00")
    assert "Options: already complete" in job.run()
    assert db.scalar(select(func.count()).select_from(OptionSnapshot)) == count


# The schedule

def test_runs_twice_a_day_and_sleeps_in_between(db):
    fake, job = build(db, at(MONDAY, "15:10"))
    db.add(FetchRun(started_at=at(date(2026, 12, 24), "15:31"), source="t", instrument="NIFTY options", timeframe="15m", status="ok"))
    db.commit()
    run_until(fake, job, at(TUESDAY, "15:20"))
    assert sorted({f"{t:%d %H:%M}" for t, *_ in fake.calls}) == ["28 15:15", "28 15:31", "29 15:15"]
    assert len(saved_times(db, MONDAY)) == 26 and saved_times(db, TUESDAY)[-1] == "15:15"


def test_catches_up_after_the_computer_was_off(db):
    fake, job = build(db, at(date(2026, 12, 23), "15:31"))
    job.run()
    fake.now = at(date(2026, 12, 29), "10:05")  # off over the 24th, a holiday, a weekend and Monday's close
    run_until(fake, job, at(TUESDAY, "10:10"))
    assert len(saved_times(db, date(2026, 12, 24))) == len(saved_times(db, MONDAY)) == 26
    assert saved_times(db, date(2026, 12, 25)) == []
    first = min(b["fromdate"] for t, name, b in fake.calls if name == "getCandleData" and t.hour == 10 and b["interval"] == "FIFTEEN_MINUTE")
    assert first.startswith("2026-12-24")  # days that were complete are not fetched again


def test_waits_for_a_late_last_candle(db):
    fake, job = build(db, at(MONDAY, "15:30:30"))
    fake.candle_delay = timedelta(minutes=3)
    run_until(fake, job, at(MONDAY, "15:45"))
    assert len(saved_times(db, MONDAY, "candle")) == 26
    assert db.scalars(select(FetchRun.status).where(FetchRun.instrument == "NIFTY options").order_by(FetchRun.id)).all()[-1] == "ok"
    assert "failed" in db.scalars(select(FetchRun.status).where(FetchRun.instrument == "NIFTY options")).all()


def test_a_failure_is_tried_again(db):
    fake, job = build(db, at(MONDAY, "15:31"))
    fake.broken = 5  # one candle request, with all of its own retries
    run_until(fake, job, at(MONDAY, "15:40"))
    assert len(saved_times(db, MONDAY)) == 26


def candle_requests(fake):
    """How often the 15-minute candles of each option were asked for."""
    return Counter(b["symboltoken"] for _, name, b in fake.calls
                   if name == "getCandleData" and b["interval"] == "FIFTEEN_MINUTE" and b["symboltoken"] in fake.contracts)


def test_continues_where_a_refused_fetch_stopped(db):
    fake, job = build(db, at(MONDAY, "15:31"))
    job.provider._http._transport = httpx.MockTransport(lambda r: (  # refuses everything for a while after 60 requests
        httpx.Response(403, text="Access denied because of exceeding access rate")
        if len(fake.calls) >= 60 and fake.now < at(MONDAY, "15:33") else fake(r)))
    run_until(fake, job, at(MONDAY, "15:50"))
    assert len(saved_times(db, MONDAY)) == 26 and reports()[0] == ("2026-12-28", "final")
    asked = candle_requests(fake)
    assert len(asked) > 50 and max(asked.values()) == 1  # nothing was fetched twice


def test_the_final_fetch_asks_only_for_what_is_missing(db):
    fake, job = build(db, at(MONDAY, "15:15:20"))
    job.run()
    before, fake.calls, fake.now = len(candle_requests(fake)), [], at(MONDAY, "15:31")
    job.run()
    assert len(candle_requests(fake)) < before / 2 and len(saved_times(db, MONDAY)) == 26
    short = db.execute(select(OptionSnapshot.contract_id).where(OptionSnapshot.slot >= at(MONDAY, "00:00"))
                       .group_by(OptionSnapshot.contract_id).having(func.count() != 26)).all()
    assert short == []


def test_refused_open_interest_does_not_hold_up_the_prices(db):
    fake, job = build(db, at(MONDAY, "15:31"))
    refused = []
    job.provider._http._transport = httpx.MockTransport(lambda r: (
        refused.append(r) or httpx.Response(403, text="exceeding access rate") if r.url.path.endswith("getOIData") else fake(r)))
    job.run()
    assert len(saved_times(db, MONDAY)) == 26 and len(refused) == 9  # three options, three requests each


@pytest.mark.parametrize("problem", ["login", "dormant"])
def test_account_problems_are_not_repeated(db, problem):
    fake, job = build(db, at(MONDAY, "15:14"))
    fake.pin_ok, fake.dormant = problem != "login", problem == "dormant"
    run_until(fake, job, at(TUESDAY, "09:00"))
    tries = fake.logins if problem == "login" else len(fake.calls)
    assert tries == 3  # once at the start, then once for each of the two planned fetches


def test_slot_times():
    day = [f"{s:%H:%M}" for s in slots(TUESDAY, CAL, 15)]
    assert (day[0], day[1], day[-1], len(day)) == ("09:15", "09:30", "15:30", 26)
    assert slots(date(2026, 12, 25), CAL, 15) == []


# Reports

def reports():
    return [(r["day"], r["kind"]) for r in saved() if (r["subject"], r["period"]) == ("nifty", "day")]


def test_reports_are_provisional_then_final(db):
    fake, job = build(db, at(MONDAY, "15:15:05"))
    job.run()
    assert reports()[0] == ("2026-12-28", "provisional")
    fake.now = at(MONDAY, "15:31")
    report = job.run()
    assert reports()[0] == ("2026-12-28", "final") and "Report: nifty-2026-12-28-final.xlsx" in report


def test_reports_are_made_for_days_that_were_missed(db):
    fake, job = build(db, at(TUESDAY, "10:05"))
    job.run()
    assert reports()[0] == ("2026-12-28", "final")  # and none yet for today, which has just begun


def test_each_fetch_writes_daily_and_weekly_reports(db):
    fake, job = build(db, at(MONDAY, "15:31"))
    job.run()
    names = {r["name"] for r in saved()}
    assert {"nifty-2026-12-28-final.xlsx", "nifty-options-2026-12-28-final.xlsx",
            "nifty-week-2026-12-29-provisional.xlsx", "nifty-options-week-2026-12-29-provisional.xlsx"} <= names
    fake.now = at(TUESDAY, "15:31")  # the expiry day ends the week
    job.run()
    assert {(r["subject"], r["kind"]) for r in saved() if (r["period"], r["day"]) == ("week", "2026-12-29")} == {("nifty", "final"), ("options", "final")}


def test_a_failed_report_does_not_fail_the_fetch(db, monkeypatch):
    fake, job = build(db, at(MONDAY, "15:31"))
    monkeypatch.setattr("nifty_app.daily.create", lambda *a, **k: 1 / 0)
    run_until(fake, job, at(MONDAY, "15:50"))
    assert len(saved_times(db, MONDAY)) == 26 and len([c for c in fake.calls if c[1] == "optionGreek"]) <= 2
