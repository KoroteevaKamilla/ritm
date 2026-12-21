"""Изменения подписки и её платежей выполняются в одной транзакции."""

from datetime import date

from .billing import schedule
from .db import transaction


class Conflict(ValueError):
    """Действие устарело или уже выполнено."""


def subscription(db, sub_id):
    return db.execute("SELECT * FROM subscriptions WHERE id = ? AND is_deleted = 0", (sub_id,)).fetchone()


def payment(db, payment_id):
    return db.execute("""
        SELECT p.*, s.name, s.category
        FROM payments p JOIN subscriptions s ON s.id = p.subscription_id
        WHERE p.id = ?
    """, (payment_id,)).fetchone()


def add_dates(db, sub, today):
    first = date.fromisoformat(sub["first_charge_date"])
    resumed = date.fromisoformat(sub["resumed_on"]) if sub["resumed_on"] else None
    dates = schedule(first, sub["period"], today, resumed)
    for day in dates:
        db.execute("""
            INSERT INTO payments (subscription_id, planned_date, amount_kopecks)
            SELECT :sub, :day, :amount WHERE NOT EXISTS (
                SELECT 1 FROM payments WHERE subscription_id = :sub AND planned_date = :day
            )
        """, {"sub": sub["id"], "day": day.isoformat(), "amount": sub["amount_kopecks"]})


def extend_plan(db, today):
    with transaction(db):
        for sub in db.execute("SELECT * FROM subscriptions WHERE is_active = 1"):
            add_dates(db, sub, today)


def create_subscription(db, values, today):
    with transaction(db):
        inserted = db.execute("""
            INSERT INTO subscriptions
                (name, category, amount_kopecks, period, first_charge_date, creation_key)
            VALUES (:name, :category, :amount_kopecks, :period, :first_charge_date, :creation_key)
            ON CONFLICT(creation_key) DO NOTHING
        """, values)
        if not inserted.rowcount:
            raise Conflict("Эта форма уже отправлена. Проверьте список подписок.")
        add_dates(db, subscription(db, inserted.lastrowid), today)
        return inserted.lastrowid


def edit_subscription(db, sub_id, values, today):
    with transaction(db):
        amount = values["amount_kopecks"]
        changed = db.execute("""
            UPDATE subscriptions SET name = ?, category = ?, amount_kopecks = ?
            WHERE id = ? AND is_deleted = 0
        """, (values["name"], values["category"], amount, sub_id))
        if not changed.rowcount:
            raise Conflict("Подписка уже удалена.")
        db.execute("""
            UPDATE payments SET amount_kopecks = ?
            WHERE subscription_id = ? AND status = 'pending' AND planned_date > ?
        """, (amount, sub_id, today.isoformat()))


def change_activity(db, sub_id, active, today):
    with transaction(db):
        changed = db.execute("""
            UPDATE subscriptions SET is_active = ?,
                resumed_on = CASE WHEN ? THEN ? ELSE resumed_on END
            WHERE id = ? AND is_active <> ? AND is_deleted = 0
        """, (active, active, today.isoformat(), sub_id, active))
        if not changed.rowcount:
            raise Conflict("Статус подписки уже изменился. Обновите список подписок.")
        if active:
            add_dates(db, subscription(db, sub_id), today)
        else:
            db.execute("""
                DELETE FROM payments
                WHERE subscription_id = ? AND status = 'pending' AND planned_date > ?
            """, (sub_id, today.isoformat()))


def delete_subscription(db, sub_id, today):
    with transaction(db):
        changed = db.execute("""
            UPDATE subscriptions SET is_deleted = 1, is_active = 0
            WHERE id = ? AND is_deleted = 0
        """, (sub_id,))
        if not changed.rowcount:
            raise Conflict("Подписка уже удалена.")
        db.execute("""
            DELETE FROM payments
            WHERE subscription_id = ? AND status = 'pending' AND planned_date >= ?
        """, (sub_id, today.isoformat()))


def finish_payment(db, payment_id, status, paid_date, today):
    if status not in ("paid", "skipped") or (status == "paid") != (paid_date is not None):
        raise ValueError("Проверьте статус и дату оплаты.")
    if paid_date and paid_date > today:
        raise ValueError("Дата оплаты не может быть позже сегодняшней.")
    with transaction(db):
        changed = db.execute("""
            UPDATE payments SET status = ?, paid_date = ?
            WHERE id = ? AND status = 'pending'
        """, (status, paid_date.isoformat() if paid_date else None, payment_id))
        if not changed.rowcount:
            raise Conflict("Платёж уже обработан или убран из плана. Обновите календарь.")
