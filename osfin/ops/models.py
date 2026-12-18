"""Operación: auditoría, cola de mensajes salientes, costo por usuario y ajustes."""
from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+")
    action = models.CharField(max_length=60, db_index=True)
    subject_user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    target_type = models.CharField(max_length=60, blank=True)
    target_id = models.CharField(max_length=60, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class OutboundMessage(models.Model):
    class Channel(models.TextChoices):
        WHATSAPP = "whatsapp", "WhatsApp"
        EMAIL = "email", "Correo"

    class Kind(models.TextChoices):
        SESSION = "session", "Respuesta (ventana de 24 h)"
        TEMPLATE = "template", "Plantilla"

    class Status(models.TextChoices):
        QUEUED = "queued", "En cola"
        SENT = "sent", "Enviado"
        FAILED = "failed", "Falló"
        SKIPPED = "skipped", "Omitido"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.WHATSAPP)
    to = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.SESSION)
    template_name = models.CharField(max_length=80, blank=True)
    template_params = models.JSONField(default=list, blank=True)
    body = models.TextField(blank=True)
    purpose = models.CharField(max_length=40, blank=True)  # reply, budget_alert, reminder, payment...
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    provider_message_id = models.CharField(max_length=120, blank=True)
    error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)


class UsageEvent(models.Model):
    """Cada llamada a IA y cada mensaje de WhatsApp con su costo: costo real por usuario."""

    class Kind(models.TextChoices):
        AI_TEXT = "ai_text", "IA texto"
        AI_AUDIO = "ai_audio", "IA audio"
        AI_VISION = "ai_vision", "IA imagen"
        WA_OUT = "wa_out", "WhatsApp saliente"
        WA_IN = "wa_in", "WhatsApp entrante"
        WA_RECORD = "wa_record", "Registro por WhatsApp"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    kind = models.CharField(max_length=10, choices=Kind.choices, db_index=True)
    provider = models.CharField(max_length=20, blank=True)
    units = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["user", "kind", "created_at"])]


class SystemSetting(models.Model):
    """Ajustes editables desde el panel por el superadmin (sin tocar código)."""

    key = models.CharField(max_length=80, unique=True)
    value = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def get(cls, key, default=None):
        obj = cls.objects.filter(key=key).first()
        return obj.value if obj else default

    @classmethod
    def put(cls, key, value):
        cls.objects.update_or_create(key=key, defaults={"value": value})
