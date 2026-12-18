"""Pipeline de ingesta: entrada cruda -> extracción (parser, banco o IA) -> antiduplicados -> movimiento.

Todos los medios terminan en el mismo registro: tipo, monto, moneda, fecha y hora,
comercio, categoría, método de pago, cuenta (últimos 4), referencia y confianza.
"""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction as db_tx
from django.utils import timezone

from osfin.ai import service as ai
from osfin.core import storage
from osfin.core.crypto import sha256_hex
from osfin.core.images import to_webp
from osfin.ledger import services as ledger_services
from osfin.ledger.models import Ledger, Transaction

from . import bank_parsers
from .categorize import Categorizer
from .dedupe import find_duplicate
from .models import Attachment, Extraction, RawInput
from .parser import Intent, ParseResult, norm, parse

log = logging.getLogger(__name__)

AUTO_CONFIRM_MIN = 0.70  # por debajo se pide confirmación
AI_FALLBACK_BELOW = 0.65  # por debajo el parser cede a la IA


@dataclass
class Outcome:
    status: str  # recorded | needs_confirmation | duplicate | query | not_understood | ignored | failed
    intent: str = Intent.UNKNOWN
    transaction: Transaction | None = None
    duplicate_of: Transaction | None = None
    parse: ParseResult | None = None
    raw_input: RawInput | None = None
    reason: str = ""
    text: str = ""  # texto analizado (útil para notas de voz)


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def _when(occurred_on, hhmm: str | None = None):
    if not occurred_on:
        return timezone.now()
    if isinstance(occurred_on, datetime):
        dt = occurred_on
    else:
        t = time(12, 0)
        if hhmm:
            try:
                h, m = hhmm.split(":")[:2]
                t = time(int(h), int(m))
            except ValueError:
                pass
        dt = datetime.combine(occurred_on, t)
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    # Nunca en el futuro
    return min(dt, timezone.now())


def _purge_date(media: str):
    days = settings.RETENTION["RAW_EMAIL_DAYS"] if media in (RawInput.Media.EMAIL,) else settings.RETENTION[
        "RAW_TEXT_DAYS"]
    return timezone.now() + timedelta(days=days)


def new_raw_input(ledger: Ledger, user, *, channel, media, text="", external_id="", sender="") -> RawInput:
    return RawInput.objects.create(
        ledger=ledger, user=user, channel=channel, media_type=media, content_text=text[:10000],
        content_hash=sha256_hex(norm(text).encode()) if text else "", external_id=external_id,
        sender=sender[:200], purge_text_after=_purge_date(media),
    )


def _from_ai(mv, categorizer: Categorizer, kind_default="expense") -> ParseResult:
    kind = "income" if mv.intent == "register_income" else "expense"
    category = categorizer.category_by_name(mv.category or "", kind) if mv.category else None
    merchant = categorizer.find_merchant(norm(mv.merchant)) if mv.merchant else None
    if merchant and not category and merchant.default_category and merchant.default_category.kind == kind:
        category = merchant.default_category
    occurred_on = None
    if mv.date:
        try:
            occurred_on = datetime.strptime(mv.date, "%Y-%m-%d").date()
        except ValueError:
            occurred_on = None
    intent = mv.intent if mv.intent != "unknown" else Intent.UNKNOWN
    needs = mv.is_future_purchase or mv.confidence < AUTO_CONFIRM_MIN
    return ParseResult(
        intent=intent, amount=mv.amount, kind=kind, occurred_on=occurred_on,
        description=(mv.description or mv.merchant or "")[:200], merchant=merchant, category=category,
        payment_method=mv.payment_method or "", card_last4=mv.card_last4 or "", confidence=mv.confidence,
        needs_confirmation=needs, reason="compra futura" if mv.is_future_purchase else "",
        extras={"time": mv.time, "reference": getattr(mv, "reference", None), "bank": getattr(mv, "bank", None),
                "merchant_name": mv.merchant},
    )


def _save_extraction(raw: RawInput, provider: str, data: dict, confidence, res=None):
    Extraction.objects.create(
        raw_input=raw, provider=provider, model=getattr(res, "model", ""), data=data,
        confidence=Decimal(str(round(float(confidence or 0), 3))),
        tokens_in=getattr(res, "tokens_in", 0), tokens_out=getattr(res, "tokens_out", 0),
        cost_usd=getattr(res, "cost_usd", 0),
    )


def _category_names(ledger) -> list[str]:
    return list(ledger_services.categories_for(ledger).values_list("name", flat=True))


