"""Prueba de exactitud del dinero: float vs NUMERIC(12,2) (lo que usa Osfin) vs centavos enteros.

Uso:  python scripts/prueba_dinero.py
Crea una tabla temporal en la base configurada en .env, guarda los mismos montos en las tres
formas y compara los resultados contra la verdad calculada en enteros. No modifica datos reales.
"""
import os
import random
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django  # noqa: E402

django.setup()
from django.db import connection  # noqa: E402

N = 1_000_000
rng = random.Random(2026)
CENTS = [rng.randint(1, 99_999) for _ in range(N)]  # montos de $0.01 a $999.99
CENTS += [10, 20] * 1000  # el clásico 0.10 + 0.20, mil veces
TRUE_TOTAL = sum(CENTS)   # la verdad: suma en enteros

ok = lambda b: "✅ exacto" if b else "❌ ERROR"  # noqa: E731


def money(c):
    return f"${Decimal(c) / 100:,.2f}"


print(f"Montos guardados: {len(CENTS):,} (aleatorios de $0.01 a $999.99 + 1000 veces 0.10 y 0.20)")
print(f"Suma real (en centavos enteros): {money(TRUE_TOTAL)}\n")

with connection.cursor() as cur:
    cur.execute("CREATE TEMP TABLE prueba (como_float float8, como_numeric numeric(12,2), como_centavos bigint)")
    cur.execute(
        "INSERT INTO prueba SELECT c / 100.0::float8, c / 100.0, c FROM unnest(%s::bigint[]) AS c", [CENTS])

    print("1) SUMA DE TODO EN LA BASE DE DATOS")
    cur.execute("SELECT sum(como_float), sum(como_numeric), sum(como_centavos) FROM prueba")
    f, n, c = cur.fetchone()
    print(f"   float     : {f!r:<24} {ok(f == TRUE_TOTAL / 100)}  (diferencia {f - TRUE_TOTAL / 100:+.10f})")
    print(f"   NUMERIC   : {str(n):<24} {ok(n == Decimal(TRUE_TOTAL) / 100)}")
    print(f"   centavos  : {c:<24} {ok(c == TRUE_TOTAL)}")

    print("\n2) SUMA DE 0.10 + 0.20 GUARDADOS EN LA BASE")
    cur.execute("SELECT 0.10::float8 + 0.20::float8, 0.10::numeric(12,2) + 0.20::numeric(12,2), 10 + 20")
    f, n, c = cur.fetchone()
    print(f"   float     : {f!r:<24} {ok(f == 0.3)}")
    print(f"   NUMERIC   : {str(n):<24} {ok(n == Decimal('0.30'))}")
    print(f"   centavos  : {c:<24} {ok(c == 30)}")

    print("\n3) ¿EL VALOR GUARDADO ES EXACTAMENTE EL QUE SE ESCRIBIÓ? (todos los montos, leídos de la base)")
    cur.execute("SELECT como_float, como_numeric, como_centavos FROM prueba")
    f_bad = n_bad = 0
    for f, n, c in cur.fetchall():
        exact = Decimal(c) / 100
        f_bad += Decimal(f) != exact  # Decimal(float) muestra el valor binario real, sin redondear
        n_bad += n != exact
    print(f"   float     : {f_bad:,} de {len(CENTS):,} guardados como aproximación  {ok(f_bad == 0)}")
    print(f"               ej.: 0.10 queda guardado como {Decimal(0.10)}")
    print(f"   NUMERIC   : {n_bad:,} distintos al original                       {ok(n_bad == 0)}")
    print("   centavos  : 0 (un entero siempre es exacto)                      ✅ exacto")

print("\n4) REDONDEOS CLÁSICOS QUE FALLAN (a 2 decimales, 0.5 sube)")
for s in ("2.675", "1.005", "0.285", "1.015"):
    as_float = round(float(s), 2)
    as_decimal = Decimal(s).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    cents = (int(Decimal(s) * 1000) + 5) // 10
    print(f"   {s}:  float → {as_float:<6} {ok(Decimal(str(as_float)) == as_decimal):<10}"
          f" Decimal → {as_decimal:<6} {ok(True):<10} centavos → {money(cents)}")

print("\n5) DIVIDIR $100.00 ENTRE 3 PERSONAS (aquí ningún tipo de dato salva: hace falta una regla)")
print(f"   float     : 100/3 = {100 / 3!r}  → x3 = {100 / 3 * 3!r}")
d = (Decimal("100") / 3).quantize(Decimal("0.01"))
print(f"   NUMERIC   : {d} x3 = {d * 3}  ← falta 1 centavo si no se reparte el sobrante")
print(f"   centavos  : 10000 // 3 = {10000 // 3} x3 = {10000 // 3 * 3}  ← falta 1 centavo igual")
print("   Regla correcta (la que usa Osfin para el IVA): calcular una parte y la otra como total − parte,")
print("   así la suma siempre da el total exacto.")
