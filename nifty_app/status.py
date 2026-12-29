from __future__ import annotations

from sqlalchemy import func, select

from .config import IST
from .db import Candle, FetchRun, Instrument, OptionSnapshot


def coverage(db) -> list[dict]:
    rows = db.execute(select(Instrument.code, Candle.timeframe, func.count(), func.min(Candle.ts),  # PostgreSQL does the counting, so no candles are loaded
                             func.max(Candle.ts)).join(Candle).group_by(
        Instrument.code, Candle.timeframe).order_by(Instrument.code, Candle.timeframe))
    return [dict(instrument=c, timeframe=t, candles=n, first=a.astimezone(IST).isoformat(),
                 last=b.astimezone(IST).isoformat()) for c, t, n, a, b in rows]


def option_days(db, limit: int = 10) -> list[dict]:
    day = func.date(func.timezone("Asia/Kolkata", OptionSnapshot.slot)).label("day")  # the Indian date of each slot
    rows = db.execute(select(day, func.count(OptionSnapshot.slot.distinct()),
                             func.count(OptionSnapshot.contract_id.distinct()), func.count(),
                             func.count(OptionSnapshot.greeks_source)).group_by(day)  # counts only rows where it is filled in
                      .order_by(day.desc()).limit(limit))
    return [dict(day=d, slots=s, contracts=c, rows=n, with_greeks=g) for d, s, c, n, g in rows]


def recent_runs(db, limit: int = 10) -> list[dict]:
    runs = db.scalars(select(FetchRun).order_by(FetchRun.id.desc()).limit(limit))  # newest first
    return [dict(started=r.started_at.astimezone(IST).isoformat(), instrument=r.instrument,
                 timeframe=r.timeframe, status=r.status, received=r.received, new=r.inserted,
                 revised=r.revised, rejected=r.rejected, error=r.error) for r in runs]
