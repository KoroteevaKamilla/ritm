from datetime import date

import pytest

from app.billing import money, monthly_cost, parse_amount, payment_state, schedule


@pytest.mark.parametrize("year,day,feb", [(2023, 31, 28), (2024, 31, 29), (2026, 30, 28)])
def test_end_of_month_and_inclusive_horizon(year, day, feb):
    first = date(year, 1, day)
    dates = list(schedule(first, "month", first))
    assert dates[:3] == [first, date(year, 2, feb), date(year, 3, day)]
    assert dates[-2:] == [date(year, 12, day), date(year + 1, 1, day)]
    assert len(dates) == 13


def test_leap_year_and_original_day():
    first = date(2024, 2, 29)
    assert list(schedule(first, "year", first)) == [first, date(2025, 2, 28)]
    assert list(schedule(first, "year", date(2026, 2, 28))) == [
        date(2026, 2, 28), date(2027, 2, 28)
    ]
    assert list(schedule(first, "year", date(2027, 3, 1))) == [date(2028, 2, 29)]


def test_future_start_and_elapsed_dates():
    today = date(2026, 2, 1)
    assert list(schedule(date(2027, 2, 1), "month", today)) == [date(2027, 2, 1)]
    assert not list(schedule(date(2027, 2, 2), "month", today))
    assert next(schedule(date(2019, 1, 31), "month", today)) == date(2026, 2, 28)


@pytest.mark.parametrize("value", ["0", "0,00", "-500", "NaN", "Infinity", "бесконечность",
                                   "5.000", "1,235", "1e3", "10000000000", "", "2,"])
def test_bad_amount(value):
    with pytest.raises(ValueError):
        parse_amount(value)


def test_precise_kopecks_and_format():
    assert parse_amount("10,50") == parse_amount("10.5") == 1050
    assert parse_amount("0,01") == 1
    assert money(123456789) == "1 234 567,89"
    assert money(0) == "0,00"


def test_monthly_cost():
    def sub(amount, period, active=True):
        return dict(amount_kopecks=amount, period=period, is_active=active)

    assert monthly_cost([]) == 0
    assert monthly_cost([sub(50000, "month"), sub(120000, "year"), sub(100, "month", False)]) == 60000
    assert monthly_cost([sub(3, "year"), sub(3, "year")]) == 1
    assert monthly_cost([sub(6, "year"), sub(6, "year")]) == 1


def test_only_past_pending_is_overdue():
    today = date(2026, 9, 2)
    assert payment_state("pending", "2026-09-01", today) == "overdue"
    assert payment_state("pending", "2026-09-02", today) == "pending"
    assert payment_state("pending", "2026-09-03", today) == "pending"
    for status in ("paid", "skipped"):
        assert payment_state(status, "2026-09-01", today) == status
