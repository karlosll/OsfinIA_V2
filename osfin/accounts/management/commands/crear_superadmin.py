"""Crea el primer superadmin del panel interno.

    python manage.py crear_superadmin --email tu@correo.com
La contraseña se pide por consola (nunca queda en el repositorio ni en el historial).
"""
import getpass

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from osfin.accounts.models import User


class Command(BaseCommand):
    help = "Crea un superadmin del panel interno"

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--nombre", default="")

    def handle(self, *args, **opts):
        email = opts["email"].lower().strip()
        if User.objects.filter(email=email).exists():
            raise CommandError("Ya existe un usuario con ese correo")
        password = getpass.getpass("Contraseña: ")
        if password != getpass.getpass("Repite la contraseña: "):
            raise CommandError("Las contraseñas no coinciden")
        try:
            validate_password(password)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        User.objects.create_superuser(email=email, password=password, full_name=opts["nombre"])
        self.stdout.write(self.style.SUCCESS(
            f"Superadmin {email} creado. Al entrar a /{settings.PANEL_PATH} deberá configurar 2FA."))
