from calendar import Calendar
from datetime import timedelta
from decimal import Decimal
from secrets import token_hex

from flask import (
    Blueprint, abort, flash, g, redirect, render_template, request, url_for,
)

from . import operations
from .billing import (
    monthly_cost, parse_amount, parse_date, payment_state, shift_months,
)
from .db import get_db
from .operations import Conflict

web = Blueprint("web", __name__)
MONTHS = "Январь Февраль Март Апрель Май Июнь Июль Август Сентябрь Октябрь Ноябрь Декабрь".split()
GENITIVE = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
WEEKDAYS = "понедельник вторник среда четверг пятница суббота воскресенье".split()
STATES = {
    "pending": "Ожидается", "paid": "Оплачен", "skipped": "Пропущен", "overdue": "Просрочен",
}


@web.app_context_processor
def common():
    return dict(today=g.today, months=MONTHS, weekdays=WEEKDAYS, states=STATES)


@web.app_template_filter("date_ru")
def date_ru(value, style="short"):
    day = parse_date(value) if isinstance(value, str) else value
    if style == "month":
        return f"{MONTHS[day.month - 1]} {day.year}"
    if style == "numeric":
        return day.strftime("%d.%m.%Y")
    if style == "relative":
        if day == g.today:
            return "Сегодня"
        if day == g.today + timedelta(days=1):
            return "Завтра"
    text = f"{day.day} {GENITIVE[day.month - 1]}"
    if style == "full" or day.year != g.today.year:
        return f"{text} {day.year}"
    return text


def get_record(loader, record_id):
    if not 0 < record_id <= 2**63 - 1:
        abort(404)
    record = loader(get_db(), record_id)
    if record is None:
        abort(404)
    return record


def facts(db, start, end):
    return db.execute("""
        SELECT substr(paid_date, 1, 7) AS month, sum(amount_kopecks) AS amount,
               count(*) AS quantity
        FROM payments WHERE status = 'paid' AND paid_date BETWEEN ? AND ?
        GROUP BY month ORDER BY month
    """, (start, end)).fetchall()


@web.get("/")
def overview():
    db = get_db()
    today = g.today
    offset = request.args.get("month", 0, type=int)
    if not -12 <= offset <= 12:
        abort(400)
    operations.extend_plan(db, today)
    subs = db.execute("SELECT * FROM subscriptions WHERE is_deleted = 0").fetchall()
    active = sum(row["is_active"] for row in subs)
    paid = facts(db, today.replace(day=1).isoformat(), today.isoformat())
    due = db.execute("""
        SELECT p.*, s.name, s.category
        FROM payments p JOIN subscriptions s ON p.subscription_id = s.id
        WHERE p.status = 'pending' ORDER BY p.planned_date, p.id
    """).fetchall()
    overdue = [row for row in due if row["planned_date"] < today.isoformat()]
    upcoming = [row for row in due if row["planned_date"] >= today.isoformat()]
    month = shift_months(today.replace(day=1), offset)
    weeks = Calendar().monthdayscalendar(month.year, month.month)
    marks = {p["planned_date"] for p in due}
    return render_template(
        "overview.html", subs=subs, active=active, cost=monthly_cost(subs),
        paid=paid[0]["amount"] if paid else 0, overdue=overdue,
        upcoming=upcoming[:5], month=month, offset=offset, weeks=weeks, marks=marks,
    )


@web.get("/subscriptions")
def subscriptions():
    rows = get_db().execute("""
        SELECT s.*, (SELECT min(p.planned_date) FROM payments p
                     WHERE p.subscription_id = s.id AND p.status = 'pending'
                       AND p.planned_date >= ?) AS upcoming
        FROM subscriptions s WHERE s.is_deleted = 0
        ORDER BY s.is_active DESC, upcoming IS NULL, upcoming, s.id
    """, (g.today.isoformat(),)).fetchall()
    return render_template("subscriptions.html", subs=rows)


def validate_subscription(form, creating):
    errors = {}
    values = {}
    for key, limit in (("name", 100), ("category", 60)):
        value = form.get(key, "").strip()
        if not value or len(value) > limit or not value.isprintable():
            errors[key] = f"Введите текст длиной от 1 до {limit} символов."
        values[key] = value
    try:
        values["amount_kopecks"] = parse_amount(form.get("amount", ""))
    except ValueError as exc:
        errors["amount"] = str(exc)
    if creating:
        values["period"] = form.get("period")
        if values["period"] not in ("month", "year"):
            errors["period"] = "Выберите месяц или год."
        try:
            values["first_charge_date"] = parse_date(form.get("first_charge_date", "")).isoformat()
        except ValueError as exc:
            errors["first_charge_date"] = str(exc)
        key = form.get("creation_key", "")
        if len(key) != 32 or any(ch not in "0123456789abcdef" for ch in key):
            abort(400)
        values["creation_key"] = key
    return values, errors


