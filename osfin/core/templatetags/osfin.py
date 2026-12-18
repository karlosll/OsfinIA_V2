from decimal import Decimal

from django import template

from osfin.core.money import fmt

register = template.Library()


@register.filter
def money(value):
    if value in (None, ""):
        return "$0.00"
    return fmt(value)


@register.filter
def abs_money(value):
    try:
        return fmt(abs(Decimal(str(value))))
    except (ArithmeticError, ValueError, TypeError):
        return "$0.00"


@register.filter
def pct_of(value, total):
    try:
        total = Decimal(str(total))
        if total <= 0:
            return 0
        return min(int(Decimal(str(value)) / total * 100), 100)
    except (ArithmeticError, ValueError, TypeError):
        return 0


@register.filter
def meter_color(state):
    return {"ok": "bg-positive", "warn": "bg-amber", "over": "bg-coral"}.get(state, "bg-brand")


@register.filter
def status_badge(status):
    return {
        "confirmed": "badge-positive", "pending": "badge-amber", "duplicate": "badge-coral",
        "discarded": "badge-muted", "approved": "badge-positive", "in_review": "badge-amber",
        "rejected": "badge-coral", "failed": "badge-coral", "canceled": "badge-muted",
        "active": "badge-positive", "trial": "badge-brand", "past_due": "badge-amber", "expired": "badge-coral",
        "free": "badge-muted", "open": "badge-amber", "answered": "badge-positive", "closed": "badge-muted",
    }.get(status, "badge-muted")


@register.simple_tag(takes_context=True)
def active(context, *names):
    request = context.get("request")
    match = getattr(request, "resolver_match", None)
    if match and match.view_name in names:
        return "is-active"
    return ""
