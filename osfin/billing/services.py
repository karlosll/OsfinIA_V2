"""Reglas de suscripción y pagos."""
from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction as db_tx
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from osfin.core.crypto import sha256_hex
from osfin.core.money import fmt, to_cents, to_money
from osfin.ops import audit

from .models import Payment, PaymentProof, Plan, Subscription
from .payphone import PayPhoneClient, PayPhoneDisabled, PayPhoneError

log = logging.getLogger(__name__)


def _notify(user, purpose, text, template=None, params=None):
    from osfin.whatsapp.outbound import notify

    notify(user, purpose=purpose, text=text, template=template, params=params or [])


def free_plan() -> Plan:
    return Plan.objects.get(code="free")


def subscription_for(user) -> Subscription:
    sub = Subscription.objects.select_related("plan").filter(user=user).first()
    if sub:
        return sub
    return Subscription.objects.create(user=user, plan=free_plan(), status=Subscription.Status.FREE)


def start_trial(user) -> Subscription:
    premium = Plan.objects.get(code="premium_monthly")
    days = settings.BUSINESS["TRIAL_DAYS"]
    sub, _ = Subscription.objects.update_or_create(
        user=user,
        defaults={"plan": premium, "status": Subscription.Status.TRIAL,
                  "trial_ends_at": timezone.now() + timedelta(days=days)},
    )
    return sub


def is_premium(user) -> bool:
    return subscription_for(user).is_premium_now


def wa_monthly_limit(user) -> int | None:
    """Límite de registros por WhatsApp al mes. None = sin límite."""
    if is_premium(user):
        return None
    return free_plan().wa_monthly_limit


def budget_limit(user) -> int | None:
    return None if is_premium(user) else 2


# ---------------------------------------------------------------------------
# Activación
# ---------------------------------------------------------------------------
def _add_interval(start, plan: Plan):
    if plan.interval == Plan.Interval.YEAR:
        return start + timedelta(days=365)
    return start + timedelta(days=30)


@db_tx.atomic
def activate(payment: Payment) -> Subscription:
    sub = Subscription.objects.select_for_update().get(pk=subscription_for(payment.user).pk)
    now = timezone.now()
    base = sub.current_period_end if (sub.current_period_end and sub.current_period_end > now and
                                      sub.status in (Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE)) \
        else now
    if sub.status == Subscription.Status.TRIAL and sub.trial_ends_at and sub.trial_ends_at > now:
        base = sub.trial_ends_at  # no se pierden los días de prueba
    sub.plan = payment.plan
    sub.status = Subscription.Status.ACTIVE
    sub.current_period_end = _add_interval(base, payment.plan)
    sub.grace_until = None
    sub.provisional_until = None
    sub.cancel_at_period_end = False
    sub.save()
    return sub


# ---------------------------------------------------------------------------
# Transferencia bancaria validada por el equipo
# ---------------------------------------------------------------------------
def create_transfer_payment(user, plan: Plan) -> Payment:
    existing = Payment.objects.filter(
        user=user, plan=plan, method=Payment.Method.TRANSFER,
        status__in=[Payment.Status.PENDING, Payment.Status.IN_REVIEW],
    ).first()
    if existing:
        return existing
    return Payment.objects.create(user=user, plan=plan, amount=plan.price, method=Payment.Method.TRANSFER)


def _proof_flags(payment: Payment, reading, digest: str) -> list[str]:
    flags = []
    if PaymentProof.objects.filter(sha256=digest).exclude(payment=payment).exists():
        flags.append("Comprobante ya usado en otro pago")
    if reading is None:
        flags.append("No se pudo leer el comprobante")
        return flags
    if reading.amount is None:
        flags.append("Sin monto legible")
    elif to_money(reading.amount) < payment.amount:
        flags.append(f"Monto menor al plan ({fmt(reading.amount)} de {fmt(payment.amount)})")
    elif to_money(reading.amount) != payment.amount:
        flags.append(f"Monto distinto ({fmt(reading.amount)})")
    if reading.reference and PaymentProof.objects.filter(extracted__reference=reading.reference).exclude(
            payment=payment).exists():
        flags.append("Referencia bancaria repetida")
    if reading.date:
        try:
            from datetime import date

            d = date.fromisoformat(reading.date)
            if (timezone.localdate() - d).days > 7:
                flags.append("Comprobante de hace más de 7 días")
            if d < payment.created_at.date() - timedelta(days=1):
                flags.append("Fecha anterior a la solicitud del pago")
        except ValueError:
            flags.append("Fecha ilegible")
    if not reading.is_transfer_receipt:
        flags.append("No parece un comprobante de transferencia")
    acct = settings.BANK_TRANSFER["ACCOUNT_NUMBER"]
    if reading.destination_account_last4 and acct and not acct.endswith(reading.destination_account_last4):
        flags.append("La cuenta destino no coincide")
    return flags


