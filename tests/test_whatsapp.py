import hashlib
import hmac
import json
from decimal import Decimal

import pytest
from django.urls import reverse

from osfin.accounts.models import PhoneLinkCode
from osfin.ledger.models import Transaction
from osfin.whatsapp import bot
from osfin.whatsapp.client import WhatsAppClient
from osfin.whatsapp.models import InboundMessage

PHONE = "593991234567"


@pytest.fixture(autouse=True)
def fake_meta(monkeypatch):
    sent = []
    monkeypatch.setattr(WhatsAppClient, "send_text", lambda self, to, body: sent.append((to, body)) or "wamid.out")
    monkeypatch.setattr(WhatsAppClient, "send_template",
                        lambda self, to, name, params, lang="es": sent.append((to, name)) or "wamid.tpl")
    monkeypatch.setattr(WhatsAppClient, "mark_read", lambda self, mid: None)
    return sent


@pytest.fixture
def linked(user):
    code = PhoneLinkCode.issue(user)
    reply = bot.handle(bot.IncomingMessage(phone=PHONE, kind="text", text=code.message))
    assert "vinculado" in reply
    return user


def say(text):
    return bot.handle(bot.IncomingMessage(phone=PHONE, kind="text", text=text))


def test_unlinked_number_gets_signup_link(db):
    assert "registro" in say("hola")


def test_record_and_safe_today(linked, ledger):
    from osfin.ledger.models import IncomeSettings

    IncomeSettings.objects.update_or_create(ledger=ledger, defaults={"monthly_income": Decimal("900")})
    reply = say("gasté 12.50 en almuerzo")
    assert "12.50" in reply
    tx = Transaction.objects.get(ledger=ledger)
    assert tx.amount == Decimal("12.50") and tx.status == Transaction.Status.CONFIRMED
    assert "$" in say("cuánto puedo gastar hoy")


def test_confirmation_flow(linked, ledger):
    say("voy a comprar zapatos de 60")
    tx = Transaction.objects.get(ledger=ledger)
    assert tx.status == Transaction.Status.PENDING
    say("sí")
    tx.refresh_from_db()
    assert tx.status == Transaction.Status.CONFIRMED


def test_undo(linked, ledger):
    say("gasté 5 en café")
    say("deshacer")
    assert not Transaction.objects.filter(ledger=ledger, status=Transaction.Status.CONFIRMED).exists()


def _signed_post(client, payload, secret="secreto"):
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post(reverse("whatsapp:webhook"), body, content_type="application/json",
                       HTTP_X_HUB_SIGNATURE_256=sig)


def _payload(text, mid="wamid.1"):
    return {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "123"}, "messages": [
        {"id": mid, "from": PHONE, "type": "text", "text": {"body": text}}]}}]}]}


def test_webhook_verification(client, db):
    url = reverse("whatsapp:webhook")
    ok = client.get(url, {"hub.mode": "subscribe", "hub.verify_token": "verifica", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.content == b"42"
    assert client.get(url, {"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "42"}).status_code == 403


def test_webhook_rejects_bad_signature(client, db):
    assert _signed_post(client, _payload("hola"), secret="otro").status_code == 403


def test_webhook_processes_once(client, linked, ledger, fake_meta):
    assert _signed_post(client, _payload("gasté 7 en bus")).status_code == 200
    assert _signed_post(client, _payload("gasté 7 en bus")).status_code == 200  # reintento de Meta
    assert InboundMessage.objects.count() == 1
    assert Transaction.objects.filter(ledger=ledger).count() == 1
    assert any("7.00" in body for _, body in fake_meta)
