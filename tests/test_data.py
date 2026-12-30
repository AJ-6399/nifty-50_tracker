import threading
from datetime import date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nifty_app.config import IST, market_calendar, settings
from nifty_app.db import Candle, FetchRun, one_download
from nifty_app.loader import is_sane, load
from nifty_app.providers.angel_one import AngelOneProvider
from nifty_app.providers.base import AccountError, Bar, LoginError, ProviderError, RateLimited
from nifty_app.quality import check, expected_hours

from .fake_angel import FakeAngel

CAL, CONF = market_calendar(), settings()
NOW = datetime(2026, 12, 29, 12, 0, tzinfo=IST)  # a Tuesday, mid-session
CRED = {"ANGEL_API_KEY": "key", "ANGEL_CLIENT_CODE": "A1", "ANGEL_PIN": "1234", "ANGEL_TOTP_SECRET": "JBSWY3DPEHPK3PXP"}


def provider(fake, **cred):
    return AngelOneProvider(CONF["angel_one"], CRED | cred, httpx.MockTransport(fake), sleep=lambda s: None)


def load_all(db, fake, now=NOW, **kw):
    p = provider(fake)
    return {(c, t): load(db, p, CONF, CAL, c, t, now=now, **kw)
            for c in CONF["instruments"] for t in CONF["history"]["timeframes"]}


def count(db):
    return db.scalar(select(func.count()).select_from(Candle))


# Provider

def test_wrong_pin_is_tried_once():
    fake = FakeAngel(CAL)
    with pytest.raises(LoginError, match="Invalid totp"):
        provider(fake, ANGEL_PIN="0000").check_login()
    assert fake.logins == 1


def test_bad_totp_secret_is_explained():
    with pytest.raises(LoginError, match="not the 6-digit code"):
        provider(FakeAngel(CAL), ANGEL_TOTP_SECRET="123456").check_login()


def ask(p, code="NIFTY50"):
    return p.candles(CONF["instruments"][code], "1h", NOW - timedelta(days=5), NOW)


def test_retries_rate_limit_and_renews_expired_session():
    fake = FakeAngel(CAL)
    fake.queue = [httpx.Response(403, text="Access denied because of exceeding access rate"),
                  httpx.Response(200, json={"status": False, "message": "Invalid Token", "errorCode": "AG8001"})]
    assert ask(provider(fake))
    assert fake.logins == 2


TOO_FAST = "Access denied because of exceeding access rate"


@pytest.mark.parametrize("reply", [
    httpx.Response(403, text=TOO_FAST), httpx.Response(429, text=""),
    httpx.Response(200, json={"status": False, "message": "Too many requests", "errorcode": "AB1021"})])
def test_waits_longer_and_goes_on_more_slowly_when_told_to(reply):
    fake, waits = FakeAngel(CAL), []
    fake.queue = [reply] * 4
    p = AngelOneProvider(CONF["angel_one"], CRED, httpx.MockTransport(fake), sleep=waits.append)
    assert ask(p) and [w for w in waits if w in (5, 10, 20, 40)] == [5, 10, 20, 40]
    slow = p._gap
    assert slow > 4 * p._usual_gap
    for _ in range(100):
        ask(p)
    assert p._gap == p._usual_gap  # back to normal once the replies are fine


def test_stops_when_the_limit_never_clears():
    fake = FakeAngel(CAL)
    fake.queue = [httpx.Response(403, text=TOO_FAST)] * 50
    with pytest.raises(RateLimited):
        ask(provider(fake))
    assert len(fake.queue) == 43  # one request and six more, not five times that


def test_a_refused_pace_is_not_a_wrong_login():
    fake, replies = FakeAngel(CAL), [httpx.Response(403, text=TOO_FAST)] * 2
    provider(lambda request: replies.pop() if replies else fake(request)).check_login()
    assert fake.logins == 1


def test_only_one_download_runs_at_a_time(db):
    order = []

    def second():
        with Session(db.get_bind()) as other, one_download(other):
            order.append("second")
    with one_download(db):
        thread = threading.Thread(target=second)
        thread.start()
        thread.join(0.5)
        order.append("first")
    thread.join(5)
    assert order == ["first", "second"]


def test_gives_up_with_the_reason():
    fake = FakeAngel(CAL)
    fake.queue = [httpx.Response(500, text="down")] * 5
    with pytest.raises(ProviderError, match="after 5 attempts: HTTP 500"):
        ask(provider(fake))


