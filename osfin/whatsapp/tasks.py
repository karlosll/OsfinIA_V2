import logging

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from osfin.ops.models import OutboundMessage

from . import bot, outbound
from .client import WhatsAppClient, WhatsAppError
from .models import InboundMessage

log = logging.getLogger(__name__)
SUPPORTED = {"text", "audio", "image", "document", "interactive", "button"}


def enqueue_inbound(message: dict) -> None:
    msg_id = message.get("id", "")
    try:
        with transaction.atomic():  # savepoint: un duplicado no rompe la transacción del webhook
            InboundMessage.objects.create(wa_message_id=msg_id, phone=message.get("from", "")[:20],
                                          msg_type=message.get("type", "")[:20])
    except IntegrityError:
        return  # Meta reintentó un mensaje ya recibido
    if settings.Q_CLUSTER.get("sync"):
        process_inbound(message)
    else:
        from django_q.tasks import async_task

        async_task("osfin.whatsapp.tasks.process_inbound", message, task_name=f"wa-in-{msg_id}")


def normalize(message: dict) -> bot.IncomingMessage:
    mtype = message.get("type", "")
    phone = message.get("from", "")
    incoming = bot.IncomingMessage(phone=phone, kind="unsupported", message_id=message.get("id", ""))
    if mtype == "text":
        incoming.kind, incoming.text = "text", message.get("text", {}).get("body", "")
    elif mtype == "button":
        incoming.kind, incoming.text = "button", message.get("button", {}).get("text", "")
    elif mtype == "interactive":
        inter = message.get("interactive", {})
        reply = inter.get("button_reply") or inter.get("list_reply") or {}
        incoming.kind, incoming.text = "button", reply.get("title", "")
    elif mtype in ("audio", "image", "document"):
        media = message.get(mtype, {})
        incoming.kind = mtype
        incoming.text = media.get("caption", "")
        incoming.media_mime = media.get("mime_type", "")
        incoming.extras["media_id"] = media.get("id")
        if mtype == "document" and incoming.media_mime not in ("application/pdf",) and \
                not incoming.media_mime.startswith("image/"):
            incoming.kind = "unsupported"
    return incoming


def process_inbound(message: dict) -> None:
    incoming = normalize(message)
    record = InboundMessage.objects.filter(wa_message_id=incoming.message_id).first()
    try:
        if incoming.extras.get("media_id"):
            # Solo se descarga si el usuario está vinculado y es Premium (lo decide el bot)
            from osfin.accounts.services import user_for_phone
            from osfin.billing.services import is_premium

            user = user_for_phone(incoming.phone)
            if user and is_premium(user):
                try:
                    client = WhatsAppClient()
                    data, mime = client.download_media(incoming.extras["media_id"], settings.MAX_UPLOAD_BYTES)
                    incoming.media_bytes, incoming.media_mime = data, mime or incoming.media_mime
                except WhatsAppError as exc:
                    log.warning("No se pudo descargar media: %s", exc)
        # Todo o nada: el movimiento, el estado de la conversación, el conteo de uso, la respuesta
        # en cola y la marca de procesado se guardan juntos. Si algo falla, no queda un gasto
        # registrado sin respuesta ni una respuesta de algo que no se guardó.
        with transaction.atomic():
            answer = bot.handle(incoming)
            if answer:
                from osfin.accounts.services import user_for_phone

                outbound.reply(incoming.phone, answer, user=user_for_phone(incoming.phone))
            if record:
                record.processed_at = timezone.now()
                record.save(update_fields=["processed_at"])
    except Exception as exc:  # noqa: BLE001
        log.exception("Error procesando mensaje de WhatsApp")
        if record:
            record.error = str(exc)[:300]
            record.save(update_fields=["error"])
        outbound.reply(incoming.phone, "Tuve un problema procesando tu mensaje. Intenta de nuevo en un momento.")


def update_status(status: dict) -> None:
    """Actualiza el estado de un mensaje saliente (sent, delivered, read, failed)."""
    if status.get("status") == "failed":
        errors = status.get("errors") or [{}]
        OutboundMessage.objects.filter(provider_message_id=status.get("id", "")).update(
            status=OutboundMessage.Status.FAILED, error=str(errors[0].get("title", ""))[:500]
        )
