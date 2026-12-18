from django.db import migrations

from osfin.core import rls


def apply(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for stmt in rls.policy_sql():
        schema_editor.execute(stmt)


def revert(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for stmt in rls.reverse_policy_sql():
        schema_editor.execute(stmt)


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0001_initial"),
        ("ingestion", "0002_initial"),
    ]
    operations = [migrations.RunPython(apply, revert)]