@db_tx.atomic
def record_from_parse(ledger: Ledger, user, p: ParseResult, *, source, raw: RawInput | None, reference="",
                      occurred_at=None, force_pending=False) -> Outcome:
    occurred_at = occurred_at or _when(p.occurred_on, p.extras.get("time") if p.extras else None)
    kind = Transaction.Kind.INCOME if p.kind == "income" else Transaction.Kind.EXPENSE
    reference = reference or (p.extras.get("reference") if p.extras else "") or ""
    dup = find_duplicate(ledger, kind=kind, amount=p.amount, occurred_at=occurred_at, source=source,
                         reference=reference, last4=p.card_last4)
    status = Transaction.Status.CONFIRMED
    if dup:
        status = Transaction.Status.DUPLICATE
    elif force_pending or p.needs_confirmation or p.confidence < AUTO_CONFIRM_MIN:
        status = Transaction.Status.PENDING
    description = p.description
    if p.merchant and (not description or norm(description) == norm(p.merchant.display_name)):
        description = p.merchant.display_name
    tx = ledger_services.create_transaction(
        ledger, kind=kind, amount=p.amount, occurred_at=occurred_at, category=p.category, merchant=p.merchant,
        description=description, payment_method=p.payment_method, card_last4=p.card_last4,
        bank_reference=reference[:60], source=source, status=status,
        confidence=Decimal(str(round(p.confidence, 3))), raw_input=raw, created_by=user, duplicate_of=dup,
    )
    if raw:
        raw.status = {
            Transaction.Status.CONFIRMED: RawInput.Status.PROCESSED,
            Transaction.Status.DUPLICATE: RawInput.Status.PROCESSED,
            Transaction.Status.PENDING: RawInput.Status.NEEDS_CONFIRMATION,
        }[status]
        raw.save(update_fields=["status", "updated_at"])
    if status == Transaction.Status.CONFIRMED and source in (Transaction.Source.EMAIL,
                                                             Transaction.Source.NOTIFICATION):
        from osfin.ops.jobs import check_budget_alerts

        db_tx.on_commit(lambda: check_budget_alerts(ledger))
    if status == Transaction.Status.DUPLICATE:
        return Outcome("duplicate", p.intent, tx, dup, p, raw)
    if status == Transaction.Status.PENDING:
        return Outcome("needs_confirmation", p.intent, tx, None, p, raw, reason=p.reason)
    return Outcome("recorded", p.intent, tx, None, p, raw)


# ---------------------------------------------------------------------------
# Texto (WhatsApp o web) y notas de voz
# ---------------------------------------------------------------------------
def analyze_text(ledger: Ledger, user, text: str, raw: RawInput | None = None, *, allow_ai=True) -> ParseResult:
    categorizer = Categorizer(ledger)
    p = parse(text, today=timezone.localdate(), categorizer=categorizer)
    if raw:
        _save_extraction(raw, "parser", {"intent": p.intent, "amount": str(p.amount) if p.amount else None,
                                         "category": getattr(p.category, "name", None)}, p.confidence)
    looks_like_record = p.is_record or (p.intent == Intent.UNKNOWN and len(text.split()) >= 2)
    if allow_ai and looks_like_record and (p.intent == Intent.UNKNOWN or p.confidence < AI_FALLBACK_BELOW):
        try:
            mv, res = ai.extract_movement(text, user=user, category_names=_category_names(ledger))
            ai_p = _from_ai(mv, categorizer)
            if raw:
                _save_extraction(raw, res.provider, mv.model_dump(mode="json"), mv.confidence, res)
            if ai_p.intent != Intent.UNKNOWN and (ai_p.confidence >= p.confidence or not p.is_record):
                # La IA no decide la categoría si la memoria del usuario ya la conoce
                if p.category and p.category.kind == ai_p.kind and p.amount == ai_p.amount:
                    ai_p.category = p.category
                # Las alertas del parser (compra futura, varios montos) se conservan
                if p.is_record and p.needs_confirmation:
                    ai_p.needs_confirmation, ai_p.reason = True, ai_p.reason or p.reason
                return ai_p
        except ai.AIUnavailable as exc:
            log.info("IA no disponible: %s", exc)
    return p


