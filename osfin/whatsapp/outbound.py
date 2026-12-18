"""Mensajes salientes: respuestas del bot, alertas y recordatorios.

- Dentro de la ventana de 24 h desde el último mensaje del usuario: mensaje de sesión.
- Fuera de la ventana: plantilla aprobada por Meta; si no hay plantilla aprobada o el
  usuario no vinculó WhatsApp, se envía por correo.
Cada envío queda en OutboundMessage y su costo en UsageEvent.
"""
from __future__ import annotations

import logging
from decimal import Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from osfin.ops import usage
from osfin.ops.models import OutboundMessage, UsageEvent

from .client import WhatsAppClient, WhatsAppError

log = logging.getLogger(__name__)


def _enqueue(msg: OutboundMessage) -> None:
    from django_q.tasks import async_task

    if settings.Q_CLUSTER.get("sync"):
        deliver(msg.pk)
    else:
        async_task("osfin.whatsapp.outbound.deliver", msg.pk, task_name=f"wa-out-{msg.pk}")


def _service_cost() -> Decimal:
    """Las primeras N respuestas de servicio del mes por número son gratis."""
    sent = OutboundMessage.objects.filter(
        channel=OutboundMessage.Channel.WHATSAPP, kind=OutboundMessage.Kind.SESSION,
        status=OutboundMessage.Status.SENT, sent_at__gte=usage.month_start(),
    ).count()
    return Decimal("0") if sent < settings.WHATSAPP["FREE_SERVICE_MESSAGES"] else usage.wa_message_cost()


def deliver(message_id: int) -> None:
    msg = OutboundMessage.objects.select_related("user").get(pk=message_id)
    if msg.status != OutboundMessage.Status.QUEUED:
        return
    try:
        if msg.channel == OutboundMessage.Channel.EMAIL:
            send_mail(f"{settings.APP_NAME}: aviso", msg.body, settings.DEFAULT_FROM_EMAIL, [msg.to])
            cost = Decimal("0")
        else:
            client = WhatsAppClient()
            if msg.kind == OutboundMessage.Kind.TEMPLATE:
                msg.provider_message_id = client.send_template(
                    msg.to, msg.template_name, msg.template_params, settings.WHATSAPP["TEMPLATE_LANG"])
                cost = usage.wa_message_cost()
            else:
                msg.provider_message_id = client.send_text(msg.to, msg.body)
                cost = _service_cost()
            usage.record(msg.user, UsageEvent.Kind.WA_OUT, cost=cost, provider="meta", purpose=msg.purpose,
                         message_kind=msg.kind)
        msg.status = OutboundMessage.Status.SENT
        msg.sent_at = timezone.now()
    except (WhatsAppError, OSError) as exc:
        log.warning("Envío %s falló: %s", msg.pk, exc)
        msg.status = OutboundMessage.Status.FAILED
        msg.error = str(exc)[:500]
    msg.save()


def reply(phone: str, text: str, user=None, purpose: str = "reply") -> OutboundMessage:
    """Respuesta dentro de la ventana de 24 h (el usuario acaba de escribir)."""
    msg = OutboundMessage.objects.create(user=user, to=phone, body=text, purpose=purpose,
                                         kind=OutboundMessage.Kind.SESSION)
    _enqueue(msg)
    return msg


def notify(user, *, purpose: str, text: str, template: str | None = None, params=None) -> OutboundMessage | None:
    """Aviso iniciado por Osfin (alertas, recordatorios, pagos)."""
    try:
        phone = user.phone
    except Exception:  # noqa: BLE001 - RelatedObjectDoesNotExist
        phone = None
    wa_ready = settings.WHATSAPP["ENABLED"] and phone and phone.verified_at
    if wa_ready and phone.in_service_window():
        msg = OutboundMessage.objects.create(user=user, to=phone.phone_e164, body=text, purpose=purpose,
                                             kind=OutboundMessage.Kind.SESSION)
    elif wa_ready and template and template in settings.WHATSAPP["APPROVED_TEMPLATES"]:
        msg = OutboundMessage.objects.create(user=user, to=phone.phone_e164, body=text, purpose=purpose,
                                             kind=OutboundMessage.Kind.TEMPLATE, template_name=template,
                                             template_params=[str(p) for p in (params or [])])
    elif user.email and user.is_active:
        msg = OutboundMessage.objects.create(user=user, to=user.email, body=text, purpose=purpose,
                                             channel=OutboundMessage.Channel.EMAIL)
    else:
        return None
    _enqueue(msg)
    return msg
