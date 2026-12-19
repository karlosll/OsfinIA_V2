"""Capa de servicios financieros: la única puerta a los datos.

Regla de oro: todo cálculo de dinero se hace aquí, en Python/SQL. La IA solo
extrae datos y redacta; nunca calcula saldos ni presupuestos.
"""
from __future__ import annotations

import calendar
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_DOWN, Decimal

from django.db import transaction as db_tx
from django.db.models import Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from osfin.core.money import to_money

from .models import (
    Account,
    Budget,
    Category,
    Debt,
    IncomeSettings,
    Ledger,
    LedgerMember,
    RecurringPayment,
    Transaction,
)

ZERO = Decimal("0.00")
SALARY_SLUG = "sueldo"


# ---------------------------------------------------------------------------
# Libros
# ---------------------------------------------------------------------------
@db_tx.atomic
def create_personal_ledger(user) -> Ledger:
    ledger = Ledger.objects.create(owner=user, name="Mis finanzas", inbound_token=secrets.token_hex(12))
    LedgerMember.objects.create(ledger=ledger, user=user, role=LedgerMember.Role.OWNER)
    IncomeSettings.objects.create(ledger=ledger)
    Account.objects.create(ledger=ledger, name="Efectivo", kind=Account.Kind.CASH, is_default=True)
    return ledger


def ledger_for(user) -> Ledger:
    """Libro principal del usuario (el personal). Lo crea si no existe."""
    membership = (
        LedgerMember.objects.select_related("ledger")
        .filter(user=user, role=LedgerMember.Role.OWNER, ledger__kind=Ledger.Kind.PERSONAL)
        .first()
    )
    if membership:
        return membership.ledger
    return create_personal_ledger(user)


def user_can_access(user, ledger: Ledger) -> bool:
    return LedgerMember.objects.filter(user=user, ledger=ledger).exists()


def categories_for(ledger: Ledger, kind: str | None = None):
    qs = Category.objects.filter(Q(ledger__isnull=True) | Q(ledger=ledger))
    if kind:
        qs = qs.filter(kind=kind)
    return qs.order_by("name")


def default_category(kind: str) -> Category | None:
    slug = "otros-gastos" if kind == Transaction.Kind.EXPENSE else "otros-ingresos"
    return Category.objects.filter(ledger__isnull=True, slug=slug, kind=kind).first()


# ---------------------------------------------------------------------------
# Ciclo de pago
# ---------------------------------------------------------------------------
def _clamp_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def cycle_bounds(pay_day: int, today: date | None = None) -> tuple[date, date]:
    """Ciclo actual [inicio, fin) según el día de cobro. pay_day=1 equivale al mes calendario."""
    today = today or timezone.localdate()
    this_month_pay = _clamp_day(today.year, today.month, pay_day)
    if today >= this_month_pay:
        start = this_month_pay
        ny, nm = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        end = _clamp_day(ny, nm, pay_day)
    else:
        py, pm = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
        start = _clamp_day(py, pm, pay_day)
        end = this_month_pay
    return start, end


def _aware(d: date) -> datetime:
    return timezone.make_aware(datetime.combine(d, time.min))


def current_cycle(ledger: Ledger, today: date | None = None) -> tuple[date, date]:
    settings_obj = IncomeSettings.objects.filter(ledger=ledger).first()
    return cycle_bounds(settings_obj.pay_day if settings_obj else 1, today)


def confirmed(ledger: Ledger):
    return Transaction.objects.filter(ledger=ledger, status=Transaction.Status.CONFIRMED)


def _sum(qs) -> Decimal:
    return to_money(qs.aggregate(t=Sum("amount"))["t"] or 0)


# ---------------------------------------------------------------------------
# Resumen y "¿cuánto puedo gastar hoy?"
# ---------------------------------------------------------------------------
@dataclass
class CycleSummary:
    start: date
    end: date
    income_base: Decimal
    income_registered: Decimal
    income_total: Decimal
    expenses: Decimal
    expenses_today: Decimal
    savings_reserved: Decimal
    pending_fixed: Decimal
    available: Decimal
    days_left: int
    safe_today: Decimal
    by_category: list = field(default_factory=list)

    @property
    def balance(self) -> Decimal:
        return self.income_total - self.expenses


