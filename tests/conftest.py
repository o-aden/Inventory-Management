from datetime import date

import pytest

from inventory import create_app
from inventory.db import initialize, open_database


@pytest.fixture
def today():
    return date(2026, 12, 11)


@pytest.fixture
def app(tmp_path, today):
    config = {
        "TESTING": True,
        "DATABASE": tmp_path / "inventory.sqlite",
        "DEMO_DATABASE": tmp_path / "demo.sqlite",
        "TODAY": lambda: today,
    }
    with open_database(config["DATABASE"]) as db:
        initialize(db)
    return create_app(config)


@pytest.fixture
def db(app):
    with open_database(app.config["DATABASE"], existing=True) as connection:
        yield connection


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def form(client):
    token = "test-session-form-token"
    with client.session_transaction() as session:
        session["csrf_token"] = token

    def submit(url, **data):
        return client.post(url, data={"csrf_token": token, **data})

    return submit
