from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text

from .. import db as database
from ..backtest import load_series, previous_day_ranges
from ..config import IST, market_calendar, settings, strategy_rules
from ..db import BacktestRun, BacktestSignal, Candle, Instrument
from ..options import countdown, day_report, expiry_week, recorded_days, recorded_expiries
from ..overview import latest_runs, overview, verdict
from ..quality import check, summary
from ..reports import NAME, folder, saved
from ..status import coverage, option_days, recent_runs
from ..strategies import STRATEGIES
from .auth import guard
from .auth import router as login
from .chat import router as chat_router

PAGES = Path(__file__).with_name("static")  # built from frontend/ when the image is made

app = FastAPI(title="NIFTY app")  # also creates interactive API docs at /docs
app.add_middleware(GZipMiddleware, minimum_size=2000)  # compresses long answers, such as the chart
app.middleware("http")(guard)  # asks for the login before anything under /api/ runs
app.include_router(login)


@app.get("/api/overview")
def market_overview():
    with database.session() as s:
        return overview(s, settings(), strategy_rules(), market_calendar())


@app.get("/api/chart")
def chart():
    """All hourly candles with the average, the stand-in volume and the previous day's range.
    Sent as columns, because repeating the names for thousands of candles would triple the size."""
    conf = settings()
    with database.session() as s:
        x = load_series(s, conf, strategy_rules()["common"])
        ranges = previous_day_ranges(s, conf["price_instrument"], market_calendar())
    before = [ranges.get(x.day(i), (None, None)) for i in range(len(x))]
    return {"time": [int(t.timestamp()) for t in x.ts], "open": x.open, "high": x.high, "low": x.low, "close": x.close,
            "volume": x.volume, "ma": [None if v is None else round(v, 2) for v in x.ma],
            "previous_high": [h for h, _ in before], "previous_low": [low for _, low in before],
            "volume_of": conf["volume_instrument"]}


@app.get("/api/backtests")
def backtests():
    """The latest run of each strategy."""
    with database.session() as s:
        return [dict(id=r.id, strategy=r.strategy, title=STRATEGIES[r.strategy][0], created=r.created_at.astimezone(IST),
                     start=r.period_start, end=r.period_end, gaps=r.gaps, rules=r.rules, data_hash=r.data_hash,
                     summary=[k | {"verdict": verdict(k)} for k in r.summary], patterns=r.patterns)
                for r in latest_runs(s)]


@app.get("/api/backtests/{run_id}/signals")
def backtest_signals(run_id: int):
    with database.session() as s:
        if not s.get(BacktestRun, run_id):
            raise HTTPException(404, f"No backtest {run_id}")
        rows = s.scalars(select(BacktestSignal).where(BacktestSignal.run_id == run_id)
                         .order_by(BacktestSignal.number)).all()
    return [dict(ts=r.ts.astimezone(IST), kind=r.kind, direction=r.direction, level=r.level, result=r.result,
                 **r.details) for r in rows]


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


@app.get("/api/reports")
def reports():
    return saved()


@app.get("/api/reports/{name}")
def report_file(name: str):
    if not NAME.fullmatch(name) or not (path := folder() / name).is_file():  # only names that the app itself gives
        raise HTTPException(404, f"No report {name}")
    return FileResponse(path, filename=name)


app.include_router(chat_router)

# The pages. This comes last, because the first matching address wins.

app.mount("/assets", StaticFiles(directory=PAGES / "assets", check_dir=False), name="assets")


@app.get("/{page:path}", include_in_schema=False)
def page(page: str):
    """Every other address opens the same file, and the browser then shows the right page."""
    if page.startswith("api/"):
        raise HTTPException(404, "No such address")
    if not (index := PAGES / "index.html").is_file():
        return PlainTextResponse("The pages haven't been built. Run: docker compose build", 503)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})  # so an update shows at once