def pending_fixed_payments(ledger: Ledger, start: date, end: date, today: date) -> list[tuple[RecurringPayment, date]]:
    """Pagos fijos activos que vencen entre hoy y el fin del ciclo y aún no se pagan en este ciclo."""
    result = []
    for rp in RecurringPayment.objects.filter(ledger=ledger, active=True):
        due_candidates = []
        d = start
        while d < end:
            due = _clamp_day(d.year, d.month, rp.day_of_month)
            if start <= due < end:
                due_candidates.append(due)
            ny, nm = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
            d = date(ny, nm, 1)
        for due in due_candidates:
            paid = rp.last_paid_on and rp.last_paid_on >= start
            if due >= today and not paid:
                result.append((rp, due))
    return result


def cycle_summary(ledger: Ledger, today: date | None = None) -> CycleSummary:
    today = today or timezone.localdate()
    start, end = current_cycle(ledger, today)
    s_dt, e_dt = _aware(start), _aware(end)
    income_settings = IncomeSettings.objects.filter(ledger=ledger).first()
    base = to_money(income_settings.monthly_income if income_settings else 0)
    savings_pct = income_settings.savings_goal_pct if income_settings else 0

    in_cycle = confirmed(ledger).filter(occurred_at__gte=s_dt, occurred_at__lt=e_dt)
    incomes = in_cycle.filter(kind=Transaction.Kind.INCOME)
    salary_registered = _sum(incomes.filter(category__slug=SALARY_SLUG))
    other_income = _sum(incomes.exclude(category__slug=SALARY_SLUG))
    # Si el sueldo ya se registró como movimiento, no se suma dos veces el sueldo base
    income_total = max(base, salary_registered) + other_income
    expenses_qs = in_cycle.filter(kind=Transaction.Kind.EXPENSE)
    expenses = _sum(expenses_qs)
    expenses_today = _sum(
        expenses_qs.filter(occurred_at__gte=_aware(today), occurred_at__lt=_aware(today + timedelta(days=1)))
    )
    savings = to_money(income_total * Decimal(savings_pct) / Decimal(100))
    pending = to_money(sum((rp.amount for rp, _ in pending_fixed_payments(ledger, start, end, today)), ZERO))
    available = income_total - savings - expenses - pending
    # Lo de hoy ya gastado se suma de vuelta para repartir el disponible desde el inicio del día
    days_left = max((end - today).days, 1)
    daily_base = (available + expenses_today) / Decimal(days_left)
    safe_today = max(daily_base - expenses_today, ZERO).quantize(Decimal("0.01"), rounding=ROUND_DOWN)

    by_cat = (
        expenses_qs.values("category__name", "category__color")
        .annotate(total=Sum("amount"))
        .order_by("-total")
    )
    return CycleSummary(
        start=start, end=end, income_base=base, income_registered=salary_registered + other_income,
        income_total=to_money(income_total), expenses=expenses, expenses_today=expenses_today,
        savings_reserved=savings, pending_fixed=pending, available=to_money(available), days_left=days_left,
        safe_today=safe_today,
        by_category=[
            {"name": r["category__name"] or "Sin categoría", "color": r["category__color"] or "#62667A",
             "total": to_money(r["total"])}
            for r in by_cat
        ],
    )


def daily_cumulative_expenses(ledger: Ledger, start: date, end: date) -> list[tuple[date, Decimal]]:
    rows = (
        confirmed(ledger)
        .filter(kind=Transaction.Kind.EXPENSE, occurred_at__gte=_aware(start), occurred_at__lt=_aware(end))
        .annotate(d=TruncDate("occurred_at"))
        .values("d")
        .annotate(t=Sum("amount"))
        .order_by("d")
    )
    per_day = {r["d"]: to_money(r["t"]) for r in rows}
    out, acc, d = [], ZERO, start
    last = min(end - timedelta(days=1), timezone.localdate())
    while d <= last:
        acc += per_day.get(d, ZERO)
        out.append((d, acc))
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------------------
# Presupuestos
# ---------------------------------------------------------------------------
@dataclass
class BudgetStatus:
    budget: Budget
    spent: Decimal
    pct: int

    @property
    def remaining(self) -> Decimal:
        return self.budget.amount - self.spent

    @property
    def state(self) -> str:
        if self.pct >= 100:
            return "over"
        if self.pct >= self.budget.alert_threshold:
            return "warn"
        return "ok"

    @property
    def label(self) -> str:
        return self.budget.category.name if self.budget.category else "Presupuesto total"


