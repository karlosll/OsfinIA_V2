"""Alta autoservicio, vinculación del número de WhatsApp, bloqueo y borrado de cuentas."""
from __future__ import annotations

import re

from django.db import transaction as db_tx
from django.utils import timezone

from osfin.ops import audit

from .models import Consent, PhoneIdentity, PhoneLinkCode, User

LEGAL_VERSION = "2026-12"


@db_tx.atomic
def register_customer(*, email: str, password: str, full_name: str = "", ip=None,
                      accept_training: bool = False, accept_marketing: bool = False) -> User:
    from osfin.billing.services import start_trial
    from osfin.ledger.services import create_personal_ledger

    user = User.objects.create_user(email=email, password=password, full_name=full_name.strip())
    for kind in (Consent.Kind.TERMS, Consent.Kind.PRIVACY, Consent.Kind.AI_PROCESSING):
        Consent.objects.create(user=user, kind=kind, version=LEGAL_VERSION, granted=True, ip_address=ip)
    Consent.objects.create(user=user, kind=Consent.Kind.TRAINING, version=LEGAL_VERSION, granted=accept_training,
                           ip_address=ip)
    Consent.objects.create(user=user, kind=Consent.Kind.MARKETING, version=LEGAL_VERSION, granted=accept_marketing,
                           ip_address=ip)
    create_personal_ledger(user)
    start_trial(user)
    return user


def normalize_phone(raw: str) -> str:
    """Devuelve el número en formato de WhatsApp (solo dígitos, con código de país)."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0") and len(digits) == 10:  # 0991234567 -> 593991234567
        digits = "593" + digits[1:]
    return digits


class LinkError(Exception):
    pass


@db_tx.atomic
def link_phone_with_code(phone_e164: str, code: str) -> User:
    """El usuario envía OSF-123456 por WhatsApp: se vincula ese número a su cuenta."""
    phone_e164 = normalize_phone(phone_e164)
    link = (
        PhoneLinkCode.objects.select_for_update()
        .filter(code=code, used_at__isnull=True, expires_at__gt=timezone.now())
        .select_related("user")
        .first()
    )
    if not link:
        raise LinkError("Código inválido o vencido")
    user = link.user
    if not user.is_active or user.is_blocked:
        raise LinkError("Cuenta no disponible")
    existing = PhoneIdentity.objects.filter(phone_e164=phone_e164).exclude(user=user).first()
    if existing:
        raise LinkError("Ese número ya está vinculado a otra cuenta")
    PhoneIdentity.objects.update_or_create(
        user=user, defaults={"phone_e164": phone_e164, "verified_at": timezone.now(), "last_inbound_at": timezone.now()}
    )
    link.used_at = timezone.now()
    link.save(update_fields=["used_at"])
    audit.log("phone.linked", subject=user, phone=f"***{phone_e164[-3:]}")
    return user


def unlink_phone(user: User, request=None) -> None:
    PhoneIdentity.objects.filter(user=user).delete()
    audit.log("phone.unlinked", actor=user, subject=user, request=request)


def user_for_phone(phone_e164: str) -> User | None:
    ident = PhoneIdentity.objects.select_related("user").filter(
        phone_e164=normalize_phone(phone_e164), verified_at__isnull=False
    ).first()
    return ident.user if ident else None


def block_user(user: User, *, by, reason: str, request=None) -> None:
    user.blocked_at = timezone.now()
    user.blocked_reason = reason[:255]
    user.save(update_fields=["blocked_at", "blocked_reason"])
    audit.log("user.blocked", actor=by, subject=user, request=request, reason=reason)


def unblock_user(user: User, *, by, request=None) -> None:
    user.blocked_at = None
    user.blocked_reason = ""
    user.save(update_fields=["blocked_at", "blocked_reason"])
    audit.log("user.unblocked", actor=by, subject=user, request=request)


@db_tx.atomic
def delete_account(user: User, request=None) -> None:
    """Derecho de eliminación (LOPDP): borra datos financieros, archivos e identidad.

    Se conserva un registro mínimo de auditoría sin datos personales y los pagos
    (obligación tributaria), desvinculados del correo.
    """
    from osfin.core import storage
    from osfin.ingestion.models import Attachment

    for att in Attachment.objects.filter(raw_input__ledger__owner=user):
        storage.delete_file(att.path)
    audit.log("account.deleted", subject=None, user_id=user.pk, request=request)
    user.owned_ledgers.all().delete()
    PhoneIdentity.objects.filter(user=user).delete()
    user.email = f"eliminado-{user.pk}@osfin.invalid"
    user.full_name = ""
    user.is_active = False
    user.set_unusable_password()
    user.deletion_requested_at = timezone.now()
    user.save()
