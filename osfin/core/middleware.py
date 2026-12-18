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
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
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
        return response
