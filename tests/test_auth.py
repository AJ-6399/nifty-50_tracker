import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from nifty_app import accounts, cli
from nifty_app import db as database
from nifty_app.db import Account, LoginSession
from nifty_app.web.app import app

pytestmark = pytest.mark.real_login
PASSWORD = "correct horse battery"


@pytest.fixture
def site(db, monkeypatch):
    """The website with one admin and one viewer. Each call returns a new browser."""
    monkeypatch.setattr(database, "session", lambda: type(db)(db.get_bind()))
    accounts.add(db, "Boss", PASSWORD, "admin")
    accounts.add(db, "guest", PASSWORD, "viewer")
    db.commit()

    def browser(name=None, password=PASSWORD, **options):
        c = TestClient(app, **options)
        if name:
            assert c.post("/api/session", json={"name": name, "password": password}).status_code == 200
        return c
    return browser


def addresses():
    """Every address of the API, with something filled in for its parameters."""
    fill = {"run_id": 1, "account_id": 1, "day": "2026-12-22", "expiry": "2026-12-22", "code": "NIFTY50", "timeframe": "1h", "name": "x"}
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            yield method.upper(), path.format(**fill)


def test_visitors_get_no_data(site):
    visitor, found = site(), list(addresses())
    assert ("GET", "/api/overview") in found and ("GET", "/api/reports") in found
    for method, path in found:
        if path not in ("/api/health", "/api/session"):
            assert visitor.request(method, path).status_code == 401, path
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect", "/api/not-there"):
        assert visitor.get(path).status_code == 401, path
    assert visitor.get("/api/session").json() == {"user": None, "ready": True}


def test_viewers_cannot_open_admin_addresses(site):
    viewer, admin = site("guest"), site("BOSS")  # capitals don't matter in the name
    assert viewer.get("/api/reports").status_code == 200
    for path in ("/api/admin/accounts", "/api/data/status", "/openapi.json"):
        assert viewer.get(path).status_code == 403, path
        assert admin.get(path).status_code == 200, path
    assert viewer.post("/api/admin/accounts", json={"name": "friend", "role": "admin"}).status_code == 403


def test_a_wrong_name_and_a_wrong_password_look_the_same(site):
    answers = [site().post("/api/session", json={"name": n, "password": "wrong"}) for n in ("boss", "nobody")]
    assert [a.status_code for a in answers] == [401, 401]
    assert answers[0].json() == answers[1].json()


def test_guessing_is_stopped_for_that_address_only(site):
    c = site()
    attempt = lambda address, password: c.post("/api/session", json={"name": "boss", "password": password},
                                               headers={"X-Forwarded-For": f"9.9.9.9, {address}"}).status_code
    assert [attempt("1.1.1.1", "wrong") for _ in range(11)] == [401] * 10 + [429]
    assert attempt("1.1.1.1", PASSWORD) == 429
    assert attempt("2.2.2.2", PASSWORD) == 200


def test_the_cookie_is_protected(site):
    login = {"name": "boss", "password": PASSWORD}
    cookie = site().post("/api/session", json=login, headers={"X-Forwarded-Proto": "https"}).headers["set-cookie"]
    assert all(word in cookie for word in ("HttpOnly", "Secure", "SameSite=strict"))
    assert "Secure" not in site().post("/api/session", json=login).headers["set-cookie"]  # http://localhost still works


def test_logging_out_ends_the_session_on_the_server(site):
    c = site("boss")
    token = c.cookies["nifty_session"]
    c.delete("/api/session")
    assert TestClient(app, cookies={"nifty_session": token}).get("/api/reports").status_code == 401


def test_sessions_expire(site, db):
    c = site("boss")
    db.execute(update(LoginSession).values(expires_at=LoginSession.expires_at - accounts.timedelta(days=accounts.SESSION_DAYS)))
    db.commit()
    assert c.get("/api/reports").status_code == 401


def test_other_sites_cannot_change_anything(site):
    c = site("boss")
    assert c.post("/api/admin/accounts", json={"name": "friend"}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert len(c.get("/api/admin/accounts").json()) == 2


def test_only_hashes_are_stored(site, db):
    token = site("boss").cookies["nifty_session"]
    hashes = db.scalars(select(Account.password_hash)).all()
    assert len(set(hashes)) == 2 and not any(PASSWORD in h for h in hashes)  # the same password, two different hashes
    assert db.scalars(select(LoginSession.token_hash)).all() == [accounts.fingerprint(token)]


def test_an_admin_manages_accounts(site):
    admin = site("boss")
    made = admin.post("/api/admin/accounts", json={"name": "Friend"}).json()
    friend = site(made["name"], made["password"])
    assert friend.get("/api/session").json()["user"] == {"name": "friend", "role": "viewer"}
    assert admin.post("/api/admin/accounts", json={"name": "friend"}).status_code == 400
    ids = {a["name"]: a["id"] for a in admin.get("/api/admin/accounts").json()}
    new = admin.post(f"/api/admin/accounts/{ids['friend']}/password").json()["password"]
    assert friend.get("/api/reports").status_code == 401  # the old session has ended
    friend = site("friend", new)
    assert admin.delete(f"/api/admin/accounts/{ids['friend']}").status_code == 200
    assert friend.get("/api/reports").status_code == 401
    assert admin.delete(f"/api/admin/accounts/{ids['boss']}").status_code == 400  # never the own account


def test_changing_the_password_logs_out_the_other_browsers(site):
    here, there = site("guest"), site("guest")
    change = lambda current, new: here.put("/api/account/password", json={"current": current, "new": new}).status_code
    assert change("wrong", "another long password") == 400
    assert change(PASSWORD, "short") == 400
    assert change(PASSWORD, "another long password") == 200
    assert here.get("/api/reports").status_code == 200 and there.get("/api/reports").status_code == 401
    site("guest", "another long password")


def test_the_command_creates_and_resets_an_account(site, monkeypatch):
    monkeypatch.setattr(cli, "getpass", lambda _: "typed in the terminal")
    with pytest.raises(SystemExit) as done:
        cli.main(["account", "owner"])
    assert done.value.code == 0
    assert site("owner", "typed in the terminal").get("/api/admin/accounts").status_code == 200
    with pytest.raises(SystemExit):
        cli.main(["account", "guest", "--viewer"])
    site("guest", "typed in the terminal")
