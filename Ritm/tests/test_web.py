from datetime import date
import re

import pytest

from app import create_app
from app.db import get_db
from app.routes import facts


def hidden(response, name):
    return re.search(f'name="{name}" value="([^"]+)"', response.text).group(1)


def valid_form(client):
    page = client.get("/subscriptions/new")
    return dict(name="Альбом", category="Связь", amount="500,00", period="month",
                first_charge_date="2026-01-31", csrf_token=hidden(page, "csrf_token"),
                creation_key=hidden(page, "creation_key"))


def test_empty_and_submission(client, db, config):
    for url in ("/", "/subscriptions", "/calendar", "/expenses"):
        assert client.get(url).status_code == 200
    assert "Добавьте первую подписку" in client.get("/").text
    form = valid_form(client)
    form["name"] = "<b>Тест ' &</b>"
    created = client.post("/subscriptions/new", data=form)
    assert created.status_code == 303
    assert created.location == "/subscriptions"
    page = client.get(created.location).text
    assert "&lt;b&gt;Тест" in page and form["name"] not in page
    assert client.post("/subscriptions/new", data=form).status_code == 409
    assert db.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM payments").fetchone()[0] == 13
    assert "500,00 ₽" in create_app(config).test_client().get("/").text


def test_failures_leave_database_intact(client, db):
    form = valid_form(client)
    no_token = form.copy()
    del no_token["csrf_token"]
    assert client.post("/subscriptions/new", data=no_token).status_code == 400
    for field, value in [("period", "week"), ("amount", "0.001"), ("first_charge_date", "2026-02-29"),
                         ("name", " "), ("category", "")]:
        result = client.post("/subscriptions/new", data={**form, field: value})
        assert result.status_code == 422 and f'id="{field}-error"' in result.text
        if field != "name":
            assert form["name"] in result.text
    for table in ("subscriptions", "payments"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    for url in ("/subscriptions/99/edit", "/payments/9223372036854775808/pay",
                "/subscriptions/0/pause", "/payments/10/skip", "/calendar/missing"):
        response = client.get(url)
        assert response.status_code == 404 and "не найдена" in response.text


def test_invalid_edits_and_repeated_actions(client, db):
    form = valid_form(client)
    client.post("/subscriptions/new", data=form)
    token = dict(csrf_token=form["csrf_token"])
    for url in ["/subscriptions/1/edit", "/subscriptions/1/pause", "/payments/1/pay", "/payments/1/skip"]:
        assert client.post(url).status_code == 400
    assert client.post("/subscriptions/1/edit", data=dict(form, amount="-1")).status_code == 422
    assert db.execute("SELECT amount_kopecks FROM subscriptions").fetchone()[0] == 50000
    edited = dict(form, period="year", amount="49.90", first_charge_date="2026-09-10")
    assert client.post("/subscriptions/1/edit", data=edited).status_code == 303
    sub = db.execute("SELECT * FROM subscriptions").fetchone()
    assert sub["period"] == "month" and sub["first_charge_date"] == "2026-01-31"
    for value in ("", "2026-02-30", "2026-04-01"):
        assert client.post("/payments/1/pay", data=dict(token, paid_date=value)).status_code == 422
    assert client.post("/payments/1/skip", data=token).status_code == 303
    assert client.post("/payments/1/skip", data=token).status_code == 409
    assert client.post("/payments/1/pay", data=dict(token, paid_date="2026-03-30")).status_code == 409
    for action in ("pause", "resume"):
        url = f"/subscriptions/1/{action}"
        assert client.get(url).status_code == 200
        assert client.post(url, data=token).status_code == 303
        assert client.post(url, data=token).status_code == 409
    assert db.execute("SELECT status FROM payments WHERE id=1").fetchone()[0] == "skipped"
    assert client.post("/payments/2/skip", data=token).status_code == 404


def test_fact_date_status_filters_and_inclusive_period(app, client, db):
    form = valid_form(client)
    client.post("/subscriptions/new", data=form)
    app.config["TODAY"] = lambda: date(2026, 6, 30)
    token = dict(csrf_token=form["csrf_token"])
    assert client.post("/payments/1/pay", data=dict(token, paid_date="2026-04-01")).status_code == 303
    client.post("/payments/2/skip", data=token)
    client.post("/payments/5/pay", data=dict(token, paid_date="2026-04-30"))
    overdue = client.get("/calendar?status=overdue").text
    assert "31.05.2026" in overdue and "30.06.2026" not in overdue
    assert "31.03.2026" not in overdue and "30.04.2026" not in overdue
    assert "Просрочен" in client.get("/calendar").text
    assert "1 платёж" in client.get("/").text
    rows = facts(db, "2026-03-01", "2026-07-31")
    assert [(r["month"], r["amount"]) for r in rows] == [("2026-04", 100000)]
    assert "1 000,00 ₽" in client.get("/expenses?start=2026-04-01&end=2026-04-30").text
    assert "500,00 ₽" in client.get("/expenses?start=2026-04-01&end=2026-04-01").text
    day = client.get("/calendar?start=2026-03-31&end=2026-03-31&status=paid").text
    assert "01.04.2026" in day and "30.04.2026" not in day
    client.post("/subscriptions/1/pause", data=token)
    assert "1 000,00 ₽" in client.get("/expenses").text
    for url in ("/expenses?start=bad", "/calendar?status=bad", "/calendar?start=2026-01-02&end=2026-01-01"):
        assert client.get(url).status_code == 422


@pytest.mark.parametrize("today", [date(2026, 1, 1), date(2024, 2, 29), date(2026, 12, 31)])
def test_demo_is_separate_and_repeatable(config, today):
    app = create_app(dict(config, DEMO=True, TODAY=lambda: today))
    runner = app.test_cli_runner()
    assert runner.invoke(args=["seed-demo"]).exit_code == 0
    with app.app_context():
        db = get_db()
        subs = db.execute("SELECT * FROM subscriptions").fetchall()
        assert len(subs) == 8 and {r["period"] for r in subs} == {"month", "year"}
        assert any(not r["is_active"] for r in subs)
        assert len(facts(db, "0001-01-01", today.isoformat())) == 3
        assert db.execute("SELECT 1 FROM payments WHERE status='skipped'").fetchone()
        assert db.execute("SELECT 1 FROM payments WHERE status='pending' AND planned_date < ?",
                          (today.isoformat(),)).fetchone()
        assert db.execute("SELECT 1 FROM payments WHERE substr(paid_date,1,7) <> substr(planned_date,1,7)").fetchone()
        db.execute("UPDATE subscriptions SET name='Правка' WHERE id=1")
        db.execute("UPDATE payments SET status='skipped' WHERE status='pending'")
        before = list(db.iterdump())
        assert runner.invoke(args=["seed-demo"]).exit_code == 0
        assert list(db.iterdump()) == before
    assert "Учебные данные" in app.test_client().get("/subscriptions").text


def test_working_db_rejects_demo(app, db):
    result = app.test_cli_runner().invoke(args=["seed-demo"])
    assert result.exit_code != 0 and "APP_DEMO" in result.output
    assert not db.execute("SELECT 1 FROM subscriptions").fetchone()


@pytest.mark.parametrize("paused", [True, False])
def test_delete_preserves_history_and_stays_deleted(app, client, db, config, paused):
    form = valid_form(client)
    token = dict(csrf_token=form["csrf_token"])
    client.post("/subscriptions/new", data=form)
    app.config["TODAY"] = lambda: date(2026, 4, 30)
    client.post("/payments/3/pay", data=dict(token, paid_date="2026-04-30"))
    client.post("/payments/4/skip", data=token)
    if paused:
        client.post("/subscriptions/1/pause", data=token)
    url = "/subscriptions/1/delete"
    assert url in client.get("/subscriptions").text
    assert "Удалить подписку?" in client.get(url).text
    assert client.post(url).status_code == 400
    assert "Альбом" in client.get("/subscriptions").text
    assert client.post(url, data=token).status_code == 303
    assert client.post(url, data=token).status_code == 404
    assert client.post("/subscriptions/1/resume", data=token).status_code == 404
    reopened = create_app(dict(config, TODAY=app.config["TODAY"])).test_client()
    assert "Альбом" not in reopened.get("/subscriptions").text
    assert "Активных подписок · 0" in reopened.get("/").text
    assert "500,00 ₽" in reopened.get("/expenses").text
    assert "Альбом" in reopened.get("/calendar?status=overdue").text
    rows = db.execute("SELECT planned_date, status FROM payments ORDER BY planned_date")
    assert [tuple(row) for row in rows] == [
        ("2026-03-31", "pending"), ("2026-05-31", "paid"), ("2026-06-30", "skipped")
    ]
