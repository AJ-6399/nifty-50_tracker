import json
import re
from contextlib import nullcontext
from datetime import date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select

from nifty_app.config import IST, market_calendar, settings
from nifty_app.db import OptionContract, OptionSnapshot
from nifty_app.providers.angel_one import AngelOneProvider
from nifty_app.providers.base import AccountError
from nifty_app.recorder import Recorder, slots
from nifty_app.status import option_days

CAL, CONF = market_calendar(), settings()
CRED = {"ANGEL_API_KEY": "key", "ANGEL_CLIENT_CODE": "A1", "ANGEL_PIN": "1234", "ANGEL_TOTP_SECRET": "JBSWY3DPEHPK3PXP" * 2}
TUESDAY = datetime(2026, 12, 29, 9, 15, 10, tzinfo=IST)
EXPIRIES = ["22DEC2026", "29DEC2026", "05JAN2027", "12JAN2027"]


class FakeOptions:
    """Answers quotes, Greeks and the contract list in Angel One's format."""

    def __init__(self):
        self.now, self.spot, self.feed_age = TUESDAY, 26020.0, timedelta(0)
        self.greeks_expiry, self.greeks_down, self.pin_ok, self.logins, self.lists = None, False, True, 0, 0
        self.batches = []
        self.contracts = {}
        for e in EXPIRIES:
            for k in range(24000, 28001, 50):
                for r in ("CE", "PE"):
                    token = str(40000 + len(self.contracts))
                    self.contracts[token] = dict(
                        token=token, symbol=f"NIFTY{e[:5]}{e[-2:]}{k}{r}", name="NIFTY", expiry=e, strike=f"{k * 100}.000000",
                        lotsize="65", instrumenttype="OPTIDX", exch_seg="NFO", tick_size="5.000000")

    def __call__(self, request):
        path = request.url.path
        if path.endswith("ScripMaster.json"):
            assert not request.headers["x-privatekey"]  # the key is not sent to the public file
            self.lists += 1
            other = dict(token="1", symbol="BANKNIFTY29DEC2650000CE", name="BANKNIFTY", expiry="29DEC2026", strike="5000000.0",
                         lotsize="30", instrumenttype="OPTIDX", exch_seg="NFO")
            stock = dict(token="2", symbol="SBIN-EQ", name="SBIN", expiry="", strike="-1.0", lotsize="1", instrumenttype="", exch_seg="NSE")
            return httpx.Response(200, json=[other, stock, *self.contracts.values()])
        body = json.loads(request.content)
        if path.endswith("loginByPassword"):
            self.logins += 1
            return httpx.Response(200, json={"status": True, "data": {"jwtToken": "j"}} if self.pin_ok else
                                  {"status": False, "message": "Invalid PIN", "errorcode": "AB1007"})
        if path.endswith("optionGreek"):
            if self.greeks_down:
                return httpx.Response(200, json={"status": False, "message": "No Data Available", "errorcode": "AB9019", "data": None})
            e = self.greeks_expiry or body["expirydate"]
            return httpx.Response(200, json={"status": True, "data": [
                dict(name="NIFTY", expiry=e, strikePrice=f"{k}.000000", optionType=r, delta="0.49", gamma="0.0008", theta="-14.2",
                     vega="12.1", impliedVolatility="13.4", tradeVolume="100.00") for k in range(24000, 28001, 50) for r in ("CE", "PE")]})
        [(exchange, tokens)] = body["exchangeTokens"].items()
        self.batches.append(len(tokens))
        feed = (self.now - self.feed_age).strftime("%d-%b-%Y %H:%M:%S")
        return httpx.Response(200, json={"status": True, "data": {"unfetched": [], "fetched": [
            dict(exchange=exchange, tradingSymbol="x", symbolToken=t, ltp=self.spot if exchange == "NSE" else 101.5, tradeVolume=5000,
                 opnInterest=7000, exchFeedTime=feed,
                 depth={"buy": [{"price": 101.4, "quantity": 65}], "sell": [{"price": 0, "quantity": 0}]}) for t in tokens]}})


@pytest.fixture
def fake():
    return FakeOptions()


@pytest.fixture
def rec(db, fake):
    provider = AngelOneProvider(CONF["angel_one"], CRED, httpx.MockTransport(fake), sleep=lambda s: None)

    def sleep(seconds):
        fake.now += timedelta(seconds=seconds)
    return Recorder(provider, CONF, CAL, lambda: nullcontext(db), now=lambda: fake.now, sleep=sleep)


def saved(db, slot=None):
    q = select(OptionContract.expiry, OptionContract.strike, OptionContract.right).join(OptionSnapshot)
    return set(tuple(r) for r in db.execute(q.where(OptionSnapshot.slot == slot) if slot else q).all())


