"""Webhook de WhatsApp Cloud API.

GET: verificación de Meta (hub.verify_token).
POST: valida la firma X-Hub-Signature-256, guarda el id del mensaje para no
procesarlo dos veces y lo encola: el webhook responde en milisegundos y el
procesamiento (IA, audio, imágenes) ocurre en el worker.
"""
import json
import logging

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .client import verify_signature
from .tasks import enqueue_inbound, update_status

log = logging.getLogger(__name__)


@csrf_exempt
@require_http_methods(["GET", "POST"])
def webhook(request):
    if request.method == "GET":
        mode = request.GET.get("hub.mode")
        token = request.GET.get("hub.verify_token")
        challenge = request.GET.get("hub.challenge", "")
        if mode == "subscribe" and token and token == settings.WHATSAPP["VERIFY_TOKEN"]:
            return HttpResponse(challenge, content_type="text/plain")
        return HttpResponseForbidden("verificación inválida")

    if not verify_signature(request.body, request.headers.get("X-Hub-Signature-256", "")):
        log.warning("Firma de WhatsApp inválida")
        return HttpResponseForbidden("firma inválida")
    try:
        payload = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"ok": False}, status=400)

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            if value.get("metadata", {}).get("phone_number_id") not in (None, settings.WHATSAPP["PHONE_NUMBER_ID"]):
                continue
            for message in value.get("messages", []):
                enqueue_inbound(message)
            for status in value.get("statuses", []):
                update_status(status)
    return JsonResponse({"ok": True})
