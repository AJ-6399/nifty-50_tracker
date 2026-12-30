"""What every market data provider must offer. The rest of the app only uses this."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime, timedelta

TIMEFRAMES = {"1h": timedelta(hours=1), "1d": timedelta(days=1),
              **{f"{n}m": timedelta(minutes=n) for n in (5, 10, 15, 30)}}  # how long each candle lasts


class ProviderError(Exception):  # anything that goes wrong with a provider
    pass


class LoginError(ProviderError):  # separate, because retrying a login is risky
    pass


class RateLimited(ProviderError):
    """The provider still refuses after several waits, because it was asked too often."""


class AccountError(ProviderError):  # the account itself is blocked, so trying again can't help
    pass


@dataclass(frozen=True)
class Bar:
    ts: datetime  # start of the candle, with time zone
    open: float
    high: float
    low: float
    close: float
    volume: int | None


@dataclass(frozen=True)
class Contract:
    expiry: date
    strike: float
    right: str  # CE or PE
    symbol: str
    token: str
    lot_size: int


@dataclass(frozen=True)
class Quote:
    ltp: float
    bid: float | None
    ask: float | None
    volume: int | None
    oi: int | None
    feed_time: datetime | None  # when the exchange last sent an update
    raw: dict


@dataclass(frozen=True)
class Greeks:
    """As supplied by the provider, never estimated here."""
    iv: float
    delta: float
    gamma: float
    theta: float
    vega: float
    raw: dict


class MarketDataProvider(ABC):  # ABC: a contract that each provider must fulfil
    name: str  # saved beside the data to show where it came from

    @abstractmethod
    def check_login(self) -> None:
        """Raise LoginError when the saved credentials don't work."""

    @abstractmethod
    def days_per_request(self, timeframe: str) -> int: ...

    @abstractmethod
    def candles(self, instrument: dict, timeframe: str, start: datetime, end: datetime) -> list[Bar]:
        """Candles that start in [start, end]. `instrument` is its settings.yaml entry."""

    @abstractmethod
    def option_contracts(self, underlying: str) -> list[Contract]:
        """Every listed option on the underlying, from the exchange's contract list."""

    @abstractmethod
    def quotes(self, exchange: str, tokens: list[str]) -> dict[str, Quote]:
        """Live quotes by token. A token without a quote is left out."""

    @abstractmethod
    def open_interest(self, exchange: str, token: str, timeframe: str, start: datetime,
                      end: datetime) -> dict[datetime, int]:
        """Past open interest of a contract that hasn't expired, by candle start."""

    @abstractmethod
    def option_greeks(self, underlying: str, expiry: date) -> dict[tuple[float, str], Greeks]:
        """Greeks by (strike, CE or PE)."""
