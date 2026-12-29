import random
from dataclasses import asdict
from datetime import date, datetime, timedelta
from math import exp

import pytest

from nifty_app.config import IST, market_calendar, settings
from nifty_app.db import OptionContract, OptionSnapshot
from nifty_app.expiry import scheduled_expiry, years_left
from nifty_app.options import day_report, expiry_week, is_sideways, pick, recorded_days
from nifty_app.pricing import greeks, implied_forward, implied_vol, price
from nifty_app.recorder import slots

CAL, CONF = market_calendar(), settings()
RATE = CONF["options"]["risk_free_percent"] / 100
EXPIRY = date(2026, 12, 22)  # a Tuesday


# The pricing model, against published textbook values (Hull, Options, Futures, and Other Derivatives)

def test_textbook_prices():
    forward = 42 * exp(0.1 * 0.5)
    assert price(forward, 40, 0.5, 0.1, 0.2, "CE") == pytest.approx(4.76, abs=0.005)
    assert price(forward, 40, 0.5, 0.1, 0.2, "PE") == pytest.approx(0.81, abs=0.005)


def test_textbook_greeks():
    years, rate = 0.3846, 0.05
    forward = 49 * exp(rate * years)
    g = greeks(price(forward, 50, years, rate, 0.2, "CE"), 49, forward, 50, years, rate, "CE")
    assert g.iv == pytest.approx(20, abs=1e-3)
    assert g.delta == pytest.approx(0.522, abs=0.001)
    assert g.gamma == pytest.approx(0.066, abs=0.001)
    assert g.theta * 365 == pytest.approx(-4.31, abs=0.01)
    assert g.vega * 100 == pytest.approx(12.1, abs=0.05)


@pytest.mark.parametrize("right", ["CE", "PE"])
@pytest.mark.parametrize("strike", [24700, 25000, 25300])
def test_greeks_match_small_changes_in_price(right, strike):
    """Each Greek is a slope, so nudging one input must move the price by that much."""
    spot, years, vol, growth = 25010.0, 4 / 365, 0.13, 0.04  # growth: rate minus dividends
    value = lambda s=spot, t=years, v=vol: price(s * exp(growth * t), strike, t, RATE, v, right)
    g = greeks(value(), spot, spot * exp(growth * years), strike, years, RATE, right)
    assert g.delta == pytest.approx((value(s=spot + 1) - value(s=spot - 1)) / 2, abs=1e-4)
    assert g.gamma == pytest.approx(value(s=spot + 1) - 2 * value() + value(s=spot - 1), abs=1e-6)
    assert g.vega == pytest.approx((value(v=vol + 1e-4) - value(v=vol - 1e-4)) / 2e-4 / 100, rel=1e-3)
    hour = 1 / 365 / 24
    assert g.theta == pytest.approx((value(t=years - hour) - value(t=years + hour)) / 2 * 24, rel=1e-2)


def test_impossible_premiums_have_no_volatility():
    assert implied_vol(400, 25000, 24500, 0.01, RATE, "CE") is None  # cheaper than its value if used now
    assert implied_vol(10, 25000, 25000, 0, RATE, "CE") is None      # already expired


def test_forward_comes_from_call_and_put_prices():
    years, forward = 0.02, 25060.0
    pairs = {k: tuple(price(forward, k, years, RATE, 0.13, r) for r in ("CE", "PE")) for k in range(24800, 25201, 50)}
    assert implied_forward(25010, years, RATE, pairs) == pytest.approx(forward)
    assert implied_forward(25010, years, RATE, {}) > 25010  # without pairs: grows with the interest rate


# Expiry rule

def test_expiry_is_tuesday_or_the_trading_day_before():
    assert scheduled_expiry(date(2026, 12, 23), "tuesday", CAL) == date(2026, 12, 29)
    assert scheduled_expiry(date(2026, 12, 29), "Tuesday", CAL) == date(2026, 12, 29)
    assert scheduled_expiry(date(2026, 3, 2), "tuesday", CAL) == date(2026, 3, 2)     # Tuesday 3 March is Holi
    assert scheduled_expiry(date(2026, 3, 4), "tuesday", CAL) == date(2026, 3, 10)
    assert scheduled_expiry(date(2026, 11, 24), "tuesday", CAL) == date(2026, 12, 1)  # that week's expiry moved to Monday


def test_time_left_ends_at_the_close():
    assert years_left(datetime(2026, 12, 21, 15, 30, tzinfo=IST), EXPIRY, CAL) == pytest.approx(1 / 365)
    assert years_left(datetime(2026, 12, 22, 15, 31, tzinfo=IST), EXPIRY, CAL) == 0


# Choosing contracts

def test_picks_the_example_from_the_brief():
    labels = pick([float(k) for k in range(24500, 25501, 50)], 25000, 3)
    assert {k: v for k, v in labels.items() if "OTM" in v} == {
        (25050, "CE"): "OTM1 CE", (25100, "CE"): "OTM2 CE", (25150, "CE"): "OTM3 CE",
        (24950, "PE"): "OTM1 PE", (24900, "PE"): "OTM2 PE", (24850, "PE"): "OTM3 PE"}


def test_otm_means_beyond_the_price_not_only_beyond_the_strike():
    labels = pick([24950.0, 25000.0, 25050.0, 25100.0], 25030, 1)
    assert labels == {(25050, "CE"): "ATM CE", (25050, "PE"): "ATM PE", (25100, "CE"): "OTM1 CE", (25000, "PE"): "OTM1 PE"}


