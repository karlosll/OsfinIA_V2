from . import rls


class RowLevelSecurityMiddleware:
    """Activa RLS en modo usuario para peticiones de clientes autenticados."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        customer = bool(user and user.is_authenticated and getattr(user, "is_customer", False))
        if customer:
            rls.set_user_mode(user.pk)
        try:
            return self.get_response(request)
        finally:
            if customer:
                rls.set_system_mode()


class SecurityHeadersMiddleware:
    """Cabeceras de seguridad adicionales (CSP básica y permisos del navegador)."""

    CSP = (
        "default-src 'self'; "
        "img-src 'self' data: blob:; "
        "style-src 'self' 'unsafe-inline'; "
        "font-src 'self'; "
        "script-src 'self'; "
        "connect-src 'self'; "
        "frame-src https://pay.payphonetodoesposible.com; "
        "form-action 'self' https://pay.payphonetodoesposible.com; "
        "frame-ancestors 'none'; base-uri 'self'"
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", self.CSP)
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            # Páginas con datos personales: que el navegador no las guarde en disco ni las
            # muestre con el botón "atrás" después de cerrar sesión en un equipo compartido.
            response.headers["Cache-Control"] = "no-store, private"
        return response


class SessionTimeoutMiddleware:
    """Cierra la sesión por inactividad y por antigüedad.

    - Inactividad: SESSION_IDLE_MINUTES para clientes, STAFF_SESSION_IDLE_MINUTES para el equipo.
    - Máximo absoluto: SESSION_MAX_HOURS desde que inició sesión, aunque siga activo.
    Las consultas automáticas (`?poll=1`) no cuentan como actividad.
    """

    LAST = "_osfin_last_activity"
    STARTED = "_osfin_login_at"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            expired = self._check(request, user)
            if expired:
                return expired
        return self.get_response(request)

    def _check(self, request, user):
        import time

        from django.conf import settings

        now = int(time.time())
        session = request.session
        idle_minutes = settings.STAFF_SESSION_IDLE_MINUTES if user.is_team else settings.SESSION_IDLE_MINUTES
        last = session.get(self.LAST)
        started = session.setdefault(self.STARTED, now)
        if (last and now - last > idle_minutes * 60) or now - started > settings.SESSION_MAX_HOURS * 3600:
            return self._expire(request, user)
        if not request.GET.get("poll") and (not last or now - last >= 60):
            session[self.LAST] = now  # se guarda como mucho una vez por minuto
        return None

    def _expire(self, request, user):
        from django.contrib import messages
        from django.contrib.auth import logout
        from django.http import HttpResponse
        from django.shortcuts import redirect
        from django.urls import reverse

        is_team = user.is_team
        logout(request)
        messages.info(request, "Tu sesión se cerró por inactividad. Ingresa de nuevo.")
        login_url = reverse("panel:login") if is_team else f"{reverse('web:login')}?next={request.path}"
        if request.headers.get("HX-Request"):
            response = HttpResponse(status=200)
            response["HX-Redirect"] = login_url
            return response
        return redirect(login_url)
