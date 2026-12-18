from datetime import date, timedelta
from decimal import Decimal

import pytest

from osfin.ingestion.parser import Intent, parse

TODAY = date(2026, 12, 18)


@pytest.mark.parametrize("text,amount,kind", [
    ("gasté 12 en almuerzo", "12", "expense"),
    ("gaste 8,50 en taxi", "8.50", "expense"),
    ("pagué $1.250,00 de arriendo", "1250.00", "expense"),
    ("me pagaron 900", "900", "income"),
    ("compré pan por 2 dólares con 50", "2.50", "expense"),
    ("gasté 1k en el carro", "1000", "expense"),
    ("cobré 45.75 por un trabajo", "45.75", "income"),
])
def test_amounts_and_kind(text, amount, kind):
    r = parse(text, today=TODAY)
    assert r.is_record
    assert r.amount == Decimal(amount)
    assert r.kind == kind


def test_yesterday():
    r = parse("ayer gasté 5 en café", today=TODAY)
    assert r.occurred_on == TODAY - timedelta(days=1)


def test_card_last4_is_not_amount():
    r = parse("pagué 30 de luz con tarjeta 4321", today=TODAY)
    assert r.amount == Decimal("30")
    assert r.card_last4 == "4321"


def test_future_purchase_needs_confirmation():
    r = parse("voy a comprar zapatos de 60", today=TODAY)
    assert r.needs_confirmation


def test_queries_are_not_records():
    assert parse("¿cuánto puedo gastar hoy?", today=TODAY).intent == Intent.SAFE_TODAY
    assert not parse("hola", today=TODAY).is_record


def test_money_is_decimal():
    r = parse("gasté 0.1 en chicle", today=TODAY)
    assert isinstance(r.amount, Decimal)
