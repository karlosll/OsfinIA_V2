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


# ---------------------------------------------------------------------------
# IVA incluido en el precio
# ---------------------------------------------------------------------------
# Con IVA incluido, no todo precio tiene una base exacta: base + redondeo(base × 15 %) salta algunos
# centavos (con 15 % no existe base para $0.04, $0.11, $4.02…). Para esos precios la factura no
# cuadraría, así que se rechazan en vez de ajustarlos en silencio. Todo se calcula en centavos enteros.
class InexactVATPrice(ValueError):
    """El precio con IVA incluido no se puede separar en base + IVA exactos."""


def _rate() -> Decimal:
    from django.conf import settings

    return Decimal(str(settings.VAT_RATE))


def vat_of(base_cents: int, rate: Decimal | None = None) -> int:
    """IVA de una base en centavos, redondeado como en la factura (0.5 sube)."""
    rate = _rate() if rate is None else rate
    return int((Decimal(base_cents) * rate).to_integral_value(rounding=ROUND_HALF_UP))


def split_vat_included(total, rate: Decimal | None = None) -> tuple[int, int]:
    """Separa un precio con IVA incluido en (base, iva) en centavos, con base + iva == total exacto
    e iva == redondeo(base × tasa). Lanza InexactVATPrice si ese precio no existe."""
    rate = _rate() if rate is None else rate
    total_cents = to_cents(total)
    guess = int((Decimal(total_cents) / (1 + rate)).to_integral_value(rounding=ROUND_HALF_UP))
    for base in (guess, guess - 1, guess + 1, guess - 2, guess + 2):
        if base >= 0 and base + vat_of(base, rate) == total_cents:
            return base, total_cents - base
    raise InexactVATPrice(f"{fmt(total)} no se puede separar en base + IVA exactos")


def nearest_vat_prices(total, rate: Decimal | None = None, count: int = 2) -> list[Decimal]:
    """Precios válidos más cercanos (por debajo y por encima) para sugerir en el panel."""
    rate = _rate() if rate is None else rate
    total_cents = to_cents(total)
    below, above = [], []
    for step in range(1, 50):
        for cents, bucket in ((total_cents - step, below), (total_cents + step, above)):
            if cents > 0 and len(bucket) < count:
                try:
                    split_vat_included(Decimal(cents) / 100, rate)
                    bucket.append(Decimal(cents) / 100)
                except InexactVATPrice:
                    pass
    return sorted(below + above)
