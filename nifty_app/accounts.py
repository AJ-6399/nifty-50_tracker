"""Who may log in: accounts, passwords and login sessions."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from threading import BoundedSemaphore

from sqlalchemy import delete, select

from .db import Account, LoginSession

ROLES = ("admin", "viewer")  # a viewer reads the market pages; an admin also sees the data checks and the accounts
SESSION_DAYS = 7
SHORTEST = 12  # characters in a password
SCRYPT = dict(n=2**14, r=8, p=5)  # the cost of one guess: 16 MB of memory and a noticeable moment
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{1,39}")
_two_at_once = BoundedSemaphore(2)  # many logins at the same moment can't use up the machine's memory


class AccountError(Exception):  # a problem that the person can put right
    pass


def _scrypt(password: str, salt: bytes) -> bytes:
    with _two_at_once:
        return hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)


def hash_password(password: str) -> str:
    """A random salt makes two equal passwords look different in the database."""
    if len(password) < SHORTEST:
        raise AccountError(f"Use at least {SHORTEST} characters for the password.")
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{_scrypt(password, salt).hex()}"


def matches(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)).hex(), digest)  # takes equally long for any wrong value


NOBODY = f"{'00' * 16}:{'00' * 64}"  # compared when the name is unknown, so the answer takes as long as for a known one


def find(db, name: str) -> Account | None:
    return db.scalar(select(Account).where(Account.name == name.strip().lower()))


def check(db, name: str, password: str) -> Account | None:
    """The account, when the name and the password are both right."""
    account = find(db, name)
    right = matches(password, account.password_hash if account else NOBODY)
    return account if account and right else None


def add(db, name: str, password: str, role: str) -> Account:
    name = name.strip().lower()
    if not NAME.fullmatch(name):
        raise AccountError("Use 2 to 40 letters, digits, dots, dashes or underscores for the user name.")
    if role not in ROLES:
        raise AccountError(f"The role must be one of: {', '.join(ROLES)}.")
    if find(db, name):
        raise AccountError(f"There is already an account called {name}.")
    account = Account(name=name, password_hash=hash_password(password), role=role)
    db.add(account)
    db.flush()  # fills in the id
    return account


def set_password(db, account: Account, password: str, keep: str | None = None) -> None:
    """Changes the password and logs the account out everywhere, except in the session `keep`."""
    account.password_hash = hash_password(password)
    db.execute(delete(LoginSession).where(LoginSession.account_id == account.id,
                                          LoginSession.token_hash != (fingerprint(keep) if keep else "")))


# Sessions. The browser holds a random token, and the database only its fingerprint,
# so a copy of the database can't be used to log in.

def fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db, account: Account) -> str:
    now = datetime.now(timezone.utc)
    db.execute(delete(LoginSession).where(LoginSession.expires_at < now))  # tidy up old ones
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(token_hash=fingerprint(token), account_id=account.id, expires_at=now + timedelta(days=SESSION_DAYS)))
    account.last_login = now
    return token


def end_session(db, token: str) -> None:
    db.execute(delete(LoginSession).where(LoginSession.token_hash == fingerprint(token)))


def who(db, token: str) -> Account | None:
    """The account behind a token, unless the session has ended."""
    return db.scalar(select(Account).join(LoginSession).where(
        LoginSession.token_hash == fingerprint(token), LoginSession.expires_at > datetime.now(timezone.utc)))
