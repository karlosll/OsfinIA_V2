"""Configuración de Osfin V2.

Todo valor que cambia entre entornos se lee de variables de entorno (archivo .env
en desarrollo, variables del contenedor en producción). Ver .env.example.
"""
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

# ---------------------------------------------------------------------------
# Núcleo
# ---------------------------------------------------------------------------
SECRET_KEY = env("SECRET_KEY", default="dev-inseguro-cambiar")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])
# Ruta del panel interno. En producción usa una difícil de adivinar (ej. "equipo-7k2m/").
PANEL_PATH = env("PANEL_PATH", default="panel/").strip("/") + "/"
SITE_URL = env("SITE_URL", default="http://localhost:8000").rstrip("/")
APP_NAME = "Osfin"
# SEO y medición (opcionales; vacíos = desactivados)
SEO_BRAND = "Osfin IA"
GOOGLE_SITE_VERIFICATION = env("GOOGLE_SITE_VERIFICATION", default="")  # Search Console (meta tag)
BING_SITE_VERIFICATION = env("BING_SITE_VERIFICATION", default="")
# Google Analytics 4: solo se carga si el visitante acepta las cookies de medición
ANALYTICS_GA4_ID = env("ANALYTICS_GA4_ID", default="")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "django_htmx",
    "django_q",
    "osfin.core",
    "osfin.accounts",
    "osfin.ledger",
    "osfin.ingestion",
    "osfin.ai",
    "osfin.ops",
    "osfin.billing",
    "osfin.whatsapp",
    "osfin.web",
    "osfin.panel",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "osfin.core.middleware.SessionTimeoutMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "osfin.core.middleware.RowLevelSecurityMiddleware",
    "osfin.core.middleware.SecurityHeadersMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "osfin.core.context_processors.site",
            ],
        },
    },
]

# ---------------------------------------------------------------------------
# Base de datos (PostgreSQL obligatorio: se usa Row Level Security)
# ---------------------------------------------------------------------------
DATABASES = {
    "default": env.db("DATABASE_URL", default="postgres://osfin:osfin@localhost:5432/osfin"),
}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

# Caché en PostgreSQL: compartida por todos los procesos (límite de intentos de login).
# La tabla la crea la migración core/0002_cache_table.
CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "osfin_cache"}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Autenticación
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "web:login"
LOGIN_REDIRECT_URL = "web:dashboard"
LOGOUT_REDIRECT_URL = "web:landing"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
OTP_TOTP_ISSUER = "Osfin Panel"

# ---------------------------------------------------------------------------
# Idioma y zona horaria
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "es-ec"
TIME_ZONE = "America/Guayaquil"
USE_I18N = True
USE_TZ = True
DEFAULT_CURRENCY = "USD"

# ---------------------------------------------------------------------------
# Archivos estáticos y subidos
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
MEDIA_ROOT = Path(env("MEDIA_ROOT", default=str(BASE_DIR / "media")))
MEDIA_URL = "/media-privado/"  # nunca se sirve directo: los archivos están cifrados
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
MAX_UPLOAD_BYTES = env.int("MAX_UPLOAD_BYTES", default=8 * 1024 * 1024)

# Clave para cifrar archivos en reposo (comprobantes, imágenes). Fernet, base64 de 32 bytes.
FILE_ENCRYPTION_KEY = env("FILE_ENCRYPTION_KEY", default="")
# Clave para cifrar campos sensibles (tokens de tarjeta de PayPhone).
FIELD_ENCRYPTION_KEY = env("FIELD_ENCRYPTION_KEY", default="")

# ---------------------------------------------------------------------------
# Seguridad en producción
# ---------------------------------------------------------------------------
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = env.bool("SECURE_COOKIES", default=not DEBUG)
CSRF_COOKIE_SECURE = env.bool("SECURE_COOKIES", default=not DEBUG)
SESSION_COOKIE_HTTPONLY = True
# Sesiones en el servidor (cookie con un id aleatorio, sin datos dentro). Se cierran:
# por inactividad, por antigüedad máxima y al cerrar el navegador.
SESSION_IDLE_MINUTES = env.int("SESSION_IDLE_MINUTES", default=30)
STAFF_SESSION_IDLE_MINUTES = env.int("STAFF_SESSION_IDLE_MINUTES", default=60)
SESSION_MAX_HOURS = env.int("SESSION_MAX_HOURS", default=12)
SESSION_COOKIE_AGE = SESSION_MAX_HOURS * 60 * 60
SESSION_EXPIRE_AT_BROWSER_CLOSE = env.bool("SESSION_EXPIRE_AT_BROWSER_CLOSE", default=True)
SESSION_COOKIE_SAMESITE = "Lax"
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=0 if DEBUG else 60 * 60 * 24 * 30)
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"

