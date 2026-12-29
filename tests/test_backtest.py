import copy
import random
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from nifty_app.backtest import DataNotReady, baseline, evaluate, judge, run, summarise
from nifty_app.config import IST, market_calendar, settings, strategy_rules
from nifty_app.db import BacktestRun, BacktestSignal
from nifty_app.loader import history_start, instrument_id, store
from nifty_app.providers.base import Bar
from nifty_app.quality import expected_hours
from nifty_app.strategies import STRATEGIES
from nifty_app.strategies.base import Series, moving_average
from nifty_app.strategies.chart_patterns import find as find_patterns
from nifty_app.strategies.levels import level_signals

CAL, RULES = market_calendar(), strategy_rules()
CONF = settings() | {"history": {"years": 1, "warmup_days": 60, "timeframes": ["1h", "1d"]}}
NOW = datetime(2026, 12, 29, 20, 0, tzinfo=IST)


def series(closes, wick=2.0, ma_period=None, volume=None):
    """Candles that open at the previous close, with a small wick on both ends."""
    t0 = datetime(2026, 1, 5, 9, 15, tzinfo=IST)
    opens = [closes[0], *closes[:-1]]
    common = RULES["common"] | ({"ma_period": ma_period} if ma_period else {})
    return Series(ts=[t0 + timedelta(days=i // 7, hours=i % 7) for i in range(len(closes))], open=opens, close=list(closes),
                  high=[max(a, b) + wick for a, b in zip(opens, closes)], low=[min(a, b) - wick for a, b in zip(opens, closes)],
                  volume=volume or [1000.0] * len(closes), ma=moving_average(closes, common["ma_period"]), params=common)


def walk(n, seed=1, start=24500.0):
    rnd, out, price = random.Random(seed), [], start
    for _ in range(n):
        price *= 1 + rnd.gauss(0, 0.0045)
        out.append(price)
    return out


def path(*points):
    """Straight lines between (candle, price) points."""
    out = [points[0][1]]
    for (a, p), (b, q) in zip(points, points[1:]):
        out += [p + (q - p) * k / (b - a) for k in range(1, b - a + 1)]
    return out


def kinds(signals):
    return [(x.i, x.kind) for x in signals]


# Averages and volume

def test_moving_averages():
    assert moving_average([1, 2, 3, 4, 5], 3) == [None, None, 2, 3, 4]
    assert moving_average([1, 2, 3, 5], 3, "ema") == [None, None, 2, 3.5]
    with pytest.raises(ValueError):
        moving_average([1, 2], 1, "wma")


def test_volume_is_compared_with_earlier_candles_only():
    s = series([100.0] * 25, volume=[1000.0] * 20 + [3000.0] + [1000.0] * 4)
    assert s.volume_ratio(20) == 3.0
    assert s.volume_ratio(19) is None  # fewer than 20 candles before it


# Levels

LEVEL_RULES = RULES["round_levels"]


def levels(closes, **kw):
    return kinds(level_signals(series(closes, **kw), "25,000", lambda i: 25000.0, LEVEL_RULES))


def test_breakout_then_new_support():
    assert levels([24900, 24950, 25100, 25200, 25050, 25004, 25150]) == [(2, "breakout"), (5, "new_support")]


def test_failed_breakout_and_recovery():
    assert levels([24900, 25100, 24950]) == [(1, "breakout"), (2, "failed_breakout")]
    assert levels([25100, 24900, 25050]) == [(1, "breakdown"), (2, "recovery")]


def test_wick_to_the_level_is_resistance_once():
    assert levels([24900, 24995, 24990, 24992, 24900], wick=8) == [(1, "resistance")]


# Chart patterns

HEAD = path((0, 24000), (12, 24400), (20, 24200), (32, 24700), (44, 24210), (54, 24420), (66, 24000), (90, 23500))


def test_head_and_shoulders_breaks_down():
    signals, patterns = find_patterns(series(HEAD), RULES["chart_patterns"], {})
    [p] = [p for p in patterns if p.kind == "head_and_shoulders"]
    [x] = [x for x in signals if x.kind == "head_and_shoulders"]
    assert (p.start, p.formed, p.status) == (12, 57, "confirmed")
    assert x.direction == -1 and 24150 < x.level < 24250 and x.i == p.resolved > p.formed


def test_inverse_head_and_shoulders_is_the_mirror_image():
    signals, _ = find_patterns(series([48000 - x for x in HEAD]), RULES["chart_patterns"], {})
    [x] = [x for x in signals if x.kind == "inverse_head_and_shoulders"]
    assert x.direction == +1 and 23750 < x.level < 23850


def test_head_and_shoulders_fails_above_the_right_shoulder():
    closes = path((0, 24000), (12, 24400), (20, 24200), (32, 24700), (44, 24210), (54, 24420), (59, 24350), (70, 24800))
    signals, patterns = find_patterns(series(closes), RULES["chart_patterns"], {})
    assert [p.status for p in patterns if p.kind == "head_and_shoulders"] == ["failed"]
    assert not [x for x in signals if x.kind == "head_and_shoulders"]


FLAG = [24000.0] * 10 + path((0, 24080), (5, 24500)) + [24470, 24480, 24440, 24450, 24410, 24420, 24390, 24520, 24600, 24700]


def test_bullish_and_bearish_flags():
    signals, _ = find_patterns(series(FLAG), RULES["chart_patterns"], {})
    [x] = [x for x in signals if "flag" in x.kind]
    assert (x.i, x.kind, x.direction) == (23, "bullish_flag", +1)
    signals, _ = find_patterns(series([48000 - x for x in FLAG]), RULES["chart_patterns"], {})
    [x] = [x for x in signals if "flag" in x.kind]
    assert (x.i, x.kind, x.direction) == (23, "bearish_flag", -1) and x.level > 0


# Judging

OUT = {"window_bars": 4, "target_percent": 1.0, "stop_percent": 0.5, "hold_bars": 2, "cost_percent": 0.05}


def test_target_first_is_a_success():
    r = judge(series([100.0, 100.0, 100.4, 101.5, 101.0, 101.0], wick=0.1), 1, +1, 99.9, OUT)
    assert (r["result"], r["ended_by"], r["bars"], r["level_held"]) == ("success", "target", 2, True)
    assert r["net_percent"] == pytest.approx(0.95) and r["move_percent"] == pytest.approx(1.0)
    assert r["best_percent"] == pytest.approx(1.6) and r["worst_percent"] == pytest.approx(-0.1)


def test_moving_the_right_way_later_does_not_undo_a_stop():
    r = judge(series([100.0, 100.0, 99.0, 103.0, 104.0, 105.0], wick=0.1), 1, +1, 99.9, OUT)
    assert (r["result"], r["ended_by"]) == ("failed", "stop")
    assert r["net_percent"] == pytest.approx(-0.55)


def test_both_in_one_candle_counts_as_a_loss():
    assert judge(series([100.0] * 6, wick=2), 1, +1, 99.9, OUT)["ended_by"] == "stop"


def test_a_gap_fills_at_the_worse_price():
    s = series([100.0, 100.0, 100.0, 98.0, 98.0, 98.0], wick=0.1)
    s.open[3] = 98.0
    assert judge(s, 1, +1, 99.9, OUT)["exit"] == 98.0


def test_time_limit_and_unfinished_window():
    flat = series([100.0] * 6, wick=0.1)
    assert judge(flat, 1, -1, 100.5, OUT)["ended_by"] == "time"
    assert judge(flat, 2, -1, 100.5, OUT) == {"result": "open"}


def test_fall_signals_are_measured_the_other_way():
    r = judge(series([100.0, 100.0, 98.5, 98.5, 98.5, 98.5], wick=0.1), 1, -1, 100.1, OUT)
    assert r["result"] == "success" and r["move_percent"] == pytest.approx(1.5)


# All strategies together

def ranges(s):
    days, out, before = {}, {}, None
    for i in range(len(s)):
        days.setdefault(s.day(i), []).append(i)
    for day, idx in days.items():
        if before:
            out[day] = before
        before = (max(s.high[i] for i in idx), min(s.low[i] for i in idx))
    return out


@pytest.mark.parametrize("name", list(STRATEGIES))
def test_no_look_ahead(name):
    """Hiding the later candles must not change any earlier signal."""
    closes = walk(2500, seed=7)
    whole = series(closes)
    everything = STRATEGIES[name][1](whole, RULES[name], ranges(whole))[0]
    assert len(everything) > 5
    for cut in range(400, 2500, 150):
        part = series(closes[:cut])
        seen = STRATEGIES[name][1](part, RULES[name], ranges(part))[0]
        key = lambda x: (x.i, x.kind, x.direction, x.level)
        assert sorted(map(key, seen)) == sorted(map(key, (x for x in everything if x.i < cut)))


@pytest.mark.parametrize("name", list(STRATEGIES))
def test_summary_adds_up(name):
    s = series(walk(3000, seed=3))
    chance = baseline(s, 100, RULES["outcome"])
    rows, summary, _ = evaluate(name, s, ranges(s), RULES, 100, chance)
    total, parts = summary[0], summary[1:]
    assert total["signals"] + total["still_open"] == len(rows)
    for key in ("signals", "successful", "failed"):
        assert total[key] == sum(p[key] for p in parts)
    assert total["success_rate"] == pytest.approx(100 * total["successful"] / total["signals"])


def test_chance_rate_on_random_prices_matches_the_odds():
    """Without costs or trend, a 0.75 target and a 0.5 stop should win about 40% of finished trades."""
    s = series(walk(12000, seed=11), wick=0)
    done = [r for i in range(100, 11900) if (r := judge(s, i, +1, 0, RULES["outcome"]))["ended_by"] != "time"]
    won = sum(r["result"] == "success" for r in done) / len(done)
    assert 0.35 < won < 0.45


def test_empty_result():
    assert summarise([], {1: None, -1: None}) == []


# With the database

def fill(db, skip=None):
    rnd, price = random.Random(5), 24800.0
    hourly, daily, day = [], [], history_start(CONF, NOW).date()
    while day <= NOW.date():
        if CAL.session_kind(day) and day != skip:
            bars = []
            for h in expected_hours(CAL):
                o, price = price, price * (1 + rnd.gauss(0, 0.0045))
                ts = datetime.combine(day, datetime.strptime(h, "%H:%M").time(), IST)
                bars.append(Bar(ts, round(o, 2), round(max(o, price) + 5, 2), round(min(o, price) - 5, 2), round(price, 2), rnd.randint(1000, 9000)))
            hourly += bars
            daily.append(Bar(datetime.combine(day, datetime.min.time(), IST), bars[0].open, max(b.high for b in bars),
                             min(b.low for b in bars), bars[-1].close, sum(b.volume for b in bars)))
        day += timedelta(days=1)
    for code in CONF["instruments"]:
        for tf, bars in (("1h", hourly), ("1d", daily)):
            store(db, instrument_id(db, code), tf, bars, "test")
    db.commit()


def test_backtest_is_saved_and_repeatable(db):
    fill(db)
    first = run(db, CONF, RULES, CAL, now=NOW)
    again = run(db, CONF, RULES, CAL, now=NOW)
    assert [r.strategy for r in first] == list(STRATEGIES)
    for a, b in zip(first, again):
        assert a.id != b.id and (a.data_hash, a.summary, a.patterns) == (b.data_hash, b.summary, b.patterns)
        saved = db.scalar(select(func.count()).select_from(BacktestSignal).where(BacktestSignal.run_id == a.id))
        assert saved == a.summary[0]["signals"] + a.summary[0]["still_open"] > 0
        assert a.period_start >= date(2025, 12, 29)  # the warm-up period is not counted


def test_changed_rules_are_recorded(db):
    fill(db)
    rules = copy.deepcopy(RULES)
    rules["outcome"]["target_percent"] = 0.2
    [a] = run(db, CONF, RULES, CAL, ["previous_day"], now=NOW)
    [b] = run(db, CONF, rules, CAL, ["previous_day"], now=NOW)
    assert b.rules["outcome"]["target_percent"] == 0.2 and a.data_hash == b.data_hash
    assert b.summary[0]["success_rate"] > a.summary[0]["success_rate"]


def test_gaps_stop_the_backtest(db):
    with pytest.raises(DataNotReady, match="load-history"):
        run(db, CONF, RULES, CAL, now=NOW)
    fill(db, skip=date(2026, 6, 10))
    with pytest.raises(DataNotReady, match="4 gaps"):
        run(db, CONF, RULES, CAL, now=NOW)
    assert run(db, CONF, RULES, CAL, now=NOW, allow_gaps=True)[0].gaps == 4
    assert db.scalar(select(func.count()).select_from(BacktestRun)) == 3
