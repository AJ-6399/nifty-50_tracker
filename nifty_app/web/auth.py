"""The login of the website. Every address under /api/ needs one, unless it is listed as open."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from ipaddress import ip_address, ip_network
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from .. import accounts
from .. import db as database
from ..config import IST
from ..db import Account

COOKIE = "nifty_session"
OPEN = {"/api/health", "/api/session"}  # everything else under /api/ is closed, also addresses added later
ADMIN_ONLY = ("/api/admin/", "/api/data/", "/docs", "/redoc", "/openapi.json")
TRIES, PERIOD = 10, 15 * 60  # wrong passwords allowed from one address, and for how many seconds they count

router = APIRouter()


@dataclass(frozen=True)
class User:
    id: int
    name: str
    role: str


def current_user(request: Request) -> User | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with database.session() as s:
        a = accounts.who(s, token)
        return User(a.id, a.name, a.role) if a else None


async def guard(request: Request, call_next):
    """Runs before every request, so no page can forget to ask for the login."""
    path = request.scope["path"]  # the same value that the router uses, so the two can't disagree
    admin_only = path.startswith(ADMIN_ONLY)
    if not path.startswith("/api/") and not admin_only:
        return await call_next(request)  # the pages themselves hold no data
    if request.method not in ("GET", "HEAD") and request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        return JSONResponse({"detail": "Requests from other sites are refused."}, 403)
    request.state.user = await run_in_threadpool(current_user, request)
    if path not in OPEN:
        if not request.state.user:
            return JSONResponse({"detail": "Log in first."}, 401)
        if admin_only and request.state.user.role != "admin":
            return JSONResponse({"detail": "Only an admin can open this."}, 403)
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "private, no-store")  # nothing stays in the browser after logging out
    return response


# Slowing down guesses

_failures: dict[str, list[float]] = defaultdict(list)
_lock = Lock()


def _address(request: Request) -> str:
    """Where the request came from. The website container adds the visitor's address as the last entry."""
    seen = request.headers.get("x-forwarded-for", "").split(",")[-1].strip() or (request.client.host if request.client else "")
    try:
        ip = ip_address(seen)
    except ValueError:
        return "unknown"
    return str(ip) if ip.version == 4 else str(ip_network(f"{ip}/64", strict=False))  # one home usually owns a whole /64


def _count_try(request: Request) -> str:
    """Counts the try before the password is checked, so many at once can't slip through."""
    address, now = _address(request), monotonic()
    with _lock:
        for key in [k for k, times in _failures.items() if times[-1] < now - PERIOD]:
            del _failures[key]
        recent = [t for t in _failures.get(address, []) if t > now - PERIOD]
        if len(recent) >= TRIES:
            raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")
        _failures[address] = [*recent, now]
    return address


def _forget_tries(address: str) -> None:
    with _lock:
        _failures.pop(address, None)


# Logging in and out

class Login(BaseModel):
    name: str = Field(max_length=100)
    password: str = Field(max_length=200)


class NewPassword(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


@router.get("/api/session")
def session(request: Request):
    """Who is logged in. `ready` is false until the first account exists."""
    user = request.state.user
    with database.session() as s:
        ready = bool(user) or s.scalar(select(Account.id).limit(1)) is not None
    return {"user": user and {"name": user.name, "role": user.role}, "ready": ready}


@router.post("/api/session")
def log_in(login: Login, request: Request, response: Response):
    address = _count_try(request)
    with database.session() as s:
        account = accounts.check(s, login.name, login.password)
        if not account:
            raise HTTPException(401, "The user name or password is wrong.")  # doesn't say which one
        token = accounts.start_session(s, account)
        user = {"name": account.name, "role": account.role}
        s.commit()
    _forget_tries(address)
    response.set_cookie(COOKIE, token, max_age=accounts.SESSION_DAYS * 86400,
                        httponly=True,       # scripts on the page can't read it
                        samesite="strict",   # other sites can't make the browser send it
                        secure=request.headers.get("x-forwarded-proto") == "https")  # on the website, only over HTTPS
    return {"user": user, "ready": True}


@router.delete("/api/session")
def log_out(request: Request, response: Response):
    if token := request.cookies.get(COOKIE):
        with database.session() as s:
            accounts.end_session(s, token)
            s.commit()
    response.delete_cookie(COOKIE)
    return {"user": None, "ready": True}


@router.put("/api/account/password")
def change_password(body: NewPassword, request: Request):
    address = _count_try(request)
    with database.session() as s:
        account = accounts.check(s, request.state.user.name, body.current)
        if not account:
            raise HTTPException(400, "The current password is wrong.")
        _forget_tries(address)
        try:
            accounts.set_password(s, account, body.new, keep=request.cookies.get(COOKIE))
        except accounts.AccountError as e:
            raise HTTPException(400, str(e))
        s.commit()
    return {"changed": True}


# Accounts, for admins

class NewAccount(BaseModel):
    name: str = Field(max_length=100)
    role: str = "viewer"


def _other(s, account_id: int, request: Request) -> Account:
    """An account that isn't the admin's own, so that at least one admin always remains."""
    if account_id == request.state.user.id:
        raise HTTPException(400, "You can't do this to your own account.")
    if not (account := s.get(Account, account_id)):
        raise HTTPException(404, "There is no such account.")
    return account


@router.get("/api/admin/accounts")
def list_accounts():
    with database.session() as s:
        return [dict(id=a.id, name=a.name, role=a.role, created=a.created_at.astimezone(IST),
                     last_login=a.last_login and a.last_login.astimezone(IST))
                for a in s.scalars(select(Account).order_by(Account.name))]


@router.post("/api/admin/accounts")
def add_account(body: NewAccount):
    """The password is made here and shown once. Only its hash is stored."""
    password = token_urlsafe(12)
    with database.session() as s:
        try:
            account = accounts.add(s, body.name, password, body.role)
        except accounts.AccountError as e:
            raise HTTPException(400, str(e))
        name = account.name
        s.commit()
    return {"name": name, "password": password}


@router.post("/api/admin/accounts/{account_id}/password")
def reset_password(account_id: int, request: Request):
    password = token_urlsafe(12)
    with database.session() as s:
        account = _other(s, account_id, request)
        accounts.set_password(s, account, password)
        name = account.name
        s.commit()
    return {"name": name, "password": password}


@router.delete("/api/admin/accounts/{account_id}")
def remove_account(account_id: int, request: Request):
    with database.session() as s:
        s.delete(_other(s, account_id, request))  # its sessions go with it
        s.commit()
    return {"removed": True}
