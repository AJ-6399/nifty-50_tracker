"""Save live option prices and Greeks at fixed times through each trading day."""
from __future__ import annotations

import logging
import time as clock
from datetime import date, datetime, time, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from .config import IST, MarketCalendar
from .db import OptionContract, OptionSnapshot
from .providers.base import AccountError, Contract, LoginError, MarketDataProvider, ProviderError

log = logging.getLogger(__name__)
SPECIAL_CLOSE = time(20, 0)  # Muhurat hours change every year, so keep looking until then
LOGINS_PER_DAY = 2           # repeated failed logins can lock the account


def slots(day: date, cal: MarketCalendar, minutes: int) -> list[datetime]:
    kind = cal.session_kind(day)  # full, short or closed
    if kind is None:
        return []
    t = datetime.combine(day, cal.open, IST)
    close = datetime.combine(day, cal.close if kind == "full" else SPECIAL_CLOSE, IST)
    out = []
    while t <= close:  # <= so that 15:30 itself is included
        out.append(t)
        t += timedelta(minutes=minutes)
    return out


def choose(contracts: list[Contract], spot: float, today: date, expiries: int, each_side: int,
           keep: frozenset[tuple[date, float, str]] = frozenset()) -> list[Contract]:
    """Strikes around the money for the nearest expiries, plus `keep`: contracts already
    saved today stay in even after the price has moved away from them."""
    live = sorted({c.expiry for c in contracts if c.expiry >= today})[:expiries]  # the nearest expiries that haven't passed
    out = []
    for expiry in live:
        chain = [c for c in contracts if c.expiry == expiry]  # all contracts for one expiry
        strikes = sorted({c.strike for c in chain})  # strike spacing comes from the exchange's own list
        atm = min(range(len(strikes)), key=lambda i: abs(strikes[i] - spot))  # at the money: the strike closest to the current price
        near = set(strikes[max(0, atm - each_side):atm + each_side + 1])  # a slice of strikes on both sides
        out += [c for c in chain if c.strike in near or (c.expiry, c.strike, c.right) in keep]
    return out


