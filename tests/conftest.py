import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from nifty_app.db import Base

URL = os.environ.get("TEST_DATABASE_URL")
SCHEMA = f"nifty_tests_{uuid.uuid4().hex[:8]}"  # a random name lets test runs happen side by side


@pytest.fixture  # pytest hands the result to any test with a "db" argument
def db():
    """Tests run in their own schema, so they never touch your stored candles."""
    if not URL:
        pytest.skip("set TEST_DATABASE_URL to run the database tests")
    engine = create_engine(URL, connect_args={"options": f"-csearch_path={SCHEMA}"})
    with engine.begin() as c:
        c.execute(text(f"drop schema if exists {SCHEMA} cascade"))
        c.execute(text(f"create schema {SCHEMA}"))
        Base.metadata.create_all(c)  # create empty tables
    with Session(engine) as s:
        yield s  # the test runs here; the lines below clean up
    with engine.begin() as c:
        c.execute(text(f"drop schema {SCHEMA} cascade"))
    engine.dispose()


@pytest.fixture(autouse=True)  # used by every test without asking
def reports_folder(tmp_path, monkeypatch):
    """Reports made by tests go to a temporary folder."""
    monkeypatch.setenv("NIFTY_REPORTS_DIR", str(tmp_path / "reports"))


@pytest.fixture(autouse=True)
def own_lock(monkeypatch):
    """Tests share the database with the app, so they use a lock of their own."""
    monkeypatch.setattr("nifty_app.db.DOWNLOAD_LOCK", uuid.uuid4().int % 2**62)


@pytest.fixture(autouse=True)
def signed_in(request, monkeypatch):
    """Tests call the API as an admin, except those marked real_login."""
    from nifty_app.web import auth
    auth._failures.clear()
    if "real_login" not in request.keywords:
        monkeypatch.setattr(auth, "current_user", lambda _: auth.User(0, "tester", "admin"))
