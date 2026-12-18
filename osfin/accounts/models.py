"""Identidad: usuarios finales, equipo interno, vinculación de WhatsApp y consentimientos.

Los usuarios finales (clientes B2C) y el equipo interno comparten la tabla de
autenticación de Django, pero están separados por `kind`: un cliente nunca
puede entrar al panel y un miembro del equipo nunca tiene libros financieros.
Los permisos del equipo viven en StaffRole/StaffMember (RBAC por acción).
"""
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone as dj_tz

from osfin.core.models import TimeStampedModel


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **extra):
        if not email:
            raise ValueError("El correo es obligatorio")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("kind", User.Kind.CUSTOMER)
        return self._create(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        """Crea un superadmin del panel (equipo interno)."""
        extra.update(kind=User.Kind.STAFF, is_staff=True, is_superuser=True)
        user = self._create(email, password, **extra)
        role = StaffRole.objects.filter(slug="superadmin").first()
        StaffMember.objects.get_or_create(user=user, defaults={"role": role, "is_superadmin": True})
        return user


class User(AbstractBaseUser, PermissionsMixin):
    class Kind(models.TextChoices):
        CUSTOMER = "customer", "Cliente"
        STAFF = "staff", "Equipo interno"

    email = models.EmailField("correo", unique=True)
    full_name = models.CharField("nombre", max_length=150, blank=True)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CUSTOMER, db_index=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)  # solo para compatibilidad con Django
    blocked_at = models.DateTimeField(null=True, blank=True)
    blocked_reason = models.CharField(max_length=255, blank=True)
    timezone = models.CharField(max_length=64, default="America/Guayaquil")
    date_joined = models.DateTimeField(default=dj_tz.now)
    deletion_requested_at = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        verbose_name = "usuario"

    def __str__(self):
        return self.email

    @property
    def is_customer(self) -> bool:
        return self.kind == self.Kind.CUSTOMER

    @property
    def is_team(self) -> bool:
        return self.kind == self.Kind.STAFF

    @property
    def first_name(self) -> str:
        return (self.full_name or self.email).split()[0]

    @property
    def is_blocked(self) -> bool:
        return self.blocked_at is not None


