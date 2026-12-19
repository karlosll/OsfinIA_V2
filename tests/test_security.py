"""Aislamiento entre usuarios con Row Level Security de PostgreSQL."""
from decimal import Decimal

from osfin.core.rls import as_user
from osfin.ledger.models import Transaction
from osfin.ledger.services import create_transaction, ledger_for


def test_rls_hides_other_users_rows(user, other_user):
    mine = ledger_for(user)
    theirs = ledger_for(other_user)
    create_transaction(mine, kind="expense", amount=Decimal("10"), created_by=user)
    create_transaction(theirs, kind="expense", amount=Decimal("99"), created_by=other_user)
    with as_user(user.pk):
        amounts = list(Transaction.objects.values_list("amount", flat=True))
    assert amounts == [Decimal("10.00")]
    # En modo sistema (workers) se ven todos
    assert Transaction.objects.count() == 2


def test_rls_blocks_writes_into_other_ledger(user, other_user):
    import pytest
    from django.db import DatabaseError, transaction

    theirs = ledger_for(other_user)
    with as_user(user.pk), pytest.raises(DatabaseError), transaction.atomic():
        Transaction.objects.create(ledger=theirs, kind="expense", amount=Decimal("1"))


# ---------------------------------------------------------------------------
# Lo que se ve desde el navegador
# ---------------------------------------------------------------------------
import re  # noqa: E402

import pytest  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from osfin.core import public_ids  # noqa: E402


def test_public_ids_round_trip_and_hide_sequence():
    ids = [public_ids.encode(n) for n in range(1, 2001)]
    assert all(public_ids.decode(p) == n for n, p in enumerate(ids, start=1))
    assert len(set(ids)) == len(ids)
    assert all(re.fullmatch(r"[0-9A-Za-z]{11}", p) for p in ids)
    # Ids vecinos no se parecen: no se puede "contar" ni adivinar el siguiente
    assert sum(a[:4] == b[:4] for a, b in zip(ids, ids[1:], strict=False)) < 5
    assert public_ids.encode(2**62) and public_ids.decode(public_ids.encode(2**62)) == 2**62


@pytest.mark.parametrize("bad", ["00000000000", "zzzzzzzzzzz", "abc", "12345678901!"])
def test_public_ids_reject_garbage(bad):
    with pytest.raises(ValueError):
        public_ids.decode(bad)


def test_urls_never_show_numeric_ids(client, user, ledger):
    tx = create_transaction(ledger, kind="expense", amount=Decimal("3"), description="café", created_by=user)
    url = reverse("web:movement_edit", args=[tx.pk])
    assert f"/{tx.pk}/" not in url
    client.force_login(user)
    html = client.get(reverse("web:movements")).content.decode()
    assert url in html
    assert not re.search(r"/app/[a-z-]+/\d+/", html)
    assert client.get(url).status_code == 200
    assert client.get(f"/app/movimientos/{tx.pk}/").status_code == 404  # el id numérico ya no sirve


def test_other_users_record_is_404_even_with_its_real_url(client, user, other_user):
    theirs = create_transaction(ledger_for(other_user), kind="expense", amount=Decimal("50"), created_by=other_user)
    client.force_login(user)
    assert client.get(reverse("web:movement_edit", args=[theirs.pk])).status_code == 404
    r = client.post(reverse("web:movement_action", args=[theirs.pk, "discard"]))
    assert r.status_code == 404
    theirs.refresh_from_db()
    assert theirs.status != Transaction.Status.DISCARDED


def test_private_pages_are_not_cached_and_no_third_parties(client, user):
    client.force_login(user)
    r = client.get(reverse("web:dashboard"))
    assert r.headers["Cache-Control"] == "no-store, private"
    csp = r.headers["Content-Security-Policy"]
    assert "googleapis" not in csp and "gstatic" not in csp
    assert "fonts.googleapis.com" not in r.content.decode()
    assert "no-store" not in Client().get(reverse("web:landing")).headers.get("Cache-Control", "")


def test_no_secrets_in_rendered_pages(client, user, settings):
    settings.SECRET_KEY = "k" * 50 + "SECRETOUNICO"
    settings.FIELD_ENCRYPTION_KEY = "CLAVECAMPOUNICA"
    client.force_login(user)
    names = ["web:dashboard", "web:movements", "web:settings", "web:integrations", "web:whatsapp", "web:plan",
             "web:privacy", "web:support"]
    for name in names:
        html = client.get(reverse(name)).content.decode()
        for needle in ("SECRETOUNICO", "CLAVECAMPOUNICA", "secreto", "SECRET_KEY", "ACCESS_TOKEN",
                       "APP_SECRET", "ENCRYPTION_KEY", "PAYPHONE_TOKEN", "API_KEY"):
            assert needle not in html, (name, needle)


# ---------------------------------------------------------------------------
# Límite de intentos
# ---------------------------------------------------------------------------
def test_login_locks_after_five_failures_per_email(user):
    c = Client()
    for _ in range(5):
        r = c.post(reverse("web:login"), {"username": user.email, "password": "mala"})
        assert r.status_code == 200
    # Ni siquiera la contraseña correcta entra mientras dura el bloqueo
    r = c.post(reverse("web:login"), {"username": user.email, "password": "Clave-segura-123"})
    assert r.status_code == 429
    assert "Demasiados intentos" in r.content.decode()