class Recorder:
    def __init__(self, provider: MarketDataProvider, conf: dict, cal: MarketCalendar, session,
                 now=lambda: datetime.now(IST), sleep=clock.sleep):
        self.provider, self.conf, self.opt, self.cal = provider, conf, conf["options"], cal
        self.session, self.now, self.sleep = session, now, sleep  # passed in, so tests can use a pretend clock
        self._contracts: tuple[date, list[Contract]] | None = None  # today's contract list, kept in memory
        self._login_failures: tuple[date | None, int] = (None, 0)
        self._blocked_on: date | None = None  # the day the account was refused

    @property
    def interval(self) -> timedelta:
        return timedelta(minutes=self.opt["interval_minutes"])

    def next_slot(self, after: datetime) -> datetime:
        for i in range(30):  # look ahead over weekends and holidays
            for s in slots(after.date() + timedelta(days=i), self.cal, self.opt["interval_minutes"]):
                if s > after:
                    return s
        raise RuntimeError("no trading day in the next 30 days, check market_calendar.yaml")

    def run_forever(self) -> None:
        done = self.now() - self.interval / 2  # a slot that has just begun still counts
        while True:  # a service runs until it is stopped
            slot = self.next_slot(done)  # the next quarter hour to record
            log.info("Next options snapshot: %s", slot.strftime("%a %d %b %H:%M"))
            due = slot + timedelta(seconds=self.opt["delay_seconds"])
            while (left := (due - self.now()).total_seconds()) > 0:
                self.sleep(min(left, 60))  # short waits, so a sleeping laptop wakes on time
            if self.now() - slot < self.interval / 2:  # too late means the prices belong to another slot
                self._attempt(slot)
            else:
                log.warning("Missed %s: the computer was off, asleep or busy", slot.strftime("%d %b %H:%M"))
            done = max(slot, self.now() - self.interval / 2)

    def _attempt(self, slot: datetime) -> None:
        if self._blocked_on == slot.date():
            return
        day, failures = self._login_failures
        if day == slot.date() and failures >= LOGINS_PER_DAY:
            log.error("Skipped: the Angel One login failed %d times today. Fix it with "
                      "./scripts/set-credentials.sh, then: docker compose up -d", failures)
            return
        try:
            log.info(self.record(slot))
        except LoginError as e:  # must come first: LoginError is a kind of ProviderError
            self._login_failures = (slot.date(), failures + 1 if day == slot.date() else 1)
            log.error("%s", e)
        except AccountError as e:  # nothing will change today, so wait for tomorrow
            self._blocked_on = slot.date()
            log.error("%s No more attempts today.", e)
        except (ProviderError, httpx.HTTPError, SQLAlchemyError) as e:
            log.error("Snapshot %s failed: %s: %s", slot.strftime("%H:%M"), type(e).__name__, e)
        except Exception:  # one odd reply must not stop the following snapshots
            log.exception("Snapshot %s failed", slot.strftime("%H:%M"))

    def record_now(self) -> str:
        now = self.now()
        passed = [s for s in slots(now.date(), self.cal, self.opt["interval_minutes"]) if s <= now]  # today's slots so far
        if passed and now - passed[-1] < self.interval:
            return self.record(passed[-1])
        return self.record(now, save=False)

    def record(self, slot: datetime, save: bool = True) -> str:
        spec = self.conf["instruments"][self.conf["price_instrument"]]
        index = self.provider.quotes(spec["exchange"], [spec["token"]]).get(spec["token"])  # NIFTY first, because it decides the strikes
        if index is None:
            raise ProviderError("no index price in the reply")
        if index.feed_time is None:
            log.warning("The index price has no readable time, so a closed market can't be detected")
        elif save and self.now() - index.feed_time > self.interval:  # an old price means a holiday that the calendar missed
            return f"Nothing saved: the market looks closed, the last index price is from {index.feed_time:%d %b %H:%M}"

        today = slot.date()  # used to pick expiries
        with self.session() as db:
            keep = frozenset((e, float(k), r) for e, k, r in db.execute(
                select(OptionContract.expiry, OptionContract.strike, OptionContract.right).distinct()
                .join(OptionSnapshot).where(OptionSnapshot.slot >= datetime.combine(today, time(0), IST),
                                            OptionContract.underlying == self.opt["underlying"])))
            chosen = choose(self._contract_list(today), index.ltp, today, self.opt["expiries"],  # about 84 contracts
                            self.opt["strikes_each_side"], keep)
            if not chosen:
                raise ProviderError(f"no {self.opt['underlying']} options in the contract list")
            quotes = self.provider.quotes(self.opt["exchange"], [c.token for c in chosen])  # prices for all of them, in batches
            captured, greeks = self.now(), {}  # note the time right after the prices arrive
            for expiry in sorted({c.expiry for c in chosen}):
                try:
                    found = self.provider.option_greeks(self.opt["underlying"], expiry)
                    greeks |= {(expiry, *k): g for k, g in found.items()}  # merge this expiry's Greeks into one dictionary
                except AccountError:
                    raise
                except (ProviderError, httpx.HTTPError) as e:  # prices are still worth saving
                    log.warning("No Greeks for %s: %s", expiry, e)
            rows = [(c, quotes[c.token], greeks.get((c.expiry, c.strike, c.right)))  # pair each contract with its price and Greeks
                    for c in chosen if c.token in quotes]
            result = (f"{len(rows)} of {len(chosen)} contracts, {sum(g is not None for *_, g in rows)} "
                      f"with Greeks, NIFTY {index.ltp:g}")
            if not save:
                return f"The market is closed, so nothing was saved. Angel One answered with {result}"
            if not rows:
                raise ProviderError("no option prices in the reply")
            self._store(db, slot, captured, index.ltp, rows)
        return f"Saved {slot:%d %b %H:%M}: {result}"

    def _contract_list(self, today: date) -> list[Contract]:
        if not self._contracts or self._contracts[0] != today:  # download the large list once a day
            self._contracts = (today, self.provider.option_contracts(self.opt["underlying"]))
        return self._contracts[1]

    def _store(self, db, slot, captured, spot, rows) -> None:
        name = self.opt["underlying"]
        stmt = insert(OptionContract).values([dict(underlying=name, **vars(c)) for c, *_ in rows])
        stmt = stmt.on_conflict_do_update(
            index_elements=["underlying", "expiry", "strike", "right"],
            set_={k: stmt.excluded[k] for k in ("symbol", "token", "lot_size")})
        ids = {(e, float(k), r): i for i, e, k, r in db.execute(stmt.returning(  # the database id for each contract
            OptionContract.id, OptionContract.expiry, OptionContract.strike, OptionContract.right))}
        db.execute(insert(OptionSnapshot).values([dict(
            slot=slot, contract_id=ids[c.expiry, c.strike, c.right], captured_at=captured,
            feed_time=q.feed_time, spot=spot, ltp=q.ltp, bid=q.bid, ask=q.ask, volume=q.volume, oi=q.oi,
            **{k: getattr(g, k, None) for k in ("iv", "delta", "gamma", "theta", "vega")},
            greeks_source="provider" if g else None,
            raw={"quote": q.raw, "greeks": g.raw if g else None}) for c, q, g in rows]
        ).on_conflict_do_nothing())  # the first save of a slot stands
        db.commit()  # nothing is saved until this line
