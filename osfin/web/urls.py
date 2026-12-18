from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = "web"
urlpatterns = [
    path("", views.landing, name="landing"),
    path("legal/<str:page>/", views.legal, name="legal"),
    path("registro/", views.register, name="register"),
    path("ingresar/", views.LoginView.as_view(), name="login"),
    path("salir/", views.logout_view, name="logout"),
    path("clave/recuperar/", views.PasswordResetView.as_view(), name="password_reset"),
    path("clave/enviada/", auth_views.PasswordResetDoneView.as_view(template_name="public/password_reset_done.html"),
         name="password_reset_done"),
    path("clave/nueva/<uidb64>/<token>/", views.PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("sw.js", views.service_worker, name="sw"),
    path("salud/", views.health, name="health"),
    # App del usuario
    path("app/", views.dashboard, name="dashboard"),
    path("app/registro-rapido/", views.quick_entry, name="quick_entry"),
    path("app/movimientos/", views.movements, name="movements"),
    path("app/movimientos/nuevo/", views.movement_form, name="movement_new"),
    path("app/movimientos/exportar/", views.export_csv, name="export_csv"),
    path("app/movimientos/<int:pk>/", views.movement_form, name="movement_edit"),
    path("app/movimientos/<int:pk>/<str:action>/", views.movement_action, name="movement_action"),
    path("app/presupuestos/", views.budgets, name="budgets"),
    path("app/presupuestos/<int:pk>/", views.budget_edit, name="budget_edit"),
    path("app/pagos-fijos/", views.recurring, name="recurring"),
    path("app/pagos-fijos/<int:pk>/", views.recurring, name="recurring_edit"),
    path("app/pagos-fijos/<int:pk>/pagado/", views.recurring_paid, name="recurring_paid"),
    path("app/deudas/", views.debts, name="debts"),
    path("app/deudas/<int:pk>/", views.debts, name="debt_edit"),
    path("app/deudas/<int:pk>/saldar/", views.debt_settle, name="debt_settle"),
    path("app/cuentas/", views.accounts, name="accounts"),
    path("app/cuentas/<int:pk>/", views.accounts, name="account_edit"),
    path("app/reportes/", views.reports, name="reports"),
    path("app/configuracion/", views.settings_view, name="settings"),
    path("app/whatsapp/", views.whatsapp, name="whatsapp"),
    path("app/integraciones/", views.integrations, name="integrations"),
    path("app/plan/", views.plan, name="plan"),
    path("app/plan/<slug:code>/pagar/", views.checkout, name="checkout"),
    path("app/plan/<slug:code>/payphone/", views.pay_with_payphone, name="pay_payphone"),
    path("app/plan/cancelar-renovacion/", views.cancel_renewal, name="cancel_renewal"),
    path("app/soporte/", views.support, name="support"),
    path("app/privacidad/", views.privacy, name="privacy"),
    path("app/privacidad/mis-datos.json", views.export_json, name="export_json"),
]