# ---------------------------------------------------------------------------
# Correo saliente (Resend por SMTP u otro proveedor SMTP)
# ---------------------------------------------------------------------------
EMAIL_BACKEND = env(
    "EMAIL_BACKEND",
    default="django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = env("EMAIL_HOST", default="smtp.resend.com")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="resend")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Osfin <no-responder@localhost>")

# ---------------------------------------------------------------------------
# Cola de tareas (django-q2 sobre PostgreSQL, sin Redis)
# ---------------------------------------------------------------------------
Q_CLUSTER = {
    "name": "osfin",
    "orm": "default",
    "workers": env.int("Q_WORKERS", default=6),  # casi todo es espera de red (Meta, IA)
    "timeout": 120,
    "retry": 180,
    "max_attempts": 3,
    "queue_limit": 50,
    "catch_up": False,
    "sync": env.bool("Q_SYNC", default=False),
}

# ---------------------------------------------------------------------------
# Integraciones (todas se activan solo con sus credenciales)
# ---------------------------------------------------------------------------
# WhatsApp Cloud API (Meta)
WHATSAPP = {
    "ENABLED": env.bool("WHATSAPP_ENABLED", default=False),
    "GRAPH_VERSION": env("WHATSAPP_GRAPH_VERSION", default="v23.0"),
    "PHONE_NUMBER_ID": env("WHATSAPP_PHONE_NUMBER_ID", default=""),
    "ACCESS_TOKEN": env("WHATSAPP_ACCESS_TOKEN", default=""),
    "APP_SECRET": env("WHATSAPP_APP_SECRET", default=""),
    "VERIFY_TOKEN": env("WHATSAPP_VERIFY_TOKEN", default=""),
    "BOT_NUMBER": env("WHATSAPP_BOT_NUMBER", default=""),  # E.164 sin '+', para enlaces wa.me
    "COST_PER_MESSAGE": env("WHATSAPP_COST_PER_MESSAGE", default="0.0113"),
    "FREE_SERVICE_MESSAGES": env.int("WHATSAPP_FREE_SERVICE_MESSAGES", default=1000),
    # Plantillas ya aprobadas por Meta (nombres separados por coma). Ver docs/WHATSAPP.md
    "APPROVED_TEMPLATES": env.list("WHATSAPP_APPROVED_TEMPLATES", default=[]),
    "TEMPLATE_LANG": env("WHATSAPP_TEMPLATE_LANG", default="es"),
}

# Proveedores de IA: orden de respaldo configurable. Valores: groq, gemini, fake
AI = {
    "TEXT_PROVIDERS": env.list("AI_TEXT_PROVIDERS", default=["groq", "gemini"]),
    "AUDIO_PROVIDERS": env.list("AI_AUDIO_PROVIDERS", default=["groq", "gemini"]),
    "VISION_PROVIDERS": env.list("AI_VISION_PROVIDERS", default=["gemini"]),
    "GROQ_API_KEY": env("GROQ_API_KEY", default=""),
    "GROQ_TEXT_MODEL": env("GROQ_TEXT_MODEL", default="openai/gpt-oss-20b"),
    "GROQ_AUDIO_MODEL": env("GROQ_AUDIO_MODEL", default="whisper-large-v3-turbo"),
    "GEMINI_API_KEY": env("GEMINI_API_KEY", default=""),
    "GEMINI_MODEL": env("GEMINI_MODEL", default="gemini-2.5-flash-lite"),
    "TIMEOUT": env.float("AI_TIMEOUT", default=20.0),
    # Precios por millón de tokens (USD) para medir costo por usuario
    "PRICES": {
        "groq_text_in": env.float("PRICE_GROQ_TEXT_IN", default=0.075),
        "groq_text_out": env.float("PRICE_GROQ_TEXT_OUT", default=0.30),
        "groq_audio_hour": env.float("PRICE_GROQ_AUDIO_HOUR", default=0.04),
        "gemini_in": env.float("PRICE_GEMINI_IN", default=0.10),
        "gemini_out": env.float("PRICE_GEMINI_OUT", default=0.40),
        "gemini_audio_in": env.float("PRICE_GEMINI_AUDIO_IN", default=0.30),
    },
}

