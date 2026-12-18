from django.urls import path

from . import views

app_name = "panel"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("ingresar/", views.staff_login, name="login"),
    path("salir/", views.staff_logout, name="logout"),
    path("2fa/configurar/", views.otp_setup, name="otp_setup"),
    path("2fa/verificar/", views.otp_verify, name="otp_verify"),
    path("usuarios/", views.users, name="users"),
    path("usuarios/<int:pk>/", views.user_detail, name="user_detail"),
    path("usuarios/<int:pk>/finanzas/", views.user_finance, name="user_finance"),
    path("accesos/", views.grants, name="grants"),
    path("pagos/", views.payments, name="payments"),
    path("pagos/<int:pk>/", views.payment_detail, name="payment_detail"),
    path("pagos/comprobante/<int:pk>/", views.proof_file, name="proof_file"),
    path("planes/", views.plans, name="plans"),
    path("equipo/", views.staff, name="staff"),
    path("soporte/", views.support, name="support"),
    path("auditoria/", views.audit_log, name="audit"),
]
