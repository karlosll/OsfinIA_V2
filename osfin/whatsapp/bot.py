"""Lógica conversacional del bot (independiente del canal).

WhatsApp es un adaptador: el núcleo recibe un mensaje normalizado y devuelve
la respuesta en texto. Así mañana se puede sumar Telegram o la web sin tocar
esta lógica. Regla de costo: una sola respuesta corta por mensaje.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import transaction as db_tx
from django.utils import timezone

from osfin.accounts.models import PhoneIdentity
from osfin.accounts.services import LinkError, link_phone_with_code, normalize_phone, user_for_phone
from osfin.billing import services as billing
from osfin.billing.models import Plan
from osfin.core.money import fmt
from osfin.ingestion import pipeline
from osfin.ingestion.categorize import learn_rule
from osfin.ingestion.parser import Intent, parse
from osfin.ledger import services as ledger_services
from osfin.ledger.models import Transaction
from osfin.ops import usage
from osfin.ops.models import UsageEvent

from .models import ConversationState

log = logging.getLogger(__name__)


@dataclass
class IncomingMessage:
    """Mensaje normalizado, sin importar el canal."""

    phone: str
    kind: str  # text | audio | image | document | button | unsupported
    text: str = ""
    media_bytes: bytes | None = None
    media_mime: str = ""
    message_id: str = ""
    extras: dict = field(default_factory=dict)


def web_url(path: str = "") -> str:
    return f"{settings.SITE_URL}{path}"


HELP_TEXT = (
    "Puedes escribirme así:\n"
    "• *15 gasolina*\n"
    "• *gasté 20 en KFC con tarjeta*\n"
    "• *cobré 1200 sueldo*\n"
    "• *¿cuánto puedo gastar hoy?*\n"
    "• *resumen* · *presupuestos* · *borrar último*\n"
    "Con Premium también entiendo notas de voz y fotos de comprobantes."
)


def _state(user) -> ConversationState:
    state, _ = ConversationState.objects.get_or_create(user=user)
    return state


def _clear(state: ConversationState) -> None:
    state.awaiting, state.transaction, state.options = "", None, []
    state.save()


def _tx_line(tx: Transaction) -> str:
    cat = tx.category.name if tx.category else "Sin categoría"
    label = "Gasto" if tx.kind == Transaction.Kind.EXPENSE else "Ingreso"
    extra = f" · {tx.description}" if tx.description and tx.description.lower() != cat.lower() else ""
    when = ""
    local = timezone.localtime(tx.occurred_at)
    if local.date() != timezone.localdate():
        when = f" · {local:%d/%m}"
    return f"{label} {fmt(tx.amount)} · {cat}{extra}{when}"


def _safe_today_line(ledger) -> str:
    s = ledger_services.cycle_summary(ledger)
    if s.income_total <= 0:
        return "Configura tu sueldo en la web para saber cuánto puedes gastar al día."
    return f"Hoy puedes gastar {fmt(s.safe_today)}."


def _budget_alert_line(ledger, tx: Transaction) -> str:
    if tx.kind != Transaction.Kind.EXPENSE:
        return ""
    for st in ledger_services.budget_statuses(ledger):
        if st.budget.category_id in (None, tx.category_id) and st.state in ("warn", "over"):
            if st.state == "over":
                return f"⚠️ Pasaste tu presupuesto de {st.label} ({st.pct}%)."
            return f"⚠️ Llevas {st.pct}% de tu presupuesto de {st.label}."
    return ""


# ---------------------------------------------------------------------------
# Punto de entrada
# ---------------------------------------------------------------------------
def handle(msg: IncomingMessage) -> str | None:
    phone = normalize_phone(msg.phone)
    user = user_for_phone(phone)
    if user is None:
        return _handle_unlinked(phone, msg)
    if not user.is_active or user.is_blocked:
        return "Tu cuenta está suspendida. Escríbenos desde la web para revisarla."
    PhoneIdentity.objects.filter(user=user).update(last_inbound_at=timezone.now())
    usage.record(user, UsageEvent.Kind.WA_IN, provider="meta")
    ledger = ledger_services.ledger_for(user)

    if msg.kind in ("audio", "image", "document"):
        return _handle_media(user, ledger, msg)
    if msg.kind == "button":
        msg.text = msg.extras.get("button_text") or msg.text
    if msg.kind not in ("text", "button") or not msg.text.strip():
        return "Por ahora entiendo texto, notas de voz y fotos de comprobantes."
    return _handle_text(user, ledger, msg)


def _handle_unlinked(phone: str, msg: IncomingMessage) -> str:
    from osfin.ingestion.parser import LINK, norm

    m = LINK.search(norm(msg.text or ""))
    if m:
        try:
            user = link_phone_with_code(phone, m.group(1))
        except LinkError as exc:
            return f"No pude vincular tu número: {exc}. Genera un código nuevo en {web_url('/app/whatsapp/')}"
        return (f"¡Listo, {user.first_name}! Tu WhatsApp quedó vinculado a Osfin.\n\n{HELP_TEXT}")
    return (
        "¡Hola! Soy Osfin, tu asistente de finanzas. Para usarme, crea tu cuenta gratis en "
        f"{web_url('/registro/')} y envíame el código que te aparece (OSF-123456)."
    )


def _limit_reached(user) -> str | None:
    limit = billing.wa_monthly_limit(user)
    if limit is None:
        return None
    if usage.wa_records_this_month(user) >= limit:
        return (f"Llegaste a tus {limit} registros por WhatsApp de este mes del plan Free. "
                f"Puedes seguir registrando gratis en la web ({web_url('/app/')}) o activar Premium.")
    return None


def _after_record(user, ledger, out: pipeline.Outcome) -> str:
    tx = out.transaction
    usage.record(user, UsageEvent.Kind.WA_RECORD, provider="osfin")
    if out.status == "duplicate":
        state = _state(user)
        state.awaiting, state.transaction = ConversationState.Awaiting.CONFIRM, tx
        state.save()
        return (f"Parece que ya tenías este movimiento: {_tx_line(out.duplicate_of)}.\n"
                "¿Lo registro igual? Responde *sí* o *no*.")
    if out.status == "needs_confirmation":
        state = _state(user)
        state.awaiting, state.transaction = ConversationState.Awaiting.CONFIRM, tx
        state.save()
        why = {"compra futura": "Parece una compra que aún no haces. ",
               "varios montos": "Vi varios montos. ",
               "monto alto": "Es un monto alto. "}.get(out.reason, "")
        return f"{why}¿Registro esto?\n{_tx_line(tx)}\nResponde *sí* o *no*."
    lines = [f"✅ {_tx_line(tx)}"]
    alert = _budget_alert_line(ledger, tx)
    if alert:
        lines.append(alert)
    if tx.kind == Transaction.Kind.EXPENSE:
        lines.append(_safe_today_line(ledger))
    return "\n".join(lines)


def _handle_text(user, ledger, msg: IncomingMessage) -> str:
    state = _state(user)
    # Solo la intención: sin categorizar ni IA (el registro hace el análisis completo una vez)
    analysis = parse(msg.text, today=timezone.localdate())

    # Respuesta a una confirmación pendiente
    if state.awaiting == ConversationState.Awaiting.CONFIRM and state.transaction_id:
        tx = state.transaction
        if analysis.intent == Intent.CONFIRM_YES:
            pipeline.confirm(tx)
            _clear(state)
            return f"✅ {_tx_line(tx)}\n{_safe_today_line(ledger)}"
        if analysis.intent == Intent.CONFIRM_NO:
            pipeline.discard(tx)
            _clear(state)
            return "Listo, no lo registré."
        _clear(state)  # el usuario cambió de tema: lo pendiente queda por confirmar en la web

    if analysis.intent == Intent.CONFIRM_YES or analysis.intent == Intent.CONFIRM_NO:
        return "No tengo nada pendiente por confirmar. Escribe *ayuda* para ver qué puedo hacer."
    if analysis.intent in (Intent.HELP, Intent.GREETING):
        greet = f"¡Hola, {user.first_name}! " if analysis.intent == Intent.GREETING else ""
        return greet + HELP_TEXT
    if analysis.intent == Intent.LINK:
        return "Este número ya está vinculado a tu cuenta."
    if analysis.intent == Intent.SAFE_TODAY:
        return _reply_safe_today(ledger)
    if analysis.intent == Intent.SUMMARY:
        return _reply_summary(ledger)
    if analysis.intent == Intent.BUDGET:
        return _reply_budgets(ledger)
    if analysis.intent == Intent.LAST:
        tx = ledger_services.last_transaction(ledger)
        return f"Tu último movimiento: {_tx_line(tx)}" if tx else "Aún no tienes movimientos."
    if analysis.intent == Intent.UNDO:
        return _reply_undo(user, ledger)
    if analysis.intent == Intent.PLAN:
        return _reply_plan(user)
    if analysis.intent == Intent.SUPPORT:
        return f"Escríbenos desde {web_url('/app/soporte/')} y te respondemos por correo en horario hábil."
    if analysis.intent == Intent.WEB_LINK:
        return f"Tu panel: {web_url('/app/')}"

    # Registro de movimiento (con IA de respaldo si el parser no está seguro)
    limit_msg = _limit_reached(user)
    if limit_msg:
        return limit_msg
    out = pipeline.process_text(ledger, user, msg.text, external_id=msg.message_id)
    if out.status in ("recorded", "needs_confirmation", "duplicate"):
        return _after_record(user, ledger, out)
    if out.status == "query":
        return {
            Intent.SAFE_TODAY: lambda: _reply_safe_today(ledger),
            Intent.SUMMARY: lambda: _reply_summary(ledger),
            Intent.BUDGET: lambda: _reply_budgets(ledger),
        }.get(out.intent, lambda: HELP_TEXT)()
    return "No entendí el monto. Prueba así: *12.50 almuerzo* o *cobré 300*. Escribe *ayuda* para más ejemplos."


def _handle_media(user, ledger, msg: IncomingMessage) -> str:
    if not billing.is_premium(user):
        return ("Las notas de voz y fotos de comprobantes son parte de Premium. "
                f"Mientras tanto, escríbeme el gasto (ej. *15 gasolina*). Activa Premium en {web_url('/app/plan/')}")
    if not msg.media_bytes:
        return "No pude descargar el archivo. ¿Me lo envías de nuevo?"
    if msg.kind == "audio":
        out = pipeline.process_audio(ledger, user, msg.media_bytes, msg.media_mime, external_id=msg.message_id)
        if out.status == "failed":
            return "No pude escuchar la nota de voz. ¿Me lo escribes?"
        if out.status in ("not_understood",):
            return f"Escuché: “{out.text[:120]}”, pero no encontré un monto. ¿Me lo escribes?"
        if out.status == "query":
            return _reply_safe_today(ledger) if out.intent == Intent.SAFE_TODAY else _reply_summary(ledger)
        return _after_record(user, ledger, out)
    out = pipeline.process_document(ledger, user, msg.media_bytes, msg.media_mime, external_id=msg.message_id,
                                    caption=msg.text)
    if out.status == "ignored":
        return "Ese comprobante ya lo tenía registrado."
    if out.status in ("failed", "not_understood"):
        return "No pude leer el comprobante. ¿Me escribes el monto y el comercio?"
    return _after_record(user, ledger, out)


# ---------------------------------------------------------------------------
# Consultas (todo calculado en código)
# ---------------------------------------------------------------------------
def _reply_safe_today(ledger) -> str:
    s = ledger_services.cycle_summary(ledger)
    if s.income_total <= 0:
        return f"Aún no sé tu ingreso del mes. Configúralo en {web_url('/app/configuracion/')} y te diré cuánto puedes gastar."
    lines = [f"Hoy puedes gastar *{fmt(s.safe_today)}*.",
             f"Te quedan {fmt(max(s.available, 0))} para {s.days_left} días."]
    if s.pending_fixed > 0:
        lines.append(f"Ya aparté {fmt(s.pending_fixed)} de pagos fijos.")
    return "\n".join(lines)


def _reply_summary(ledger) -> str:
    s = ledger_services.cycle_summary(ledger)
    lines = [
        f"Tu ciclo ({s.start:%d/%m} – {s.end:%d/%m}):",
        f"Ingresos: {fmt(s.income_total)}",
        f"Gastos: {fmt(s.expenses)}",
    ]
    for c in s.by_category[:3]:
        lines.append(f"• {c['name']}: {fmt(c['total'])}")
    if s.income_total > 0:
        lines.append(f"Hoy puedes gastar {fmt(s.safe_today)}.")
    return "\n".join(lines)


def _reply_budgets(ledger) -> str:
    statuses = ledger_services.budget_statuses(ledger)
    if not statuses:
        return f"Aún no tienes presupuestos. Créalos en {web_url('/app/presupuestos/')}"
    icon = {"ok": "🟢", "warn": "🟡", "over": "🔴"}
    return "\n".join(
        f"{icon[st.state]} {st.label}: {fmt(st.spent)} de {fmt(st.budget.amount)} ({st.pct}%)" for st in statuses[:6]
    )


def _reply_undo(user, ledger) -> str:
    tx = ledger_services.last_transaction(ledger, user=user)
    if not tx:
        return "No encontré movimientos para borrar."
    if timezone.now() - tx.created_at > timedelta(hours=24):
        return f"Tu último registro es de hace más de un día. Edítalo en {web_url('/app/movimientos/')}"
    with db_tx.atomic():
        pipeline.discard(tx)
    return f"🗑️ Borré: {_tx_line(tx)}"


def _reply_plan(user) -> str:
    sub = billing.subscription_for(user)
    if sub.status == sub.Status.TRIAL and sub.trial_ends_at:
        return f"Estás en tu prueba Premium hasta el {timezone.localtime(sub.trial_ends_at):%d/%m}."
    if sub.is_premium_now:
        end = sub.current_period_end or sub.provisional_until
        return f"Tienes {sub.plan.name}" + (f" hasta el {timezone.localtime(end):%d/%m/%Y}." if end else ".")
    limit = billing.wa_monthly_limit(user)
    used = usage.wa_records_this_month(user)
    monthly = Plan.objects.filter(code="premium_monthly", is_active=True).first()
    price = f" cuesta {fmt(monthly.price)} al mes" if monthly else ""
    return (f"Estás en el plan Free: llevas {used} de {limit} registros por WhatsApp este mes. "
            f"Premium{price}: {web_url('/app/plan/')}")


def learn_from_correction(tx: Transaction, category) -> None:
    """Cuando el usuario corrige la categoría en la web, el bot lo recuerda."""
    text = tx.merchant.key if tx.merchant else tx.description
    if text:
        learn_rule(tx.ledger, text, category, tx.merchant)