class PhoneIdentity(TimeStampedModel):
    """Número de WhatsApp vinculado a un usuario (user_identities)."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="phone")
    phone_e164 = models.CharField(max_length=20, unique=True)  # sin '+', como lo envía Meta
    verified_at = models.DateTimeField(null=True, blank=True)
    last_inbound_at = models.DateTimeField(null=True, blank=True)  # ventana de 24 h de WhatsApp

    def __str__(self):
        return f"+{self.phone_e164}"

    @property
    def masked(self) -> str:
        return f"+{self.phone_e164[:3]}•••{self.phone_e164[-3:]}"

    def in_service_window(self) -> bool:
        return bool(self.last_inbound_at and dj_tz.now() - self.last_inbound_at < timedelta(hours=24))


def _new_link_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


class PhoneLinkCode(models.Model):
    """Código de un solo uso que el usuario envía por WhatsApp para vincular su número."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="link_codes")
    code = models.CharField(max_length=6, default=_new_link_code, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    @classmethod
    def issue(cls, user: User) -> "PhoneLinkCode":
        cls.objects.filter(user=user, used_at__isnull=True).delete()
        minutes = settings.BUSINESS["LINK_CODE_MINUTES"]
        for _ in range(5):
            code = _new_link_code()
            if not cls.objects.filter(code=code, used_at__isnull=True, expires_at__gt=dj_tz.now()).exists():
                break
        return cls.objects.create(user=user, code=code, expires_at=dj_tz.now() + timedelta(minutes=minutes))

    @property
    def message(self) -> str:
        return f"OSF-{self.code}"

    def is_valid(self) -> bool:
        return self.used_at is None and self.expires_at > dj_tz.now()


class Consent(models.Model):
    class Kind(models.TextChoices):
        TERMS = "terms", "Términos y condiciones"
        PRIVACY = "privacy", "Política de privacidad"
        AI_PROCESSING = "ai_processing", "Procesamiento con IA"
        TRAINING = "training", "Uso de correcciones para mejorar el servicio"
        MARKETING = "marketing", "Comunicaciones comerciales"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="consents")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    version = models.CharField(max_length=20)
    granted = models.BooleanField(default=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


# ---------------------------------------------------------------------------
# Equipo interno (RBAC por acción)
# ---------------------------------------------------------------------------
class Perm:
    """Catálogo de permisos por acción del panel interno."""

    METRICS_VIEW = "metrics.view"
    USERS_VIEW = "users.view"
    USERS_BLOCK = "users.block"
    PAYMENTS_VIEW = "payments.view"
    PAYMENTS_REVIEW = "payments.review"
    PLANS_MANAGE = "plans.manage"
    STAFF_MANAGE = "staff.manage"
    AUDIT_VIEW = "audit.view"
    SETTINGS_MANAGE = "settings.manage"
    FINANCE_ACCESS_REQUEST = "finance.request"
    FINANCE_ACCESS_GRANT = "finance.grant"
    SUPPORT_REPLY = "support.reply"

    CHOICES = [
        (METRICS_VIEW, "Ver métricas agregadas"),
        (USERS_VIEW, "Ver estado de cuentas"),
        (USERS_BLOCK, "Bloquear y reactivar cuentas"),
        (PAYMENTS_VIEW, "Ver pagos y comprobantes"),
        (PAYMENTS_REVIEW, "Aprobar o rechazar pagos"),
        (PLANS_MANAGE, "Gestionar planes y precios"),
        (STAFF_MANAGE, "Gestionar el equipo y sus roles"),
        (AUDIT_VIEW, "Ver la bitácora de auditoría"),
        (SETTINGS_MANAGE, "Configurar IA e integraciones"),
        (FINANCE_ACCESS_REQUEST, "Pedir acceso temporal a finanzas de un usuario"),
        (FINANCE_ACCESS_GRANT, "Autorizar accesos temporales"),
        (SUPPORT_REPLY, "Responder solicitudes de soporte"),
    ]
    ALL = [c[0] for c in CHOICES]


class StaffRole(models.Model):
    name = models.CharField(max_length=60)
    slug = models.SlugField(unique=True)
    description = models.CharField(max_length=255, blank=True)
    permissions = models.JSONField(default=list)

    def __str__(self):
        return self.name


class StaffMember(TimeStampedModel):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="staff")
    role = models.ForeignKey(StaffRole, on_delete=models.PROTECT, null=True, blank=True)
    is_superadmin = models.BooleanField(default=False)
    on_duty_note = models.CharField("turno u horario", max_length=120, blank=True)

    def has_perm(self, perm: str) -> bool:
        if self.is_superadmin:
            return True
        return bool(self.role and perm in (self.role.permissions or []))


class FinanceAccessGrant(models.Model):
    """Acceso temporal y auditado del equipo a las finanzas de un usuario."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pendiente"
        APPROVED = "approved", "Aprobado"
        DENIED = "denied", "Rechazado"

    staff = models.ForeignKey(User, on_delete=models.CASCADE, related_name="finance_grants")
    subject = models.ForeignKey(User, on_delete=models.CASCADE, related_name="finance_grants_received")
    reason = models.CharField(max_length=255)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    approved_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def is_active(self) -> bool:
        return self.status == self.Status.APPROVED and self.expires_at and self.expires_at > dj_tz.now()


class SupportRequest(TimeStampedModel):
    """Soporte asíncrono: el usuario escribe desde la web o el bot."""

    class Status(models.TextChoices):
        OPEN = "open", "Abierta"
        ANSWERED = "answered", "Respondida"
        CLOSED = "closed", "Cerrada"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="support_requests")
    subject = models.CharField(max_length=150)
    message = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    answer = models.TextField(blank=True)
    answered_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    answered_at = models.DateTimeField(null=True, blank=True)
