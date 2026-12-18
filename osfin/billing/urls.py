from django.urls import path

from . import views

app_name = "billing"
urlpatterns = [
    path("payphone/retorno/", views.payphone_return, name="payphone_return"),
    path("payphone/cancelado/", views.payphone_cancel, name="payphone_cancel"),
]