def test_dormant_account_is_not_retried():
    fake = FakeAngel(CAL)
    reply = {"status": False, "message": "Your demat account is dormant", "errorcode": "AB2000"}
    fake.queue = [httpx.Response(200, json=reply)] * 5
    with pytest.raises(AccountError, match="Reactivate"):
        ask(provider(fake))
    assert len(fake.queue) == 4  # one request, not five


def test_index_has_no_volume_and_etf_token_is_looked_up():
    fake = FakeAngel(CAL)
    p = provider(fake)
    assert {b.volume for b in ask(p)} == {None}
    assert {b.volume for b in ask(p, "NIFTYBEES")} == {1000}
    assert fake.requests[-1]["symboltoken"] == "10576"


# Loader and data check

def test_three_years_load_without_gaps_or_duplicates(db):
    fake = FakeAngel(CAL)
    load_all(db, fake)
    assert [i for i in check(db, CONF, CAL, NOW) if i.is_error] == []
    first = db.scalar(select(func.min(Candle.ts)))
    assert first < datetime(2023, 12, 29, tzinfo=IST)
    total = count(db)
    again = load_all(db, fake)
    assert count(db) == total and all(r.inserted == r.revised == 0 for r in again.values())


def test_unfinished_candles_are_not_stored(db):
    load_all(db, FakeAngel(CAL))
    last = dict(db.execute(select(Candle.timeframe, func.max(Candle.ts)).group_by(Candle.timeframe)).all())
    assert last["1h"].astimezone(IST) == datetime(2026, 12, 29, 10, 15, tzinfo=IST)
    assert last["1d"].astimezone(IST).date() == date(2026, 12, 28)


def test_rest_of_the_day_is_added_later(db):
    fake = FakeAngel(CAL)
    load_all(db, fake)
    evening = NOW.replace(hour=16)
    runs = load_all(db, fake, now=evening)
    assert runs["NIFTY50", "1h"].inserted == 5 and runs["NIFTY50", "1d"].inserted == 1
    assert not [i for i in check(db, CONF, CAL, evening) if i.is_error]


def test_missing_candles_are_reported(db):
    fake = FakeAngel(CAL, skip_hours={(date(2025, 6, 10), "11:15")}, skip_days={date(2024, 7, 3)})
    load_all(db, fake)
    found = {(i.instrument, i.timeframe, i.day, i.kind, i.detail) for i in check(db, CONF, CAL, NOW) if i.is_error}
    assert ("NIFTY50", "1h", date(2025, 6, 10), "missing_hours", "11:15") in found
    assert ("NIFTY50", "1d", date(2024, 7, 3), "missing_day", "") in found
    assert len(found) == 6  # one hourly gap and two missing-day gaps, for both instruments


def test_stopped_download_resumes_without_a_hole(db):
    fake = FakeAngel(CAL)
    p = provider(fake)
    ask(p)  # log in
    real, calls = p.candles, []

    def breaks(*a):
        calls.append(a)
        if len(calls) == 4:
            raise ProviderError("line dropped")
        return real(*a)
    p.candles = breaks
    with pytest.raises(ProviderError):
        load(db, p, CONF, CAL, "NIFTY50", "1h", now=NOW)
    assert db.scalar(select(FetchRun.status)) == "failed" and count(db) > 0
    load_all(db, fake)
    assert not [i for i in check(db, CONF, CAL, NOW) if i.is_error]


def test_changed_prices_are_counted_as_revised(db):
    fake = FakeAngel(CAL)
    load_all(db, fake)
    total, fake.bump = count(db), 1
    runs = load_all(db, fake, full=True)
    assert count(db) == total
    assert sum(r.revised for r in runs.values()) == total


def test_missing_calendar_year_is_flagged(db):
    later = datetime(2028, 3, 1, 12, tzinfo=IST)
    assert "calendar_missing_year" in {i.kind for i in check(db, CONF, CAL, later)}


def test_impossible_prices_are_rejected():
    assert is_sane(Bar(NOW, 10, 12, 9, 11, 1))
    assert not is_sane(Bar(NOW, 10, 9, 8, 11, 1))
    assert not is_sane(Bar(NOW, 0, 0, 0, 0, 1))


def test_seven_hourly_candles_a_day():
    assert expected_hours(CAL) == [f"{h:02}:15" for h in range(9, 16)]
