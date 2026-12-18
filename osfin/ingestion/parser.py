"""Parser propio (costo $0): entiende los formatos frecuentes sin IA.

Ejemplos: "15 gasolina", "gasté 20 en KFC", "cobré 1200", "pagué 35,50 de luz
con tarjeta", "ayer 12 almuerzo", "uber 4.75", "me pagaron 300 del proyecto".
Si no entiende con suficiente confianza, el pipeline llama a la IA.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from osfin.core.money import to_money


# ---------------------------------------------------------------------------
# Normalización
# ---------------------------------------------------------------------------
def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def norm(text: str) -> str:
    text = strip_accents((text or "").lower())
    text = re.sub(r"[^\w\s$.,/:%-]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# Montos
# ---------------------------------------------------------------------------
_NUM = r"(?:\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
AMOUNT_RE = re.compile(
    rf"(?<![\w/])(?:\$|usd\s?|us\$\s?)?\s?(?P<num>{_NUM})(?:\s?(?P<k>k|mil))?\s?"
    r"(?P<cur>\$|usd|dolares|dolar|dls|ctvs|centavos)?(?![\w/:])"
)

UNITS = {
    "cero": 0, "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
    "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14,
    "quince": 15, "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20,
    "veintiuno": 21, "veintiun": 21, "veintidos": 22, "veintitres": 23, "veinticuatro": 24, "veinticinco": 25,
    "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29,
}
TENS = {"treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80,
        "noventa": 90}
HUNDREDS = {"cien": 100, "ciento": 100, "doscientos": 200, "trescientos": 300, "cuatrocientos": 400,
            "quinientos": 500, "seiscientos": 600, "setecientos": 700, "ochocientos": 800, "novecientos": 900}
NUMBER_WORDS = set(UNITS) | set(TENS) | set(HUNDREDS) | {"mil", "y"}


def _parse_number_token(raw: str) -> Decimal | None:
    s = raw
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?", s):
        # Miles con separador: 1.200,50 / 1,200.50 / 1.200
        last_sep = max(s.rfind("."), s.rfind(","))
        decimals = s[last_sep + 1:]
        if len(decimals) in (1, 2):
            integer = re.sub(r"[.,]", "", s[:last_sep])
            s = f"{integer}.{decimals}"
        else:
            s = re.sub(r"[.,]", "", s)
    else:
        s = s.replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def words_to_number(tokens: list[str]) -> Decimal | None:
    total, current, seen = 0, 0, False
    for t in tokens:
        if t in UNITS:
            current += UNITS[t]
        elif t in TENS:
            current += TENS[t]
        elif t in HUNDREDS:
            current += HUNDREDS[t]
        elif t == "mil":
            current = (current or 1) * 1000
            total += current
            current = 0
        elif t == "y":
            continue
        else:
            return None
        seen = True
    return Decimal(total + current) if seen else None


@dataclass
class AmountMatch:
    value: Decimal
    start: int
    end: int
    explicit_currency: bool


# ---------------------------------------------------------------------------
# Dólares y centavos dichos como en Ecuador: "2 dolares con 50", "un dolar con cinco centavos",
# "veinte con cincuenta", "dos dolares y cincuenta", "cincuenta centavos".
# Cada número puede ir en cifras o en palabras.
# ---------------------------------------------------------------------------
_WORD = "|".join(sorted((w for w in NUMBER_WORDS if w != "y"), key=len, reverse=True))
_WORDS = rf"(?:(?:{_WORD})(?: (?:y )?(?:{_WORD}))*)"
_NUMTOK = rf"(?:\d+|{_WORDS})"
_CENTS_WORD = r"(?:centavos|centavo|ctvs|ctv)"
_AFTER = r"(?=$|[,.;:!?]| (?:de|del|en|para|por|al|a|hoy|ayer)\b)"

DOLLARS_AND_CENTS_RE = re.compile(
    rf"(?<![\w/.,])(?P<d>{_NUMTOK}) ?(?:dolares|dolar|usd) (?:con|y) (?P<c>{_NUMTOK})(?P<ct> ?{_CENTS_WORD})?(?![\w/])"
)
# Sin la palabra "dólares": "veinte con cincuenta en taxi". Exige que después venga el final o una palabra
# como "en", "de", "para" para no confundir "20 con 2 amigos".
NUM_CON_CENTS_RE = re.compile(
    rf"(?<![\w/.,])(?P<d>{_NUMTOK}) con (?P<c>{_NUMTOK})(?P<ct> ?{_CENTS_WORD})?(?![\w/]){_AFTER}"
)
ONLY_CENTS_RE = re.compile(rf"(?<![\w/.,])(?P<c>{_NUMTOK}) ?{_CENTS_WORD}(?![\w/])")


def _token_value(tok: str) -> Decimal | None:
    tok = tok.strip()
    if tok.isdigit():
        return Decimal(tok)
    return words_to_number(tok.split())


def _cents_value(tok: str, explicit_cents: bool) -> Decimal | None:
    """'50' → 50 ctvs; '5' en cifras sin 'centavos' → 50 ctvs (como 3,5); en palabras o con 'centavos', literal."""
    value = _token_value(tok)
    if value is None or value >= 100:
        return None
    if tok.strip().isdigit() and len(tok.strip()) == 1 and not explicit_cents:
        value *= 10
    return value / 100


def _mask(text: str, start: int, end: int) -> str:
    return text[:start] + " " * (end - start) + text[end:]


def find_amounts(text_norm: str) -> list[AmountMatch]:
    found: list[AmountMatch] = []
    for regex in (DOLLARS_AND_CENTS_RE, NUM_CON_CENTS_RE):
        for m in list(regex.finditer(text_norm)):
            dollars = _token_value(m.group("d"))
            cents = _cents_value(m.group("c"), bool(m.group("ct")))
            if dollars is None or cents is None:
                continue
            found.append(AmountMatch(value=dollars + cents, start=m.start(), end=m.end(), explicit_currency=True))
            text_norm = _mask(text_norm, m.start(), m.end())
    for m in list(ONLY_CENTS_RE.finditer(text_norm)):
        cents = _token_value(m.group("c"))
        if cents is None or cents >= 100 or not cents:
            continue
        found.append(AmountMatch(value=cents / 100, start=m.start(), end=m.end(), explicit_currency=True))
        text_norm = _mask(text_norm, m.start(), m.end())
    for m in AMOUNT_RE.finditer(text_norm):
        value = _parse_number_token(m.group("num"))
        if value is None:
            continue
        # Ignorar años, horas y fechas ("2026", "10:30", "15/12")
        if re.fullmatch(r"(19|20)\d{2}", m.group("num")) and not m.group("cur"):
            continue
        if m.group("k"):
            value *= 1000
        if m.group("cur") in ("ctvs", "centavos"):
            value = value / 100
        explicit = bool(m.group("cur")) or m.group(0).lstrip().startswith(("$", "usd", "us$"))
        found.append(AmountMatch(value=value, start=m.start(), end=m.end(), explicit_currency=explicit))
    if not found:
        # Números escritos en palabras: "gaste veinte dolares en taxi"
        tokens = text_norm.split()
        i = 0
        while i < len(tokens):
            if tokens[i] in NUMBER_WORDS and tokens[i] != "y":
                j = i
                while j < len(tokens) and tokens[j] in NUMBER_WORDS:
                    j += 1
                value = words_to_number(tokens[i:j])
                if value:
                    nxt = tokens[j] if j < len(tokens) else ""
                    if nxt in ("dolares", "dolar", "usd") or value >= 2:
                        start = len(" ".join(tokens[:i])) + (1 if i else 0)
                        end = len(" ".join(tokens[:j]))
                        found.append(AmountMatch(value=value, start=start, end=end,
                                                 explicit_currency=nxt in ("dolares", "dolar", "usd")))
                i = j
            else:
                i += 1
    return [a for a in found if a.value > 0]


# ---------------------------------------------------------------------------
# Fechas relativas
# ---------------------------------------------------------------------------
WEEKDAYS = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6}


def find_date(text_norm: str, today: date) -> tuple[date | None, str]:
    if re.search(r"\bantier\b|\banteayer\b|\bantes de ayer\b", text_norm):
        return today - timedelta(days=2), "anteayer"
    if re.search(r"\bayer\b", text_norm):
        return today - timedelta(days=1), "ayer"
    if re.search(r"\bhoy\b", text_norm):
        return today, "hoy"
    m = re.search(r"\b(?:el\s+)?(lunes|martes|miercoles|jueves|viernes|sabado|domingo)(?:\s+pasado)?\b", text_norm)
    if m:
        delta = (today.weekday() - WEEKDAYS[m.group(1)]) % 7 or 7
        return today - timedelta(days=delta), m.group(0)
    m = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", text_norm)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        y = int(m.group(3)) if m.group(3) else today.year
        if y < 100:
            y += 2000
        try:
            found = date(y, mo, d)
            if found > today and not m.group(3):
                found = date(y - 1, mo, d)
            return found, m.group(0)
        except ValueError:
            pass
    m = re.search(r"\bel\s+(\d{1,2})\s+de\s+este\s+mes\b|\bel\s+dia\s+(\d{1,2})\b", text_norm)
    if m:
        d = int(m.group(1) or m.group(2))
        try:
            found = today.replace(day=d)
            if found > today:
                prev = (today.replace(day=1) - timedelta(days=1))
                found = prev.replace(day=min(d, prev.day))
            return found, m.group(0)
        except ValueError:
            pass
    return None, ""


# ---------------------------------------------------------------------------
# Intenciones
# ---------------------------------------------------------------------------
class Intent:
    EXPENSE = "register_expense"
    INCOME = "register_income"
    SAFE_TODAY = "query_safe_today"
    SUMMARY = "query_summary"
    BUDGET = "query_budget"
    LAST = "query_last"
    UNDO = "undo_last"
    CONFIRM_YES = "confirm_yes"
    CONFIRM_NO = "confirm_no"
    LINK = "link_phone"
    HELP = "help"
    GREETING = "greeting"
    PLAN = "plan"
    SUPPORT = "support"
    WEB_LINK = "web_link"
    UNKNOWN = "unknown"


INCOME_WORDS = re.compile(
    r"\b(cobre|cobro|me pagaron|me pago|me depositaron|me deposito|me transfirieron|me transfirio|recibi|"
    r"ingreso|ingresaron|sueldo|salario|quincena|vendi|gane|me dieron|me devolvieron|bono|decimo|utilidades)\b"
)
EXPENSE_WORDS = re.compile(
    r"\b(gaste|gasto|gastos|pague|pago|compre|compra|consumi|invite|di|preste|transferi|deposite|recargue|"
    r"tanquee|puse)\b"
)
FUTURE_WORDS = re.compile(
    r"\b(voy a|vamos a|quiero|quisiera|pienso|planeo|comprare|pagare|tengo que pagar|debo pagar|necesito)\b"
)
QUERY_SAFE = re.compile(r"(cuanto puedo gastar|puedo gastar|disponible hoy|me queda para hoy|cuanto me queda)")
QUERY_SUMMARY = re.compile(
    r"(resumen|como voy|cuanto (he|llevo) gastado|cuanto gaste|gastos del mes|mi saldo|saldo|balance|reporte)"
)
QUERY_BUDGET = re.compile(r"\bpresupuesto")
QUERY_LAST = re.compile(r"(ultimo (movimiento|registro|gasto)|que registre|que anote)")
UNDO = re.compile(r"^(deshacer|deshaz|deshazlo|me equivoque)$|"
                  r"(borra|borrar|borralo|elimina|eliminar|deshacer|deshaz|anula|anular|quita|quitar).{0,20}(ultimo|eso)")
YES = re.compile(r"^(si|sii+|claro|correcto|ok|okay|dale|confirmo|confirmar|asi es|exacto|listo|va|yes|1)\W*$")
NO = re.compile(r"^(no|nop|cancelar|cancela|incorrecto|esta mal|no es|2)\W*$")
LINK = re.compile(r"\bosf[-\s]?(\d{6})\b")
HELP = re.compile(r"^(ayuda|help|menu|opciones|comandos|que puedes hacer|como funciona|\?)\W*$")
GREETING = re.compile(r"^(hola|buenas|buenos dias|buenas tardes|buenas noches|hey|holi|saludos)\W*\w{0,12}\W*$")
PLAN = re.compile(r"\b(mi plan|premium|suscripcion|cuanto cuesta|precio)\b")
SUPPORT = re.compile(r"\b(soporte|ayuda humana|hablar con alguien|reclamo|problema con)\b")
WEB = re.compile(r"\b(abrir (la )?web|dashboard|panel|ver en la web|link de la web)\b")

METHOD_PATTERNS = [
    ("credit", re.compile(r"\b(tarjeta de credito|con credito|credito|tc|visa|mastercard|diners|amex)\b")),
    ("debit", re.compile(r"\b(tarjeta de debito|con debito|debito|td)\b")),
    ("transfer", re.compile(r"\b(transferencia|transferi|deposito|deposite)\b")),
    ("wallet", re.compile(r"\b(deuna|de una|payphone|peigo|kushki|billetera)\b")),
    ("cash", re.compile(r"\b(efectivo|cash|en billete|sencillo)\b")),
    ("credit", re.compile(r"\b(con tarjeta|tarjeta)\b")),
]

FILLER = re.compile(
    r"\b(gaste|gasto|pague|pago|compre|compra|cobre|cobro|me pagaron|me depositaron|recibi|ingreso|en|de|del|la|"
    r"el|los|las|un|una|por|para|con|y|que|hoy|ayer|anteayer|dolares|dolar|usd|tarjeta|efectivo|debito|credito|"
    r"transferencia|me|mi|mis|al|a|voy|vamos|quiero|comprar|pagar|pienso|planeo|registra|registrar|anota|anotar|"
    r"apunta|apuntar|porfa|por favor|gastado|pagado|comprado)\b"
)


@dataclass
class ParseResult:
    intent: str
    amount: Decimal | None = None
    kind: str | None = None  # expense | income
    occurred_on: date | None = None
    description: str = ""
    merchant: object | None = None
    category: object | None = None
    payment_method: str = ""
    card_last4: str = ""
    confidence: float = 0.0
    needs_confirmation: bool = False
    reason: str = ""
    link_code: str = ""
    extras: dict = field(default_factory=dict)

    @property
    def is_record(self) -> bool:
        return self.intent in (Intent.EXPENSE, Intent.INCOME)


def detect_method(text_norm: str) -> str:
    for method, pattern in METHOD_PATTERNS:
        if pattern.search(text_norm):
            return method
    return ""


def clean_description(original: str, text_norm: str, amount: AmountMatch | None) -> str:
    t = text_norm
    if amount:
        t = t[: amount.start] + " " + t[amount.end:]
    t = re.sub(r"\$|\d+[.,]?\d*", " ", t)
    t = FILLER.sub(" ", t)
    t = re.sub(r"\b(ayer|anteayer|antier|lunes|martes|miercoles|jueves|viernes|sabado|domingo|pasado)\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" .,-")
    return t[:1].upper() + t[1:] if t else ""


def parse(text: str, *, today: date, categorizer=None) -> ParseResult:
    """Analiza un mensaje. `categorizer(text_norm, kind)` devuelve (merchant, category, score)."""
    original = (text or "").strip()
    t = norm(original)
    if not t:
        return ParseResult(intent=Intent.UNKNOWN, reason="vacío")

    m = LINK.search(t)
    if m:
        return ParseResult(intent=Intent.LINK, link_code=m.group(1), confidence=1.0)
    if YES.match(t):
        return ParseResult(intent=Intent.CONFIRM_YES, confidence=1.0)
    if NO.match(t):
        return ParseResult(intent=Intent.CONFIRM_NO, confidence=1.0)
    if HELP.match(t):
        return ParseResult(intent=Intent.HELP, confidence=1.0)
    if GREETING.match(t):
        return ParseResult(intent=Intent.GREETING, confidence=1.0)
    if UNDO.search(t):
        return ParseResult(intent=Intent.UNDO, confidence=0.95)

    last4 = ""
    m4 = re.search(r"(?:terminada en|termina en|xxxx|\*{2,4}|tarjeta)\s*(\d{4})\b", t)
    if m4:
        last4 = m4.group(1)
        t_amounts = t[: m4.start(1)] + " " * 4 + t[m4.end(1):]
    else:
        t_amounts = t
    amounts = find_amounts(t_amounts)
    if not amounts:
        for intent, pattern in ((Intent.SAFE_TODAY, QUERY_SAFE), (Intent.BUDGET, QUERY_BUDGET),
                                (Intent.LAST, QUERY_LAST), (Intent.SUMMARY, QUERY_SUMMARY),
                                (Intent.PLAN, PLAN), (Intent.SUPPORT, SUPPORT), (Intent.WEB_LINK, WEB)):
            if pattern.search(t):
                return ParseResult(intent=intent, confidence=0.9)
        return ParseResult(intent=Intent.UNKNOWN, reason="sin monto")

    if QUERY_SAFE.search(t) and not EXPENSE_WORDS.search(t):
        return ParseResult(intent=Intent.SAFE_TODAY, confidence=0.8)

    # Con varios montos se toma el que tiene moneda explícita; si hay duda se confirma
    explicit = [a for a in amounts if a.explicit_currency]
    chosen = explicit[0] if len(explicit) == 1 else amounts[0]
    ambiguous = len(amounts) > 1 and len(explicit) != 1

    is_income = bool(INCOME_WORDS.search(t))
    is_expense = bool(EXPENSE_WORDS.search(t))
    kind = "income" if is_income and not is_expense else "expense"

    occurred_on, _ = find_date(t, today)
    method = detect_method(t)

    description = clean_description(original, t_amounts, chosen)
    merchant, category, cat_score = (None, None, 0.0)
    if categorizer:
        merchant, category, cat_score = categorizer(t, kind)

    confidence = 0.6
    if is_income or is_expense:
        confidence += 0.15
    if category is not None:
        confidence += 0.2 * cat_score
    if chosen.explicit_currency:
        confidence += 0.05
    if ambiguous:
        confidence -= 0.3
    needs_confirmation = False
    reason = ""
    if FUTURE_WORDS.search(t):
        needs_confirmation, reason = True, "compra futura"
        confidence = min(confidence, 0.5)
    elif ambiguous:
        needs_confirmation, reason = True, "varios montos"
    elif chosen.value >= Decimal("5000"):
        needs_confirmation, reason = True, "monto alto"

    return ParseResult(
        intent=Intent.INCOME if kind == "income" else Intent.EXPENSE,
        amount=to_money(chosen.value), kind=kind, occurred_on=occurred_on, description=description,
        merchant=merchant, category=category, payment_method=method, card_last4=last4,
        confidence=round(max(0.0, min(confidence, 0.99)), 3), needs_confirmation=needs_confirmation, reason=reason,
        extras={"amounts_found": len(amounts)},
    )
