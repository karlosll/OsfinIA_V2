"""Proveedores de IA intercambiables: interfaz extract() / transcribe() / read_document().

Se eligen por configuración (AI_TEXT_PROVIDERS, AI_AUDIO_PROVIDERS, AI_VISION_PROVIDERS)
y se prueban en orden: si uno falla, se usa el siguiente. Siempre se usan planes de
pago (el plan gratuito de Gemini usa los datos para mejorar sus productos).
A los proveedores solo se envía el contenido necesario: nunca nombre, teléfono ni cédula.
"""
from __future__ import annotations

import base64
import json
import logging
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import httpx
from django.conf import settings

log = logging.getLogger(__name__)
PROMPTS = Path(__file__).parent / "prompts"


class ProviderError(Exception):
    pass


class ProviderNotConfigured(ProviderError):
    pass


@dataclass
class AIResult:
    data: dict | str
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: Decimal = Decimal("0")
    audio_seconds: float = 0.0


def load_prompt(name: str, **kwargs) -> str:
    text = (PROMPTS / f"{name}.txt").read_text(encoding="utf-8")
    for k, v in kwargs.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def _parse_json(text: str) -> dict:
    text = (text or "").strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ProviderError("La respuesta no trae JSON")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        raise ProviderError(f"JSON inválido: {exc}") from exc


def _price(key: str) -> Decimal:
    return Decimal(str(settings.AI["PRICES"][key]))


class BaseProvider:
    name = "base"

    def extract(self, system_prompt: str, text: str) -> AIResult:
        raise ProviderError("No soportado")

    def transcribe(self, audio: bytes, mime: str) -> AIResult:
        raise ProviderError("No soportado")

    def read_document(self, system_prompt: str, content: bytes, mime: str) -> AIResult:
        raise ProviderError("No soportado")


class GroqProvider(BaseProvider):
    name = "groq"
    BASE = "https://api.groq.com/openai/v1"

    def __init__(self):
        self.key = settings.AI["GROQ_API_KEY"]
        if not self.key:
            raise ProviderNotConfigured("Falta GROQ_API_KEY")
        self.timeout = settings.AI["TIMEOUT"]

    def _headers(self):
        return {"Authorization": f"Bearer {self.key}"}

    def extract(self, system_prompt: str, text: str) -> AIResult:
        model = settings.AI["GROQ_TEXT_MODEL"]
        payload = {
            "model": model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": text}],
        }
        try:
            r = httpx.post(f"{self.BASE}/chat/completions", json=payload, headers=self._headers(),
                           timeout=self.timeout)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Groq: {exc}") from exc
        body = r.json()
        usage = body.get("usage", {})
        tin, tout = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        cost = (_price("groq_text_in") * tin + _price("groq_text_out") * tout) / Decimal(1_000_000)
        content = body["choices"][0]["message"].get("content") or ""
        return AIResult(_parse_json(content), self.name, model, tin, tout, cost)

    def transcribe(self, audio: bytes, mime: str) -> AIResult:
        model = settings.AI["GROQ_AUDIO_MODEL"]
        ext = {"audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/amr": "amr",
               "audio/aac": "aac", "audio/wav": "wav", "audio/webm": "webm"}.get(mime.split(";")[0], "ogg")
        try:
            r = httpx.post(
                f"{self.BASE}/audio/transcriptions",
                headers=self._headers(),
                data={"model": model, "language": "es", "response_format": "verbose_json", "temperature": "0"},
                files={"file": (f"nota.{ext}", audio, mime.split(";")[0])},
                timeout=self.timeout * 2,
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Groq audio: {exc}") from exc
        body = r.json()
        seconds = float(body.get("duration") or 0)
        # Groq factura un mínimo de 10 segundos por petición
        billable = max(seconds, 10.0)
        cost = _price("groq_audio_hour") * Decimal(str(billable)) / Decimal(3600)
        return AIResult((body.get("text") or "").strip(), self.name, model, cost_usd=cost, audio_seconds=seconds)


class GeminiProvider(BaseProvider):
    name = "gemini"
    BASE = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self):
        self.key = settings.AI["GEMINI_API_KEY"]
        if not self.key:
            raise ProviderNotConfigured("Falta GEMINI_API_KEY")
        self.model = settings.AI["GEMINI_MODEL"]
        self.timeout = settings.AI["TIMEOUT"]

    def _call(self, parts: list, system_prompt: str | None, json_mode: bool) -> tuple[str, int, int]:
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0},
        }
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        if system_prompt:
            body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        try:
            r = httpx.post(
                f"{self.BASE}/models/{self.model}:generateContent",
                headers={"x-goog-api-key": self.key},
                json=body,
                timeout=self.timeout * 2,
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Gemini: {exc}") from exc
        data = r.json()
        try:
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError) as exc:
            raise ProviderError("Gemini sin respuesta") from exc
        usage = data.get("usageMetadata", {})
        return text, usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0)

    def _cost(self, tin, tout, audio=False) -> Decimal:
        pin = _price("gemini_audio_in") if audio else _price("gemini_in")
        return (pin * tin + _price("gemini_out") * tout) / Decimal(1_000_000)

    def extract(self, system_prompt: str, text: str) -> AIResult:
        out, tin, tout = self._call([{"text": text}], system_prompt, True)
        return AIResult(_parse_json(out), self.name, self.model, tin, tout, self._cost(tin, tout))

    def transcribe(self, audio: bytes, mime: str) -> AIResult:
        parts = [
            {"text": "Transcribe literalmente esta nota de voz en español. Responde solo con la transcripción."},
            {"inline_data": {"mime_type": mime.split(";")[0], "data": base64.b64encode(audio).decode()}},
        ]
        out, tin, tout = self._call(parts, None, False)
        return AIResult(out.strip(), self.name, self.model, tin, tout, self._cost(tin, tout, audio=True))

    def read_document(self, system_prompt: str, content: bytes, mime: str) -> AIResult:
        parts = [
            {"text": "Lee este comprobante."},
            {"inline_data": {"mime_type": mime, "data": base64.b64encode(content).decode()}},
        ]
        out, tin, tout = self._call(parts, system_prompt, True)
        return AIResult(_parse_json(out), self.name, self.model, tin, tout, self._cost(tin, tout))


