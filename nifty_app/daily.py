"""The daily job: twice near the close it fetches the whole day and writes the Excel report, then sleeps
until the next trading day. The first report is provisional and the second is final.

If the computer was off, the job runs as soon as the app starts again. Contracts that haven't
expired still have their history then, so only an expiry day can't be fetched later.
"""
from __future__ import annotations

import logging
import time as clock
from datetime import date, datetime, time, timedelta

import httpx
from sqlalchemy.exc import SQLAlchemyError

from .backtest import DataNotReady, refresh
from .config import IST, MarketCalendar
from .db import one_download
from .loader import load
from .options import nearest_expiries, recorded_days, week_of
from .options_report import create_options, create_options_week
from .providers.base import AccountError, LoginError, MarketDataProvider, ProviderError
from .recorder import fetch_days, last_success, record_live, slots
from .reports import create, saved
from .week_report import create_week

log = logging.getLogger(__name__)
TRIES, PAUSE = 5, 180  # attempts for each planned fetch, and seconds between them
REPORT_DAYS = 7         # recent days that should have a final report
PROBLEMS = (ProviderError, httpx.HTTPError, SQLAlchemyError)


def write_reports(db, conf: dict, rules: dict, cal: MarketCalendar, days: list[date], now: datetime, again: bool = False) -> list[str]:
    """Write the reports of these days and of the weeks they belong to, and return the names of the files.
    Final reports are left alone, unless `again` is set. One that fails doesn't stop the others."""
    nearest, days = nearest_expiries(db), sorted(days)
    weeks = sorted({week_of(d, nearest, conf, cal) for d in days})
    done = {(r["subject"], r["period"], r["day"]) for r in saved() if r["kind"] == "final" and not again}
    jobs = [("nifty", "day", d, lambda d=d: create(db, conf, rules, cal, d, now)) for d in days]
    jobs += [("options", "day", d, lambda d=d: create_options(db, conf, cal, d, now)) for d in days]
    jobs += [("nifty", "week", w, lambda w=w: create_week(db, conf, rules, cal, w, now)) for w in weeks]
    jobs += [("options", "week", w, lambda w=w: create_options_week(db, conf, cal, w, now)) for w in weeks]
    names = []
    for subject, period, day, write in jobs:
        if (subject, period, str(day)) in done:
            continue
        try:
            names.append(write().name)
        except ValueError as e:  # nothing is stored for it
            log.warning("No %s report for the %s %s: %s", subject, period, day, e)
        except Exception:
            db.rollback()
            log.exception("The %s report for the %s %s failed. Try again with: docker compose run --rm cli report --all", subject, period, day)
    return names


