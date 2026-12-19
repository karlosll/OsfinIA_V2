from django.conf import settings
from django.urls import include, path, register_converter

from osfin.core.public_ids import PublicIdConverter

register_converter(PublicIdConverter, "pid")  # ids opacos en las URLs (antes de cargar las rutas)

urlpatterns = [
    path("", include("osfin.web.urls")),
    path("pagos/", include("osfin.billing.urls")),
    path(settings.PANEL_PATH, include("osfin.panel.urls")),
    path("webhooks/whatsapp/", include("osfin.whatsapp.urls")),
    path("webhooks/", include("osfin.ingestion.urls")),
]

handler404 = "osfin.web.errors.not_found"
handler500 = "osfin.web.errors.server_error"