class FakeProvider(BaseProvider):
    """Proveedor local para desarrollo y pruebas: no llama a ninguna API."""

    name = "fake"

    def extract(self, system_prompt: str, text: str) -> AIResult:
        from datetime import date

        from osfin.ingestion.parser import parse

        r = parse(text, today=date.today())
        data = {
            "intent": r.intent if r.intent in ("register_expense", "register_income", "query_safe_today",
                                               "query_summary", "query_budget", "help") else "unknown",
            "amount": str(r.amount) if r.amount else None,
            "description": r.description or None,
            "payment_method": r.payment_method or None,
            "confidence": 0.7 if r.amount else 0.2,
            "is_future_purchase": r.reason == "compra futura",
        }
        return AIResult(data, self.name, "fake")

    def transcribe(self, audio: bytes, mime: str) -> AIResult:
        text = audio.decode("utf-8", "ignore") if audio[:5] != b"OggS" else "gasté 10 en almuerzo"
        return AIResult(text, self.name, "fake", audio_seconds=5)

    def read_document(self, system_prompt: str, content: bytes, mime: str) -> AIResult:
        return AIResult({"intent": "register_expense", "amount": "12.50", "merchant": "Comercio de prueba",
                         "confidence": 0.6, "reference": "FAKE-001"}, self.name, "fake")


REGISTRY = {"groq": GroqProvider, "gemini": GeminiProvider, "fake": FakeProvider}


def get_providers(kind: str) -> list[BaseProvider]:
    key = {"text": "TEXT_PROVIDERS", "audio": "AUDIO_PROVIDERS", "vision": "VISION_PROVIDERS"}[kind]
    providers = []
    for name in settings.AI[key]:
        cls = REGISTRY.get(name.strip())
        if not cls:
            continue
        try:
            providers.append(cls())
        except ProviderNotConfigured as exc:
            log.debug("Proveedor %s omitido: %s", name, exc)
    return providers
