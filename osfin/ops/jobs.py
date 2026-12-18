"""Tareas programadas (django-q2). Se registran con `manage.py setup_schedules`."""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from osfin.core import storage
from osfin.core.money import fmt

log = logging.getLogger(__name__)


def _notify(user, purpose, text, template=None, params=None):
    from osfin.whatsapp.outbound import notify

    return notify(user, purpose=purpose, text=text, template=template, params=params or [])


# ---------------------------------------------------------------------------
# Alertas de presupuesto (80 % y 100 %), una vez por ciclo
# ---------------------------------------------------------------------------
def check_budget_alerts(ledger, *, notify=True) -> int:
    from osfin.ledger import services
    from osfin.ledger.models import BudgetAlert

    start, _ = services.current_cycle(ledger)
    sent = 0
    for st in services.budget_statuses(ledger):
        for threshold in (100, st.budget.alert_threshold):
            if st.pct < threshold:
                continue
            try:
                with transaction.atomic():
                    BudgetAlert.objects.create(budget=st.budget, cycle_start=start, threshold=threshold)
            except IntegrityError:
                break  # ya avisado en este ciclo
            if notify:
                text = (f"⚠️ Pasaste tu presupuesto de {st.label}: {fmt(st.spent)} de {fmt(st.budget.amount)}."
                        if threshold >= 100 else
                        f"⚠️ Llevas {st.pct}% de tu presupuesto de {st.label}: {fmt(st.spent)} de "
                        f"{fmt(st.budget.amount)}.")
                _notify(ledger.owner, "budget_alert", text, template="alerta_presupuesto",
                        params=[st.label, f"{st.pct}%", fmt(st.spent), fmt(st.budget.amount)])
            sent += 1
            break
    return sent


def budget_alerts_all() -> int:
    from osfin.ledger.models import Budget, Ledger

    total = 0
    for ledger in Ledger.objects.filter(pk__in=Budget.objects.filter(active=True).values("ledger_id")):
        total += check_budget_alerts(ledger)
    return total


# ---------------------------------------------------------------------------
# Recordatorios de pagos fijos y deudas
# ---------------------------------------------------------------------------
def recurring_reminders(today=None) -> int:
    from osfin.billing.services import is_premium
    from osfin.ledger.models import RecurringPayment
    from osfin.ledger.services import _clamp_day

    today = today or timezone.localdate()
    count = 0
    for rp in RecurringPayment.objects.filter(active=True).select_related("ledger__owner"):
        due = _clamp_day(today.year, today.month, rp.day_of_month)
        if due < today:
            continue
        if (due - today).days != rp.remind_days_before or rp.last_reminded_on == today:
            continue
        if not is_premium(rp.ledger.owner):
            continue
        _notify(rp.ledger.owner, "recurring_reminder",
                f"📅 Recordatorio: {rp.name} por {fmt(rp.amount)} vence el {due:%d/%m}.",
                template="recordatorio_pago_fijo", params=[rp.name, fmt(rp.amount), f"{due:%d/%m}"])
        rp.last_reminded_on = today
        rp.save(update_fields=["last_reminded_on"])
        count += 1
    return count


def debt_reminders(today=None) -> int:
    from osfin.billing.services import is_premium
    from osfin.ledger.models import Debt

    today = today or timezone.localdate()
    count = 0
    qs = Debt.objects.filter(settled_at__isnull=True, remind=True, due_date__isnull=False,
                             due_date__lte=today + timedelta(days=1)).select_related("ledger__owner")
    for debt in qs.filter(Q(last_reminded_on__isnull=True) | Q(last_reminded_on__lt=today - timedelta(days=6))):
        if not is_premium(debt.ledger.owner):
            continue
        if debt.direction == Debt.Direction.THEY_OWE_ME:
            text = f"💸 {debt.counterparty} te debe {fmt(debt.amount)} (vence {debt.due_date:%d/%m})."
        else:
            text = f"💸 Le debes {fmt(debt.amount)} a {debt.counterparty} (vence {debt.due_date:%d/%m})."
        _notify(debt.ledger.owner, "debt_reminder", text, template="recordatorio_deuda",
                params=[debt.counterparty, fmt(debt.amount), f"{debt.due_date:%d/%m}"])
        debt.last_reminded_on = today
        debt.save(update_fields=["last_reminded_on"])
        count += 1
    return count


# ---------------------------------------------------------------------------
# Resumen diario de lo capturado automáticamente (un solo mensaje, no uno por movimiento)
# ---------------------------------------------------------------------------
def daily_auto_summary(today=None) -> int:
    from osfin.ledger.models import Ledger, Transaction

    today = today or timezone.localdate()
    start = timezone.make_aware(datetime.combine(today, time.min))
    auto = [Transaction.Source.EMAIL, Transaction.Source.NOTIFICATION]
    count = 0
    ledgers = Ledger.objects.filter(transactions__source__in=auto, transactions__created_at__gte=start).distinct()
    for ledger in ledgers.select_related("owner"):
        txs = list(Transaction.objects.filter(ledger=ledger, source__in=auto, created_at__gte=start)
                   .exclude(status=Transaction.Status.DISCARDED).select_related("category")[:15])
        if not txs:
            continue
        lines = [f"📥 Hoy detecté {len(txs)} movimiento(s):"]
        for tx in txs[:8]:
            sign = "-" if tx.kind == Transaction.Kind.EXPENSE else "+"
            dup = " (posible duplicado)" if tx.status == Transaction.Status.DUPLICATE else ""
            lines.append(f"{sign}{fmt(tx.amount)} {tx.description or (tx.category.name if tx.category else '')}{dup}")
        if len(txs) > 8:
            lines.append(f"…y {len(txs) - 8} más.")
        lines.append(f"Revisa o corrige en {settings.SITE_URL}/app/movimientos/")
        _notify(ledger.owner, "daily_summary", "\n".join(lines), template="resumen_diario",
                params=[str(len(txs)), fmt(sum(t.amount for t in txs if t.kind == Transaction.Kind.EXPENSE))])
        count += 1
    return count


# ---------------------------------------------------------------------------
# Retención de datos
# ---------------------------------------------------------------------------
def purge_retention(now=None) -> dict:
    from osfin.ingestion.models import Attachment, RawInput
    from osfin.ops.models import AuditLog, OutboundMessage

    now = now or timezone.now()
    texts = RawInput.objects.filter(purge_text_after__lte=now).exclude(content_text="").update(
        content_text="", sender="")
    files = 0
    for att in Attachment.objects.filter(delete_after__lte=now):
        storage.delete_file(att.path)
        att.delete()
        files += 1
    msgs = OutboundMessage.objects.filter(created_at__lte=now - timedelta(days=90)).update(body="")
    audits = AuditLog.objects.filter(
        created_at__lte=now - timedelta(days=settings.RETENTION["AUDIT_DAYS"])).delete()[0]
    return {"texts": texts, "files": files, "messages": msgs, "audit": audits}


def billing_tick():
    from osfin.billing.services import daily_billing_tick

    return daily_billing_tick()
