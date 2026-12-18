"""Row Level Security de PostgreSQL como segunda barrera de aislamiento.

Modelo:
- Toda conexión nueva arranca en "modo sistema" (osfin.rls_bypass = 'on'): el
  worker, los comandos y los webhooks trabajan con la capa de servicios, que
  siempre filtra por libro (ledger).
- En cada petición web de un cliente autenticado, el middleware pasa a "modo
  usuario": bypass = 'off' y osfin.user_id = <id>. Si una vista olvida filtrar
  por libro, PostgreSQL igual oculta las filas de otros usuarios.
- Al terminar la petición se vuelve al modo sistema.

Las políticas se crean en la migración ledger/0002_rls.
"""
from contextlib import contextmanager

from django.db import connection


def _is_postgres(conn) -> bool:
    return conn.vendor == "postgresql"


def on_connection_created(sender, connection, **kwargs):
    if _is_postgres(connection):
        with connection.cursor() as cur:
            cur.execute("SELECT set_config('osfin.rls_bypass', 'on', false), set_config('osfin.user_id', '', false)")


def set_user_mode(user_id: int) -> None:
    if not _is_postgres(connection):
        return
    with connection.cursor() as cur:
        cur.execute(
            "SELECT set_config('osfin.rls_bypass', 'off', false), set_config('osfin.user_id', %s, false)",
            [str(int(user_id))],
        )


def set_system_mode() -> None:
    if not _is_postgres(connection):
        return
    with connection.cursor() as cur:
        cur.execute("SELECT set_config('osfin.rls_bypass', 'on', false), set_config('osfin.user_id', '', false)")


@contextmanager
def as_user(user_id: int):
    """Ejecuta un bloque con las restricciones de RLS de un usuario."""
    set_user_mode(user_id)
    try:
        yield
    finally:
        set_system_mode()


# Tablas cuyo aislamiento depende de ledger_id
LEDGER_TABLES = [
    "ledger_account",
    "ledger_transaction",
    "ledger_budget",
    "ledger_recurringpayment",
    "ledger_debt",
    "ledger_incomesettings",
    "ingestion_merchantrule",
    "ingestion_rawinput",
]
# Tablas con ledger_id opcional (NULL = registro del sistema, visible para todos)
LEDGER_OR_GLOBAL_TABLES = ["ledger_category"]

MEMBER_CHECK = (
    "ledger_id IN (SELECT m.ledger_id FROM ledger_ledgermember m "
    "WHERE m.user_id = NULLIF(current_setting('osfin.user_id', true), '')::bigint)"
)
BYPASS_CHECK = "coalesce(current_setting('osfin.rls_bypass', true), 'on') = 'on'"


def policy_sql() -> list[str]:
    stmts = []
    for table in LEDGER_TABLES:
        stmts += [
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
            f"DROP POLICY IF EXISTS osfin_isolation ON {table}",
            f"CREATE POLICY osfin_isolation ON {table} USING ({BYPASS_CHECK} OR {MEMBER_CHECK}) "
            f"WITH CHECK ({BYPASS_CHECK} OR {MEMBER_CHECK})",
        ]
    for table in LEDGER_OR_GLOBAL_TABLES:
        stmts += [
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
            f"DROP POLICY IF EXISTS osfin_isolation ON {table}",
            f"CREATE POLICY osfin_isolation ON {table} USING ({BYPASS_CHECK} OR ledger_id IS NULL OR {MEMBER_CHECK}) "
            f"WITH CHECK ({BYPASS_CHECK} OR {MEMBER_CHECK})",
        ]
    return stmts


def reverse_policy_sql() -> list[str]:
    stmts = []
    for table in LEDGER_TABLES + LEDGER_OR_GLOBAL_TABLES:
        stmts += [
            f"DROP POLICY IF EXISTS osfin_isolation ON {table}",
            f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY",
            f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
        ]
    return stmts
