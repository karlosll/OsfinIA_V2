import io
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from osfin.billing import services
from osfin.billing.models import Payment, Plan, Subscription
from osfin.billing.payphone import split_amount


@pytest.fixture
def payphone_on(settings):
    settings.PAYPHONE = {**settings.PAYPHONE, "ENABLED": True, "TOKEN": "tok", "STORE_ID": "store",
                         "API_BASE": "https://pay.example"}


def _png():
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(buf, "PNG")
    return buf.getvalue()


def test_new_user_starts_trial(user):
    sub = services.subscription_for(user)
    assert sub.status == Subscription.Status.TRIAL and sub.is_premium_now
    assert (sub.trial_ends_at - timezone.now()).days in (13, 14)


def test_trial_expires_to_free(user):
    sub = services.subscription_for(user)
    sub.trial_ends_at = timezone.now() - timedelta(minutes=1)
    sub.save()
    services.daily_billing_tick()
    sub.refresh_from_db()
    assert not sub.is_premium_now
    assert services.wa_monthly_limit(user) == 30
    assert services.budget_limit(user) == 2


def test_split_amount_vat_included():
    parts = split_amount(Decimal("3.99"))
    assert parts["amount"] == 399
    assert parts["amountWithTax"] + parts["tax"] + parts["amountWithoutTax"] == 399
    assert parts["amountWithTax"] == 347 and parts["tax"] == 52


def test_transfer_flow(user, staff):
    plan = Plan.objects.get(code="premium_monthly")
    payment = services.create_transfer_payment(user, plan)
    assert payment.reference_code.startswith("OSF-")
    services.submit_transfer_proof(payment, _png(), "image/png")
    payment.refresh_from_db()
    assert payment.status == Payment.Status.IN_REVIEW
    services.approve_payment(payment, by=staff)
    sub = services.subscription_for(user)
    assert sub.status == Subscription.Status.ACTIVE and sub.plan == plan
    # Los días de prueba no se pierden: el período parte del fin de la prueba
    assert sub.current_period_end > timezone.now() + timedelta(days=40)


def test_reject_payment(user, staff):
    payment = services.create_transfer_payment(user, Plan.objects.get(code="premium_annual"))
    services.reject_payment(payment, by=staff, note="Monto distinto")
    payment.refresh_from_db()
    assert payment.status == Payment.Status.REJECTED


class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status_code, self.text = data, status, str(data)

    def json(self):
        return self._data


def test_payphone_prepare_and_confirm(client, user, payphone_on, monkeypatch):
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append((url, json))
        if url.endswith("/api/button/Prepare"):
            return FakeResponse({"paymentId": 555, "payWithCard": "https://pay.example/card/555"})
        return FakeResponse({"statusCode": 3, "transactionStatus": "Approved", "transactionId": 777,
                             "clientTransactionId": json["clientTxId"], "amount": 399})

    monkeypatch.setattr(httpx, "post", fake_post)
    client.force_login(user)
    resp = client.post(reverse("web:pay_payphone", args=["premium_monthly"]))
    assert resp.status_code == 302 and resp["Location"] == "https://pay.example/card/555"
    payment = Payment.objects.get(method=Payment.Method.PAYPHONE)
    assert calls[0][1]["amount"] == 399 and calls[0][1]["storeId"] == "store"

    resp = client.get(reverse("billing:payphone_return"),
                      {"id": "777", "clientTransactionId": payment.client_transaction_id})
    assert resp.status_code == 302
    payment.refresh_from_db()
    assert payment.status == Payment.Status.APPROVED
    assert services.subscription_for(user).status == Subscription.Status.ACTIVE
    # Volver a la URL de retorno no activa dos veces
    services.confirm_payphone_payment("777", payment.client_transaction_id)
    assert Payment.objects.filter(status=Payment.Status.APPROVED).count() == 1


def test_payphone_amount_mismatch_is_not_approved(user, payphone_on, monkeypatch):
    plan = Plan.objects.get(code="premium_monthly")
    payment = Payment.objects.create(user=user, plan=plan, amount=plan.price, method=Payment.Method.PAYPHONE,
                                     client_transaction_id="OSFTEST1")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: FakeResponse({"statusCode": 3, "amount": 100}))
    services.confirm_payphone_payment("1", "OSFTEST1")
    payment.refresh_from_db()
    assert payment.status != Payment.Status.APPROVED


@pytest.mark.usefixtures("verified_staff")
def test_panel_payment_detail(client, user):
    payment = services.create_transfer_payment(user, Plan.objects.get(code="premium_monthly"))
    services.submit_transfer_proof(payment, _png(), "image/png")
    assert client.get(reverse("panel:payment_detail", args=[payment.pk])).status_code == 200
    proof = payment.proofs.get()
    resp = client.get(reverse("panel:proof_file", args=[proof.pk]))
    assert resp.status_code == 200 and resp["Content-Type"] == "image/webp"
    resp = client.post(reverse("panel:payment_detail", args=[payment.pk]), {"action": "approve"})
    assert resp.status_code == 302
    payment.refresh_from_db()
    assert payment.status == Payment.Status.APPROVED
