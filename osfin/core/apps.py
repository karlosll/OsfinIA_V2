from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "osfin.core"
    label = "core"
    verbose_name = "Núcleo"

    def ready(self):
        from django.db.backends.signals import connection_created

        from . import rls

        connection_created.connect(rls.on_connection_created)
