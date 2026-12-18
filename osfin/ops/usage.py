from decimal import Decimal

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from .models import UsageEvent


def record(user, kind, cost=0, provider="", units=1, **metadata):
    return UsageEvent.objects.create(
        user=user, kind=kind, provider=provider, units=Decimal(str(units)),
        cost_usd=Decimal(str(cost)).quantize(Decimal("0.000001")), metadata=metadata,
    )


def month_start():
    now = timezone.localtime()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def wa_records_this_month(user) -> int:
    return UsageEvent.objects.filter(user=user, kind=UsageEvent.Kind.WA_RECORD, created_at__gte=month_start()).count()


def cost_this_month(user=None) -> Decimal:
    qs = UsageEvent.objects.filter(created_at__gte=month_start())
    if user is not None:
        qs = qs.filter(user=user)
    return qs.aggregate(t=Sum("cost_usd"))["t"] or Decimal("0")


def wa_message_cost() -> Decimal:
    return Decimal(settings.WHATSAPP["COST_PER_MESSAGE"])
