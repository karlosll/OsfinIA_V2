from django.urls import include, path

urlpatterns = [
    path("", include("osfin.web.urls")),
    path("pagos/", include("osfin.billing.urls")),
    path("panel/", include("osfin.panel.urls")),
    path("webhooks/whatsapp/", include("osfin.whatsapp.urls")),
    path("webhooks/", include("osfin.ingestion.urls")),
]

handler404 = "osfin.web.errors.not_found"
handler500 = "osfin.web.errors.server_error"
