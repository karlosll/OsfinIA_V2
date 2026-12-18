"""Guardado de archivos cifrados en disco (o en Spaces en el futuro).

Los archivos se guardan cifrados con FILE_ENCRYPTION_KEY y solo se entregan
descifrados a través de vistas con control de permisos.
"""
import uuid

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from .crypto import decrypt_bytes, encrypt_bytes


def save_encrypted(data: bytes, folder: str, ext: str = "bin") -> str:
    name = f"{folder}/{uuid.uuid4().hex}.{ext}.enc"
    return default_storage.save(name, ContentFile(encrypt_bytes(data)))


def read_encrypted(path: str) -> bytes:
    with default_storage.open(path, "rb") as fh:
        return decrypt_bytes(fh.read())


def delete_file(path: str) -> None:
    if path and default_storage.exists(path):
        default_storage.delete(path)
