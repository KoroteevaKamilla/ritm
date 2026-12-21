import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import current_app, g


def get_db():
    if "db" not in g:
        db = sqlite3.connect(current_app.config["DATABASE"], isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        g.db = db
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def transaction(db):
    # Захватываем запись до чтения статуса или цены.
    with db:
        db.execute("BEGIN IMMEDIATE")
        yield


def init_db():
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    db = get_db()
    db.executescript(schema)
    with transaction(db):
        columns = {row["name"] for row in db.execute("PRAGMA table_info(subscriptions)")}
        if "is_deleted" not in columns:
            db.execute("""
                ALTER TABLE subscriptions ADD COLUMN is_deleted INTEGER NOT NULL DEFAULT 0
                CHECK (is_deleted IN (0, 1) AND (is_deleted = 0 OR is_active = 0))
            """)
