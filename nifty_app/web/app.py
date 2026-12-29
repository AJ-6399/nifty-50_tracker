from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select, text

from .. import db as database
from ..config import IST, market_calendar, settings
from ..db import BacktestRun, BacktestSignal, Candle, Instrument
from ..options import countdown, day_report, expiry_week, recorded_days, recorded_expiries
from ..quality import check, summary
from ..status import coverage, option_days, recent_runs
from ..strategies import STRATEGIES

app = FastAPI(title="NIFTY app")  # also creates interactive API docs at /docs


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/results", include_in_schema=False)
def results_page():
    return FileResponse(Path(__file__).with_name("results.html"))


@app.get("/api/backtests")
def backtests():
    """The latest run of each strategy."""
    with database.session() as s:
        latest = s.scalars(select(BacktestRun).distinct(BacktestRun.strategy)
                           .order_by(BacktestRun.strategy, BacktestRun.id.desc())).all()
    order = list(STRATEGIES)
    return [dict(id=r.id, strategy=r.strategy, title=STRATEGIES[r.strategy][0], created=r.created_at.astimezone(IST),
                 start=r.period_start, end=r.period_end, gaps=r.gaps, rules=r.rules, data_hash=r.data_hash,
                 summary=r.summary, patterns=r.patterns)
            for r in sorted((r for r in latest if r.strategy in order), key=lambda r: order.index(r.strategy))]


@app.get("/api/backtests/{run_id}/signals")
def backtest_signals(run_id: int):
    with database.session() as s:
        if not s.get(BacktestRun, run_id):
            raise HTTPException(404, f"No backtest {run_id}")
        rows = s.scalars(select(BacktestSignal).where(BacktestSignal.run_id == run_id)
                         .order_by(BacktestSignal.number)).all()
    return [dict(ts=r.ts.astimezone(IST), kind=r.kind, direction=r.direction, level=r.level, result=r.result,
                 **r.details) for r in rows]


@app.get("/options", include_in_schema=False)
def options_page():
    return FileResponse(Path(__file__).with_name("options.html"))


@app.get("/api/options")
def options_index():
    """What has been recorded, for the menus on the page."""
    with database.session() as s:
        return {"days": recorded_days(s), "expiries": recorded_expiries(s)}


@app.get("/api/options/day/{day}")
def options_day(day: date, expiry: date | None = None):
    cal = market_calendar()
    with database.session() as s:
        report = day_report(s, day, settings(), cal, expiry)
    if not report:
        raise HTTPException(404, f"No options were recorded on {day} for this expiry")
    return report | {"hours_to_expiry": countdown(report["expiry"], cal)}


@app.get("/api/options/week/{expiry}")
def options_week(expiry: date):
    with database.session() as s:
        return expiry_week(s, expiry, settings(), market_calendar())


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