def process_text(ledger: Ledger, user, text: str, *, channel=RawInput.Channel.WHATSAPP,
                 source=Transaction.Source.WA_TEXT, external_id="", media=RawInput.Media.TEXT,
                 raw: RawInput | None = None) -> Outcome:
    raw = raw or new_raw_input(ledger, user, channel=channel, media=media, text=text, external_id=external_id)
    raw.status = RawInput.Status.PROCESSING
    raw.save(update_fields=["status"])
    p = analyze_text(ledger, user, text, raw)
    if not p.is_record:
        raw.status = RawInput.Status.IGNORED
        raw.save(update_fields=["status"])
        status = "not_understood" if p.intent == Intent.UNKNOWN else "query"
        return Outcome(status, p.intent, parse=p, raw_input=raw, text=text)
    if not p.amount:
        raw.status = RawInput.Status.IGNORED
        raw.save(update_fields=["status"])
        return Outcome("not_understood", p.intent, parse=p, raw_input=raw, reason="sin monto", text=text)
    out = record_from_parse(ledger, user, p, source=source, raw=raw)
    out.text = text
    return out


def process_audio(ledger: Ledger, user, audio: bytes, mime: str, *, external_id="") -> Outcome:
    """La voz es dato biométrico: el audio se transcribe y se descarta, nunca se guarda."""
    raw = new_raw_input(ledger, user, channel=RawInput.Channel.WHATSAPP, media=RawInput.Media.AUDIO,
                        external_id=external_id)
    try:
        text, res = ai.transcribe(audio, mime, user=user)
    except ai.AIUnavailable as exc:
        raw.status, raw.error = RawInput.Status.FAILED, str(exc)[:500]
        raw.save(update_fields=["status", "error"])
        return Outcome("failed", raw_input=raw, reason="transcripcion")
    finally:
        del audio
    raw.content_text = text[:10000]
    raw.content_hash = sha256_hex(norm(text).encode())
    raw.save(update_fields=["content_text", "content_hash"])
    _save_extraction(raw, res.provider, {"transcription_chars": len(text)}, 1, res)
    return process_text(ledger, user, text, source=Transaction.Source.WA_VOICE, raw=raw)


# ---------------------------------------------------------------------------
# Fotos y PDF de comprobantes
# ---------------------------------------------------------------------------
def _pdf_text(content: bytes) -> str:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content))
        return "\n".join((page.extract_text() or "") for page in reader.pages[:3]).strip()
    except Exception:  # noqa: BLE001 - PDF dañado o escaneado
        return ""


def store_attachment(raw: RawInput, content: bytes, mime: str) -> Attachment:
    if mime.startswith("image/"):
        data, mime_saved, ext = to_webp(content), "image/webp", "webp"
    else:
        data, mime_saved, ext = content, mime, "pdf"
    path = storage.save_encrypted(data, f"comprobantes/{timezone.now():%Y/%m}", ext)
    return Attachment.objects.create(
        raw_input=raw, path=path, mime_type=mime_saved, size=len(data), sha256=sha256_hex(content),
        delete_after=timezone.now() + timedelta(days=settings.RETENTION["IMAGE_DAYS"]),
    )


def process_document(ledger: Ledger, user, content: bytes, mime: str, *, channel=RawInput.Channel.WHATSAPP,
                     external_id="", caption="") -> Outcome:
    is_pdf = mime == "application/pdf"
    media = RawInput.Media.PDF if is_pdf else RawInput.Media.IMAGE
    raw = new_raw_input(ledger, user, channel=channel, media=media, text=caption, external_id=external_id)
    digest = sha256_hex(content)
    if Attachment.objects.filter(sha256=digest, raw_input__ledger=ledger).exists():
        raw.status = RawInput.Status.IGNORED
        raw.save(update_fields=["status"])
        return Outcome("ignored", raw_input=raw, reason="comprobante repetido")
    store_attachment(raw, content, mime)
    source = Transaction.Source.PDF if is_pdf else Transaction.Source.RECEIPT
    categorizer = Categorizer(ledger)

    # PDF con texto: se intenta leer sin IA
    if is_pdf:
        text = _pdf_text(content)
        if text:
            raw.content_text = text[:10000]
            raw.save(update_fields=["content_text"])
            reading = bank_parsers.read("", caption, text)
            if reading.amount and reading.kind and reading.confidence >= 0.8:
                return _record_bank_reading(ledger, user, raw, reading, source, categorizer)

    try:
        mv, res = ai.read_receipt(content, mime, user=user, category_names=_category_names(ledger))
    except ai.AIUnavailable as exc:
        raw.status, raw.error = RawInput.Status.FAILED, str(exc)[:500]
        raw.save(update_fields=["status", "error"])
        return Outcome("failed", raw_input=raw, reason="lectura")
    _save_extraction(raw, res.provider, mv.model_dump(mode="json"), mv.confidence, res)
    p = _from_ai(mv, categorizer)
    if not p.amount or p.intent not in (Intent.EXPENSE, Intent.INCOME):
        raw.status = RawInput.Status.IGNORED
        raw.save(update_fields=["status"])
        return Outcome("not_understood", raw_input=raw, reason="sin monto")
    if caption:
        cap = parse(caption, today=timezone.localdate(), categorizer=categorizer)
        if cap.category and cap.kind == p.kind:
            p.category = cap.category
    return record_from_parse(ledger, user, p, source=source, raw=raw, reference=mv.reference or "")


