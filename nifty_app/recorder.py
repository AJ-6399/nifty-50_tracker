"""Save option prices: a live snapshot with Greeks, or the whole day from 15-minute candles."""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert

from .config import IST, MarketCalendar
from .db import FetchRun, OptionContract, OptionSnapshot
from .providers.base import (TIMEFRAMES, AccountError, Bar, Contract, LoginError, MarketDataProvider,
                             ProviderError)

log = logging.getLogger(__name__)
RUN_NAME = "NIFTY options"  # how these downloads are named in fetch_runs


def slots(day: date, cal: MarketCalendar, minutes: int) -> list[datetime]:
    """The times to record on a normal trading day: 09:15, 09:30 and so on to 15:30."""
    if cal.session_kind(day) != "full":
        return []
    t, close = datetime.combine(day, cal.open, IST), datetime.combine(day, cal.close, IST)
    out = []
    while t <= close:  # <= so that 15:30 itself is included
        out.append(t)
        t += timedelta(minutes=minutes)
    return out


def choose(contracts: list[Contract], low: float, high: float, today: date, expiries: int,
           each_side: int) -> list[Contract]:
    """Strikes from `each_side` below the lowest price to `each_side` above the highest, nearest expiries."""
    live = sorted({c.expiry for c in contracts if c.expiry >= today})[:expiries]  # those that haven't passed
    out = []
    for expiry in live:
        chain = [c for c in contracts if c.expiry == expiry]  # all contracts for one expiry
        strikes = sorted({c.strike for c in chain})           # strike spacing comes from the exchange's list
        closest = lambda p: min(range(len(strikes)), key=lambda i: abs(strikes[i] - p))
        near = set(strikes[max(0, closest(low) - each_side):closest(high) + each_side + 1])
        out += [c for c in chain if c.strike in near]
    return out


# A live snapshot

def record_live(db, provider: MarketDataProvider, conf: dict, contracts: list[Contract], slot: datetime,
                now: datetime) -> str:
    """Save the prices of this moment, with the provider's own Greeks, which exist only live."""
    opt, spec = conf["options"], conf["instruments"][conf["price_instrument"]]
    index = provider.quotes(spec["exchange"], [spec["token"]]).get(spec["token"])  # NIFTY decides the strikes
    if index is None:
        raise ProviderError("no index price in the reply")
    if index.feed_time and now - index.feed_time > timedelta(minutes=opt["interval_minutes"]):
        return f"no live prices, the last index price is from {index.feed_time:%d %b %H:%M}"  # market is closed
    chosen = choose(contracts, index.ltp, index.ltp, slot.date(), opt["expiries"], opt["strikes_each_side"])
    quotes = provider.quotes(opt["exchange"], [c.token for c in chosen])  # prices for all of them, in batches
    greeks = {}
    for expiry in sorted({c.expiry for c in chosen}):
        try:
            found = provider.option_greeks(opt["underlying"], expiry)
            greeks |= {(expiry, *k): g for k, g in found.items()}
        except (AccountError, LoginError):
            raise
        except (ProviderError, httpx.HTTPError) as e:  # prices are still worth saving
            log.warning("No Greeks for %s: %s", expiry, e)
    rows = []
    for c in chosen:
        if q := quotes.get(c.token):
            g = greeks.get((c.expiry, c.strike, c.right))
            rows.append((c, dict(
                slot=slot, captured_at=now, feed_time=q.feed_time, spot=index.ltp, ltp=q.ltp, bid=q.bid, ask=q.ask,
                volume=q.volume, oi=q.oi, **{k: getattr(g, k, None) for k in ("iv", "delta", "gamma", "theta", "vega")},
                greeks_source="provider" if g else None, source="live",
                raw={"quote": q.raw, "greeks": g.raw if g else None})))
    save(db, opt["underlying"], rows)
    db.commit()
    return f"{len(rows)} live prices, {sum(r['greeks_source'] is not None for _, r in rows)} with Greeks"


# Whole days from candles

def at_slots(bars: list[Bar], step: timedelta, cal: MarketCalendar) -> dict[datetime, tuple[float, int]]:
    """Turn candles into prices at fixed times: {time: (price, volume so far that day)}.

    The price at 09:30 is the close of the candle that ran from 09:15 to 09:30.
    The price at 09:15 is the opening price of that first candle.
    """
    out, day, total = {}, None, 0
    for b in sorted(bars, key=lambda b: b.ts):
        start = b.ts.astimezone(IST)
        if start.date() != day:
            day, total = start.date(), 0   # volume starts again each morning
            if start.time() == cal.open:
                out[start] = (b.open, 0)
        total += b.volume or 0
        out[start + step] = (b.close, total)
    return out


def first_missing_day(db, conf: dict, cal: MarketCalendar, now: datetime) -> date:
    """Everything before this day is complete, so the fetch starts here."""
    oldest = now.date() - timedelta(days=conf["options"]["backfill_days"])
    last = last_success(db)
    if last is None:
        return oldest
    finished = last.time() >= cal.close    # a fetch after the close got the whole day
    return max(last.date() + timedelta(days=finished), now.date() - timedelta(days=25))


def last_success(db) -> datetime | None:
    last = db.scalar(select(func.max(FetchRun.started_at)).where(
        FetchRun.instrument == RUN_NAME, FetchRun.status == "ok"))
    return last.astimezone(IST) if last else None


