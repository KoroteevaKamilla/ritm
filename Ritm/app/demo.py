"""Разовая загрузка вымышленных подписок в отдельную учебную базу."""

from datetime import timedelta

from .billing import schedule, shift_months
from .db import transaction
from .operations import add_dates, subscription


def load_demo(db, today):
    month = today.replace(day=1)
    previous = shift_months(month, -1)
    start = shift_months(month, -2)
    # Относительные даты оставляют ближайшие платежи видимыми в день показа.
    examples = [
        ("Волна", "Музыка", 34900, "month", today, True),
        ("Облако 24", "Хранение данных", 19900, "month", today + timedelta(days=2), True),
        ("Кинолента", "Кино и сериалы", 59900, "month", today + timedelta(days=4), True),
        ("Листай", "Книги", 29900, "month", today + timedelta(days=7), True),
        ("Студия Форм", "Дизайн", 549000, "year", today + timedelta(days=9), True),
        ("Связь Плюс", "Связь", 65000, "month", month, True),
        ("Маяк Курсы", "Образование", 240000, "year", previous, True),
        ("Темп", "Спорт", 99000, "month", start.replace(day=12), False),
    ]
    with transaction(db):
        if db.execute("SELECT 1 FROM subscriptions LIMIT 1").fetchone():
            return False
        for index, (name, category, amount, period, anchor, active) in enumerate(examples):
            first = anchor
            if period == "month":
                # Берём исходный день в месяце, где он существует.
                first = shift_months(anchor, -4)
                if first.day != anchor.day:
                    first = shift_months(anchor, -5)
            inserted = db.execute("""
                INSERT INTO subscriptions
                    (name, category, amount_kopecks, period, first_charge_date, is_active, creation_key)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (name, category, amount, period, first.isoformat(), active, f"demo-{index}"))
            sub_id = inserted.lastrowid
            for due in schedule(first, period, start):
                if due > today or (due == today and anchor != month):
                    break
                if not active and due >= month:
                    break
                status, paid = "paid", due
                if previous <= due < month:
                    if index == 0:
                        status, paid = "pending", None
                    if index == 1:
                        status, paid = "skipped", None
                    if index == 2:
                        paid = month
                db.execute("""
                    INSERT INTO payments (subscription_id, planned_date, amount_kopecks, status, paid_date)
                    VALUES (?, ?, ?, ?, ?)
                """, (sub_id, due.isoformat(), amount, status, paid.isoformat() if paid else None))
            if active:
                add_dates(db, subscription(db, sub_id), today)
    return True