class DailyJob:
    def __init__(self, provider: MarketDataProvider, conf: dict, rules: dict, cal: MarketCalendar, session,
                 now=lambda: datetime.now(IST), sleep=clock.sleep):
        self.provider, self.conf, self.rules, self.cal = provider, conf, rules, cal
        self.session, self.now, self.sleep = session, now, sleep  # passed in, so tests can use a pretend clock
        self._gave_up: datetime | None = None                     # the planned fetch that won't be tried again

    def run(self) -> list[str]:
        """One complete fetch. Raises when the options, the part that can't be fetched later, failed."""
        opt, report = self.conf["options"], []
        with self.session() as db, one_download(db):
            now = self.now()  # after waiting for another download
            contracts = self.provider.option_contracts(opt["underlying"])
            passed = [s for s in slots(now.date(), self.cal, opt["interval_minutes"]) if s <= now]
            if passed and now - passed[-1] < timedelta(minutes=opt["interval_minutes"]):  # the market is open or just closed
                try:
                    report.append("Now: " + record_live(db, self.provider, self.conf, contracts, passed[-1], now))
                except (AccountError, LoginError):
                    raise
                except PROBLEMS as e:  # the whole day matters more, so carry on
                    db.rollback()
                    log.warning("No live snapshot: %s", e)
            report.append("Options: " + fetch_days(db, self.provider, self.conf, self.cal, contracts, self.now()))
            for code in self.conf["instruments"]:
                for timeframe in self.conf["history"]["timeframes"]:
                    try:
                        done = load(db, self.provider, self.conf, self.cal, code, timeframe, now=self.now())
                        report.append(f"{code} {timeframe}: {done.inserted} new candles")
                    except (AccountError, LoginError):
                        raise
                    except PROBLEMS as e:  # can be fetched tomorrow
                        log.warning("%s %s failed: %s", code, timeframe, e)
            report += self.after_fetch(db)
        return report

    def after_fetch(self, db) -> list[str]:
        """Refresh the backtest and write the report. A problem here never repeats the fetch."""
        report, now = [], self.now()
        try:
            if now >= self.latest_close(now):  # once a day is enough, when its candles are complete
                if updated := refresh(db, self.conf, self.rules, self.cal, now):
                    report.append(f"Backtest: {len(updated)} strategies updated")
        except DataNotReady as e:
            log.warning("No new backtest: %s", e)
        except Exception:
            db.rollback()
            log.exception("The backtest failed")
        first_fetch = datetime.combine(now.date(), time.fromisoformat(min(self.conf["options"]["fetch_times"])), IST)
        days = [d for d in recorded_days(db)[:REPORT_DAYS] if d != now.date() or now >= first_fetch]  # includes days that were caught up
        return report + [f"Report: {name}" for name in write_reports(db, self.conf, self.rules, self.cal, days, now)]

    def latest_close(self, now: datetime) -> datetime:
        """Today's close on a trading day. On other days the latest candles are complete already."""
        return datetime.combine(now.date(), self.cal.close, IST) if self.cal.session_kind(now.date()) else now

    def planned(self, day: date) -> list[datetime]:
        if self.cal.session_kind(day) != "full":  # short sessions are picked up by the next fetch
            return []
        return [datetime.combine(day, time.fromisoformat(t), IST) for t in self.conf["options"]["fetch_times"]]

    def latest_planned(self, now: datetime) -> datetime:
        for back in range(30):
            if times := [t for t in self.planned(now.date() - timedelta(days=back)) if t <= now]:
                return max(times)
        raise RuntimeError("no trading day in the last 30 days, check market_calendar.yaml")

    def next_planned(self, now: datetime) -> datetime:
        for ahead in range(30):
            if times := [t for t in self.planned(now.date() + timedelta(days=ahead)) if t > now]:
                return min(times)
        raise RuntimeError("no trading day in the next 30 days, check market_calendar.yaml")

    def run_forever(self) -> None:
        while True:  # a service runs until it is stopped
            due = self.latest_planned(self.now())
            if self._gave_up != due and self._is_missing(due):
                self._try(due)
            following = self.next_planned(self.now())
            log.info("Next fetch: %s", following.strftime("%a %d %b %H:%M"))
            while (left := (following - self.now()).total_seconds()) > 0:
                self.sleep(min(left, 60))  # short waits, so a laptop that was asleep notices the time

    def _is_missing(self, due: datetime) -> bool:
        try:
            with self.session() as db:
                last = last_success(db)
            return last is None or last < due
        except SQLAlchemyError as e:
            log.error("The database didn't answer: %s", type(e).__name__)
            return True

    def _try(self, due: datetime) -> None:
        for attempt in range(1, TRIES + 1):
            try:
                for line in self.run():
                    log.info(line)
                return
            except (AccountError, LoginError) as e:  # repeated logins can lock the account
                log.error("%s Not trying again before the next planned fetch.", e)
                break
            except PROBLEMS as e:
                log.error("Fetch failed, attempt %d of %d: %s", attempt, TRIES, e)
            except Exception:  # an odd reply must not stop tomorrow's fetch
                log.exception("Fetch failed, attempt %d of %d", attempt, TRIES)
            if attempt < TRIES:
                self.sleep(PAUSE)
        self._gave_up = due
