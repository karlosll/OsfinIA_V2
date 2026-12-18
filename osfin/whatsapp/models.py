from django.conf import settings
from django.db import models


class InboundMessage(models.Model):
    """Registro mínimo de mensajes entrantes para no procesar dos veces el mismo (Meta reintenta)."""

    wa_message_id = models.CharField(max_length=120, unique=True)
    phone = models.CharField(max_length=20, db_index=True)
    msg_type = models.CharField(max_length=20)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)


class ConversationState(models.Model):
    """Lo que el bot espera del usuario (por ejemplo, confirmar un registro dudoso)."""

    class Awaiting(models.TextChoices):
        NOTHING = "", "Nada"
        CONFIRM = "confirm", "Confirmar movimiento"
        CATEGORY = "category", "Elegir categoría"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wa_state")
    awaiting = models.CharField(max_length=10, choices=Awaiting.choices, blank=True, default="")
    transaction = models.ForeignKey("ledger.Transaction", null=True, blank=True, on_delete=models.SET_NULL)
    options = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
