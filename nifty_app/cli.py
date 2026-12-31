"""The `nifty` command."""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from getpass import getpass

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError, ProgrammingError

from . import accounts
from . import db as database
from .backtest import DataNotReady, run
from .config import IST, ConfigError, market_calendar, settings, strategy_rules
from .loader import load
from .options import day_report, expiry_week, recorded_days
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
    with database.session() as s, database.one_download(s):  # "with" closes the connection even after an error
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


def options_report(args):
    conf, cal = settings(), market_calendar()
    with database.session() as s:
        day = args.day or next(iter(recorded_days(s)), None)  # the latest day unless one was given
        report = day_report(s, day, conf, cal) if day else None
        if not report:
            print("No options were recorded for this day. They are fetched near the close of each trading day.")
            return 1
        week = expiry_week(s, report["expiry"], conf, cal)
    print(f"{day}, expiry {report['expiry']} ({report['days_to_expiry']} days left), "
          f"NIFTY {report['spot_first']:g} to {report['spot_last']:g}{', sideways' if report['sideways'] else ''}")
    if report["expiry"] != report["expected_expiry"]:
        print(f"Note: the weekday rule expected {report['expected_expiry']}. The exchange's list is used.")
    print(f"{'option':16}{'premium':>18}{'change':>9}{'IV':>14}{'theta':>16}{'gamma':>18}{'vega':>14}  Greeks from")
    for c in report["contracts"]:
        x = c["change"]
        pair = lambda k, d: "-" if None in (x[f"{k}_first"], x[f"{k}_last"]) else f"{x[f'{k}_first']:.{d}f} > {x[f'{k}_last']:.{d}f}"
        sources = " + ".join(sorted({p["greeks_source"] or "none" for p in c["points"]}))
        print(f"{c['strike']:<8g}{c['label']:8}{pair('premium', 2):>18}{percent(x['premium_percent']):>9}{pair('iv', 1):>14}"
              f"{pair('theta', 1):>16}{pair('gamma', 5):>18}{pair('vega', 1):>14}  {sources}")
    print("\nThis expiry, day by day (theta as a share of the premium)")
    for d in week:
        print(f"  {d['day']}  {d['days_to_expiry']} days left  at the money {percent(d['atm']['theta_percent'], 1):>7}"
              f"  out of the money {percent(d['otm']['theta_percent'], 1):>7}{'  sideways' if d['sideways'] else ''}")


def percent(value, digits=0):
    return "-" if value is None else f"{value:.{digits}f}%"


def latest_day(s) -> date | None:
    """The last day with candles or options."""
    candle = s.scalar(select(func.max(database.Candle.ts)))
    return max(([candle.astimezone(IST).date()] if candle else []) + recorded_days(s)[:1], default=None)


def make_report(args):
    from .daily import write_reports
    with database.session() as s:
        days = [args.day] if args.day else recorded_days(s) if args.all else [d for d in [latest_day(s)] if d]
        names = write_reports(s, settings(), strategy_rules(), market_calendar(), days, datetime.now(IST), again=not args.all)
    for name in names:
        print(f"Created {name}")
    if not names:
        print("Every report is final already." if args.all and days else "Nothing is stored to report on. Run load-history first.")
        return 0 if args.all and days else 1
    print("Download them at http://localhost:8000/reports")


def collect_daily(args):
    from .daily import DailyJob  # imported here so other commands start faster
    job = DailyJob(get_provider(), settings(), strategy_rules(), market_calendar(), database.session)
    if args.once:
        print("\n".join(job.run()))
    else:
        job.run_forever()


def account(args):
    """Creates an account, or gives an existing one a new password and role."""
    password = getpass("Password, at least 12 characters (nothing shows as you type): ")
    if password != getpass("The same password again: "):
        print("The two passwords differ. Nothing was changed.")
        return 1
    role = "viewer" if args.viewer else "admin"
    with database.session() as s:
        if found := accounts.find(s, args.name):
            accounts.set_password(s, found, password)  # also logs it out everywhere
            found.role = role
        else:
            found = accounts.add(s, args.name, password, role)
        s.commit()
        print(f"{found.name} can now log in as {found.role}.")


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
        ("options-report", options_report, "show how the recorded options moved"),
        ("account", account, "create a login for the pages, or change its password"),
        ("report", make_report, "write the Excel reports for one day and its week"),
        ("collect-daily", collect_daily, "fetch the whole day near the close and write the Excel reports"),
        ("serve", serve, "open the app at http://localhost:8000"),
    ]:
        p = sub.add_parser(name, help=text)
        p.set_defaults(func=func)  # remembers which function to run
        if name == "load-history":
            p.add_argument("--full", action="store_true", help="download the whole period again")
        if name == "backtest":
            p.add_argument("--strategy", action="append", choices=list(STRATEGIES), help="only this one")
            p.add_argument("--allow-gaps", action="store_true", help="run although candles are missing")
        if name in ("options-report", "report"):
            p.add_argument("--day", type=date.fromisoformat, help="for example 2026-12-30; the latest by default")
        if name == "report":
            p.add_argument("--all", action="store_true", help="every recorded day and week that has no final report yet")
        if name == "collect-daily":
            p.add_argument("--once", action="store_true", help="fetch now, then stop")
        if name == "account":
            p.add_argument("name", help="the user name")
            p.add_argument("--viewer", action="store_true", help="may read the market pages only")
        if name == "serve":
            p.add_argument("--host", default="127.0.0.1")
            p.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)  # reads what was typed after "nifty"

    logging.Formatter.converter = lambda *_: datetime.now(IST).timetuple()  # log in Indian time
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # hide one line for each web request
    try:
        sys.exit(args.func(args) or 0)  # run the chosen command; None means success
    except (ConfigError, ProviderError, DataNotReady, accounts.AccountError) as e:  # expected problems: show one line, not a traceback
        sys.exit(f"Error: {e}")
    except httpx.TransportError as e:
        sys.exit(f"Error: could not reach Angel One ({type(e).__name__}). Check your connection.")
    except (OperationalError, ProgrammingError) as e:
        logging.getLogger(__name__).debug("database error", exc_info=e)
        sys.exit("Error: the database is not ready. See what is wrong with: docker compose ps")