# ---------------------------------------------------------------------------
# Correos bancarios y notificaciones del celular
# ---------------------------------------------------------------------------
def _record_bank_reading(ledger, user, raw, reading, source, categorizer) -> Outcome:
    kind = reading.kind
    text_for_cat = norm(f"{reading.merchant}")
    merchant, category, score = categorizer(text_for_cat, kind) if reading.merchant else (None, None, 0)
    occurred_at = None
    if reading.occurred_at:
        occurred_at = timezone.make_aware(reading.occurred_at) if timezone.is_naive(reading.occurred_at) else \
            reading.occurred_at
        occurred_at = min(occurred_at, timezone.now())
    p = ParseResult(
        intent=Intent.INCOME if kind == "income" else Intent.EXPENSE, amount=reading.amount, kind=kind,
        description=reading.merchant or (f"Movimiento {reading.bank}" if reading.bank else "Movimiento bancario"),
        merchant=merchant, category=category, card_last4=reading.last4, confidence=reading.confidence,
        payment_method="credit" if reading.last4 and kind == "expense" else "",
    )
    _save_extraction(raw, "bank_parser", {"bank": reading.bank, "kind": kind, "amount": str(reading.amount),
                                          "merchant": reading.merchant, "reference": reading.reference},
                     reading.confidence)
    return record_from_parse(ledger, user, p, source=source, raw=raw, reference=reading.reference,
                             occurred_at=occurred_at or timezone.now())


def process_bank_message(ledger: Ledger, *, sender: str, subject: str, body: str, channel: str,
                         external_id="") -> Outcome:
    user = ledger.owner
    media = RawInput.Media.EMAIL if channel == RawInput.Channel.EMAIL else RawInput.Media.NOTIFICATION
    text = f"{subject}\n{body}".strip()
    if external_id and RawInput.objects.filter(ledger=ledger, external_id=external_id).exists():
        return Outcome("ignored", reason="repetido")
    raw = new_raw_input(ledger, user, channel=channel, media=media, text=text, external_id=external_id,
                        sender=sender)
    source = Transaction.Source.EMAIL if channel == RawInput.Channel.EMAIL else Transaction.Source.NOTIFICATION
    reading = bank_parsers.read(sender, subject, body)
    if reading.ignored:
        raw.status = RawInput.Status.IGNORED
        raw.save(update_fields=["status"])
        return Outcome("ignored", raw_input=raw, reason="no es un movimiento")
    categorizer = Categorizer(ledger)
    if reading.amount and reading.kind and reading.confidence >= 0.8:
        return _record_bank_reading(ledger, user, raw, reading, source, categorizer)
    try:
        mv, res = ai.extract_movement(text[:3000], user=user, category_names=_category_names(ledger),
                                      prompt="correo")
    except ai.AIUnavailable as exc:
        raw.status, raw.error = RawInput.Status.FAILED, str(exc)[:500]
        raw.save(update_fields=["status", "error"])
        return Outcome("failed", raw_input=raw, reason="lectura")
    _save_extraction(raw, res.provider, mv.model_dump(mode="json"), mv.confidence, res)
    p = _from_ai(mv, categorizer)
    if not p.amount or p.intent not in (Intent.EXPENSE, Intent.INCOME):
        raw.status = RawInput.Status.IGNORED
        raw.save(update_fields=["status"])
        return Outcome("ignored", raw_input=raw, reason="no es un movimiento")
    p.needs_confirmation = False  # lo automático se confirma solo; el usuario lo revisa en el resumen diario
    return record_from_parse(ledger, user, p, source=source, raw=raw, reference=mv.reference or "")


# ---------------------------------------------------------------------------
# Confirmaciones y correcciones
# ---------------------------------------------------------------------------
def confirm(tx: Transaction) -> Transaction:
    tx.status = Transaction.Status.CONFIRMED
    tx.save(update_fields=["status", "updated_at"])
    if tx.raw_input_id:
        RawInput.objects.filter(pk=tx.raw_input_id).update(status=RawInput.Status.PROCESSED)
    return tx


def discard(tx: Transaction) -> Transaction:
    tx.status = Transaction.Status.DISCARDED
    tx.save(update_fields=["status", "updated_at"])
    return tx
