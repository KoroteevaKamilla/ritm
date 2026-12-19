from datetime import date
from secrets import token_hex

import pytest

from app import create_app
from app.db import get_db


@pytest.fixture
def config(tmp_path):
    return dict(TESTING=True, DATABASE=tmp_path / "test.sqlite3", SECRET_KEY=token_hex(),
                TODAY=lambda: date(2026, 3, 31), DEMO=False)


@pytest.fixture
def app(config):
    return create_app(config)


@pytest.fixture
def db(app):
    with app.app_context():
        yield get_db()


@pytest.fixture
def client(app):
    return app.test_client()
