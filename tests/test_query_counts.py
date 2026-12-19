"""Protección contra el problema N+1.

Cada pantalla y cada mensaje del bot deben hacer el mismo número de consultas
a la base de datos tenga el usuario 3 registros o 30. Si alguien agrega un
bucle que consulta fila por fila, el conteo crece con los datos y esta prueba falla.
"""
from decimal import Decimal

from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from osfin.accounts.models import PhoneLinkCode
from osfin.accounts.services import register_customer
from osfin.billing import services as billing
from osfin.billing.models import Plan
from osfin.ledger.models import Account, Budget, Debt, IncomeSettings, RecurringPayment
from osfin.ledger.services import categories_for, create_transaction
from osfin.ops import audit
from osfin.whatsapp import bot

WEB = ["web:dashboard", "web:movements", "web:budgets", "web:recurring", "web:debts", "web:accounts",
       "web:reports", "web:integrations", "web:plan", "web:support", "web:export_csv", "web:export_json"]
PANEL = ["panel:dashboard", "panel:users", "panel:payments", "panel:grants", "panel:support", "panel:audit",
         "panel:staff", "panel:plans"]
BOT = ["gasté 12.50 en almuerzo", "cuánto puedo gastar hoy", "resumen", "presupuestos", "plan", "ayuda"]
PHONE = "593991111111"


def _add_ledger_data(ledger, user, start, n):
    cats = list(categories_for(ledger, "expense"))
    for i in range(start, start + n):
        cat = cats[i % len(cats)]
        create_transaction(ledger, kind="expense", amount=Decimal("1.50") + i, category=cat,
                           description=f"g{i}", created_by=user)
        Budget.objects.get_or_create(ledger=ledger, category=cat, defaults={"amount": 100})
        RecurringPayment.objects.create(ledger=ledger, name=f"r{i}", amount=5, day_of_month=i % 28 + 1, category=cat)
        Debt.objects.create(ledger=ledger, direction="owed_to_me", counterparty=f"p{i}", amount=3)
        Account.objects.create(ledger=ledger, name=f"a{i}", kind="bank")


def _add_customers_with_payments(start, n):
    audit.log("test.seed")  # con el registro vacío Django ni siquiera consulta las filas
    plan = Plan.objects.get(code="premium_monthly")
    for i in range(start, start + n):
        u = register_customer(email=f"cliente{i}@example.com", password="Clave-segura-123")
        billing.create_transfer_payment(u, plan)


def _queries(client, name):
    with CaptureQueriesContext(connection) as ctx:
        response = client.get(reverse(name))
    assert response.status_code == 200, name
    return len(ctx)


def _bot_queries(text):
    with CaptureQueriesContext(connection) as ctx:
        bot.handle(bot.IncomingMessage(phone=PHONE, kind="text", text=text))
    return len(ctx)


def test_pages_do_not_grow_with_data(client, user, ledger, verified_staff):
    customer = Client()
    customer.force_login(user)

    def measure():
        counts = {name: _queries(client, name) for name in PANEL}  # `client` es el staff con 2FA
        counts |= {name: _queries(customer, name) for name in WEB}
        return counts

    _add_ledger_data(ledger, user, 0, 3)
    _add_customers_with_payments(0, 3)
    small = measure()
    _add_ledger_data(ledger, user, 3, 27)
    _add_customers_with_payments(3, 27)
    big = measure()
    grown = {name: (small[name], big[name]) for name in small if big[name] > small[name]}
    assert not grown, f"Consultas que crecen con los datos (3 -> 30 filas): {grown}"


def test_bot_does_not_grow_with_history(user, ledger):
    PhoneLinkCode.issue(user)
    bot.handle(bot.IncomingMessage(phone=PHONE, kind="text", text=PhoneLinkCode.objects.get().message))
    IncomeSettings.objects.update_or_create(ledger=ledger, defaults={"monthly_income": Decimal("900")})

    _add_ledger_data(ledger, user, 0, 3)
    small = {m: _bot_queries(m) for m in BOT}
    _add_ledger_data(ledger, user, 3, 40)
    big = {m: _bot_queries(m) for m in BOT}
    grown = {m: (small[m], big[m]) for m in BOT if big[m] > small[m]}
    assert not grown, f"Mensajes cuyo número de consultas crece con el historial: {grown}"
