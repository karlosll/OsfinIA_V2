from django.urls import path

from . import views

app_name = "ingestion"
urlpatterns = [
    path("correo/", views.inbound_email, name="email"),
    path("notificacion/<str:token>/", views.inbound_notification, name="notification"),
]
