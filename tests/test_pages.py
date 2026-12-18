"""Humo: todas las pantallas del usuario y del panel cargan sin errores."""
from decimal import Decimal

import pytest
from django.urls import reverse

from osfin.ledger.models import Budget, Debt, RecurringPayment, Transaction
from osfin.ledger.services import create_transaction

PUBLIC = ["web:landing", "web:register", "web:login", "web:password_reset", "web:manifest", "web:sw", "web:health"]
APP = ["web:dashboard", "web:movements", "web:movement_new", "web:budgets", "web:recurring", "web:debts",
       "web:accounts", "web:reports", "web:settings", "web:whatsapp", "web:integrations", "web:plan",
       "web:support", "web:privacy", "web:export_csv", "web:export_json"]


@pytest.mark.parametrize("name", PUBLIC)
def test_public_pages(client, db, name):
    assert client.get(reverse(name)).status_code == 200


@pytest.mark.parametrize("page", ["terminos", "privacidad"])
def test_legal_pages(client, db, page):
    assert client.get(reverse("web:legal", args=[page])).status_code == 200


def test_app_requires_login(client, db):
    resp = client.get(reverse("web:dashboard"))
    assert resp.status_code == 302 and reverse("web:login") in resp["Location"]


@pytest.fixture
def filled(ledger, user):
    create_transaction(ledger, kind=Transaction.Kind.INCOME, amount=Decimal("900"), description="Sueldo",
                       created_by=user)
    tx = create_transaction(ledger, kind=Transaction.Kind.EXPENSE, amount=Decimal("12.50"),
                            description="Almuerzo", created_by=user)
    Budget.objects.create(ledger=ledger, amount=Decimal("300"))
    RecurringPayment.objects.create(ledger=ledger, name="Internet", amount=Decimal("25"), day_of_month=28)
    Debt.objects.create(ledger=ledger, direction=Debt.Direction.THEY_OWE_ME, counterparty="Luis",
                        amount=Decimal("20"))
    return tx


@pytest.mark.parametrize("name", APP)
def test_app_pages(client, user, filled, name):
    client.force_login(user)
    assert client.get(reverse(name)).status_code == 200


def test_detail_pages(client, user, filled, ledger):
    client.force_login(user)
    assert client.get(reverse("web:movement_edit", args=[filled.pk])).status_code == 200
    assert client.get(reverse("web:budget_edit", args=[Budget.objects.get().pk])).status_code == 200
    assert client.get(reverse("web:recurring_edit", args=[RecurringPayment.objects.get().pk])).status_code == 200
    assert client.get(reverse("web:checkout", args=["premium_monthly"])).status_code == 200
    resp = client.get(reverse("web:movements"), {"q": "alm"}, HTTP_HX_REQUEST="true",
                      HTTP_HX_TARGET="movements-table")
    assert resp.status_code == 200 and b"Almuerzo" in resp.content


def test_quick_entry_and_confirm(client, user, ledger):
    client.force_login(user)
    resp = client.post(reverse("web:quick_entry"), {"text": "gasté 8.50 en taxi"}, HTTP_HX_REQUEST="true")
    assert resp.status_code == 200
    tx = Transaction.objects.get(ledger=ledger)
    assert tx.amount == Decimal("8.50")
    resp = client.post(reverse("web:movement_action", args=[tx.pk, "discard"]), {"ctx": "quick"},
                       HTTP_HX_REQUEST="true")
    assert resp.status_code == 200 and resp["HX-Trigger"] == "movements-changed"


def test_user_cannot_see_other_ledger(client, user, other_user, filled):
    client.force_login(other_user)
    assert client.get(reverse("web:movement_edit", args=[filled.pk])).status_code == 404




PANEL = ["panel:dashboard", "panel:users", "panel:grants", "panel:payments", "panel:plans", "panel:staff",
         "panel:support", "panel:audit"]


@pytest.mark.parametrize("name", PANEL)
def test_panel_pages(client, verified_staff, user, name):
    assert client.get(reverse(name)).status_code == 200


def test_panel_user_detail(client, verified_staff, user):
    assert client.get(reverse("panel:user_detail", args=[user.pk])).status_code == 200


def test_panel_requires_otp(client, staff):
    client.force_login(staff)
    resp = client.get(reverse("panel:dashboard"))
    assert resp.status_code == 302 and "2fa" in resp["Location"]


def test_customer_cannot_enter_panel(client, user):
    client.force_login(user)
    assert client.get(reverse("panel:dashboard")).status_code == 302
