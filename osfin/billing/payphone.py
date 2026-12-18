"""Cliente de PayPhone (Ecuador): botón de pago por redirección.

Flujo:
1. prepare(): POST /api/button/Prepare con los montos en centavos. Devuelve
   paymentId y las URLs payWithCard / payWithPayPhone a donde se redirige al usuario.
2. PayPhone redirige al responseUrl con ?id=<transactionId>&clientTransactionId=<nuestro id>.
3. confirm(): POST /api/button/V2/Confirm con {id, clientTxId}. statusCode 3 = aprobado,
   2 = cancelado. Sin confirmación PayPhone reversa el cobro, por eso se confirma siempre.

Regla de montos (documentación oficial de Prepare):
    amount = amountWithoutTax + amountWithTax + tax + service + tip   (todo en centavos)

Verificar contra https://docs.payphone.app al activar la cuenta:
- nombres exactos de la respuesta de Confirm (statusCode, transactionStatus, cardBrand, lastDigits)
- API de tokenización (cobro recurrente): requiere aprobación de PayPhone; aquí queda una
  interfaz lista (charge_token) que se completa con su documentación privada.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

import httpx
from django.conf import settings

from osfin.core.money import split_vat_included

log = logging.getLogger(__name__)

STATUS_APPROVED = 3
STATUS_CANCELED = 2


class PayPhoneError(Exception):
    pass


class PayPhoneDisabled(PayPhoneError):
    pass


@dataclass
class PreparedPayment:
    payment_id: str
    pay_with_card_url: str
    pay_with_payphone_url: str
    raw: dict


@dataclass
class ConfirmResult:
    approved: bool
    status_code: int | None
    transaction_id: str
    client_transaction_id: str
    amount_cents: int | None
    authorization_code: str
    card_brand: str
    last_digits: str
    card_token: str
    raw: dict


def split_amount(total: Decimal) -> dict:
    """Divide un precio con IVA incluido en base gravada + IVA, en centavos enteros.

    Siempre cumple amount == amountWithTax + tax y tax == redondeo(base × IVA). Si el precio no
    admite esa separación exacta lanza InexactVATPrice: no se cobra un monto que no cuadre.
    """
    base_cents, tax_cents = split_vat_included(total)
    return {
        "amount": base_cents + tax_cents,
        "amountWithoutTax": 0,
        "amountWithTax": base_cents,
        "tax": tax_cents,
        "service": 0,
        "tip": 0,
    }


class PayPhoneClient:
    def __init__(self):
        cfg = settings.PAYPHONE
        if not cfg["ENABLED"] or not cfg["TOKEN"]:
            raise PayPhoneDisabled("PayPhone no está configurado")
        self.base = cfg["API_BASE"].rstrip("/")
        self.token = cfg["TOKEN"]
        self.store_id = cfg["STORE_ID"]

    def _post(self, path: str, payload: dict) -> dict:
        try:
            r = httpx.post(
                f"{self.base}{path}",
                json=payload,
                headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
                timeout=20,
            )
        except httpx.HTTPError as exc:
            raise PayPhoneError(f"Error de red con PayPhone: {exc}") from exc
        if r.status_code >= 400:
            log.warning("PayPhone %s respondió %s: %s", path, r.status_code, r.text[:500])
            raise PayPhoneError(f"PayPhone respondió {r.status_code}")
        try:
            return r.json()
        except ValueError as exc:
            raise PayPhoneError("Respuesta de PayPhone no es JSON") from exc

    def prepare(self, *, total: Decimal, client_transaction_id: str, reference: str, response_url: str,
                cancellation_url: str, email: str = "") -> PreparedPayment:
        payload = {
            **split_amount(total),
            "currency": "USD",
            "clientTransactionId": client_transaction_id[:50],
            "reference": reference[:100],
            "responseUrl": response_url,
            "cancellationUrl": cancellation_url,
        }
        if self.store_id:
            payload["storeId"] = self.store_id
        if email:
            payload["email"] = email
        data = self._post("/api/button/Prepare", payload)
        if not data.get("paymentId"):
            raise PayPhoneError("PayPhone no devolvió paymentId")
        return PreparedPayment(
            payment_id=str(data.get("paymentId")),
            pay_with_card_url=data.get("payWithCard", ""),
            pay_with_payphone_url=data.get("payWithPayPhone", ""),
            raw=data,
        )

    def confirm(self, *, transaction_id: str, client_transaction_id: str) -> ConfirmResult:
        try:
            tx_id = int(transaction_id)
        except (TypeError, ValueError) as exc:
            raise PayPhoneError("id de transacción inválido") from exc
        data = self._post("/api/button/V2/Confirm", {"id": tx_id, "clientTxId": client_transaction_id})
        status_code = data.get("statusCode")
        return ConfirmResult(
            approved=status_code == STATUS_APPROVED or str(data.get("transactionStatus", "")).lower() == "approved",
            status_code=status_code,
            transaction_id=str(data.get("transactionId", transaction_id)),
            client_transaction_id=str(data.get("clientTransactionId", client_transaction_id)),
            amount_cents=data.get("amount"),
            authorization_code=str(data.get("authorizationCode", "") or ""),
            card_brand=str(data.get("cardBrand", "") or ""),
            last_digits=str(data.get("lastDigits", "") or "")[-4:],
            card_token=str(data.get("cardToken", "") or ""),
            raw=data,
        )

    def charge_token(self, *, card_token: str, total: Decimal, client_transaction_id: str, reference: str,
                     email: str = "") -> ConfirmResult:
        """Cobro sin interacción con tarjeta tokenizada.

        PayPhone entrega la especificación de este endpoint al aprobar la tokenización
        (3 a 5 días hábiles). Hasta entonces queda desactivado con
        PAYPHONE_TOKENIZATION_ENABLED=false y los planes se renuevan por enlace o transferencia.
        """
        if not settings.PAYPHONE["TOKENIZATION_ENABLED"]:
            raise PayPhoneDisabled("Tokenización no habilitada")
        raise PayPhoneError(
            "Completar charge_token con la especificación de tokenización entregada por PayPhone "
            "(ver docs/CONECTAR.md, sección PayPhone)."
        )
