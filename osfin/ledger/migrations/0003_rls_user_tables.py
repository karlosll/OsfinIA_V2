from django.db import migrations

from osfin.core import rls


def apply(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for stmt in rls.user_policy_sql():
        schema_editor.execute(stmt)


def revert(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for stmt in rls.reverse_user_policy_sql():
        schema_editor.execute(stmt)


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0002_rls"),
        ("accounts", "0001_initial"),
        ("billing", "0001_initial"),
        ("ops", "0001_initial"),
        ("whatsapp", "0001_initial"),
    ]
    operations = [migrations.RunPython(apply, revert)]
