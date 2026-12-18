"""Cifrado en reposo para archivos y campos sensibles (Fernet / AES-128 + HMAC)."""
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _fernet(key_setting: str) -> Fernet:
    key = getattr(settings, key_setting, "")
    if not key:
        if settings.DEBUG:
            # Clave derivada del SECRET_KEY solo para desarrollo local
            import base64

            key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
        else:
            raise ImproperlyConfigured(f"Falta {key_setting} en el entorno")
    return Fernet(key)


def encrypt_bytes(data: bytes) -> bytes:
    return _fernet("FILE_ENCRYPTION_KEY").encrypt(data)


def decrypt_bytes(data: bytes) -> bytes:
    return _fernet("FILE_ENCRYPTION_KEY").decrypt(data)


def encrypt_text(value: str) -> str:
    if not value:
        return ""
    return _fernet("FIELD_ENCRYPTION_KEY").encrypt(value.encode()).decode()


def decrypt_text(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet("FIELD_ENCRYPTION_KEY").decrypt(value.encode()).decode()
    except InvalidToken:
        return ""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