@db_tx.atomic
def submit_transfer_proof(payment: Payment, content: bytes, mime: str) -> PaymentProof:
    """Guarda el comprobante cifrado, lo lee con el mismo lector de comprobantes de la IA
    y da 48 horas de premium provisional mientras el equipo valida."""
    from osfin.ai import service as ai
    from osfin.core import storage
    from osfin.core.images import to_webp

    digest = sha256_hex(content)
    if mime.startswith("image/"):
        data, saved_mime, ext = to_webp(content), "image/webp", "webp"
    else:
        data, saved_mime, ext = content, mime, "pdf"
    path = storage.save_encrypted(data, f"pagos/{timezone.now():%Y/%m}", ext)
    reading = None
    try:
        reading, _ = ai.read_receipt(content, mime, user=payment.user)
    except ai.AIUnavailable as exc:
        log.info("Lector de comprobantes no disponible: %s", exc)
    proof = PaymentProof.objects.create(
        payment=payment, path=path, mime_type=saved_mime, sha256=digest,
        extracted=reading.model_dump(mode="json") if reading else {},
        flags=_proof_flags(payment, reading, digest),
    )
    payment.status = Payment.Status.IN_REVIEW
    payment.save(update_fields=["status", "updated_at"])
    sub = subscription_for(payment.user)
    if not sub.is_premium_now:
        sub.provisional_until = timezone.now() + timedelta(hours=settings.BUSINESS["PROVISIONAL_HOURS"])
        sub.save(update_fields=["provisional_until", "updated_at"])
    audit.log("payment.proof_submitted", actor=payment.user, subject=payment.user, target=payment)
    return proof


@db_tx.atomic
def approve_payment(payment: Payment, *, by, note="", request=None) -> Payment:
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status == Payment.Status.APPROVED:
        return payment
    payment.status = Payment.Status.APPROVED
    payment.reviewed_by = by
    payment.reviewed_at = timezone.now()
    payment.paid_at = payment.paid_at or timezone.now()
    payment.review_note = note[:255]
    payment.save()
    sub = activate(payment)
    audit.log("payment.approved", actor=by, subject=payment.user, target=payment, request=request,
              amount=str(payment.amount), method=payment.method)
    db_tx.on_commit(lambda: _notify(
        payment.user, "payment_approved",
        f"¡Listo! Tu pago de {fmt(payment.amount)} fue aprobado. Tu plan {payment.plan.name} está activo "
        f"hasta el {timezone.localtime(sub.current_period_end):%d/%m/%Y}.",
        template="pago_aprobado", params=[fmt(payment.amount), payment.plan.name,
                                          f"{timezone.localtime(sub.current_period_end):%d/%m/%Y}"],
    ))
    return payment


@db_tx.atomic
def reject_payment(payment: Payment, *, by, note: str, request=None) -> Payment:
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    payment.status = Payment.Status.REJECTED
    payment.reviewed_by = by
    payment.reviewed_at = timezone.now()
    payment.review_note = note[:255]
    payment.save()
    sub = subscription_for(payment.user)
    sub.provisional_until = None
    sub.save(update_fields=["provisional_until", "updated_at"])
    audit.log("payment.rejected", actor=by, subject=payment.user, target=payment, request=request, note=note)
    db_tx.on_commit(lambda: _notify(
        payment.user, "payment_rejected",
        f"No pudimos validar tu pago {payment.reference_code}: {note}. Puedes subir otro comprobante desde la web.",
        template="pago_rechazado", params=[payment.reference_code, note],
    ))
    return payment


# ---------------------------------------------------------------------------
# PayPhone (enlace / botón de pago)
# ---------------------------------------------------------------------------
def payphone_enabled() -> bool:
    return bool(settings.PAYPHONE["ENABLED"] and settings.PAYPHONE["TOKEN"])


def start_payphone_payment(user, plan: Plan) -> tuple[Payment, str]:
    """Crea el pago y devuelve la URL de PayPhone a la que se redirige al usuario."""
    client = PayPhoneClient()
    payment = Payment.objects.create(
        user=user, plan=plan, amount=plan.price, method=Payment.Method.PAYPHONE,
        client_transaction_id=f"OSF{uuid.uuid4().hex[:20].upper()}",
    )
    prepared = client.prepare(
        total=plan.price,
        client_transaction_id=payment.client_transaction_id,
        reference=f"Osfin {plan.name} {payment.reference_code}",
        response_url=settings.SITE_URL + reverse("billing:payphone_return"),
        cancellation_url=settings.SITE_URL + reverse("billing:payphone_cancel") + f"?ref={payment.reference_code}",
        email=user.email,
    )
    payment.provider_transaction_id = prepared.payment_id
    payment.provider_payload = {"prepare": prepared.raw}
    payment.save(update_fields=["provider_transaction_id", "provider_payload", "updated_at"])
    return payment, prepared.pay_with_card_url or prepared.pay_with_payphone_url