def test_successful_login_resets_counter(user):
    c = Client()
    for _ in range(4):
        c.post(reverse("web:login"), {"username": user.email, "password": "mala"})
    r = c.post(reverse("web:login"), {"username": user.email, "password": "Clave-segura-123"})
    assert r.status_code == 302
    c.post(reverse("web:logout"))
    r = c.post(reverse("web:login"), {"username": user.email, "password": "mala"})
    assert r.status_code == 200


def test_staff_login_locks(staff):
    c = Client()
    for _ in range(5):
        c.post(reverse("panel:login"), {"email": staff.email, "password": "mala"})
    r = c.post(reverse("panel:login"), {"email": staff.email, "password": "mala"})
    assert r.status_code == 429


def test_register_limited_per_ip(db):
    c = Client()
    for i in range(5):
        r = c.post(reverse("web:register"), {"full_name": "X", "email": f"n{i}@example.com",
                                             "password": "Clave-segura-123", "accept_legal": "on"})
        assert r.status_code == 302, i
        c.post(reverse("web:logout"))
    r = c.post(reverse("web:register"), {"full_name": "X", "email": "n9@example.com",
                                         "password": "Clave-segura-123", "accept_legal": "on"})
    assert r.status_code == 429


def test_password_reset_does_not_reveal_limit(user, mailoutbox):
    c = Client()
    for _ in range(6):
        r = c.post(reverse("web:password_reset"), {"email": user.email})
        assert r.status_code == 302  # siempre la misma respuesta
    assert len(mailoutbox) == 3  # pero solo salen 3 correos por hora a ese correo


def test_rls_also_hides_personal_tables(user, other_user):
    from osfin.accounts.models import Consent, SupportRequest
    from osfin.ledger.models import Ledger
    from osfin.ops.models import OutboundMessage

    ledger_for(user), ledger_for(other_user)
    OutboundMessage.objects.create(user=user, to="1", body="mío", purpose="t")
    OutboundMessage.objects.create(user=other_user, to="2", body="ajeno", purpose="t")
    SupportRequest.objects.create(user=other_user, subject="ajeno", message="x")
    with as_user(user.pk):
        assert list(OutboundMessage.objects.values_list("body", flat=True)) == ["mío"]
        assert not SupportRequest.objects.exists()
        assert set(Consent.objects.values_list("user_id", flat=True)) == {user.pk}
        assert list(Ledger.objects.values_list("owner_id", flat=True)) == [user.pk]


# ---------------------------------------------------------------------------
# Cierre de sesión por inactividad y por antigüedad
# ---------------------------------------------------------------------------
def _age_session(client, *, idle=None, started=None):
    import time

    from osfin.core.middleware import SessionTimeoutMiddleware as M

    s = client.session
    now = int(time.time())
    if idle is not None:
        s[M.LAST] = now - idle
    if started is not None:
        s[M.STARTED] = now - started
    s.save()


def test_session_closes_after_30_minutes_idle(client, user):
    client.force_login(user)
    assert client.get(reverse("web:dashboard")).status_code == 200
    _age_session(client, idle=29 * 60)
    assert client.get(reverse("web:dashboard")).status_code == 200  # aún activa, y renueva el contador
    _age_session(client, idle=31 * 60)
    r = client.get(reverse("web:dashboard"))
    assert r.status_code == 302 and r.url.startswith(reverse("web:login"))
    assert client.get(reverse("web:dashboard")).status_code == 302  # la sesión ya no existe


def test_session_has_absolute_limit_even_if_active(client, user):
    client.force_login(user)
    client.get(reverse("web:dashboard"))
    _age_session(client, idle=10, started=13 * 3600)
    assert client.get(reverse("web:dashboard")).status_code == 302


def test_expired_htmx_request_redirects_whole_page(client, user):
    client.force_login(user)
    client.get(reverse("web:dashboard"))
    _age_session(client, idle=31 * 60)
    r = client.get(reverse("web:movements"), headers={"HX-Request": "true"})
    assert r.headers["HX-Redirect"].startswith(reverse("web:login"))


def test_polling_does_not_keep_session_alive(client, user):
    client.force_login(user)
    client.get(reverse("web:dashboard"))
    _age_session(client, idle=20 * 60)
    client.get(reverse("web:whatsapp") + "?poll=1")
    _age_session(client)  # no tocar
    from osfin.core.middleware import SessionTimeoutMiddleware as M
    assert int(__import__("time").time()) - client.session[M.LAST] >= 20 * 60


def test_staff_idle_limit_is_one_hour(client, verified_staff):
    assert client.get(reverse("panel:dashboard")).status_code == 200
    _age_session(client, idle=59 * 60)
    assert client.get(reverse("panel:dashboard")).status_code == 200
    _age_session(client, idle=61 * 60)
    r = client.get(reverse("panel:dashboard"))
    assert r.status_code == 302 and r.url == reverse("panel:login")


def test_login_is_not_sql_injectable(user):
    c = Client()
    for payload in ("' OR '1'='1", "ana@example.com' --", "\" OR 1=1 --", "'; DROP TABLE accounts_user; --"):
        r = c.post(reverse("web:login"), {"username": payload, "password": payload})
        assert r.status_code in (200, 429)
        assert "_auth_user_id" not in c.session
    from osfin.accounts.models import User
    assert User.objects.filter(pk=user.pk).exists()


def test_session_cookie_holds_no_user_data(client, user):
    r = Client().post(reverse("web:login"), {"username": user.email, "password": "Clave-segura-123"})
    cookie = r.cookies["sessionid"]
    assert cookie["httponly"] and cookie["samesite"] == "Lax"
    assert user.email not in cookie.value and str(user.pk) not in cookie.value
    assert re.fullmatch(r"[a-z0-9]{32}", cookie.value)