# PayPhone (Ecuador)
PAYPHONE = {
    "ENABLED": env.bool("PAYPHONE_ENABLED", default=False),
    "API_BASE": env("PAYPHONE_API_BASE", default="https://pay.payphonetodoesposible.com"),
    "TOKEN": env("PAYPHONE_TOKEN", default=""),
    "STORE_ID": env("PAYPHONE_STORE_ID", default=""),
    "TOKENIZATION_ENABLED": env.bool("PAYPHONE_TOKENIZATION_ENABLED", default=False),
    "WEBHOOK_SECRET": env("PAYPHONE_WEBHOOK_SECRET", default=""),
}
# IVA de Ecuador aplicado a la suscripción. Los precios de los planes incluyen IVA.
VAT_RATE = env("VAT_RATE", default="0.15")

# Datos para pagos por transferencia (se muestran al usuario)
BANK_TRANSFER = {
    "BANK_NAME": env("TRANSFER_BANK_NAME", default=""),
    "ACCOUNT_TYPE": env("TRANSFER_ACCOUNT_TYPE", default=""),
    "ACCOUNT_NUMBER": env("TRANSFER_ACCOUNT_NUMBER", default=""),
    "ACCOUNT_HOLDER": env("TRANSFER_ACCOUNT_HOLDER", default=""),
    "HOLDER_ID": env("TRANSFER_HOLDER_ID", default=""),
    "EMAIL": env("TRANSFER_EMAIL", default=""),
}

# Correo entrante (Cloudflare Email Worker -> webhook)
INBOUND_EMAIL = {
    "DOMAIN": env("INBOUND_EMAIL_DOMAIN", default=""),
    "SECRET": env("INBOUND_EMAIL_SECRET", default=""),
}

# Reglas de negocio
BUSINESS = {
    "FREE_WA_MONTHLY_LIMIT": env.int("FREE_WA_MONTHLY_LIMIT", default=30),
    "TRIAL_DAYS": env.int("TRIAL_DAYS", default=14),
    "GRACE_DAYS": env.int("GRACE_DAYS", default=5),
    "PROVISIONAL_HOURS": env.int("PROVISIONAL_HOURS", default=48),
    "BUDGET_ALERT_THRESHOLD": env.int("BUDGET_ALERT_THRESHOLD", default=80),
    "LINK_CODE_MINUTES": env.int("LINK_CODE_MINUTES", default=30),
}

# Retención de datos (días)
RETENTION = {
    "RAW_TEXT_DAYS": env.int("RETENTION_RAW_TEXT_DAYS", default=90),
    "RAW_EMAIL_DAYS": env.int("RETENTION_RAW_EMAIL_DAYS", default=30),
    "IMAGE_DAYS": env.int("RETENTION_IMAGE_DAYS", default=365),
    "AUDIT_DAYS": env.int("RETENTION_AUDIT_DAYS", default=730),
}

# ---------------------------------------------------------------------------
# Observabilidad
# ---------------------------------------------------------------------------
SENTRY_DSN = env("SENTRY_DSN", default="")
if SENTRY_DSN:
    import sentry_sdk

    sentry_sdk.init(dsn=SENTRY_DSN, traces_sample_rate=0.0, send_default_pii=False)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}

# ---------------------------------------------------------------------------
# Producción: no arrancar con secretos por defecto
# ---------------------------------------------------------------------------
if not DEBUG and not env.bool("SKIP_PROD_CHECKS", default=False):
    from django.core.exceptions import ImproperlyConfigured

    _missing = [name for name, value in (
        ("SECRET_KEY", SECRET_KEY if SECRET_KEY != "dev-inseguro-cambiar" and len(SECRET_KEY) >= 40 else ""),
        ("FILE_ENCRYPTION_KEY", FILE_ENCRYPTION_KEY),
        ("FIELD_ENCRYPTION_KEY", FIELD_ENCRYPTION_KEY),
        ("SITE_URL", SITE_URL if SITE_URL.startswith("https://") else ""),
    ) if not value]
    if _missing:
        raise ImproperlyConfigured("Configura en .env: " + ", ".join(_missing) + " (ver .env.example)")
