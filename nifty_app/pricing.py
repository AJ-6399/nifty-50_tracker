"""Black-Scholes prices and Greeks for European options, which NIFTY options are.

Used when the provider sends no Greeks. Results are estimates and are always labelled "model".
Units match what brokers show: theta per calendar day, vega per 1 point of volatility, IV in percent.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import erf, exp, log, pi, sqrt

LOWEST_IV, HIGHEST_IV = 0.005, 5.0  # search between 0.5% and 500% a year


@dataclass(frozen=True)
class ModelGreeks:
    iv: float
    delta: float
    gamma: float
    theta: float
    vega: float


def _cdf(x: float) -> float:
    return (1 + erf(x / sqrt(2))) / 2         # chance that a normal variable is below x


def _pdf(x: float) -> float:
    return exp(-x * x / 2) / sqrt(2 * pi)     # height of the normal curve at x


def _d1_d2(forward: float, strike: float, years: float, vol: float) -> tuple[float, float]:
    width = vol * sqrt(years)                 # the typical size of the move until expiry
    d1 = log(forward / strike) / width + width / 2
    return d1, d1 - width


def price(forward: float, strike: float, years: float, rate: float, vol: float, right: str) -> float:
    d1, d2 = _d1_d2(forward, strike, years, vol)
    sign = 1 if right == "CE" else -1         # a put is the same formula with the signs turned
    return exp(-rate * years) * sign * (forward * _cdf(sign * d1) - strike * _cdf(sign * d2))


def implied_vol(premium: float, forward: float, strike: float, years: float, rate: float, right: str) -> float | None:
    """The volatility that makes the model price equal the market premium."""
    low, high = LOWEST_IV, HIGHEST_IV
    if years <= 0 or not (price(forward, strike, years, rate, low, right) < premium
                          < price(forward, strike, years, rate, high, right)):
        return None                           # no volatility can explain this premium
    while high - low > 1e-7:                  # bisection: halve the range until it is tiny
        middle = (low + high) / 2
        if price(forward, strike, years, rate, middle, right) < premium:
            low = middle                      # the premium is higher, so volatility must be too
        else:
            high = middle
    return (low + high) / 2


def greeks(premium: float, spot: float, forward: float, strike: float, years: float, rate: float,
           right: str) -> ModelGreeks | None:
    vol = implied_vol(premium, forward, strike, years, rate, right)
    if vol is None:
        return None
    d1, d2 = _d1_d2(forward, strike, years, vol)
    sign = 1 if right == "CE" else -1
    discount = exp(-rate * years)             # value today of 1 rupee at expiry
    carry = discount * forward / spot         # links a move in the index to a move in the forward
    dividend = rate - log(forward / spot) / years
    yearly_theta = (-spot * carry * _pdf(d1) * vol / (2 * sqrt(years))
                    - sign * rate * strike * discount * _cdf(sign * d2)
                    + sign * dividend * spot * carry * _cdf(sign * d1))
    return ModelGreeks(
        iv=vol * 100,
        delta=sign * carry * _cdf(sign * d1),
        gamma=carry * _pdf(d1) / (spot * vol * sqrt(years)),
        theta=yearly_theta / 365,
        vega=spot * carry * _pdf(d1) * sqrt(years) / 100)


def implied_forward(spot: float, years: float, rate: float, pairs: dict[float, tuple[float, float]]) -> float:
    """The index level that option prices expect at expiry, from call and put prices at one strike.

    Put-call parity: call - put = (forward - strike) x discount. The strikes nearest the money
    trade most, so the middle value of the nearest three is used.
    """
    near = sorted(pairs, key=lambda k: abs(k - spot))[:3]
    found = sorted(k + (pairs[k][0] - pairs[k][1]) * exp(rate * years) for k in near)
    return found[len(found) // 2] if found else spot * exp(rate * years)
