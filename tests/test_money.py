"""Exactitud del dinero: barridos completos de valores, no solo ejemplos."""
import random
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal

import pytest
from django.utils import timezone

from osfin.billing.payphone import split_amount
from osfin.core.money import InexactVATPrice, fmt, nearest_vat_prices, split_vat_included, to_cents, to_money, vat_of

RATE = Decimal("0.15")


def test_vat_split_every_price_up_to_1000():
    """Cada precio de $0.01 a $1,000.00: o se separa exacto (base + IVA = total, IVA = 15 % de la base)
    o se rechaza. Nunca se envía un desglose que no cuadre."""
    valid = rejected = 0
    for cents in range(1, 100_001):
        total = Decimal(cents) / 100
        try:
            base, tax = split_vat_included(total, RATE)
        except InexactVATPrice:
            rejected += 1
            continue
        valid += 1
        assert base + tax == cents
        assert tax == int((Decimal(base) * RATE).to_integral_value(rounding=ROUND_HALF_UP))
    assert valid + rejected == 100_000
    # Ninguna base exacta se pierde: todo total alcanzable desde alguna base es aceptado
    reachable = {b + vat_of(b, RATE) for b in range(0, 87_000)}
    assert valid == len([c for c in range(1, 100_001) if c in reachable])


@pytest.mark.parametrize("price,base,tax", [("3.99", 347, 52), ("39.99", 3477, 522), ("4.99", 434, 65)])
def test_current_plan_prices(price, base, tax):
    parts = split_amount(Decimal(price))
    assert (parts["amountWithTax"], parts["tax"], parts["amount"]) == (base, tax, base + tax)


def test_inexact_price_is_rejected_with_suggestions():
    with pytest.raises(InexactVATPrice):
        split_amount(Decimal("4.02"))
    suggestions = nearest_vat_prices(Decimal("4.02"), RATE)
    assert suggestions and all(split_vat_included(p, RATE) for p in suggestions)


def test_panel_rejects_inexact_plan_price(db):
    from osfin.billing.models import Plan
    from osfin.panel.views import PlanForm

    plan = Plan.objects.get(code="premium_monthly")
    data = {"name": plan.name, "price": "4.02", "wa_monthly_limit": "", "is_active": "on", "sort_order": "1",
            "features_text": ""}
    form = PlanForm(data, instance=plan)
    assert not form.is_valid() and "IVA" in form.errors["price"][0]
    data["price"] = "4.99"
    assert PlanForm(data, instance=plan).is_valid()


@pytest.mark.parametrize("raw,expected", [
    ("0.005", "0.01"), ("0.015", "0.02"), ("2.675", "2.68"), ("1.005", "1.01"), ("0.1", "0.10"),
    ("-0.005", "-0.01"), (0.1 + 0.2, "0.30"), ("1e-3", "0.00"), ("999999999.995", "1000000000.00"),
])
def test_rounding_half_up_never_uses_binary_float(raw, expected):
    # 2.675 y 1.005 son los casos clásicos que el float redondea mal (2.67 / 1.00)
    assert to_money(raw) == Decimal(expected)


def test_cents_roundtrip_every_value_up_to_10000():
    for cents in range(0, 1_000_001):
        assert to_cents(Decimal(cents) / 100) == cents


def test_fmt():
    assert fmt(Decimal("1234.5")) == "$1,234.50"
    assert fmt(Decimal("-0.5")) == "-$0.50"


def test_db_sums_are_exact(ledger, user):
    """Mil movimientos con centavos aleatorios: la suma de la base coincide al centavo con la suma en enteros."""
    from osfin.ledger.models import Transaction
    from osfin.ledger.services import create_transaction

    rng = random.Random(42)
    cents = [rng.randint(1, 99_999) for _ in range(1000)] + [10, 20]  # incluye 0.10 + 0.20
    Transaction.objects.bulk_create([
        Transaction(ledger=ledger, kind="expense", amount=Decimal(c) / 100, occurred_at=timezone.now(),
                    created_by=user) for c in cents
    ])
    from django.db.models import Sum

    total = Transaction.objects.filter(ledger=ledger).aggregate(s=Sum("amount"))["s"]
    assert total == Decimal(sum(cents)) / 100
    tx = create_transaction(ledger, kind="expense", amount="12.345", created_by=user)
    tx.refresh_from_db()
    assert tx.amount == Decimal("12.35")  # se redondea una sola vez, con la regla del sistema


def test_cycle_summary_balances_to_the_cent(ledger, user):
    """Ingreso = ahorro + gastos + pagos fijos pendientes + disponible, exacto, con montos aleatorios."""
    from osfin.ledger import services
    from osfin.ledger.models import IncomeSettings, RecurringPayment

    rng = random.Random(7)
    today = date(2026, 12, 18)
    for trial in range(20):
        IncomeSettings.objects.update_or_create(ledger=ledger, defaults={
            "monthly_income": Decimal(rng.randint(10_000, 500_000)) / 100, "pay_day": 1,
            "savings_goal_pct": rng.randint(0, 33)})
        services.create_transaction(
            ledger, kind="expense", amount=Decimal(rng.randint(1, 9_999)) / 100,
            occurred_at=timezone.make_aware(datetime.combine(date(2026, 12, rng.randint(1, 18)), time(10))),
            created_by=user)
        if trial % 5 == 0:
            RecurringPayment.objects.create(ledger=ledger, name=f"Fijo {trial}",
                                            amount=Decimal(rng.randint(100, 9_999)) / 100, day_of_month=28)
        s = services.cycle_summary(ledger, today)
        assert s.savings_reserved + s.expenses + s.pending_fixed + s.available == s.income_total
        for v in (s.income_total, s.expenses, s.savings_reserved, s.pending_fixed, s.available, s.safe_today):
            assert v == v.quantize(Decimal("0.01"))
        # Lo seguro de hoy nunca supera lo que realmente queda
        assert s.safe_today <= max(s.available + s.expenses_today, Decimal(0))
