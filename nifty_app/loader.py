"""Download candles in small periods and store each one once."""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert

from .config import IST, MarketCalendar
from .db import Candle, FetchRun, Instrument
from .providers.base import TIMEFRAMES, Bar, MarketDataProvider

log = logging.getLogger(__name__)
OPEN_SLACK = timedelta(days=10)  # the first stored candle may follow a run of holidays


def is_sane(b: Bar) -> bool:
    return 0 < b.low <= min(b.open, b.close) and max(b.open, b.close) <= b.high  # a real candle has low <= open, close <= high


def closes_at(ts: datetime, timeframe: str, cal: MarketCalendar) -> datetime:
    session_close = datetime.combine(ts.astimezone(IST).date(), cal.close, IST)  # the market closes at 15:30, so the last hourly candle is short
    return session_close if timeframe == "1d" else min(ts + TIMEFRAMES[timeframe], session_close)  # a daily candle is final only at the close


def periods(start: datetime, end: datetime, days: int) -> list[tuple[datetime, datetime]]:
    out = []
    while start < end:  # cut a long range into pieces the provider accepts
        stop = min(start + timedelta(days=days), end)  # the last piece may be shorter
        out.append((start, stop))
        start = stop
    return out


def history_start(conf: dict, now: datetime) -> datetime:
    day = now.astimezone(IST).date()
    days = conf["history"]["years"] * 365.25 + conf["history"]["warmup_days"]  # 365.25 allows for leap years
    return datetime.combine(day - timedelta(days=round(days)), time(0), IST)


def instrument_id(db, code: str) -> int:
    db.execute(insert(Instrument).values(code=code).on_conflict_do_nothing())  # add it the first time, do nothing after that
    return db.scalar(select(Instrument.id).where(Instrument.code == code))


def store(db, inst: int, timeframe: str, bars: list[Bar], source: str) -> tuple[int, int]:
    """Returns (new candles, candles whose stored values changed)."""
    if not bars:
        return 0, 0
    rows = [dict(instrument_id=inst, timeframe=timeframe, source=source, **vars(b)) for b in bars]  # one dictionary for each table row
    stmt = insert(Candle).values(rows)  # a single statement for all rows is much faster than one each
    values = ("open", "high", "low", "close", "volume")
    stmt = stmt.on_conflict_do_update(  # "upsert": insert, or update when the candle exists
        index_elements=["instrument_id", "timeframe", "ts"],
        set_={c: stmt.excluded[c] for c in (*values, "source")} | {"fetched_at": func.now()},
        where=or_(*(getattr(Candle, c).is_distinct_from(stmt.excluded[c]) for c in values)))  # update only when a value really changed
    count = select(func.count()).where(Candle.instrument_id == inst, Candle.timeframe == timeframe)
    before = db.scalar(count)  # count before and after to learn how many were new
    touched = len(db.execute(stmt.returning(Candle.ts)).all())
    inserted = db.scalar(count) - before  # the rest of the touched rows were revisions
    return inserted, touched - inserted


def load(db, provider: MarketDataProvider, conf: dict, cal: MarketCalendar, code: str,
         timeframe: str, now: datetime | None = None, full: bool = False) -> FetchRun:
    now = now or datetime.now(IST)  # tests pass in a fixed time
    start, inst = history_start(conf, now), instrument_id(db, code)
    first, last = db.execute(select(func.min(Candle.ts), func.max(Candle.ts)).where(  # what is stored already?
        Candle.instrument_id == inst, Candle.timeframe == timeframe)).one()
    days = provider.days_per_request(timeframe)
    if full or last is None:  # first run: get everything
        todo = periods(start, now, days)
    else:
        # Fetch the last stored day again, in case it was incomplete.
        todo = periods(max(start, datetime.combine(last.astimezone(IST).date(), time(0), IST)), now, days)
        if first > start + OPEN_SLACK:  # newest first, so a stopped run leaves no hole
            todo += reversed(periods(start, first, days))

    run = FetchRun(source=provider.name, instrument=code, timeframe=timeframe, status="running",  # record the download before it starts, so a crash leaves a trace
                   received=0, inserted=0, revised=0, rejected=0)
    db.add(run)
    db.commit()
    try:
        for a, b in todo:  # one request for each piece
            received = provider.candles(conf["instruments"][code], timeframe, a, b)  # the only line that talks to the provider
            sane = {x.ts: x for x in received if is_sane(x)}  # keyed by time, so a repeated candle counts once
            finished = [x for x in sane.values() if closes_at(x.ts, timeframe, cal) <= now]  # a candle still forming would change, so leave it for next time
            inserted, revised = store(db, inst, timeframe, finished, provider.name)
            run.received += len(received)
            run.rejected += sum(not is_sane(x) for x in received)
            run.inserted += inserted  # running totals for the log
            run.revised += revised
            db.commit()
            log.info("%s %s %s to %s: %d received, %d new", code, timeframe, a.date(), b.date(),  # progress, one line for each request
                     len(received), inserted)
        run.status = "ok"
    except BaseException as e:  # also catches Ctrl+C
        db.rollback()  # undo the half-finished piece; earlier pieces are kept
        run.status, run.error = "failed", f"{type(e).__name__}: {e}"
        raise  # pass the error on after recording it
    finally:  # runs whether it worked or not
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
    return run
