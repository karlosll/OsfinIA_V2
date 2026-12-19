"""IDs opacos para las URLs.

En la base de datos las filas siguen con su id numérico, pero en la barra del
navegador nunca se ve: /app/movimientos/9828/ pasa a ser /app/movimientos/4kQ9xZb2LmT/.
Así nadie puede deducir cuántos registros tiene el sistema ni probar ids vecinos.

Es un cifrado reversible de 64 bits (red de Feistel de 4 rondas con HMAC-SHA256)
con una clave derivada de SECRET_KEY. Ver el id en la URL no da acceso a nada:
cada vista sigue comprobando que la fila es del usuario, y PostgreSQL (RLS) también.
"""
import hashlib
import hmac
from functools import lru_cache

from django.conf import settings

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
LENGTH = 11  # 62**11 > 2**64
ROUNDS = 4
MASK32 = 0xFFFFFFFF


@lru_cache(maxsize=4)
def _key(secret: str) -> bytes:
    return hashlib.sha256(b"osfin-public-ids|" + secret.encode()).digest()


def _round(key: bytes, i: int, half: int) -> int:
    digest = hmac.new(key, bytes([i]) + half.to_bytes(4, "big"), hashlib.sha256).digest()
    return int.from_bytes(digest[:4], "big")


def _permute(value: int, *, reverse: bool) -> int:
    key = _key(settings.SECRET_KEY)
    left, right = value >> 32, value & MASK32
    rounds = range(ROUNDS - 1, -1, -1) if reverse else range(ROUNDS)
    for i in rounds:
        if reverse:
            left, right = right ^ _round(key, i, left), left
        else:
            left, right = right, left ^ _round(key, i, right)
    return (left << 32) | right


def encode(pk: int) -> str:
    pk = int(pk)
    if not 0 < pk < 2**63:
        raise ValueError("id fuera de rango")
    n = _permute(pk, reverse=False)
    chars = []
    for _ in range(LENGTH):
        n, r = divmod(n, 62)
        chars.append(ALPHABET[r])
    return "".join(reversed(chars))


def decode(public_id: str) -> int:
    if len(public_id) != LENGTH:
        raise ValueError("id inválido")
    n = 0
    for ch in public_id:
        idx = ALPHABET.find(ch)
        if idx < 0:
            raise ValueError("id inválido")
        n = n * 62 + idx
    if n >= 2**64:
        raise ValueError("id inválido")
    pk = _permute(n, reverse=True)
    if not 0 < pk < 2**63:
        raise ValueError("id inválido")
    return pk


class PublicIdConverter:
    """Conversor de rutas <pid:pk>: la vista recibe el entero, la URL muestra el id opaco."""

    regex = f"[0-9A-Za-z]{{{LENGTH}}}"

    def to_python(self, value: str) -> int:
        return decode(value)  # ValueError -> Django responde 404

    def to_url(self, value) -> str:
        return encode(int(value))
