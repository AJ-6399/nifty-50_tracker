"""Angel One SmartAPI, market data only. This module has no order functions.

It talks to the REST API directly. Angel One's own Python package writes request
details to a log file when a call fails, which would include the PIN on a failed login.
"""
from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta

import httpx
import pyotp

from ..config import IST
from .base import (TIMEFRAMES, AccountError, Bar, Contract, Greeks, LoginError, MarketDataProvider,
                   ProviderError, Quote, RateLimited)

log = logging.getLogger(__name__)

LOGIN = "/rest/auth/angelbroking/user/v1/loginByPassword"  # addresses of the services, below the base URL
CANDLES = "/rest/secure/angelbroking/historical/v1/getCandleData"
SEARCH = "/rest/secure/angelbroking/order/v1/searchScrip"
OPEN_INTEREST = "/rest/secure/angelbroking/historical/v1/getOIData"
QUOTE = "/rest/secure/angelbroking/market/v1/quote/"
GREEKS = "/rest/secure/angelbroking/marketData/v1/optionGreek"
QUOTES_PER_REQUEST = 50
INTERVALS = {"1h": "ONE_HOUR", "1d": "ONE_DAY", "5m": "FIVE_MINUTE", "10m": "TEN_MINUTE",
             "15m": "FIFTEEN_MINUTE", "30m": "THIRTY_MINUTE"}  # our names, and Angel One's names for them
ACCOUNT_BLOCKED = ("dormant",)  # words in a reply that mean only the account holder can fix it
TOO_FAST = ("access rate", "too many requests", "rate limit", "AB1021")  # words in a reply that ask for a slower pace
PAUSES = (5, 10, 20, 40, 60, 60)  # seconds to wait after each such reply, before asking again
SLOWEST = 5                       # the longest regular gap between requests, in seconds
EXPIRED_SESSION = {"AG8001", "AG8002", "AG8003", "AB1010", "AB1011", "AB8050", "AB8051"}  # error codes that mean "log in again"


