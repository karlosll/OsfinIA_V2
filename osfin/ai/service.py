"""Fachada de IA: prueba proveedores en orden, valida la salida y registra el costo."""
from __future__ import annotations

import logging

from django.utils import timezone
from pydantic import ValidationError

from osfin.ops import usage
from osfin.ops.models import UsageEvent

from .providers import AIResult, ProviderError, get_providers, load_prompt
from .schemas import ExtractedMovement, ReceiptReading

log = logging.getLogger(__name__)


class AIUnavailable(Exception):
    pass


def _record(user, kind, res: AIResult):
    usage.record(user, kind, cost=res.cost_usd, provider=res.provider,
                 units=res.audio_seconds or (res.tokens_in + res.tokens_out),
                 model=res.model, tokens_in=res.tokens_in, tokens_out=res.tokens_out)


def _categories_hint(category_names: list[str]) -> str:
    return ", ".join(category_names) if category_names else "(sin categorías)"


def extract_movement(text: str, *, user=None, category_names=None, prompt="extraccion"):
    """Texto -> ExtractedMovement. Devuelve (movimiento, AIResult)."""
    system = load_prompt(prompt, today=timezone.localdate().isoformat(),
                         categories=_categories_hint(category_names or []))
    errors = []
    for provider in get_providers("text"):
        try:
            res = provider.extract(system, text[:4000])
            _record(user, UsageEvent.Kind.AI_TEXT, res)
            return ExtractedMovement.model_validate(res.data), res
        except (ProviderError, ValidationError) as exc:
            log.warning("IA texto %s falló: %s", provider.name, exc)
            errors.append(f"{provider.name}: {exc}")
    raise AIUnavailable("; ".join(errors) or "Sin proveedores de IA configurados")


def transcribe(audio: bytes, mime: str, *, user=None) -> tuple[str, AIResult]:
    errors = []
    for provider in get_providers("audio"):
        try:
            res = provider.transcribe(audio, mime)
            _record(user, UsageEvent.Kind.AI_AUDIO, res)
            return str(res.data), res
        except ProviderError as exc:
            log.warning("IA audio %s falló: %s", provider.name, exc)
            errors.append(f"{provider.name}: {exc}")
    raise AIUnavailable("; ".join(errors) or "Sin proveedores de audio configurados")


def read_receipt(content: bytes, mime: str, *, user=None, category_names=None) -> tuple[ReceiptReading, AIResult]:
    system = load_prompt("comprobante", today=timezone.localdate().isoformat(),
                         categories=_categories_hint(category_names or []))
    errors = []
    for provider in get_providers("vision"):
        try:
            res = provider.read_document(system, content, mime)
            _record(user, UsageEvent.Kind.AI_VISION, res)
            return ReceiptReading.model_validate(res.data), res
        except (ProviderError, ValidationError) as exc:
            log.warning("IA visión %s falló: %s", provider.name, exc)
            errors.append(f"{provider.name}: {exc}")
    raise AIUnavailable("; ".join(errors) or "Sin proveedores de visión configurados")