@db_tx.atomic
def confirm_payphone_payment(transaction_id: str, client_transaction_id: str) -> Payment:
    payment = Payment.objects.select_for_update().get(client_transaction_id=client_transaction_id)
    if payment.status == Payment.Status.APPROVED:
        return payment
    result = PayPhoneClient().confirm(transaction_id=transaction_id, client_transaction_id=client_transaction_id)
    payment.provider_transaction_id = result.transaction_id
    payment.provider_payload = {**payment.provider_payload, "confirm": result.raw}
    if result.approved and (result.amount_cents is None or result.amount_cents == to_cents(payment.amount)):
        payment.status = Payment.Status.APPROVED
        payment.paid_at = timezone.now()
        payment.save()
        sub = activate(payment)
        if result.card_token and settings.PAYPHONE["TOKENIZATION_ENABLED"]:
            sub.card_token = result.card_token
            sub.card_brand = result.card_brand
            sub.card_last4 = result.last_digits
            sub.auto_renew = True
            sub.save()
        audit.log("payment.payphone_approved", subject=payment.user, target=payment, amount=str(payment.amount))
        db_tx.on_commit(lambda: _notify(
            payment.user, "payment_approved",
            f"¡Gracias! Recibimos tu pago de {fmt(payment.amount)}. Tu plan {payment.plan.name} ya está activo.",
            template="pago_aprobado", params=[fmt(payment.amount), payment.plan.name,
                                              f"{timezone.localtime(sub.current_period_end):%d/%m/%Y}"],
        ))
    else:
        payment.status = Payment.Status.CANCELED if result.status_code == 2 else Payment.Status.FAILED
        payment.save()
    return payment


# ---------------------------------------------------------------------------
# Ciclo diario: vencimientos, gracia, recordatorios y renovación automática
# ---------------------------------------------------------------------------
# Un cobro automático que quedó PENDIENTE (el proceso murió a mitad del cobro) bloquea nuevos
# intentos durante esta ventana: mejor revisarlo a mano que arriesgar un doble cobro.
RENEWAL_REVIEW_WINDOW = timedelta(days=3)


def _can_auto_renew(sub: Subscription) -> bool:
    return bool(sub.plan.is_premium and not sub.cancel_at_period_end and sub.auto_renew and sub.card_token
                and payphone_enabled())


def _charge_renewal(sub: Subscription, payment: Payment) -> bool:
    """Cobra con el token fuera de cualquier transacción y guarda el resultado de forma atómica."""
    try:
        result = PayPhoneClient().charge_token(
            card_token=sub.card_token, total=payment.amount, client_transaction_id=payment.client_transaction_id,
            reference=f"Renovación Osfin {payment.reference_code}", email=sub.user.email,
        )
    except (PayPhoneDisabled, PayPhoneError) as exc:
        Payment.objects.filter(pk=payment.pk).update(status=Payment.Status.FAILED,
                                                     provider_payload={"error": str(exc)})
        return False
    with db_tx.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment.pk)
        payment.provider_payload = {"charge": result.raw}
        if result.approved:
            payment.status = Payment.Status.APPROVED
            payment.paid_at = timezone.now()
            payment.save()
            activate(payment)  # pago aprobado y plan extendido: o los dos o ninguno
            return True
        payment.status = Payment.Status.FAILED
        payment.save()
        return False


def _mark_past_due(sub: Subscription, grace) -> None:
    sub.status = Subscription.Status.PAST_DUE
    sub.grace_until = sub.current_period_end + grace
    sub.save(update_fields=["status", "grace_until", "updated_at"])
    _notify(sub.user, "past_due",
            f"Tu plan {sub.plan.name} venció. Tienes {settings.BUSINESS['GRACE_DAYS']} días para renovarlo "
            "sin perder Premium.", template="plan_vencido", params=[sub.plan.name])


