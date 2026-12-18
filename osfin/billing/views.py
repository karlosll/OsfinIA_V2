"""Retorno de PayPhone tras el pago."""
import logging

from django.contrib import messages
from django.shortcuts import redirect

from . import services
from .models import Payment
from .payphone import PayPhoneError

log = logging.getLogger(__name__)


def payphone_return(request):
    """PayPhone redirige aquí con ?id=<transacción>&clientTransactionId=<nuestro id>. Se confirma siempre."""
    tx_id = request.GET.get("id", "")
    client_tx = request.GET.get("clientTransactionId", "")
    if not tx_id or not client_tx:
        messages.error(request, "Respuesta de pago incompleta.")
        return redirect("web:plan")
    try:
        payment = services.confirm_payphone_payment(tx_id, client_tx)
    except Payment.DoesNotExist:
        messages.error(request, "No encontramos ese pago.")
        return redirect("web:plan")
    except PayPhoneError as exc:
        log.warning("Confirmación PayPhone falló: %s", exc)
        messages.error(request, "No pudimos confirmar el pago con PayPhone. Si se debitó, escríbenos.")
        return redirect("web:plan")
    if payment.status == Payment.Status.APPROVED:
        messages.success(request, "¡Pago aprobado! Tu plan Premium está activo.")
    else:
        messages.error(request, "El pago no fue aprobado.")
    return redirect("web:plan")


def payphone_cancel(request):
    ref = request.GET.get("ref", "")
    Payment.objects.filter(reference_code=ref, method=Payment.Method.PAYPHONE,
                           status=Payment.Status.PENDING).update(status=Payment.Status.CANCELED)
    messages.info(request, "Cancelaste el pago. Puedes intentarlo de nuevo cuando quieras.")
    return redirect("web:plan")
