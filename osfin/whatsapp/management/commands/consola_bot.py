"""Consola del bot: prueba conversaciones sin WhatsApp ni costos de Meta.

    python manage.py consola_bot --email ana@example.com
"""
from django.core.management.base import BaseCommand, CommandError

from osfin.accounts.models import PhoneIdentity, User
from osfin.whatsapp import bot


class Command(BaseCommand):
    help = "Conversa con el bot de Osfin desde la terminal"

    def add_arguments(self, parser):
        parser.add_argument("--email", help="Usuario con el que se conversa (se vincula un número de prueba)")
        parser.add_argument("--phone", default="593990000001", help="Número simulado")
        parser.add_argument("-m", "--message", action="append", help="Mensaje a enviar (sin modo interactivo)")

    def handle(self, *args, **opts):
        phone = opts["phone"]
        if opts["email"]:
            try:
                user = User.objects.get(email=opts["email"].lower())
            except User.DoesNotExist as exc:
                raise CommandError("Usuario no encontrado") from exc
            from django.utils import timezone

            PhoneIdentity.objects.update_or_create(
                user=user, defaults={"phone_e164": phone, "verified_at": timezone.now(),
                                     "last_inbound_at": timezone.now()})
        messages = opts["message"]
        if messages:
            for text in messages:
                self._send(phone, text)
            return
        self.stdout.write("Consola del bot de Osfin. Escribe 'salir' para terminar.\n")
        while True:
            try:
                text = input("tú › ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if text.lower() in ("salir", "exit", "quit"):
                break
            self._send(phone, text)

    def _send(self, phone, text):
        answer = bot.handle(bot.IncomingMessage(phone=phone, kind="text", text=text))
        self.stdout.write(self.style.SUCCESS(f"osfin › {answer}\n"))