def _process_expired(sub_id: int, now, grace, stats: dict) -> None:
    """Renueva o pasa a gracia una suscripción vencida, sin cobrar nunca dos veces.

    1. Toma la suscripción con SELECT ... FOR UPDATE SKIP LOCKED: si otro proceso del cobro diario
       ya la está atendiendo, esta pasada la salta.
    2. Deja registrado el intento (Payment PENDIENTE) y lo confirma en la base ANTES de cobrar.
    3. Cobra fuera de la transacción y guarda el resultado junto con la activación del plan.
    Si el proceso muere entre 2 y 3, el pago pendiente impide otro cobro y queda para revisión.
    """
    with db_tx.atomic():
        sub = (Subscription.objects.select_for_update(skip_locked=True).select_related("plan", "user")
               .filter(pk=sub_id, status=Subscription.Status.ACTIVE, current_period_end__lte=now).first())
        if sub is None:
            return  # la atiende otro proceso, o ya cambió de estado
        if not _can_auto_renew(sub):
            _mark_past_due(sub, grace)
            stats["past_due"] += 1
            return
        stuck = Payment.objects.filter(user=sub.user, method=Payment.Method.PAYPHONE_TOKEN,
                                       status=Payment.Status.PENDING,
                                       created_at__gte=now - RENEWAL_REVIEW_WINDOW).first()
        if stuck:
            stats["needs_review"] += 1
            log.error("Renovación de %s no reintentada: el pago %s quedó pendiente; revisarlo en PayPhone",
                      sub.user_id, stuck.reference_code)
            return
        payment = Payment.objects.create(
            user=sub.user, plan=sub.plan, amount=sub.plan.price, method=Payment.Method.PAYPHONE_TOKEN,
            client_transaction_id=f"OSFR{uuid.uuid4().hex[:20].upper()}",
        )
    if _charge_renewal(sub, payment):
        stats["renewed"] += 1
        return
    with db_tx.atomic():
        sub = (Subscription.objects.select_for_update().select_related("plan", "user")
               .filter(pk=sub_id, status=Subscription.Status.ACTIVE, current_period_end__lte=now).first())
        if sub:
            _mark_past_due(sub, grace)
            stats["past_due"] += 1


def daily_billing_tick(now=None) -> dict:
    now = now or timezone.now()
    today = timezone.localdate(now)
    grace = timedelta(days=settings.BUSINESS["GRACE_DAYS"])
    stats = {"trial_ended": 0, "past_due": 0, "expired": 0, "renewed": 0, "reminders": 0, "needs_review": 0}
    free = free_plan()

    # Prueba terminada sin pago -> Free (sin borrar datos)
    for sub in Subscription.objects.filter(status=Subscription.Status.TRIAL, trial_ends_at__lte=now):
        sub.status, sub.plan = Subscription.Status.FREE, free
        sub.save(update_fields=["status", "plan", "updated_at"])
        stats["trial_ended"] += 1
        _notify(sub.user, "trial_ended",
                "Tu prueba Premium terminó. Sigues en el plan Free con tus datos intactos. "
                "Activa Premium desde la web cuando quieras.", template="prueba_terminada")

    # Aviso 3 días antes de que termine la prueba
    soon = now + timedelta(days=3)
    for sub in Subscription.objects.filter(status=Subscription.Status.TRIAL, trial_ends_at__date=soon.date()).filter(
            Q(last_reminder_on__isnull=True) | Q(last_reminder_on__lt=today)):
        _notify(sub.user, "trial_ending", "Tu prueba Premium termina en 3 días. Puedes activarlo desde la web.",
                template="prueba_por_terminar")
        sub.last_reminder_on = today
        sub.save(update_fields=["last_reminder_on"])
        stats["reminders"] += 1

    # Periodo vencido -> renovación automática o gracia
    expired = list(Subscription.objects.filter(status=Subscription.Status.ACTIVE, current_period_end__lte=now)
                   .values_list("pk", flat=True))
    for sub_id in expired:
        _process_expired(sub_id, now, grace, stats)

    # Recordatorios diarios durante la gracia
    for sub in Subscription.objects.filter(status=Subscription.Status.PAST_DUE, grace_until__gt=now).filter(
            Q(last_reminder_on__isnull=True) | Q(last_reminder_on__lt=today)):
        if sub.last_reminder_on and (today - sub.last_reminder_on).days < 2:
            continue
        days = max((sub.grace_until - now).days, 0)
        _notify(sub.user, "past_due_reminder", f"Te quedan {days} días para renovar tu plan Premium.",
                template="recordatorio_pago", params=[str(days)])
        sub.last_reminder_on = today
        sub.save(update_fields=["last_reminder_on"])
        stats["reminders"] += 1

    # Gracia terminada -> vencida, vuelve a Free
    for sub in Subscription.objects.filter(status=Subscription.Status.PAST_DUE, grace_until__lte=now):
        sub.status, sub.plan, sub.auto_renew = Subscription.Status.EXPIRED, free, False
        sub.save(update_fields=["status", "plan", "auto_renew", "updated_at"])
        stats["expired"] += 1
        _notify(sub.user, "expired", "Tu plan Premium venció y pasaste al plan Free. Tus datos siguen guardados.",
                template="plan_expirado")

    # Premium provisional vencido sin aprobación: no cambia el estado, solo expira solo
    return stats


def cancel_auto_renew(user, request=None) -> Subscription:
    sub = subscription_for(user)
    sub.auto_renew = False
    sub.cancel_at_period_end = True
    sub.card_token_encrypted = ""
    sub.save()
    audit.log("subscription.cancel_renewal", actor=user, subject=user, request=request)
    return sub
