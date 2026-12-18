import hashlib
import hmac
import json
from decimal import Decimal

import pytest
from django.urls import reverse

from osfin.ledger.models import Transaction


@pytest.fixture
def email_on(settings):
    settings.INBOUND_EMAIL = {**settings.INBOUND_EMAIL, "DOMAIN": "in.example.com", "SECRET": "s3cr3t"}


def _post(client, payload, secret="s3cr3t"):
    body = json.dumps(payload).encode()
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post(reverse("ingestion:email"), body, content_type="application/json",
                       HTTP_X_OSFIN_SIGNATURE=sig)


BANK_MAIL = {
    "from": "notificaciones@pichincha.com",
    "subject": "Consumo con tu tarjeta",
    "text": "Estimado cliente, se registró un consumo con tu tarjeta terminada en 1234 por USD 23,40 "
            "en SUPERMAXI el 18/12/2026 10:15.",
    "message_id": "<m1@banco>",
}


def test_bank_email_creates_transaction(client, ledger, email_on):
    payload = {**BANK_MAIL, "to": f"u-{ledger.inbound_token}@in.example.com"}
    assert _post(client, payload).status_code == 200
    tx = Transaction.objects.get(ledger=ledger)
    assert tx.amount == Decimal("23.40") and tx.card_last4 == "1234"
    # El mismo correo reenviado dos veces no se duplica
    _post(client, payload)
    assert Transaction.objects.filter(ledger=ledger).exclude(status="duplicate").count() == 1


def test_bad_signature(client, ledger, email_on):
    payload = {**BANK_MAIL, "to": f"u-{ledger.inbound_token}@in.example.com"}
    assert _post(client, payload, secret="x").status_code == 403


def test_notification_endpoint(client, ledger):
    url = reverse("ingestion:notification", args=[ledger.inbound_token])
    resp = client.post(url, {"app": "Banco Pichincha", "title": "Consumo",
                             "text": "Consumo de $8.75 en UBER con tarjeta ***1234"}, content_type="application/json")
    assert resp.status_code == 200
    assert Transaction.objects.filter(ledger=ledger, amount=Decimal("8.75")).exists()
    assert client.post(reverse("ingestion:notification", args=["0" * 24]), {"text": "x"},
                       content_type="application/json").status_code == 403
