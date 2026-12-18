from django.core.management.base import BaseCommand

from osfin.core.seed import seed_all


class Command(BaseCommand):
    help = "Carga o actualiza categorías, comercios, planes y roles base (idempotente)"

    def handle(self, *args, **opts):
        seed_all()
        self.stdout.write(self.style.SUCCESS("Datos base actualizados"))