@web.route("/subscriptions/new", methods=["GET", "POST"])
@web.route("/subscriptions/<int:sub_id>/edit", methods=["GET", "POST"])
def subscription_form(sub_id=None):
    sub = get_record(operations.subscription, sub_id) if sub_id is not None else None
    errors = {}
    form = dict(period="month", first_charge_date=g.today.isoformat(), creation_key=token_hex(16))
    if sub:
        amount = sub["amount_kopecks"]
        form = dict(sub, amount=f"{amount // 100},{amount % 100:02d}")
    if request.method == "POST":
        form = request.form
        values, errors = validate_subscription(form, sub is None)
        if not errors:
            if sub:
                operations.edit_subscription(get_db(), sub_id, values, g.today)
                flash("Изменения сохранены")
            else:
                operations.create_subscription(get_db(), values, g.today)
                flash("Подписка добавлена")
            return redirect(url_for("web.subscriptions"), code=303)
    categories = [r[0] for r in get_db().execute(
        "SELECT DISTINCT category FROM subscriptions WHERE is_deleted = 0 ORDER BY category"
    )]
    return render_template("subscription_form.html", sub=sub, form=form, errors=errors,
                           categories=categories), 422 if errors else 200


@web.route("/subscriptions/<int:sub_id>/delete", methods=["GET", "POST"])
def delete_subscription(sub_id):
    sub = get_record(operations.subscription, sub_id)
    if request.method == "POST":
        operations.delete_subscription(get_db(), sub_id, g.today)
        flash("Подписка удалена. История платежей сохранена.")
        return redirect(url_for("web.subscriptions"), code=303)
    return render_template("delete_subscription.html", sub=sub)


@web.route("/subscriptions/<int:sub_id>/<action>", methods=["GET", "POST"])
def activity(sub_id, action):
    if action not in ("pause", "resume"):
        abort(404)
    sub = get_record(operations.subscription, sub_id)
    active = action == "resume"
    if bool(sub["is_active"]) == active:
        raise Conflict("Статус подписки уже изменился.")
    if request.method == "POST":
        operations.change_activity(get_db(), sub_id, active, g.today)
        flash("Подписка возобновлена" if active else "Подписка приостановлена")
        return redirect(url_for("web.subscriptions"), code=303)
    return render_template("activity.html", sub=sub, resume=active)


def filter_dates(default_start="", default_end=""):
    start = request.args.get("start", default_start)
    end = request.args.get("end", default_end)
    errors = {}
    for name, value in (("start", start), ("end", end)):
        if value:
            try:
                parse_date(value)
            except ValueError as exc:
                errors[name] = str(exc)
    if not errors and start and end and end < start:
        errors["end"] = "Конечная дата раньше начальной."
    return start, end, errors


@web.get("/calendar")
def calendar():
    db = get_db()
    start, end, errors = filter_dates()
    status = request.args.get("status", "")
    if status and status not in STATES:
        errors["status"] = "Выберите статус из списка."
    rows = []
    if not errors:
        operations.extend_plan(db, g.today)
        records = db.execute("""
            SELECT p.*, s.name, s.category FROM payments p
            JOIN subscriptions s ON p.subscription_id = s.id
            WHERE planned_date BETWEEN ? AND ? ORDER BY planned_date, p.id
        """, (start or "0001-01-01", end or "9999-12-31"))
        for record in records:
            state = payment_state(record["status"], record["planned_date"], g.today)
            if not status or state == status:
                rows.append(dict(record, state=state, month=record["planned_date"][:7] + "-01"))
    return render_template("calendar.html", rows=rows, start=start, end=end,
                           status=status, errors=errors), 422 if errors else 200


@web.route("/payments/<int:payment_id>/<action>", methods=["GET", "POST"])
def payment_form(payment_id, action):
    if action not in ("pay", "skip"):
        abort(404)
    item = get_record(operations.payment, payment_id)
    if item["status"] != "pending":
        raise Conflict("Платёж уже обработан. Завершённый статус изменить нельзя.")
    pay = action == "pay"
    back = url_for("web.calendar", **{k: request.args[k] for k in ("start", "end", "status") if request.args.get(k)})
    if request.args.get("source") == "overview":
        back = url_for("web.overview")
    error = None
    value = g.today.isoformat()
    if request.method == "POST":
        value = request.form.get("paid_date", "")
        try:
            paid_date = parse_date(value) if pay else None
            operations.finish_payment(get_db(), payment_id, "paid" if pay else "skipped", paid_date, g.today)
        except Conflict:
            raise
        except ValueError as exc:
            error = str(exc)
        else:
            flash("Оплата отмечена" if pay else "Платёж пропущен")
            return redirect(back, code=303)
    return render_template("payment_form.html", item=item, pay=pay, value=value,
                           error=error, back=back), 422 if error else 200


@web.get("/expenses")
def expenses():
    first = shift_months(g.today.replace(day=1), -2)
    start, end, errors = filter_dates(first.isoformat(), g.today.isoformat())
    rows = []
    if not errors:
        rows = facts(get_db(), start or "0001-01-01", end or "9999-12-31")
    total = sum(row["amount"] for row in rows)
    maximum = max((row["amount"] for row in rows), default=0)
    bars = [dict(row, width=round(Decimal(row["amount"]) * 100 / maximum, 2)) for row in rows]
    return render_template("expenses.html", start=start, end=end, errors=errors,
                           total=total, bars=bars), 422 if errors else 200
