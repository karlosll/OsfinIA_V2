"""SEO de la página pública y política/aviso de cookies."""
import json
import re

from django.test import Client
from django.urls import reverse


def _ld(html):
    return json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1))


def test_landing_has_seo_essentials(db):
    html = Client().get(reverse("web:landing")).content.decode()
    title = re.search(r"<title>(.*?)</title>", html).group(1)
    assert "Osfin IA" in title and "Asistente financiero" in title and len(title) <= 65
    desc = re.search(r'<meta name="description" content="([^"]+)"', html).group(1)
    assert "asistente financiero" in desc.lower() and 120 <= len(desc) <= 170
    assert 'content="index, follow' in html
    assert '<link rel="canonical"' in html and 'property="og:image"' in html and "twitter:card" in html
    assert len(re.findall(r"<h1", html)) == 1


def test_structured_data_matches_visible_faq(db):
    html = Client().get(reverse("web:landing")).content.decode()
    graph = {g["@type"]: g for g in _ld(html)["@graph"]}
    assert {"Organization", "WebSite", "SoftwareApplication", "FAQPage"} <= set(graph)
    assert graph["SoftwareApplication"]["applicationCategory"] == "FinanceApplication"
    assert all(o["priceCurrency"] == "USD" for o in graph["SoftwareApplication"]["offers"])
    for q in graph["FAQPage"]["mainEntity"]:  # Google exige que las preguntas se vean en la página
        assert q["name"] in html


def test_robots_and_sitemap(db, settings):
    settings.PANEL_PATH = "equipo-secreto/"
    robots = Client().get("/robots.txt").content.decode()
    assert "Disallow: /app/" in robots and "Sitemap:" in robots
    assert "equipo-secreto" not in robots  # no revelar la ruta del panel
    sitemap = Client().get("/sitemap.xml").content.decode()
    assert "<loc>" in sitemap and "/legal/cookies/" in sitemap and "/app/" not in sitemap


def test_private_areas_are_noindex(client, user):
    r = Client().get(reverse("web:login"))
    assert 'content="noindex' in r.content.decode()
    client.force_login(user)
    r = client.get(reverse("web:dashboard"))
    assert r.headers["X-Robots-Tag"] == "noindex, nofollow"
    assert Client().get(reverse("panel:login")).headers["X-Robots-Tag"] == "noindex, nofollow"


def test_cookie_banner_and_policy(db):
    html = Client().get(reverse("web:landing")).content.decode()
    assert 'id="cookie-banner"' in html and 'data-cookie-choice="all"' in html
    assert 'data-cookie-choice="necessary"' in html and "data-cookie-configure" in html
    policy = Client().get(reverse("web:legal", args=["cookies"])).content.decode()
    for name in ("sessionid", "csrftoken", "osfin_cookies"):
        assert name in policy
    assert "/legal/cookies/" in Client().get(reverse("web:legal", args=["privacidad"])).content.decode()


def test_analytics_only_when_configured_and_only_public(client, user, settings):
    r = Client().get(reverse("web:landing"))
    assert "googletagmanager" not in r.headers["Content-Security-Policy"] and "data-ga4" not in r.content.decode()
    settings.ANALYTICS_GA4_ID = "G-TEST123"
    r = Client().get(reverse("web:landing"))
    assert "googletagmanager" in r.headers["Content-Security-Policy"]
    assert 'data-ga4="G-TEST123"' in r.content.decode()
    client.force_login(user)
    r = client.get(reverse("web:dashboard"))  # nunca dentro de la cuenta
    assert "googletagmanager" not in r.headers["Content-Security-Policy"] and "data-ga4" not in r.content.decode()
