"""Utilidades de dinero. Siempre Decimal, nunca float."""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")


def to_money(value) -> Decimal:
    if value is None or value == "":
        return Decimal("0.00")
    try:
        return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Monto inválido: {value!r}") from exc


def fmt(value) -> str:
    """Formato para mensajes: $1,234.50"""
    v = to_money(value)
    sign = "-" if v < 0 else ""
    return f"{sign}${abs(v):,.2f}"


def to_cents(value) -> int:
    return int((to_money(value) * 100).to_integral_value(rounding=ROUND_HALF_UP))
