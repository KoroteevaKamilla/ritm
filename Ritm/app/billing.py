"""Календарные и денежные расчёты, независимые от Flask и SQLite."""

import re
from calendar import monthrange
from datetime import date
from decimal import Decimal, ROUND_HALF_UP


def shift_months(origin: date, months: int) -> date:
    year, month = divmod(origin.year * 12 + origin.month - 1 + months, 12)
    last = monthrange(year, month + 1)[1]
    return date(year, month + 1, min(origin.day, last))


def schedule(first: date, period: str, today: date, resumed: date | None = None):
    start = max(first, today, resumed or first)
    end = shift_months(today, 12)
    if start > end:
        return
    step = {"month": 1, "year": 12}[period]
    # Смещение относительно исходного месяца сохраняет день после февраля.
    elapsed = (start.year - first.year) * 12 + start.month - first.month
    for offset in range(elapsed - elapsed % step, elapsed + 13, step):
        due = shift_months(first, offset)
        if due > end:
            break
        if due >= start:
            yield due


def parse_date(value: str) -> date:
    try:
        result = date.fromisoformat(value)
        if result.isoformat() == value:
            return result
    except ValueError:
        pass
    raise ValueError("Укажите существующую дату в формате ГГГГ-ММ-ДД.")


def parse_amount(value: str) -> int:
    text = value.strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", text):
        raise ValueError("Введите до 10 цифр в рублях и до двух знаков после запятой.")
    amount = int(Decimal(text) * 100)
    if amount == 0:
        raise ValueError("Сумма должна быть больше нуля.")
    return amount


def money(amount: int) -> str:
    rubles, kopecks = divmod(amount, 100)
    digits = f"{rubles:,}".replace(",", " ")
    return f"{digits},{kopecks:02d}"


def monthly_cost(subscriptions) -> int:
    monthly = annual = 0
    for sub in subscriptions:
        if sub["is_active"]:
            if sub["period"] == "month":
                monthly += sub["amount_kopecks"]
            else:
                annual += sub["amount_kopecks"]
    total = monthly + Decimal(annual) / 12
    return int(total.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def payment_state(status: str, planned: str, today: date) -> str:
    if status == "pending" and planned < today.isoformat():
        return "overdue"
    return status
