"""Cliente de WhatsApp Cloud API (Graph API de Meta)."""
from __future__ import annotations

import hashlib
import hmac
import logging
import os

import httpx
from django.conf import settings

log = logging.getLogger(__name__)
GRAPH = os.environ.get("WHATSAPP_GRAPH_BASE", "https://graph.facebook.com").rstrip("/")  # configurable para pruebas


class WhatsAppError(Exception):
    pass


def verify_signature(body: bytes, header: str) -> bool:
    """Valida X-Hub-Signature-256 con el App Secret de Meta."""
    secret = settings.WHATSAPP["APP_SECRET"]
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


class WhatsAppClient:
    def __init__(self):
        cfg = settings.WHATSAPP
        if not (cfg["ENABLED"] and cfg["ACCESS_TOKEN"] and cfg["PHONE_NUMBER_ID"]):
            raise WhatsAppError("WhatsApp no está configurado")
        self.version = cfg["GRAPH_VERSION"]
        self.phone_id = cfg["PHONE_NUMBER_ID"]
        self.headers = {"Authorization": f"Bearer {cfg['ACCESS_TOKEN']}"}

    def _post(self, payload: dict) -> dict:
        try:
            r = httpx.post(f"{GRAPH}/{self.version}/{self.phone_id}/messages", json=payload,
                           headers=self.headers, timeout=15)
        except httpx.HTTPError as exc:
            raise WhatsAppError(str(exc)) from exc
        if r.status_code >= 400:
            raise WhatsAppError(f"{r.status_code}: {r.text[:300]}")
        return r.json()

    def send_text(self, to: str, body: str) -> str:
        data = self._post({
            "messaging_product": "whatsapp", "recipient_type": "individual", "to": to,
            "type": "text", "text": {"preview_url": False, "body": body[:4096]},
        })
        return data.get("messages", [{}])[0].get("id", "")

    def send_template(self, to: str, name: str, params: list[str], lang: str = "es") -> str:
        components = []
        if params:
            components.append({"type": "body", "parameters": [{"type": "text", "text": str(p)[:1024]} for p in params]})
        data = self._post({
            "messaging_product": "whatsapp", "to": to, "type": "template",
            "template": {"name": name, "language": {"code": lang}, "components": components},
        })
        return data.get("messages", [{}])[0].get("id", "")

    def mark_read(self, message_id: str) -> None:
        try:
            self._post({"messaging_product": "whatsapp", "status": "read", "message_id": message_id})
        except WhatsAppError:
            pass

    def download_media(self, media_id: str, max_bytes: int) -> tuple[bytes, str]:
        try:
            meta = httpx.get(f"{GRAPH}/{self.version}/{media_id}", headers=self.headers, timeout=15)
            meta.raise_for_status()
            info = meta.json()
            if int(info.get("file_size") or 0) > max_bytes:
                raise WhatsAppError("Archivo demasiado grande")
            r = httpx.get(info["url"], headers=self.headers, timeout=30)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise WhatsAppError(str(exc)) from exc
        if len(r.content) > max_bytes:
            raise WhatsAppError("Archivo demasiado grande")
        return r.content, info.get("mime_type", "application/octet-stream")
