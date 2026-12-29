"""Settings come from config/*.yaml, secrets and the database address from .env."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent  # project folder, found from this file's own location
ENV_FILE = ROOT / ".env"
IST = ZoneInfo("Asia/Kolkata")  # all market times are in Indian time
CREDENTIAL_KEYS = ("ANGEL_API_KEY", "ANGEL_CLIENT_CODE", "ANGEL_PIN", "ANGEL_TOTP_SECRET")


class ConfigError(Exception):  # raised when a setting is missing, so the user sees one clear line
    pass


def env(name: str) -> str | None:
    """A real environment variable wins over .env."""
    return os.environ.get(name) or dotenv_values(ENV_FILE).get(name) or None  # Docker passes these in as environment variables


def _load(name: str) -> dict:
    folder = Path(env("NIFTY_CONFIG_DIR") or ROOT / "config")  # the folder can be moved without changing code
    return yaml.safe_load((folder / name).read_text())  # safe_load reads plain data only and never runs code from the file


def settings() -> dict:
    return _load("settings.yaml")


def strategy_rules() -> dict:
    return _load("strategies.yaml")


def database_url() -> str:
    url = env("DATABASE_URL")
    if not url:  # stop early instead of failing later with a confusing error
        raise ConfigError("DATABASE_URL is not set. Run the app with docker compose.")
    return url


def credentials() -> dict[str, str]:
    found = {k: env(k) for k in CREDENTIAL_KEYS}  # look up all four at once
    missing = [k for k, v in found.items() if not v]  # so that one message can name everything that is absent
    if missing:
        raise ConfigError(
            f"Missing {', '.join(missing)}. Run ./scripts/set-credentials.sh, then: docker compose up -d"
        )
    return found


@dataclass(frozen=True)  # frozen: the calendar can't be changed by accident once loaded
class MarketCalendar:
    holidays: frozenset[date]  # a set makes "is this day a holiday?" instant
    years: frozenset[int]  # years that the holiday list covers
    special: dict[date, str] = field(default_factory=dict)  # weekend and Muhurat sessions
    open: time = time(9, 15)
    close: time = time(15, 30)

    def session_kind(self, day: date) -> str | None:
        """'full', 'short', or None when the market is expected to be closed."""
        if day in self.special:  # checked first, because special sessions fall on holidays and weekends
            return self.special[day]
        if day.weekday() >= 5 or day in self.holidays:  # 5 is Saturday, 6 is Sunday
            return None
        return "full"


def market_calendar() -> MarketCalendar:
    raw, session = _load("market_calendar.yaml"), settings()["session"]
    return MarketCalendar(
        holidays=frozenset(date.fromisoformat(d) for ds in raw["holidays"].values() for d in ds),
        years=frozenset(int(y) for y in raw["holidays"]),
        special={date.fromisoformat(d): k for d, k in raw["special_sessions"].items()},
        open=time.fromisoformat(session["open"]),
        close=time.fromisoformat(session["close"]),
    )
