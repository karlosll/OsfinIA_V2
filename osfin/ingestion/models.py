"""Ingesta: todo lo que entra (texto, audio, imagen, PDF, correo, notificación)
se guarda primero como RawInput y de ahí sale una transacción. Así se puede
reprocesar si mejora la IA y auditar errores.
"""
from django.conf import settings
from django.db import models

from osfin.core.models import TimeStampedModel


class Merchant(TimeStampedModel):
    """Comercio conocido (memoria global de comercios)."""

    key = models.CharField(max_length=80, unique=True)  # nombre normalizado
    display_name = models.CharField(max_length=80)
    default_category = models.ForeignKey("ledger.Category", null=True, blank=True, on_delete=models.SET_NULL)
    ruc = models.CharField(max_length=13, blank=True)
    aliases = models.TextField(blank=True, help_text="Variantes separadas por coma")

    def __str__(self):
        return self.display_name


class MerchantRule(TimeStampedModel):
    """Memoria de comercios por libro: "KFC" -> Comida. Se crea cuando el usuario corrige."""

    ledger = models.ForeignKey("ledger.Ledger", on_delete=models.CASCADE, related_name="merchant_rules")
    pattern = models.CharField(max_length=80)  # texto normalizado
    merchant = models.ForeignKey(Merchant, null=True, blank=True, on_delete=models.SET_NULL)
    category = models.ForeignKey("ledger.Category", on_delete=models.CASCADE)
    hits = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ledger", "pattern"], name="uniq_merchant_rule")]


class RawInput(TimeStampedModel):
    class Channel(models.TextChoices):
        WHATSAPP = "whatsapp", "WhatsApp"
        WEB = "web", "Web"
        EMAIL = "email", "Correo"
        NOTIFICATION = "notification", "Notificación del celular"

    class Media(models.TextChoices):
        TEXT = "text", "Texto"
        AUDIO = "audio", "Audio"
        IMAGE = "image", "Imagen"
        PDF = "pdf", "PDF"
        EMAIL = "email", "Correo"
        NOTIFICATION = "notification", "Notificación"

    class Status(models.TextChoices):
        RECEIVED = "received", "Recibido"
        PROCESSING = "processing", "Procesando"
        PROCESSED = "processed", "Procesado"
        NEEDS_CONFIRMATION = "needs_confirmation", "Requiere confirmación"
        IGNORED = "ignored", "Sin movimiento"
        FAILED = "failed", "Error"

    ledger = models.ForeignKey("ledger.Ledger", on_delete=models.CASCADE, related_name="raw_inputs")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    channel = models.CharField(max_length=14, choices=Channel.choices)
    media_type = models.CharField(max_length=14, choices=Media.choices)
    external_id = models.CharField(max_length=120, blank=True, db_index=True)  # id del mensaje de WhatsApp
    content_text = models.TextField(blank=True)  # texto, transcripción o texto extraído
    content_hash = models.CharField(max_length=64, blank=True, db_index=True)
    sender = models.CharField(max_length=200, blank=True)  # remitente del correo o app de la notificación
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RECEIVED, db_index=True)
    error = models.CharField(max_length=500, blank=True)
    purge_text_after = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class Extraction(models.Model):
    """Resultado de un extractor (parser propio o IA) sobre una entrada cruda."""

    raw_input = models.ForeignKey(RawInput, on_delete=models.CASCADE, related_name="extractions")
    provider = models.CharField(max_length=20)  # parser, bank_email, groq, gemini, fake
    model = models.CharField(max_length=80, blank=True)
    data = models.JSONField(default=dict)
    confidence = models.DecimalField(max_digits=4, decimal_places=3, default=0)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    created_at = models.DateTimeField(auto_now_add=True)


class Attachment(models.Model):
    """Archivo cifrado en reposo (imagen WebP o PDF). El audio nunca se guarda."""

    raw_input = models.ForeignKey(RawInput, on_delete=models.CASCADE, related_name="attachments")
    path = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=80)
    size = models.PositiveIntegerField(default=0)
    sha256 = models.CharField(max_length=64, db_index=True)
    delete_after = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
