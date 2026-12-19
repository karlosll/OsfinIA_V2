"""Operaciones atómicas: todo o nada, y sin dobles registros ni dobles cobros."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from osfin.billing import services as billing
from osfin.billing.models import Payment, Plan, Subscription
from osfin.billing.payphone import ConfirmResult
from osfin.ledger.models import Debt, RecurringPayment, Transaction


# ---------------------------------------------------------------------------
# Web: doble clic
# ---------------------------------------------------------------------------
def test_recurring_paid_twice_registers_once(client, user, ledger):
    rp = RecurringPayment.objects.create(ledger=ledger, name="Internet", amount=Decimal("25"), day_of_month=5)
    client.force_login(user)
    url = reverse("web:recurring_paid", args=[rp.pk])
    client.post(url)
    client.post(url)
    assert Transaction.objects.filter(ledger=ledger, description="Internet").count() == 1


def test_debt_settled_twice_registers_once(client, user, ledger):
    debt = Debt.objects.create(ledger=ledger, direction="owed_to_me", counterparty="Beto", amount=Decimal("40"))
    client.force_login(user)
    url = reverse("web:debt_settle", args=[debt.pk])
    assert client.post(url, {"register": "1"}).status_code == 302
    assert client.post(url, {"register": "1"}).status_code == 404
    assert Transaction.objects.filter(ledger=ledger, amount=Decimal("40")).count() == 1


def test_debt_settle_rolls_back_if_transaction_fails(client, user, ledger, monkeypatch):
    debt = Debt.objects.create(ledger=ledger, direction="owed_to_me", counterparty="Beto", amount=Decimal("40"))
    from osfin.ledger import services

    def boom(*a, **k):
        raise RuntimeError("falla al guardar el movimiento")

    monkeypatch.setattr(services, "create_transaction", boom)
    client.force_login(user)
    client.raise_request_exception = False
    client.post(reverse("web:debt_settle", args=[debt.pk]), {"register": "1"})
    debt.refresh_from_db()
    assert debt.settled_at is None  # no quedó "saldada" sin su movimiento


# ---------------------------------------------------------------------------
# WhatsApp: el mensaje se procesa entero o no se procesa
# ---------------------------------------------------------------------------
def test_inbound_message_is_all_or_nothing(user, ledger, monkeypatch):
    from osfin.accounts.models import PhoneLinkCode
    from osfin.whatsapp import bot, outbound, tasks

    PhoneLinkCode.issue(user)
    bot.handle(bot.IncomingMessage(phone="593991111111", kind="text", text=PhoneLinkCode.objects.get().message))
    real_reply = outbound.reply
    sent = []

    def flaky_reply(phone, text, **kw):
        if text.startswith("✅"):
            raise RuntimeError("se cayó la base al encolar la respuesta")
        sent.append(text)
        return real_reply(phone, text, **kw)

    monkeypatch.setattr(outbound, "reply", flaky_reply)
    monkeypatch.setattr(outbound, "_enqueue", lambda msg: None)  # sin red: no hablar con Meta
    message = {"id": "wamid.ATOMIC1", "from": "593991111111", "type": "text", "text": {"body": "gasté 12 en almuerzo"}}
    tasks.process_inbound(message)
    assert not Transaction.objects.filter(ledger=ledger, amount=Decimal("12")).exists()
    assert sent and "problema" in sent[-1]  # el usuario recibe el aviso de error y puede reenviarlo


# ---------------------------------------------------------------------------
# Renovación automática: nunca cobrar dos veces
# ---------------------------------------------------------------------------
@pytest.fixture
def expiring_sub(user, settings):
    settings.PAYPHONE = {**settings.PAYPHONE, "ENABLED": True, "TOKEN": "tok", "STORE_ID": "store",
                         "API_BASE": "https://pay.example", "TOKENIZATION_ENABLED": True}
    sub = billing.subscription_for(user)
    sub.plan = Plan.objects.get(code="premium_monthly")
    sub.status = Subscription.Status.ACTIVE
    sub.current_period_end = timezone.now() - timedelta(minutes=5)
    sub.auto_renew = True
    sub.card_token = "tok_tarjeta"
    sub.save()
    return sub


def _fake_charge(calls, approved=True):
    def charge(self, *, card_token, total, client_transaction_id, reference, email):
        calls.append(client_transaction_id)
        return ConfirmResult(approved=approved, status_code=3 if approved else 2, transaction_id="pp1",
                             client_transaction_id=client_transaction_id, amount_cents=int(total * 100),
                             authorization_code="A1", card_brand="VISA", last_digits="4242", card_token="",
                             raw={"ok": approved})
    return charge


def test_renewal_charges_once_even_if_tick_runs_twice(expiring_sub, monkeypatch):
    from osfin.billing.payphone import PayPhoneClient

    calls = []
    monkeypatch.setattr(PayPhoneClient, "charge_token", _fake_charge(calls))
    first = billing.daily_billing_tick()
    second = billing.daily_billing_tick()
    assert len(calls) == 1 and first["renewed"] == 1 and second["renewed"] == 0
    expiring_sub.refresh_from_db()
    assert expiring_sub.status == Subscription.Status.ACTIVE and expiring_sub.current_period_end > timezone.now()
    assert Payment.objects.get(client_transaction_id=calls[0]).status == Payment.Status.APPROVED


def test_crash_after_charge_never_charges_again(expiring_sub, monkeypatch):
    from osfin.billing.payphone import PayPhoneClient

    calls = []
    monkeypatch.setattr(PayPhoneClient, "charge_token", _fake_charge(calls))
    real_activate = billing.activate

    def crash(payment):
        raise RuntimeError("el proceso murió justo después del cobro")

    monkeypatch.setattr(billing, "activate", crash)
    with pytest.raises(RuntimeError):
        billing.daily_billing_tick()
    payment = Payment.objects.get(client_transaction_id=calls[0])
    assert payment.status == Payment.Status.PENDING  # el registro del intento sobrevivió
    monkeypatch.setattr(billing, "activate", real_activate)
    stats = billing.daily_billing_tick()
    assert len(calls) == 1 and stats["needs_review"] == 1  # no se volvió a cobrar


def test_failed_renewal_moves_to_grace(expiring_sub, monkeypatch):
    from osfin.billing.payphone import PayPhoneClient

    calls = []
    monkeypatch.setattr(PayPhoneClient, "charge_token", _fake_charge(calls, approved=False))
    stats = billing.daily_billing_tick()
    expiring_sub.refresh_from_db()
    assert stats["past_due"] == 1 and expiring_sub.status == Subscription.Status.PAST_DUE
    assert Payment.objects.get(client_transaction_id=calls[0]).status == Payment.Status.FAILED


def test_payphone_confirmation_is_idempotent(user, monkeypatch, settings):
    from osfin.billing.payphone import PayPhoneClient

    settings.PAYPHONE = {**settings.PAYPHONE, "ENABLED": True, "TOKEN": "tok", "STORE_ID": "store",
                         "API_BASE": "https://pay.example"}
    plan = Plan.objects.get(code="premium_monthly")
    payment = Payment.objects.create(user=user, plan=plan, amount=plan.price, method=Payment.Method.PAYPHONE,
                                     client_transaction_id="OSFTEST1")
    calls = []

    def confirm(self, *, transaction_id, client_transaction_id):
        calls.append(1)
        return ConfirmResult(approved=True, status_code=3, transaction_id=transaction_id,
                             client_transaction_id=client_transaction_id, amount_cents=399, authorization_code="A",
                             card_brand="VISA", last_digits="4242", card_token="", raw={})

    monkeypatch.setattr(PayPhoneClient, "confirm", confirm)
    c = Client()
    for _ in range(3):  # el usuario recarga la página de retorno
        c.get(reverse("billing:payphone_return") + "?id=pp9&clientTransactionId=OSFTEST1")
    sub = billing.subscription_for(user)
    payment.refresh_from_db()
    assert len(calls) == 1 and payment.status == Payment.Status.APPROVED
    assert (sub.current_period_end - timezone.now()).days in (43, 44)  # 14 de prueba + 30, una sola vez