def budget_statuses(ledger: Ledger, today: date | None = None) -> list[BudgetStatus]:
    start, end = current_cycle(ledger, today)
    expenses = confirmed(ledger).filter(
        kind=Transaction.Kind.EXPENSE, occurred_at__gte=_aware(start), occurred_at__lt=_aware(end)
    )
    # Una sola consulta agrupada por categoría (evita una suma por presupuesto: N+1)
    by_category = {row["category_id"]: row["total"] or ZERO
                   for row in expenses.values("category_id").annotate(total=Sum("amount")).order_by()}
    total_spent = to_money(sum(by_category.values(), ZERO))
    out = []
    for b in Budget.objects.filter(ledger=ledger, active=True).select_related("category"):
        spent = to_money(by_category.get(b.category_id, ZERO)) if b.category_id else total_spent
        pct = int((spent / b.amount * 100).to_integral_value(rounding=ROUND_DOWN)) if b.amount else 0
        out.append(BudgetStatus(budget=b, spent=spent, pct=pct))
    return sorted(out, key=lambda s: (s.budget.category is not None, -s.pct))


# ---------------------------------------------------------------------------
# Movimientos
# ---------------------------------------------------------------------------
def create_transaction(ledger: Ledger, *, kind, amount, occurred_at=None, category=None, account=None,
                       merchant=None, description="", payment_method="", card_last4="", bank_reference="",
                       source=Transaction.Source.WEB, status=Transaction.Status.CONFIRMED, confidence=None,
                       raw_input=None, created_by=None, duplicate_of=None) -> Transaction:
    if account is None and not card_last4:
        account = Account.objects.filter(ledger=ledger, is_default=True).first()
    elif account is None and card_last4:
        account = Account.objects.filter(ledger=ledger, last4=card_last4, archived=False).first()
    if category is None:
        category = default_category(kind)
    return Transaction.objects.create(
        ledger=ledger, kind=kind, amount=to_money(amount), occurred_at=occurred_at or timezone.now(),
        category=category, account=account, merchant=merchant, description=(description or "")[:200],
        payment_method=payment_method or "", card_last4=card_last4 or "", bank_reference=bank_reference or "",
        source=source, status=status, confidence=confidence, raw_input=raw_input, created_by=created_by,
        duplicate_of=duplicate_of, currency=ledger.currency,
    )


def last_transaction(ledger: Ledger, user=None):
    qs = Transaction.objects.filter(ledger=ledger).exclude(status=Transaction.Status.DISCARDED)
    if user is not None:
        qs = qs.filter(created_by=user)
    return qs.order_by("-created_at").first()


def open_debts(ledger: Ledger):
    return Debt.objects.filter(ledger=ledger, settled_at__isnull=True)


def debt_totals(ledger: Ledger) -> dict:
    qs = open_debts(ledger)
    return {
        "owed_to_me": _sum(qs.filter(direction=Debt.Direction.THEY_OWE_ME)),
        "i_owe": _sum(qs.filter(direction=Debt.Direction.I_OWE)),
    }


def month_report(ledger: Ledger, year: int, month: int) -> dict:
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    qs = confirmed(ledger).filter(occurred_at__gte=_aware(start), occurred_at__lt=_aware(end))
    income = _sum(qs.filter(kind=Transaction.Kind.INCOME))
    expense = _sum(qs.filter(kind=Transaction.Kind.EXPENSE))
    cats = (
        qs.filter(kind=Transaction.Kind.EXPENSE)
        .values("category__name", "category__color")
        .annotate(total=Sum("amount"))
        .order_by("-total")
    )
    return {
        "start": start, "end": end, "income": income, "expense": expense, "net": income - expense,
        "count": qs.count(),
        "categories": [
            {"name": c["category__name"] or "Sin categoría", "color": c["category__color"] or "#62667A",
             "total": to_money(c["total"]),
             "pct": int(to_money(c["total"]) / expense * 100) if expense else 0}
            for c in cats
        ],
    }
