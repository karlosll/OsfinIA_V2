import pytest
from django.utils import timezone


@pytest.fixture(autouse=True)
def _test_settings(settings, tmp_path):
    settings.AI = {**settings.AI, "TEXT_PROVIDERS": ["fake"], "AUDIO_PROVIDERS": ["fake"],
                   "VISION_PROVIDERS": ["fake"]}
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.DEBUG = True
    settings.Q_CLUSTER = {**settings.Q_CLUSTER, "sync": True}
    settings.WHATSAPP = {**settings.WHATSAPP, "ENABLED": True, "APP_SECRET": "secreto", "VERIFY_TOKEN": "verifica",
                         "ACCESS_TOKEN": "token", "PHONE_NUMBER_ID": "123", "BOT_NUMBER": "593990000000"}
    settings.STORAGES = {**settings.STORAGES,
                         "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}


@pytest.fixture
def user(db):
    from osfin.accounts.services import register_customer

    return register_customer(email="ana@example.com", password="Clave-segura-123", full_name="Ana Pérez")


@pytest.fixture
def other_user(db):
    from osfin.accounts.services import register_customer

    return register_customer(email="beto@example.com", password="Clave-segura-123", full_name="Beto Ruiz")


@pytest.fixture
def ledger(user):
    from osfin.ledger.services import ledger_for

    return ledger_for(user)


@pytest.fixture
def staff(db):
    from osfin.accounts.models import StaffMember, StaffRole, User

    u = User.objects.create_user(email="ops@example.com", password="Clave-segura-123", kind=User.Kind.STAFF)
    StaffMember.objects.create(user=u, role=StaffRole.objects.get(slug="pagos"))
    return u


@pytest.fixture
def now():
    return timezone.now()


@pytest.fixture
def verified_staff(client, staff):
    from django_otp import login as otp_login
    from django_otp.plugins.otp_totp.models import TOTPDevice

    from osfin.accounts.models import StaffMember

    StaffMember.objects.filter(user=staff).update(is_superadmin=True)
    device = TOTPDevice.objects.create(user=staff, name="t", confirmed=True)
    client.force_login(staff)
    request = type("R", (), {"session": client.session, "user": staff})()
    otp_login(request, device)
    request.session.save()
    return staff
