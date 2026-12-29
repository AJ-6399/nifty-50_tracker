"""The `nifty` command."""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime

import httpx
from sqlalchemy.exc import OperationalError, ProgrammingError

from . import db as database
from .backtest import DataNotReady, run
from .config import IST, ConfigError, market_calendar, settings, strategy_rules
from .loader import load
from .providers import get_provider
from .providers.base import ProviderError
from .quality import check, summary
from .status import coverage
from .strategies import STRATEGIES

def check_login(_):
    get_provider().check_login()  # raises an error with the reason when it fails
    print("The login works.")


def load_history(args):
    conf, cal, provider = settings(), market_calendar(), get_provider()  # load once, use for every instrument
    with database.session() as s:  # "with" closes the connection even after an error
        for code in conf["instruments"]:
            for tf in conf["history"]["timeframes"]:  # hourly, then daily
                run = load(s, provider, conf, cal, code, tf, full=args.full)
                print(f"{code} {tf}: {run.received} received, {run.inserted} new, "
                      f"{run.revised} revised, {run.rejected} rejected")
    return data_check(args)  # always check what was just downloaded


def data_check(_):
    with database.session() as s:
        for c in coverage(s):
            print(f"{c['instrument']} {c['timeframe']}: {c['candles']} candles, "
                  f"{c['first'][:10]} to {c['last'][:10]}")
        issues = check(s, settings(), market_calendar())  # compare stored candles with the market calendar
    for i in issues[:40]:
        print(f"  {'GAP ' if i.is_error else 'note'} {i.instrument} {i.timeframe} {i.day or ''} {i.kind} {i.detail}")
    if len(issues) > 40:
        print(f"  and {len(issues) - 40} more, listed at http://localhost:8000")
    result = summary(issues)
    for kind, c in result["counts"].items():
        print(f"{c['count']} x {kind}: {c['meaning']}")
    print("PASSED" if result["passed"] else "GAPS FOUND")
    return 0 if result["passed"] else 1  # exit code 1 lets scripts and CI notice a failure


def backtest(args):
    with database.session() as s:
        for r in run(s, settings(), strategy_rules(), market_calendar(), args.strategy, allow_gaps=args.allow_gaps):
            print(f"\n{STRATEGIES[r.strategy][0]}, {r.period_start} to {r.period_end}")
            for p in r.patterns:
                print(f"  {p['kind']}: {p['found']} found, {p['confirmed']} confirmed, {p['failed']} failed")
            print(f"  {'signal':28}{'count':>6}{'success':>9}{'chance':>8}{'after costs':>13}")
            for k in r.summary:
                print(f"  {k['kind']:28}{k['signals']:>6}{percent(k['success_rate']):>9}"
                      f"{percent(k['chance_rate']):>8}{percent(k['average_net'], 2):>13}")
    print("\n\"chance\" is the success rate of entering at every hour. Details: http://localhost:8000/results")


def percent(value, digits=0):
    return "-" if value is None else f"{value:.{digits}f}%"


def record_options(args):
    from .recorder import Recorder  # imported here so other commands start faster
    recorder = Recorder(get_provider(), settings(), market_calendar(), database.session)
    if args.once:
        print(recorder.record_now())
    else:
        recorder.run_forever()


def serve(args):
    import uvicorn  # the web server that runs the FastAPI app
    uvicorn.run("nifty_app.web.app:app", host=args.host, port=args.port)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="nifty")
    sub = parser.add_subparsers(required=True, metavar="command")  # gives each command its own name and help
    for name, func, text in [
        ("check-login", check_login, "test the saved details"),
        ("load-history", load_history, "download candles, then check them"),
        ("data-check", data_check, "look for gaps in the stored candles"),
        ("backtest", backtest, "test the strategies on the stored candles"),
        ("record-options", record_options, "save live option prices and Greeks every 15 minutes"),
        ("serve", serve, "open the app at http://localhost:8000"),
    ]:
        p = sub.add_parser(name, help=text)
        p.set_defaults(func=func)  # remembers which function to run
        if name == "load-history":
            p.add_argument("--full", action="store_true", help="download the whole period again")
        if name == "backtest":
            p.add_argument("--strategy", action="append", choices=list(STRATEGIES), help="only this one")
            p.add_argument("--allow-gaps", action="store_true", help="run although candles are missing")
        if name == "record-options":
            p.add_argument("--once", action="store_true", help="try it once now, then stop")
        if name == "serve":
            p.add_argument("--host", default="127.0.0.1")
            p.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)  # reads what was typed after "nifty"

    logging.Formatter.converter = lambda *_: datetime.now(IST).timetuple()  # log in Indian time
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # hide one line for each web request
    try:
        sys.exit(args.func(args) or 0)  # run the chosen command; None means success
    except (ConfigError, ProviderError, DataNotReady) as e:  # expected problems: show one line, not a traceback
        sys.exit(f"Error: {e}")
    except httpx.TransportError as e:
        sys.exit(f"Error: could not reach Angel One ({type(e).__name__}). Check your connection.")
    except (OperationalError, ProgrammingError) as e:
        logging.getLogger(__name__).debug("database error", exc_info=e)
        sys.exit("Error: the database is not ready. See what is wrong with: docker compose ps")
