"""Planes, suscripciones y pagos.

Estados: trial -> active -> past_due (gracia) -> expired (vuelve a Free sin borrar datos).
Métodos: transferencia validada por el equipo, enlace de PayPhone y, cuando
PayPhone lo apruebe, renovación automática con tarjeta tokenizada.
"""
import secrets
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from osfin.core.crypto import decrypt_text, encrypt_text
from osfin.core.models import TimeStampedModel


class Plan(TimeStampedModel):
    class Interval(models.TextChoices):
        NONE = "none", "Gratis"
        MONTH = "month", "Mensual"
        YEAR = "year", "Anual"

    code = models.SlugField(unique=True)  # free, premium_monthly, premium_annual
    name = models.CharField(max_length=60)
    price = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0.00"))  # IVA incluido
    interval = models.CharField(max_length=5, choices=Interval.choices, default=Interval.MONTH)
    is_premium = models.BooleanField(default=False)
    wa_monthly_limit = models.PositiveIntegerField(null=True, blank=True, help_text="Vacío = sin límite")
    features = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order"]

    def __str__(self):
        return self.name


class Subscription(TimeStampedModel):
    class Status(models.TextChoices):
        FREE = "free", "Free"
        TRIAL = "trial", "Prueba"
        ACTIVE = "active", "Activa"
        PAST_DUE = "past_due", "Pago pendiente"
        EXPIRED = "expired", "Vencida"
        CANCELED = "canceled", "Cancelada"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="subscription")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.FREE, db_index=True)
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    grace_until = models.DateTimeField(null=True, blank=True)
    provisional_until = models.DateTimeField(null=True, blank=True)  # premium mientras se valida una transferencia
    auto_renew = models.BooleanField(default=False)
    card_token_encrypted = models.TextField(blank=True)  # token de PayPhone, cifrado
    card_brand = models.CharField(max_length=20, blank=True)
    card_last4 = models.CharField(max_length=4, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)
    last_reminder_on = models.DateField(null=True, blank=True)

    @property
    def card_token(self) -> str:
        return decrypt_text(self.card_token_encrypted)

    @card_token.setter
    def card_token(self, value: str):
        self.card_token_encrypted = encrypt_text(value)

    @property
    def is_premium_now(self) -> bool:
        now = timezone.now()
        if self.provisional_until and self.provisional_until > now:
            return True
        if self.status == self.Status.TRIAL:
            return bool(self.trial_ends_at and self.trial_ends_at > now)
        if self.status in (self.Status.ACTIVE, self.Status.PAST_DUE):
            return self.plan.is_premium
        return False


def new_reference_code() -> str:
    return f"OSF-{secrets.randbelow(10**6):06d}"


class Payment(TimeStampedModel):
    class Method(models.TextChoices):
        TRANSFER = "transfer", "Transferencia bancaria"
        PAYPHONE = "payphone", "PayPhone"
        PAYPHONE_TOKEN = "payphone_token", "PayPhone (renovación automática)"

    class Status(models.TextChoices):
        PENDING = "pending", "Pendiente"
        IN_REVIEW = "in_review", "En revisión"
        APPROVED = "approved", "Aprobado"
        REJECTED = "rejected", "Rechazado"
        CANCELED = "canceled", "Cancelado"
        FAILED = "failed", "Fallido"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="payments")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    currency = models.CharField(max_length=3, default="USD")
    method = models.CharField(max_length=16, choices=Method.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    reference_code = models.CharField(max_length=12, unique=True, default=new_reference_code)
    client_transaction_id = models.CharField(max_length=50, unique=True, null=True, blank=True)
    provider_transaction_id = models.CharField(max_length=60, blank=True, db_index=True)
    provider_payload = models.JSONField(default=dict, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=255, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference_code} {self.amount} {self.get_status_display()}"


class PaymentProof(models.Model):
    """Comprobante de transferencia subido por el usuario, leído con el lector de comprobantes."""

    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="proofs")
    path = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=80)
    sha256 = models.CharField(max_length=64, db_index=True)
    extracted = models.JSONField(default=dict, blank=True)
    flags = models.JSONField(default=list, blank=True)  # monto distinto, referencia repetida, etc.
    created_at = models.DateTimeField(auto_now_add=True)
