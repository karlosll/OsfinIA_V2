from django.conf import settings


def site(request):
    wa = settings.WHATSAPP
    user = getattr(request, "user", None)
    idle = 0
    if user is not None and user.is_authenticated:
        idle = 60 * (settings.STAFF_SESSION_IDLE_MINUTES if user.is_team else settings.SESSION_IDLE_MINUTES)
    return {
        "SESSION_IDLE_SECONDS": idle,
        "APP_NAME": settings.APP_NAME,
        "SITE_URL": settings.SITE_URL,
        "WHATSAPP_BOT_NUMBER": wa["BOT_NUMBER"],
        "WHATSAPP_LINK": f"https://wa.me/{wa['BOT_NUMBER']}" if wa["BOT_NUMBER"] else "",
    }