class AngelOneProvider(MarketDataProvider):
    name = "angel_one"

    def __init__(self, options: dict, credentials: dict[str, str],
                 transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        self._options, self._cred, self._sleep = options, credentials, sleep
        self._usual_gap = self._gap = 60 / options["requests_per_minute"]  # seconds to leave between requests
        self._last = float("-inf")
        self._jwt: str | None = None  # the pass that a login returns, needed by every later request
        self._tokens: dict[str, str] = {}  # instrument ids that were looked up already
        mac = uuid.getnode().to_bytes(6, "big").hex(":")  # this computer's network address, which Angel One asks for
        self._http = httpx.Client(  # one client reuses its connection, which is faster
            base_url=options["base_url"], timeout=options["timeout_seconds"], transport=transport,
            headers={"Accept": "application/json", "X-UserType": "USER", "X-SourceID": "WEB",
                     "X-ClientLocalIP": "127.0.0.1", "X-ClientPublicIP": "127.0.0.1",
                     "X-MACAddress": mac, "X-PrivateKey": credentials["ANGEL_API_KEY"]})

    def days_per_request(self, timeframe: str) -> int:
        if timeframe in self._options["days_per_request"]:
            return self._options["days_per_request"][timeframe]
        candles_a_day = timedelta(minutes=375) / TIMEFRAMES[timeframe]  # the market is open for 375 minutes
        return max(1, int(450 / candles_a_day * 7 / 5))                 # stays below 500 candles a reply

    def check_login(self) -> None:
        self._login()

    def candles(self, instrument, timeframe, start, end):
        rows = self._call(CANDLES, _period(  # ask for candles between two times
            instrument["exchange"], self._token(instrument), timeframe, start, end)) or []
        try:
            return [Bar(datetime.fromisoformat(r[0]).astimezone(IST), *map(float, r[1:5]),  # turn each plain list into a named, typed record
                        int(r[5]) if instrument["has_volume"] else None) for r in rows]
        except (TypeError, ValueError, IndexError) as e:  # the reply had an unexpected shape
            raise ProviderError(f"Angel One sent candles in an unexpected format: {e}") from e

    def option_contracts(self, underlying):
        try:
            response = self._http.get(self._options["contract_list_url"], timeout=120,
                                      headers={"X-PrivateKey": ""})  # a public file
            response.raise_for_status()  # turn an HTTP error into an exception
            rows = response.json()  # a very long list of everything that can be traded
            return [Contract(
                expiry=datetime.strptime(r["expiry"].title(), "%d%b%Y").date(),
                strike=float(r["strike"]) / 100, right=r["symbol"][-2:],  # strikes are in paise
                symbol=r["symbol"], token=r["token"], lot_size=int(r["lotsize"]))
                for r in rows if r["exch_seg"] == "NFO" and r["instrumenttype"] == "OPTIDX"
                and r["name"] == underlying and r["symbol"][-2:] in ("CE", "PE")]
        except (httpx.HTTPError, ValueError, KeyError) as e:
            raise ProviderError(f"Could not read Angel One's contract list: {type(e).__name__} {e}") from e

    def quotes(self, exchange, tokens):
        out = {}
        for i in range(0, len(tokens), QUOTES_PER_REQUEST):  # Angel One accepts 50 at a time
            data = self._call(QUOTE, {"mode": "FULL", "exchangeTokens": {
                exchange: tokens[i:i + QUOTES_PER_REQUEST]}}) or {}
            for r in data.get("fetched") or []:  # "or []" also covers an empty reply
                depth = r.get("depth") or {}
                out[r["symbolToken"]] = Quote(
                    ltp=float(r["ltp"]), bid=_best(depth.get("buy")), ask=_best(depth.get("sell")),
                    volume=_int(r.get("tradeVolume")), oi=_int(r.get("opnInterest")),
                    feed_time=_feed_time(r.get("exchFeedTime")),
                    raw={k: v for k, v in r.items() if k != "depth"})
        return out

    def open_interest(self, exchange, token, timeframe, start, end):
        rows = self._call(OPEN_INTEREST, _period(exchange, token, timeframe, start, end), tries=2, patience=2) or []
        try:
            pairs = [(r["time"], r["oi"]) if isinstance(r, dict) else (r[0], r[-1]) for r in rows]
            return {datetime.fromisoformat(t).astimezone(IST): int(oi) for t, oi in pairs}
        except (KeyError, TypeError, ValueError, IndexError) as e:
            raise ProviderError(f"Angel One sent open interest in an unexpected format: {e}") from e

    def option_greeks(self, underlying, expiry):
        wanted = expiry.strftime("%d%b%Y").upper()  # for example 06JAN2027
        rows = self._call(GREEKS, {"name": underlying, "expirydate": wanted}, tries=2, patience=2) or []
        # Users have reported monthly Greeks in reply to a weekly request, so check the expiry.
        right = [r for r in rows if str(r.get("expiry", "")).upper() == wanted]
        if len(right) < len(rows):
            log.warning("Angel One sent Greeks for another expiry than %s, ignored %d rows",
                        wanted, len(rows) - len(right))
        try:
            return {(float(r["strikePrice"]), r["optionType"]): Greeks(
                iv=float(r["impliedVolatility"]), delta=float(r["delta"]), gamma=float(r["gamma"]),
                theta=float(r["theta"]), vega=float(r["vega"]), raw=r) for r in right}
        except (KeyError, TypeError, ValueError) as e:
            raise ProviderError(f"Angel One sent Greeks in an unexpected format: {e}") from e

    def _token(self, instrument: dict) -> str:
        if instrument.get("token"):  # given in settings.yaml, so no lookup is needed
            return instrument["token"]
        symbol = instrument["symbol"]
        if symbol not in self._tokens:
            found = self._call(SEARCH, {"exchange": instrument["exchange"],
                                        "searchscrip": symbol.removesuffix("-EQ")}) or []
            match = [r["symboltoken"] for r in found if r["tradingsymbol"] == symbol]  # the search also returns similar names, so match exactly
            if not match:
                raise ProviderError(f"Angel One has no instrument named {symbol}")
            self._tokens[symbol] = match[0]
        return self._tokens[symbol]

    def _login(self) -> None:
        # One attempt only: repeated wrong logins can lock the account.
        # A reply that only asks for a slower pace doesn't judge the login, so _send may repeat that.
        def details() -> dict:  # made again for each try, because a code is valid for 30 seconds
            code = pyotp.TOTP(self._cred["ANGEL_TOTP_SECRET"].replace(" ", "")).now()  # makes the same 6-digit code as an authenticator app
            return {"clientcode": self._cred["ANGEL_CLIENT_CODE"], "password": self._cred["ANGEL_PIN"], "totp": code}
        try:
            details()
        except ValueError as e:
            raise LoginError("ANGEL_TOTP_SECRET is not valid. Use the key that Angel One shows "
                             "with the QR code, not the 6-digit code.") from e
        response = self._send(LOGIN, details, {})
        body = _json(response)
        if not body or not body.get("status") or not (body.get("data") or {}).get("jwtToken"):  # the login worked only if a pass came back
            raise LoginError(f"Angel One refused the login: {_reason(response, body)}")
        self._jwt = body["data"]["jwtToken"].removeprefix("Bearer ")  # keep the pass for later requests
        log.info("Logged in to Angel One")

    def _call(self, path: str, payload: dict, tries: int | None = None, patience: int = len(PAUSES)):
        if not self._jwt:  # log in only when it is first needed
            self._login()
        renewed, tries, reason = False, tries or self._options["max_retries"], ""
        for attempt in range(tries):  # try again after a passing problem
            if attempt:
                self._sleep(min(2 ** attempt, 30))  # wait 2, 4, 8 seconds: "exponential backoff"
            try:
                response = self._send(path, lambda: payload, {"Authorization": f"Bearer {self._jwt}"}, patience)
            except httpx.TransportError as e:  # no connection, or no answer in time
                reason = f"connection problem ({type(e).__name__})"
                log.warning("Angel One: %s, attempt %d of %d", reason, attempt + 1, tries)
                continue
            body = _json(response)
            if body and body.get("status") is True:  # success
                return body.get("data")
            code = (body or {}).get("errorcode") or (body or {}).get("errorCode") or ""
            reason = _reason(response, body)
            if any(word in reason.lower() for word in ACCOUNT_BLOCKED):  # stop at once
                raise AccountError(f"Angel One says: {reason}. Reactivate the account with Angel One, then try again.")
            if (code in EXPIRED_SESSION or response.status_code == 401) and not renewed:  # the pass ran out, so renew it, but only once
                renewed = True
                self._login()
                continue
            log.warning("Angel One: %s, attempt %d of %d", reason, attempt + 1, tries)
        raise ProviderError(f"Angel One request failed after {tries} attempts: {reason}")

    def _send(self, path: str, payload: Callable[[], dict], headers: dict, patience: int = len(PAUSES)) -> httpx.Response:
        """Send one request at a steady pace. When Angel One says it is too fast, wait longer each time and
        go on more slowly. Users report such replies far below the published limits, so they are expected."""
        for pause in (*PAUSES[:patience], None):
            wait = self._last + self._gap - time.monotonic()  # how long until the next request is allowed
            if wait > 0:
                self._sleep(wait)
            self._last = time.monotonic()
            response = self._http.post(path, json=payload(), headers=headers)
            if not _too_fast(response):
                self._gap = max(self._usual_gap, self._gap * 0.97)  # slowly back to the usual pace
                return response
            self._gap = min(max(self._gap * 1.5, self._usual_gap), SLOWEST)
            if pause is not None:
                log.info("Angel One asked for a slower pace. Trying again in %d seconds.", pause)
                self._sleep(pause)
        raise RateLimited("Angel One keeps answering \"exceeding access rate\". What was fetched so far is saved.")


def _period(exchange: str, token: str, timeframe: str, start: datetime, end: datetime) -> dict:
    return {"exchange": exchange, "symboltoken": token, "interval": INTERVALS[timeframe],
            "fromdate": start.astimezone(IST).strftime("%Y-%m-%d %H:%M"),  # Angel One expects Indian time
            "todate": end.astimezone(IST).strftime("%Y-%m-%d %H:%M")}


def _too_fast(response: httpx.Response) -> bool:
    if response.status_code == 429:  # the standard code for "too many requests"
        return True
    body = _json(response)
    if body and body.get("status") is True:
        return False
    return any(words.lower() in _reason(response, body).lower() for words in TOO_FAST)


def _best(side: list | None) -> float | None:
    """Best price on one side of the order book; None when nobody is quoting."""
    price = float(side[0].get("price") or 0) if side else 0
    return price or None  # 0 means that nobody is quoting


def _int(value) -> int | None:
    return None if value is None else int(value)


def _feed_time(text: str | None) -> datetime | None:
    try:
        return datetime.strptime(text, "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
    except (TypeError, ValueError):
        return None


def _json(response: httpx.Response) -> dict | None:
    try:
        body = response.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _reason(response: httpx.Response, body: dict | None) -> str:
    if body:
        code = body.get("errorcode") or body.get("errorCode") or ""
        return f"{body.get('message') or 'no message'} {code}".strip()
    return f"HTTP {response.status_code}: {response.text[:120]}"
