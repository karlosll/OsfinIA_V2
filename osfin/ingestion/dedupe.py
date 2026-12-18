"""Motor antiduplicados.

1. Misma referencia bancaria en el mismo libro: es el mismo movimiento.
2. Sin referencia: mismo tipo y monto, tarjeta compatible y hora cercana.
   Entre fuentes automáticas (correo/notificación) la ventana es corta; entre
   un registro manual y uno automático es más amplia, porque el usuario suele
   anotar el gasto un rato después de pagar.
"""
from __future__ import annotations

from datetime import timedelta

from django.db.models import Q

from osfin.ledger.models import Transaction

AUTO_SOURCES = {Transaction.Source.EMAIL, Transaction.Source.NOTIFICATION, Transaction.Source.RECEIPT,
                Transaction.Source.PDF}
AUTO_WINDOW = timedelta(minutes=20)
MIXED_WINDOW = timedelta(hours=6)


def find_duplicate(ledger, *, kind, amount, occurred_at, source, reference="", last4="", exclude_id=None):
    base = Transaction.objects.filter(ledger=ledger).exclude(
        status__in=[Transaction.Status.DISCARDED, Transaction.Status.DUPLICATE]
    )
    if exclude_id:
        base = base.exclude(pk=exclude_id)
    if reference:
        hit = base.filter(bank_reference__iexact=reference).first()
        if hit:
            return hit
    window = AUTO_WINDOW if source in AUTO_SOURCES else MIXED_WINDOW
    candidates = base.filter(
        kind=kind, amount=amount, occurred_at__gte=occurred_at - window, occurred_at__lte=occurred_at + window
    )
    if last4:
        candidates = candidates.filter(Q(card_last4="") | Q(card_last4=last4))
    if source in AUTO_SOURCES:
        # Dos alertas automáticas distintas del mismo monto pueden ser compras reales distintas:
        # solo se marcan si alguna de las dos es manual o si la hora coincide casi exacta.
        manual = candidates.exclude(source__in=AUTO_SOURCES).first()
        if manual:
            return manual
        return candidates.filter(
            occurred_at__gte=occurred_at - timedelta(minutes=3), occurred_at__lte=occurred_at + timedelta(minutes=3)
        ).first()
    return candidates.filter(source__in=AUTO_SOURCES).first()
