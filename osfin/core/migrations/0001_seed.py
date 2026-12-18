from django.db import migrations

from osfin.core import seed


def forwards(apps, schema_editor):
    seed.seed_categories(apps.get_model("ledger", "Category"))
    seed.seed_merchants(apps.get_model("ingestion", "Merchant"), apps.get_model("ledger", "Category"))
    seed.seed_plans(apps.get_model("billing", "Plan"))
    seed.seed_roles(apps.get_model("accounts", "StaffRole"))


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0002_rls"),
        ("ingestion", "0002_initial"),
        ("billing", "0001_initial"),
        ("accounts", "0001_initial"),
    ]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
