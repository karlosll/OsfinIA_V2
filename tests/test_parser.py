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


@pytest.mark.parametrize("text,amount", [
    ("un dólar con 5 centavos de chicle", "1.05"),
    ("un dólar con cinco centavos de chicle", "1.05"),
    ("compré pan por 2 dólares con 50", "2.50"),
    ("dos dólares y cincuenta de pan", "2.50"),
    ("gasté veinte con cincuenta en taxi", "20.50"),
    ("treinta y cinco dólares con veinticinco en gasolina", "35.25"),
    ("cobré cien dólares con cincuenta", "100.50"),
    ("pagué 3 con 5 de bus", "3.50"),
    ("almuerzo 4 con 50", "4.50"),
    ("gasté 8 con 75, almuerzo", "8.75"),
    ("cincuenta centavos de caramelo", "0.50"),
    ("gasté 75 ctvs en bus", "0.75"),
])
def test_dollars_and_cents_as_spoken(text, amount):
    assert parse(text, today=TODAY).amount == Decimal(amount)


@pytest.mark.parametrize("text,amount", [
    ("gasté 20 con 2 amigos en pizza", "20"),        # "con" de compañía, no de centavos
    ("gasté 15 con tarjeta en farmacia", "15"),
    ("gasté 12 en almuerzo con Juan", "12"),
])
def test_con_without_cents(text, amount):
    assert parse(text, today=TODAY).amount == Decimal(amount)