# A simulated market, priced with a known volatility

def smile(strike, spot):
    return 0.12 + 0.8 * abs(strike / spot - 1)


def record(db, day, spots, provider=False, expiry=EXPIRY, skip=()):
    contracts = {(float(c.strike), c.right): c for c in db.query(OptionContract).filter_by(expiry=expiry)}
    for slot, spot in zip(slots(day, CAL, 15), spots):
        if f"{slot:%H:%M}" in skip:
            continue
        now = slot + timedelta(seconds=12)
        years = years_left(now, expiry, CAL)
        forward = spot * exp(0.04 * years)
        for strike in range(24500, 25501, 50):
            for right in ("CE", "PE"):
                key = (float(strike), right)
                if key not in contracts:
                    contracts[key] = OptionContract(underlying="NIFTY", expiry=expiry, strike=strike, right=right, symbol="x", token="1", lot_size=65)
                    db.add(contracts[key])
                    db.flush()
                value = price(forward, strike, years, RATE, smile(strike, spot), right) if years else max(0.0, (spot - strike) * (1 if right == "CE" else -1))
                g = greeks(value, spot, forward, strike, years, RATE, right) if provider else None
                db.add(OptionSnapshot(slot=slot, contract_id=contracts[key].id, captured_at=now, spot=spot, ltp=value, bid=None, ask=None,
                                      volume=1, oi=1, raw={}, greeks_source="provider" if g else None, **(asdict(g) if g else {})))
    db.commit()


def drift(start, seed, step=8.0):
    rnd = random.Random(seed)
    out = [start]
    while len(out) < 26:
        out.append(out[-1] + rnd.gauss(0, step))
    return out


THURSDAY = date(2026, 12, 17)


def test_day_report_finds_the_known_volatility(db):
    record(db, THURSDAY, drift(25010.0, 1))
    r = day_report(db, THURSDAY, CONF, CAL)
    assert (r["expiry"], r["expected_expiry"], r["days_to_expiry"], r["missing_times"]) == (EXPIRY, EXPIRY, 5, [])
    assert [c["label"] for c in r["contracts"]][:3] == ["ATM CE", "ATM PE", "OTM1 CE"] and len(r["contracts"]) == 8
    for c in r["contracts"]:
        assert len(c["points"]) == 26
        for p in c["points"]:
            assert p["greeks_source"] == "model" and p["provider"] is None
            assert p["iv"] == pytest.approx(100 * smile(c["strike"], p["spot"]), abs=0.01)
            assert p["theta"] < 0 < p["gamma"]
    assert r["model_check"] is None


def test_premium_change_is_fully_explained(db):
    record(db, THURSDAY, drift(25010.0, 2))
    for c in day_report(db, THURSDAY, CONF, CAL)["contracts"]:
        parts, x = c["change"]["moved_by"], c["change"]
        assert sum(parts.values()) == pytest.approx(x["premium_last"] - x["premium_first"])
        assert abs(parts["other"]) < 0.5 and parts["time"] < 0


def test_provider_values_are_kept_and_checked(db):
    record(db, THURSDAY, drift(25010.0, 3), provider=True)
    r = day_report(db, THURSDAY, CONF, CAL)
    assert {p["greeks_source"] for c in r["contracts"] for p in c["points"]} == {"provider"}
    assert r["model_check"]["compared"] == 8 * 26 and r["model_check"]["iv"] < 0.01


def test_missing_times_are_listed(db):
    record(db, THURSDAY, drift(25010.0, 4), skip=("11:15",))
    assert [f"{t:%H:%M}" for t in day_report(db, THURSDAY, CONF, CAL)["missing_times"]] == ["11:15"]


def test_expiry_week(db):
    days = [date(2026, 12, d) for d in (15, 16, 17, 18, 21, 22)]  # the 15th belongs to the week before
    for n, day in enumerate(days):
        record(db, day, drift(25010.0, 10 + n, step=3.0))
    record(db, days[-1], drift(25010.0, 99), expiry=date(2026, 12, 29))
    assert recorded_days(db) == days[::-1]
    week = expiry_week(db, EXPIRY, CONF, CAL)
    assert [d["day"] for d in week] == days[1:]
    assert all(d["sideways"] and d["atm"]["premium_change_percent"] < 0 for d in week)
    share = [d["atm"]["theta_percent"] for d in week]
    assert share == sorted(share, reverse=True)                       # decay speeds up towards expiry
    assert week[-1]["atm"]["gamma"] > 2 * week[0]["atm"]["gamma"]     # so does gamma
    assert week[-1]["atm"]["vega"] < week[0]["atm"]["vega"]           # vega fades
    assert all(d["otm"]["theta_percent"] < d["atm"]["theta_percent"] for d in week[:-1])


def test_expired_options_have_no_greeks(db):
    record(db, EXPIRY, drift(25010.0, 5))
    last = day_report(db, EXPIRY, CONF, CAL)["contracts"][0]["points"][-1]
    assert last["greeks_source"] is None and last["iv"] is None


def test_sideways():
    limits = CONF["options"]["sideways"]
    assert is_sideways([25000, 25050, 25020], limits)
    assert not is_sideways([25000, 25300, 25020], limits)  # returned, but the range was wide
    assert not is_sideways([25000, 25150], limits)


def test_no_data(db):
    assert day_report(db, THURSDAY, CONF, CAL) is None and expiry_week(db, EXPIRY, CONF, CAL) == []
