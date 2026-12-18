"""Webhooks de captura automática: correos bancarios y notificaciones del celular."""
import hashlib
import hmac
import json
import logging
import re

from django.conf import settings
from django.http import HttpResponseForbidden, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from osfin.billing.services import is_premium
from osfin.ledger.models import Ledger

from .models import RawInput

log = logging.getLogger(__name__)
GMAIL_FORWARDING = ("forwarding-noreply@google.com",)


def _signed(request, secret: str) -> bool:
    sig = request.headers.get("X-Osfin-Signature", "")
    if not secret or not sig:
        return False
    expected = hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


def _enqueue(ledger_id: int, sender: str, subject: str, body: str, channel: str, external_id: str):
    args = (ledger_id, sender[:200], subject[:300], body[:20000], channel, external_id[:120])
    if settings.Q_CLUSTER.get("sync"):
        process_bank_message_task(*args)
    else:
        from django_q.tasks import async_task

        async_task("osfin.ingestion.views.process_bank_message_task", *args)


def process_bank_message_task(ledger_id, sender, subject, body, channel, external_id):
    from . import pipeline

    ledger = Ledger.objects.select_related("owner").get(pk=ledger_id)
    return pipeline.process_bank_message(ledger, sender=sender, subject=subject, body=body, channel=channel,
                                         external_id=external_id).status


@csrf_exempt
@require_POST
def inbound_email(request):
    """Recibe correos reenviados por el Cloudflare Email Worker (deploy/cloudflare-email-worker.js)."""
    if not _signed(request, settings.INBOUND_EMAIL["SECRET"]):
        return HttpResponseForbidden("firma inválida")
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"ok": False}, status=400)
    to = (data.get("to") or "").lower()
    m = re.match(r"^u-([a-f0-9]{24})@", to)
    ledger = Ledger.objects.select_related("owner").filter(inbound_token=m.group(1)).first() if m else None
    if not ledger or not ledger.owner.is_active:
        return JsonResponse({"ok": True, "ignored": "destinatario desconocido"})
    sender = (data.get("from") or "").lower()
    subject = data.get("subject") or ""
    body = data.get("text") or ""
    if any(s in sender for s in GMAIL_FORWARDING):
        # Verificación de reenvío de Gmail: se guarda para mostrar el código en la web
        RawInput.objects.create(ledger=ledger, user=ledger.owner, channel=RawInput.Channel.EMAIL,
                                media_type=RawInput.Media.EMAIL, sender=sender, content_text=f"{subject}\n{body}"[:4000],
                                status=RawInput.Status.IGNORED)
        return JsonResponse({"ok": True, "verification": True})
    if not is_premium(ledger.owner):
        return JsonResponse({"ok": True, "ignored": "plan free"})
    _enqueue(ledger.pk, sender, subject, body, RawInput.Channel.EMAIL, data.get("message_id") or "")
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def inbound_notification(request, token: str):
    """Notificaciones del celular reenviadas con MacroDroid (o Tasker / Atajos)."""
    ledger = Ledger.objects.select_related("owner").filter(inbound_token=token).first()
    if not ledger or not ledger.owner.is_active:
        return HttpResponseForbidden("token inválido")
    if not is_premium(ledger.owner):
        return JsonResponse({"ok": True, "ignored": "plan free"})
    if request.content_type == "application/json":
        try:
            data = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"ok": False}, status=400)
    else:
        data = {"text": request.body.decode("utf-8", "ignore")}
    app = str(data.get("app") or "")[:100]
    title = str(data.get("title") or "")
    text = str(data.get("text") or "")
    if not text.strip():
        return JsonResponse({"ok": False, "error": "sin texto"}, status=400)
    external = hashlib.sha256(f"{app}|{title}|{text}".encode()).hexdigest()[:40]
    _enqueue(ledger.pk, app, title, text, RawInput.Channel.NOTIFICATION, f"n-{external}")
    return JsonResponse({"ok": True})
