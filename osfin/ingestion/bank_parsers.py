"""Lectura sin IA de correos y notificaciones bancarias.

Bancos priorizados: Pichincha y Guayaquil (primero), Produbanco y Pacífico.
Los patrones cubren las frases típicas de las alertas de consumo y transferencia.
IMPORTANTE: antes de producción hay que ajustarlos con correos reales de cada
banco (ver docs/BANCOS.md). Si un correo no encaja, el pipeline usa la IA.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .parser import _parse_number_token, norm


@dataclass
class BankProfile:
    code: str
    name: str
    sender_domains: tuple[str, ...]
    body_markers: tuple[str, ...]
    priority: int


BANKS = [
    BankProfile("pichincha", "Banco Pichincha", ("pichincha.com", "bancopichincha.com"),
                ("banco pichincha", "pichincha"), 1),
    BankProfile("guayaquil", "Banco Guayaquil", ("bancoguayaquil.com",), ("banco guayaquil",), 1),
    BankProfile("produbanco", "Produbanco", ("produbanco.com", "produbanco.com.ec"), ("produbanco",), 2),
    BankProfile("pacifico", "Banco del Pacífico", ("bancodelpacifico.com", "pacifico.fin.ec"),
                ("banco del pacifico", "bancodelpacifico"), 2),
]

IGNORE = re.compile(
    r"(codigo de seguridad|clave temporal|\botp\b|token|codigo de verificacion|promocion|"
    r"te invitamos|actualiza tus datos|inicio de sesion|ingreso a (tu )?banca|cambio de clave)"
)
INCOME = re.compile(
    r"(recibiste|has recibido|te transfirieron|transferencia recibida|acreditacion|acreditado|"
    r"deposito recibido|abono|se acredito|credito a tu cuenta|pago recibido)"
)
EXPENSE = re.compile(
    r"(consumo|compra|pago realizado|realizaste un pago|debito|debitado|retiro|transferencia enviada|"
    r"transferiste|has realizado una transferencia|avance de efectivo|pago de servicio|pagaste)"
)
AMOUNT = re.compile(r"(?:usd|us\$|\$)\s?(\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})|\d+(?:[.,]\d{1,2})?)")
LAST4 = re.compile(r"(?:terminada en|terminacion|finalizada en|x{2,}|\*{2,})\s?(\d{4})\b")
REFERENCE = re.compile(
    r"(?:referencia|comprobante|documento|secuencial|n[ro°.]* de transaccion|transaccion)\s*(?:no\.?|nro\.?|#|:)?\s*"
    r"([a-z0-9-]{5,24})"
)
MERCHANT = re.compile(
    r"(?:en el establecimiento|en el comercio|establecimiento|comercio|en)\s*:?\s+"
    r"([a-z0-9][a-z0-9 &'.-]{2,40}?)(?=\s+(?:por|el|con|fecha|monto|valor|usd|\$)|[.,\n]|$)"
)
DATETIME = re.compile(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})(?:\D{1,5}(\d{1,2}):(\d{2}))?")


@dataclass
class BankReading:
    bank: str
    kind: str | None
    amount: Decimal | None
    merchant: str
    last4: str
    reference: str
    occurred_at: datetime | None
    confidence: float
    ignored: bool = False


def detect_bank(sender: str, text_norm: str) -> BankProfile | None:
    sender = (sender or "").lower()
    for bank in BANKS:
        if any(sender.endswith(d) or f"@{d}" in sender for d in bank.sender_domains):
            return bank
    for bank in BANKS:
        if any(m in text_norm for m in bank.body_markers):
            return bank
    return None


def read(sender: str, subject: str, body: str) -> BankReading:
    text = norm(f"{subject}\n{body}")
    bank = detect_bank(sender, text)
    bank_name = bank.name if bank else ""
    if IGNORE.search(text) and not AMOUNT.search(text):
        return BankReading(bank_name, None, None, "", "", "", None, 0.0, ignored=True)

    kind = None
    if INCOME.search(text):
        kind = "income"
    if EXPENSE.search(text):
        kind = "expense" if kind is None or text.find(EXPENSE.search(text).group(0)) < text.find(
            INCOME.search(text).group(0)) else kind

    amount = None
    m = AMOUNT.search(text)
    if m:
        amount = _parse_number_token(m.group(1))

    last4 = (LAST4.search(text).group(1) if LAST4.search(text) else "")
    ref = (REFERENCE.search(text).group(1).upper() if REFERENCE.search(text) else "")
    merchant = ""
    mm = MERCHANT.search(text)
    if mm and kind == "expense":
        merchant = mm.group(1).strip().title()
        if merchant.lower() in ("tu cuenta", "su cuenta", "la cuenta", "linea", "banca movil"):
            merchant = ""

    occurred = None
    md = DATETIME.search(text)
    if md:
        d, mo, y = int(md.group(1)), int(md.group(2)), int(md.group(3))
        y = y + 2000 if y < 100 else y
        hh, mi = (int(md.group(4)), int(md.group(5))) if md.group(4) else (12, 0)
        try:
            occurred = datetime(y, mo, d, hh, mi)
        except ValueError:
            occurred = None

    confidence = 0.0
    if amount:
        confidence += 0.5
    if kind:
        confidence += 0.3
    if bank:
        confidence += 0.1
    if ref or last4:
        confidence += 0.05
    return BankReading(bank_name, kind, amount, merchant, last4, ref, occurred, round(confidence, 3))