def stored_counts(db, begin: datetime, now: datetime) -> dict[tuple, int]:
    """How many moments are stored for each contract in this period."""
    rows = db.execute(select(OptionContract.expiry, OptionContract.strike, OptionContract.right, func.count())
                      .join(OptionSnapshot).where(OptionSnapshot.slot >= begin, OptionSnapshot.slot <= now)
                      .group_by(OptionContract.id))
    return {(expiry, float(strike), right): n for expiry, strike, right, n in rows}


def fetch_days(db, provider: MarketDataProvider, conf: dict, cal: MarketCalendar, contracts: list[Contract],
               now: datetime) -> str:
    """Fetch every 15-minute price since the last complete day, for contracts that haven't expired."""
    opt, spec = conf["options"], conf["instruments"][conf["price_instrument"]]
    timeframe, first = f"{opt['interval_minutes']}m", first_missing_day(db, conf, cal, now)
    step, begin = TIMEFRAMES[timeframe], datetime.combine(first, time(0), IST)
    if first > now.date():
        return "already complete"
    run = FetchRun(started_at=now, source=provider.name, instrument=RUN_NAME, timeframe=timeframe, status="running",
                   received=0, inserted=0, revised=0, rejected=0)
    db.add(run)
    db.commit()
    try:
        done = lambda bars: [b for b in bars if b.ts + step <= now]  # a candle still forming would change
        index = done(provider.candles(spec, timeframe, begin, now))
        if index:                                                    # nothing traded on a holiday
            spot = at_slots(index, step, cal)
            chosen = choose(contracts, min(b.low for b in index), max(b.high for b in index), now.date(),
                            opt["expiries"], opt["strikes_each_side"])
            stored, oi_failures = stored_counts(db, begin, now), 0
            for c in chosen:
                if stored.get((c.expiry, c.strike, c.right), 0) >= len(spot):
                    continue                                         # an earlier try that was cut short got this one
                bars = done(provider.candles({"exchange": opt["exchange"], "token": c.token, "has_volume": True},
                                             timeframe, begin, now))
                oi = None
                if bars and oi_failures < 3:                         # useful but not essential, so it may not hold up the prices
                    oi = _open_interest(provider, opt["exchange"], c, timeframe, begin, now)
                    oi_failures = oi_failures + 1 if oi is None else 0
                    if oi_failures == 3:
                        log.warning("Open interest failed three times in a row, so the rest is saved without it")
                oi = oi or {}
                rows = [(c, dict(slot=slot, captured_at=slot, feed_time=None, spot=spot[slot][0], ltp=price, bid=None,
                                 ask=None, volume=volume, oi=oi.get(slot - step), iv=None, delta=None, gamma=None,
                                 theta=None, vega=None, greeks_source=None, source="candle", raw={"from": "candle"}))
                        for slot, (price, volume) in at_slots(bars, step, cal).items() if slot in spot]
                run.received += len(bars)
                run.inserted += save(db, opt["underlying"], rows)
                db.commit()                                          # keep each contract, in case a later one fails
            if not run.received and not stored:
                raise ProviderError("NIFTY has candles but none of its options do")
        close = datetime.combine(now.date(), cal.close, IST)
        if now >= close and cal.session_kind(now.date()) == "full" and (not index or close not in spot):
            raise ProviderError("the last candle of the day isn't available yet")  # tried again shortly
        run.status = "ok"
    except BaseException as e:
        db.rollback()
        run.status, run.error = "failed", f"{type(e).__name__}: {e}"
        raise
    finally:
        run.finished_at = datetime.now(IST)
        db.commit()
    return f"{run.received} candles since {first:%d %b}, {run.inserted} prices new or changed"


def _open_interest(provider, exchange, contract, timeframe, begin, now) -> dict[datetime, int] | None:
    try:
        return provider.open_interest(exchange, contract.token, timeframe, begin, now)
    except (AccountError, LoginError):
        raise
    except (ProviderError, httpx.HTTPError) as e:
        log.warning("No open interest for %s: %s", contract.symbol, e)
        return None


# Storing

def save(db, underlying: str, rows: list[tuple[Contract, dict]]) -> int:
    """Returns how many prices were new or changed. A candle never replaces a live price,
    because the live one has bid, ask and Greeks."""
    if not rows:
        return 0
    unique = {(c.expiry, c.strike, c.right): c for c, _ in rows}
    stmt = insert(OptionContract).values([dict(underlying=underlying, **vars(c)) for c in unique.values()])
    stmt = stmt.on_conflict_do_update(
        index_elements=["underlying", "expiry", "strike", "right"],
        set_={k: stmt.excluded[k] for k in ("symbol", "token", "lot_size")})
    ids = {(e, float(k), r): i for i, e, k, r in db.execute(stmt.returning(  # the database id for each contract
        OptionContract.id, OptionContract.expiry, OptionContract.strike, OptionContract.right))}
    values = [dict(contract_id=ids[c.expiry, c.strike, c.right], **r) for c, r in rows]
    stmt, table = insert(OptionSnapshot).values(values), OptionSnapshot
    new = stmt.excluded
    stmt = stmt.on_conflict_do_update(
        index_elements=["slot", "contract_id"],
        set_={k: new[k] for k in values[0] if k not in ("slot", "contract_id")},
        where=(table.source == "candle") & or_(new.source == "live", *(  # skip rows that didn't change
            getattr(table, k).is_distinct_from(new[k]) for k in ("spot", "ltp", "volume", "oi"))))
    return len(db.execute(stmt.returning(table.slot)).all())
