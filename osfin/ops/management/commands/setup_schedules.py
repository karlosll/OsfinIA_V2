"""Registra (o actualiza) las tareas programadas del worker. Idempotente: se corre en cada despliegue."""
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone
from django_q.models import Schedule

JOBS = [
    # nombre, función, tipo, hora local (HH, MM) o minutos
    ("Cobros y vencimientos", "osfin.ops.jobs.billing_tick", Schedule.DAILY, (6, 5)),
    ("Recordatorios de pagos fijos", "osfin.ops.jobs.recurring_reminders", Schedule.DAILY, (9, 0)),
    ("Recordatorios de deudas", "osfin.ops.jobs.debt_reminders", Schedule.DAILY, (10, 0)),
    ("Resumen diario automático", "osfin.ops.jobs.daily_auto_summary", Schedule.DAILY, (20, 0)),
    ("Alertas de presupuesto", "osfin.ops.jobs.budget_alerts_all", Schedule.HOURLY, None),
    ("Retención de datos", "osfin.ops.jobs.purge_retention", Schedule.DAILY, (3, 30)),
]


def _next_run(hm):
    now = timezone.localtime()
    if hm is None:
        return now + timedelta(minutes=5)
    candidate = timezone.make_aware(datetime.combine(now.date(), time(*hm)))
    return candidate if candidate > now else candidate + timedelta(days=1)


class Command(BaseCommand):
    help = "Crea o actualiza las tareas programadas"

    def handle(self, *args, **opts):
        for name, func, kind, hm in JOBS:
            obj, created = Schedule.objects.update_or_create(
                name=name, defaults={"func": func, "schedule_type": kind, "repeats": -1},
            )
            if created or obj.next_run is None:
                obj.next_run = _next_run(hm)
                obj.save(update_fields=["next_run"])
            self.stdout.write(f"{'+' if created else '='} {name} -> {obj.next_run:%Y-%m-%d %H:%M}")
