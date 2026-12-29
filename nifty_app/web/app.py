from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select, text

from .. import db as database
from ..config import IST, market_calendar, settings
from ..db import Candle, Instrument
from ..quality import check, summary
from ..status import coverage, option_days, recent_runs

app = FastAPI(title="NIFTY app")  # also creates interactive API docs at /docs


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/api/health")
def health():
    with database.session() as s:
        s.execute(text("select 1"))  # the smallest query that proves the database answers
    return {"status": "ok"}


@app.get("/api/data/status")
def data_status():
    with database.session() as s:
        return {"coverage": coverage(s), "runs": recent_runs(s), "options": option_days(s)}


@app.get("/api/data/check")
def data_check():
    with database.session() as s:
        issues = check(s, settings(), market_calendar())
    return summary(issues) | {"issues": [  # | joins two dictionaries
        dict(instrument=i.instrument, timeframe=i.timeframe, day=i.day, kind=i.kind, detail=i.detail)
        for i in issues]}


@app.get("/api/candles/{code}/{timeframe}")
def candles(code: str, timeframe: str, start: datetime, end: datetime):
    start, end = (x if x.tzinfo else x.replace(tzinfo=IST) for x in (start, end))  # treat a time without a zone as Indian time
    with database.session() as s:
        if not s.scalar(select(Instrument.id).where(Instrument.code == code)):
            raise HTTPException(404, f"No instrument {code}")  # 404: not found
        rows = s.scalars(select(Candle).join(Instrument).where(  # only the requested period
            Instrument.code == code, Candle.timeframe == timeframe,
            Candle.ts.between(start, end)).order_by(Candle.ts)).all()
    return [dict(ts=c.ts.astimezone(IST).isoformat(), open=c.open, high=c.high, low=c.low,
                 close=c.close, volume=c.volume) for c in rows]
