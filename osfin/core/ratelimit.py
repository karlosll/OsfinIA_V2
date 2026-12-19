"""Límite de intentos (login, registro, recuperar clave) para frenar ataques de fuerza bruta.

Usa la caché de Django en la base de datos, compartida por todos los procesos de gunicorn.
Ventana fija: `limit` intentos cada `window` segundos por clave (IP, correo...).
"""
import hashlib

from django.core.cache import cache


def _key(scope: str, ident: str) -> str:
    # El correo o la IP no se guardan en claro en la tabla de caché
    return "rl:" + scope + ":" + hashlib.sha256(ident.lower().encode()).hexdigest()[:32]


def blocked(scope: str, ident: str | None, limit: int) -> bool:
    """¿Esta clave ya agotó sus intentos?"""
    if not ident:
        return False
    return (cache.get(_key(scope, ident)) or 0) >= limit


def hit(scope: str, ident: str | None, window: int) -> None:
    """Cuenta un intento (fallido, o cualquiera según el caso)."""
    if not ident:
        return
    key = _key(scope, ident)
    if cache.add(key, 1, timeout=window):
        return
    try:
        cache.incr(key)
    except ValueError:  # expiró justo entre add e incr
        cache.add(key, 1, timeout=window)


def reset(scope: str, ident: str | None) -> None:
    if ident:
        cache.delete(_key(scope, ident))
