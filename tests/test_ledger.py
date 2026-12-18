from datetime import date, datetime, time
from decimal import Decimal

from django.utils import timezone

from osfin.ledger import services
from osfin.ledger.models import Budget, IncomeSettings, RecurringPayment, Transaction


def _at(d):
    return timezone.make_aware(datetime.combine(d, time(12, 0)))


def test_cycle_bounds_by_pay_day():
    assert services.cycle_bounds(15, date(2026, 12, 18)) == (date(2026, 12, 15), date(2027, 1, 15))
    assert services.cycle_bounds(15, date(2026, 12, 3)) == (date(2026, 11, 15), date(2026, 12, 15))
    # Día 31 en meses cortos
    start, end = services.cycle_bounds(31, date(2027, 2, 10))
    assert start == date(2027, 1, 31) and end == date(2027, 2, 28)


def test_safe_today(ledger, user):
    IncomeSettings.objects.update_or_create(ledger=ledger, defaults={"monthly_income": Decimal("900"), "pay_day": 1,
                                                                      "savings_goal_pct": 10})
    today = date(2026, 12, 18)
    services.create_transaction(ledger, kind=Transaction.Kind.EXPENSE, amount=Decimal("100"),
                                occurred_at=_at(date(2026, 12, 5)), created_by=user)
    services.create_transaction(ledger, kind=Transaction.Kind.EXPENSE, amount=Decimal("10"),
                                occurred_at=_at(today), created_by=user)
    RecurringPayment.objects.create(ledger=ledger, name="Internet", amount=Decimal("30"), day_of_month=25)
    s = services.cycle_summary(ledger, today)
    assert s.income_total == Decimal("900.00")
    assert s.savings_reserved == Decimal("90.00")
    assert s.pending_fixed == Decimal("30.00")
    assert s.expenses == Decimal("110.00")
    assert s.available == Decimal("670.00")  # 900 - 90 - 110 - 30
    assert s.days_left == 14
    # (670 + 10) / 14 - 10 = 38.57
    assert s.safe_today == Decimal("38.57")


def test_pending_and_discarded_do_not_count(ledger, user):
    tx = services.create_transaction(ledger, kind=Transaction.Kind.EXPENSE, amount=Decimal("50"), created_by=user)
    tx.status = Transaction.Status.PENDING
    tx.save()
    assert services.cycle_summary(ledger).expenses == Decimal("0")


def test_budget_status(ledger, user):
    Budget.objects.create(ledger=ledger, amount=Decimal("100"))
    services.create_transaction(ledger, kind=Transaction.Kind.EXPENSE, amount=Decimal("85"), created_by=user)
    st = services.budget_statuses(ledger)[0]
    assert st.pct == 85 and st.state == "warn" and st.remaining == Decimal("15")
