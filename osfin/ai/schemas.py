"""Salida estructurada que se exige a cualquier proveedor de IA (validada con Pydantic)."""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ExtractedMovement(BaseModel):
    intent: Literal[
        "register_expense", "register_income", "query_safe_today", "query_summary", "query_budget",
        "help", "unknown",
    ] = "unknown"
    amount: Decimal | None = Field(default=None, ge=0)
    currency: str = "USD"
    date: str | None = None  # YYYY-MM-DD
    time: str | None = None  # HH:MM
    merchant: str | None = None
    category: str | None = None
    description: str | None = None
    payment_method: Literal["cash", "debit", "credit", "transfer", "wallet", "other", ""] | None = None
    card_last4: str | None = None
    bank: str | None = None
    reference: str | None = None
    merchant_ruc: str | None = None
    confidence: float = Field(default=0.5, ge=0, le=1)
    is_future_purchase: bool = False

    @field_validator("card_last4")
    @classmethod
    def only_last4(cls, v):
        if not v:
            return None
        digits = "".join(ch for ch in v if ch.isdigit())
        return digits[-4:] if len(digits) >= 4 else None

    @field_validator("amount", mode="before")
    @classmethod
    def clean_amount(cls, v):
        if isinstance(v, str):
            v = v.replace("$", "").replace("USD", "").strip()
            if "," in v and "." in v:
                v = v.replace(",", "") if v.rfind(".") > v.rfind(",") else v.replace(".", "").replace(",", ".")
            else:
                v = v.replace(",", ".")
            return v or None
        return v


class ReceiptReading(ExtractedMovement):
    """Lectura de comprobante: además de un movimiento, datos para validar pagos."""

    payer_name_present: bool = False
    is_transfer_receipt: bool = False
    destination_account_last4: str | None = None
