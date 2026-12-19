import sqlite3
from datetime import date

import pytest

from app import create_app
from app.db import get_db, init_db
from app.operations import (
    Conflict, change_activity, create_subscription, edit_subscription,
    extend_plan, finish_payment, subscription,
)

JAN = date(2026, 1, 31)
MAR = date(2026, 3, 31)


def create(db):
    values = dict(name="Курс", category="Учёба", amount_kopecks=50000, period="month",
                  first_charge_date="2025-01-31", creation_key="test")
    return create_subscription(db, values, JAN)


def rows(db):
    return {row["planned_date"]: dict(row) for row in db.execute("SELECT * FROM payments")}


def test_extend_on_open_and_restart(app, db, client, config):
    create(db)
    original = rows(db)
    assert len(original) == 13
    assert min(original) == "2026-01-31"
    assert max(original) == "2027-01-31"
    extend_plan(db, JAN)
    assert rows(db) == original
    assert client.get("/").status_code == 200
    assert len(rows(db)) == 15
    app.config["TODAY"] = lambda: date(2026, 4, 30)
    assert client.get("/calendar").status_code == 200
    assert len(rows(db)) == 16
    assert max(rows(db)) == "2027-04-30"
    with create_app(config).app_context():
        init_db()
        assert rows(get_db()) == rows(db)
        assert get_db().execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_history_and_persistent_resume_boundary(db, config):
    sub_id = create(db)
    initial = rows(db)
    finish_payment(db, initial["2026-04-30"]["id"], "paid", MAR, MAR)
    finish_payment(db, initial["2026-05-31"]["id"], "skipped", None, MAR)
    history = {day: row for day, row in rows(db).items() if day <= "2026-05-31"}
    edit_subscription(db, sub_id, dict(name="Курс 2", category="Языки", amount_kopecks=70000), MAR)
    updated = rows(db)
    for day, old in history.items():
        assert updated[day] == old
    assert updated["2026-06-30"]["amount_kopecks"] == 70000
    change_activity(db, sub_id, False, MAR)
    extend_plan(db, date(2026, 7, 1))
    assert rows(db) == history
    assert not subscription(db, sub_id)["is_active"]
    with pytest.raises(Conflict):
        change_activity(db, sub_id, False, MAR)
    resume = date(2026, 8, 31)
    change_activity(db, sub_id, True, resume)
    assert subscription(db, sub_id)["is_active"]
    assert rows(db)["2026-08-31"]["amount_kopecks"] == 70000
    with create_app(config).app_context():
        reopened = get_db()
        extend_plan(reopened, MAR)
        after = rows(reopened)
        assert "2026-06-30" not in after and "2026-07-31" not in after
        assert {k: after[k] for k in history} == history
        assert len(after) == len(history) + 13


def test_invalid_transitions_and_future_payment(db):
    create(db)
    payment = rows(db)["2026-01-31"]["id"]
    with pytest.raises(ValueError):
        finish_payment(db, payment, "paid", date(2026, 4, 1), MAR)
    assert rows(db)["2026-01-31"]["status"] == "pending"
    finish_payment(db, payment, "paid", MAR, MAR)
    before = rows(db)
    with pytest.raises(Conflict):
        finish_payment(db, payment, "skipped", None, MAR)
    assert rows(db) == before


def test_constraints_and_rollback(db):
    db.execute("""
        CREATE TEMP TRIGGER fail_plan BEFORE INSERT ON payments
        WHEN NEW.planned_date = '2026-03-31'
        BEGIN SELECT RAISE(ABORT, 'test'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="test"):
        create(db)
    assert not rows(db)
    assert db.execute("SELECT count(*) FROM subscriptions").fetchone()[0] == 0
    db.execute("DROP TRIGGER fail_plan")
    sub_id = create(db)
    for parent, day in [(sub_id, "2026-01-31"), (sub_id + 1, "2026-01-01"), (sub_id, "2026-02-31")]:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO payments(subscription_id,planned_date,amount_kopecks) VALUES(?,?,1)",
                       (parent, day))
    for sql in ["UPDATE payments SET status='paid'", "UPDATE payments SET paid_date='2026-02-01'",
                "UPDATE subscriptions SET amount_kopecks=0", "UPDATE payments SET status='bad'"]:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(sql)