def test_saves_nearest_expiries_around_the_money(db, fake, rec):
    assert "84 of 84 contracts, 84 with Greeks" in rec.record_now()
    rows = saved(db)
    assert {e for e, *_ in rows} == {date(2026, 12, 29), date(2027, 1, 5)}
    assert {k for _, k, _ in rows} == {float(k) for k in range(25500, 26501, 50)}
    s = db.scalars(select(OptionSnapshot)).first()
    assert (s.ltp, s.bid, s.ask, s.oi, s.volume, s.iv, s.theta, s.greeks_source) == (101.5, 101.4, None, 7000, 5000, 13.4, -14.2, "provider")
    assert s.slot == TUESDAY.replace(second=0) and s.raw["quote"]["opnInterest"] == 7000 and "depth" not in s.raw["quote"]
    assert max(fake.batches) <= 50


def test_contracts_stay_after_the_price_moves(db, fake, rec):
    rec.record_now()
    before = saved(db)
    fake.now += timedelta(minutes=15)
    fake.spot = 26400.0
    rec.record_now()
    later = saved(db, fake.now.replace(second=0))
    assert before < later and max(k for _, k, _ in later) == 26900
    assert fake.lists == 1


def test_same_slot_is_saved_once(db, rec):
    rec.record_now()
    rec.record_now()
    assert db.scalar(select(func.count()).select_from(OptionSnapshot)) == 84


def test_greeks_for_the_wrong_expiry_are_not_used(db, fake, rec):
    fake.greeks_expiry = "05JAN2027"
    assert "84 contracts, 42 with Greeks" in rec.record_now()
    assert set(db.scalars(select(OptionContract.expiry).join(OptionSnapshot).where(OptionSnapshot.greeks_source.is_not(None)))) == {date(2027, 1, 5)}


def test_prices_are_saved_without_greeks(db, fake, rec):
    fake.greeks_down = True
    assert "84 of 84 contracts, 0 with Greeks" in rec.record_now()


def test_closed_market_saves_nothing(db, fake, rec):
    fake.feed_age = timedelta(days=1)
    assert "market looks closed" in rec.record_now()
    fake.now, fake.feed_age = TUESDAY.replace(hour=22), timedelta(hours=6, minutes=30)
    assert re.search("market is closed, so nothing was saved.*84 of 84", rec.record_now())
    assert not saved(db)


class Stop(Exception):
    pass


def run_until(rec, fake, end):
    sleep = rec.sleep

    def stop(seconds):
        if fake.now >= end:
            raise Stop
        sleep(seconds)
    rec.sleep = stop
    with pytest.raises(Stop):
        rec.run_forever()


def test_runs_through_the_day_and_past_the_holiday(db, fake, rec):
    fake.now = datetime(2026, 12, 24, 15, 0, 0, tzinfo=IST)  # Thursday; Friday is Christmas
    run_until(rec, fake, datetime(2026, 12, 28, 9, 31, tzinfo=IST))
    got = [s.astimezone(IST).strftime("%d %H:%M") for s in db.scalars(select(OptionSnapshot.slot).distinct().order_by(OptionSnapshot.slot))]
    assert got == ["24 15:00", "24 15:15", "24 15:30", "28 09:15", "28 09:30"]
    assert [(str(d["day"]), d["slots"]) for d in option_days(db)] == [("2026-12-28", 2), ("2026-12-24", 3)]


def test_failed_login_stops_for_the_day(fake, rec):
    fake.pin_ok = False
    run_until(rec, fake, TUESDAY.replace(hour=18))
    assert fake.logins == 2


def test_dormant_account_stops_for_the_day(fake, rec):
    calls = []

    def refused(*_):
        calls.append(fake.now)
        raise AccountError("Your demat account is dormant.")
    rec.provider.quotes = refused
    run_until(rec, fake, TUESDAY.replace(day=30, hour=10))
    assert [t.day for t in calls] == [29, 30]  # one attempt a day


def test_one_failed_slot_does_not_stop_the_next(db, fake, rec):
    real, calls = rec.record, []

    def flaky(slot):
        calls.append(slot)
        if len(calls) == 1:
            raise KeyError("odd reply")
        return real(slot)
    rec.record = flaky
    run_until(rec, fake, TUESDAY.replace(minute=31))
    assert len(calls) == 2 and saved(db)


def test_slot_times():
    day = [f"{s:%H:%M}" for s in slots(date(2026, 12, 29), CAL, 15)]
    assert (day[0], day[1], day[-1], len(day)) == ("09:15", "09:30", "15:30", 26)
    assert slots(date(2026, 12, 25), CAL, 15) == []
