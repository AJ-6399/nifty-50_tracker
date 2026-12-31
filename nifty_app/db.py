from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import date, datetime
from functools import lru_cache

from sqlalchemy import (BigInteger, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text,
                        UniqueConstraint, create_engine, func, select)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import database_url


log = logging.getLogger(__name__)


class Base(DeclarativeBase):  # SQLAlchemy collects every table that inherits from this
    pass


class Instrument(Base):
    __tablename__ = "instruments"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)  # for example NIFTY50


class Candle(Base):
    """The primary key makes a duplicate candle impossible."""
    __tablename__ = "candles"
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(8), primary_key=True)  # 1h or 1d
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)  # candle start
    open: Mapped[float] = mapped_column(Numeric(14, 4, asdecimal=False))  # Numeric stores exact decimals, unlike floating point
    high: Mapped[float] = mapped_column(Numeric(14, 4, asdecimal=False))
    low: Mapped[float] = mapped_column(Numeric(14, 4, asdecimal=False))
    close: Mapped[float] = mapped_column(Numeric(14, 4, asdecimal=False))
    volume: Mapped[int | None] = mapped_column(BigInteger)  # empty for the index, which isn't traded
    source: Mapped[str] = mapped_column(String(40))  # which provider sent it
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FetchRun(Base):
    """One row for each download, so that any stored result can be traced."""
    __tablename__ = "fetch_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(40))
    instrument: Mapped[str] = mapped_column(String(40))
    timeframe: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(12))  # running, ok, failed
    received: Mapped[int] = mapped_column(Integer, default=0)  # candles the provider sent
    inserted: Mapped[int] = mapped_column(Integer, default=0)  # candles that were new
    revised: Mapped[int] = mapped_column(Integer, default=0)   # stored value changed at source
    rejected: Mapped[int] = mapped_column(Integer, default=0)  # impossible prices
    error: Mapped[str | None] = mapped_column(Text)


class OptionContract(Base):
    __tablename__ = "option_contracts"
    __table_args__ = (UniqueConstraint("underlying", "expiry", "strike", "right"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    underlying: Mapped[str] = mapped_column(String(40))
    expiry: Mapped[date] = mapped_column(Date)  # the day the contract ends
    strike: Mapped[float] = mapped_column(Numeric(12, 2, asdecimal=False))
    right: Mapped[str] = mapped_column(String(2))  # CE is a call, PE is a put
    symbol: Mapped[str] = mapped_column(String(40))
    token: Mapped[str] = mapped_column(String(20))  # the provider's id for the contract
    lot_size: Mapped[int] = mapped_column(Integer)  # units in one lot


class OptionSnapshot(Base):
    """One contract at one 15-minute slot. The raw reply is kept because it can't be fetched again."""
    __tablename__ = "option_snapshots"
    slot: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    contract_id: Mapped[int] = mapped_column(ForeignKey("option_contracts.id"), primary_key=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # when the app asked
    feed_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # when the exchange last updated the price
    spot: Mapped[float] = mapped_column(Numeric(14, 4, asdecimal=False))  # NIFTY at that moment
    ltp: Mapped[float] = mapped_column(Numeric(14, 4, asdecimal=False))  # last traded price, the premium
    bid: Mapped[float | None] = mapped_column(Numeric(14, 4, asdecimal=False))  # best buying price
    ask: Mapped[float | None] = mapped_column(Numeric(14, 4, asdecimal=False))  # best selling price
    volume: Mapped[int | None] = mapped_column(BigInteger)
    oi: Mapped[int | None] = mapped_column(BigInteger)  # open interest: contracts still open
    iv: Mapped[float | None] = mapped_column(Float)  # implied volatility
    delta: Mapped[float | None] = mapped_column(Float)  # premium change for a 1-point move in NIFTY
    gamma: Mapped[float | None] = mapped_column(Float)  # how fast delta changes
    theta: Mapped[float | None] = mapped_column(Float)  # premium lost per day as expiry nears
    vega: Mapped[float | None] = mapped_column(Float)  # premium change for a 1-point change in IV
    greeks_source: Mapped[str | None] = mapped_column(String(20))  # provider, or empty
    source: Mapped[str] = mapped_column(String(10), server_default="live")  # live quote, or candle
    raw: Mapped[dict] = mapped_column(JSONB)  # JSONB: searchable JSON inside PostgreSQL


class BacktestRun(Base):
    """One backtest of one strategy, with everything needed to repeat it."""
    __tablename__ = "backtest_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    strategy: Mapped[str] = mapped_column(String(40), index=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    rules: Mapped[dict] = mapped_column(JSONB)          # the settings that were used
    data_hash: Mapped[str] = mapped_column(String(64))  # a fingerprint of the candles that were used
    gaps: Mapped[int] = mapped_column(Integer)          # gaps in the candles, when the user allowed them
    summary: Mapped[list] = mapped_column(JSONB)        # statistics for each kind of signal
    patterns: Mapped[list] = mapped_column(JSONB)       # formations found, confirmed and failed


class BacktestSignal(Base):
    __tablename__ = "backtest_signals"
    run_id: Mapped[int] = mapped_column(ForeignKey("backtest_runs.id", ondelete="CASCADE"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # start of the signal candle
    kind: Mapped[str] = mapped_column(String(40))
    direction: Mapped[int] = mapped_column(Integer)                # +1 expects a rise, -1 a fall
    level: Mapped[float] = mapped_column(Float)
    result: Mapped[str] = mapped_column(String(10))                # success, failed or open
    details: Mapped[dict] = mapped_column(JSONB)                   # context, movement and trade


class Account(Base):
    """Someone who may log in to the website."""
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)  # always in small letters
    password_hash: Mapped[str] = mapped_column(String(200))     # can check a password but can't reveal it
    role: Mapped[str] = mapped_column(String(10))               # admin or viewer
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_login: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginSession(Base):
    """One logged-in browser."""
    __tablename__ = "login_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


DOWNLOAD_LOCK = 50_0915  # any fixed number; it names the lock


@contextmanager
def one_download(db):
    """Only one download at a time, also across containers. Two at once would double the pace
    of requests, and the provider would refuse some of them."""
    with db.get_bind().connect().execution_options(isolation_level="AUTOCOMMIT") as c:  # PostgreSQL drops the lock if this connection dies
        if not c.scalar(select(func.pg_try_advisory_lock(DOWNLOAD_LOCK))):
            log.info("Another download is running. Waiting for it to finish.")
            c.execute(select(func.pg_advisory_lock(DOWNLOAD_LOCK)))
        try:
            yield
        finally:
            c.execute(select(func.pg_advisory_unlock(DOWNLOAD_LOCK)))


@lru_cache  # build the connection pool once, then reuse it
def _factory(url: str) -> sessionmaker:
    return sessionmaker(create_engine(url, pool_pre_ping=True))  # pre_ping replaces a connection that has died


def session():
    return _factory(database_url())()
