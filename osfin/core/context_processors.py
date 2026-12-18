from django.conf import settings


def site(request):
    wa = settings.WHATSAPP
    return {
        "APP_NAME": settings.APP_NAME,
        "SITE_URL": settings.SITE_URL,
        "WHATSAPP_BOT_NUMBER": wa["BOT_NUMBER"],
        "WHATSAPP_LINK": f"https://wa.me/{wa['BOT_NUMBER']}" if wa["BOT_NUMBER"] else "",
    }
