"""Web del usuario: landing, registro, acceso y la app (/app/) con HTMX."""
from __future__ import annotations

import csv
import json
from datetime import date
from decimal import Decimal
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth import views as auth_views
from django.core.paginator import Paginator
from django.db import transaction as db_tx
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from osfin.accounts.models import PhoneIdentity, PhoneLinkCode, SupportRequest
from osfin.accounts.services import delete_account, register_customer, unlink_phone
from osfin.billing import services as billing
from osfin.billing.models import Payment, Plan
from osfin.billing.payphone import PayPhoneError
from osfin.core import ratelimit
from osfin.core.money import InexactVATPrice, fmt
from osfin.ingestion import pipeline
from osfin.ingestion.models import RawInput
from osfin.ledger import services
from osfin.ledger.models import Account, Budget, Debt, IncomeSettings, RecurringPayment, Transaction
from osfin.ops import audit, usage
from osfin.ops.audit import client_ip
from osfin.whatsapp.bot import learn_from_correction

from . import forms


# ---------------------------------------------------------------------------
# Acceso
# ---------------------------------------------------------------------------
def customer_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            return redirect(f"{reverse('web:login')}?next={request.path}")
        if not user.is_customer:
            return redirect("panel:dashboard")
        if user.is_blocked:
            logout(request)
            messages.error(request, "Tu cuenta está suspendida. Escríbenos para revisarla.")
            return redirect("web:login")
        request.ledger = services.ledger_for(user)
        return view(request, *args, **kwargs)

    return wrapper


def _landing_faq(plans):
    monthly = next((p for p in plans if p.code == "premium_monthly"), None)
    price = f"desde {fmt(monthly.price)} al mes" if monthly else "con planes mensuales y anuales"
    return [
        ("¿Qué es Osfin IA?",
         "Osfin IA es un asistente financiero personal que funciona en WhatsApp. Le escribes tus gastos e ingresos "
         "como hablas y él los ordena, te dice cuánto puedes gastar hoy y te avisa antes de pasarte del presupuesto."),
        ("¿Cómo registro un gasto en el bot de WhatsApp?",
         "Escribe algo como “15 gasolina” o “gasté 20 en el almuerzo con tarjeta”, envía una nota de voz o una foto "
         "del comprobante. Osfin IA detecta el monto, la categoría y el comercio, y te confirma en segundos."),
        ("¿Tengo que dar las claves de mi banca en línea?",
         "No. Osfin IA nunca pide usuario ni contraseña de tu banco. Si quieres, puedes reenviar las alertas de "
         "tu banco o las notificaciones del celular para que tus movimientos lleguen solos."),
        ("¿Cuánto cuesta Osfin IA?",
         f"Hay un plan gratuito y un plan Premium {price}, con IVA incluido. "
         "Todas las cuentas empiezan con 14 días de Premium gratis, sin tarjeta."),
        ("¿Mis datos financieros están seguros?",
         "Sí. La conexión es cifrada, los comprobantes se guardan cifrados, cada usuario solo puede ver sus propios "
         "datos y puedes descargarlos o borrar tu cuenta cuando quieras."),
        ("¿Funciona en Ecuador?",
         "Sí. Osfin IA está pensado para Ecuador: montos en dólares, precios con IVA y pagos con PayPhone o transferencia."),
    ]


def _landing_structured_data(plans, faq):
    from django.templatetags.static import static

    site = settings.SITE_URL
    brand = settings.SEO_BRAND
    offers = [{
        "@type": "Offer", "name": p.name, "price": str(p.price), "priceCurrency": "USD",
        "url": site + reverse("web:register"),
    } for p in plans]
    graph = [
        {"@type": "Organization", "@id": site + "/#org", "name": brand, "alternateName": ["Osfin", "OsfinIA"],
         "url": site + "/", "logo": site + static("img/icon-512.png")},
        {"@type": "WebSite", "@id": site + "/#web", "url": site + "/", "name": brand, "inLanguage": "es",
         "publisher": {"@id": site + "/#org"}},
        {"@type": "SoftwareApplication", "name": brand, "applicationCategory": "FinanceApplication",
         "operatingSystem": "WhatsApp, Web, Android, iOS", "inLanguage": "es", "url": site + "/",
         "description": "Asistente financiero personal con inteligencia artificial en WhatsApp: registra gastos "
                        "por texto, audio o foto, presupuestos con alertas y cuánto puedes gastar hoy.",
         "image": site + static("img/og-osfin.png"), "offers": offers, "publisher": {"@id": site + "/#org"}},
        {"@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]},
    ]
    data = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False)
    return data.replace("</", "<\\/")  # nunca cerrar la etiqueta <script> desde los datos


def landing(request):
    if request.user.is_authenticated and getattr(request.user, "is_customer", False):
        return redirect("web:dashboard")
    plans = list(Plan.objects.filter(is_active=True))
    faq = _landing_faq(plans)
    return render(request, "public/landing.html", {
        "plans": plans, "faq": faq, "structured_data": _landing_structured_data(plans, faq)})


def robots_txt(request):
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /app/",
        "Disallow: /pagos/",
        "Disallow: /webhooks/",
        "Disallow: /clave/",
        "Disallow: /salir/",
        # El panel interno no se lista aquí (revelaría su ruta): lleva noindex en cabecera y HTML.
        f"Sitemap: {settings.SITE_URL}{reverse('web:sitemap')}",
    ]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8")


def sitemap_xml(request):
    pages = [(reverse("web:landing"), "weekly", "1.0"), (reverse("web:register"), "monthly", "0.8")]
    pages += [(reverse("web:legal", args=[p]), "yearly", "0.3") for p in ("terminos", "privacidad", "cookies")]
    items = "".join(
        f"<url><loc>{settings.SITE_URL}{path}</loc><changefreq>{freq}</changefreq><priority>{prio}</priority></url>"
        for path, freq, prio in pages)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{items}</urlset>'
    return HttpResponse(xml, content_type="application/xml; charset=utf-8")


def legal(request, page):
    templates = {"terminos": "public/terminos.html", "privacidad": "public/privacidad.html",
                 "cookies": "public/cookies.html"}
    if page not in templates:
        raise Http404
    return render(request, templates[page])


# Límites de intentos (fuerza bruta y abuso). Ventanas en segundos.
LOGIN_WINDOW = 15 * 60
LOGIN_FAILS_PER_EMAIL = 5
LOGIN_FAILS_PER_IP = 30
REGISTER_PER_IP_PER_HOUR = 5
RESET_PER_IP_PER_HOUR = 5
RESET_PER_EMAIL_PER_HOUR = 3
TOO_MANY = "Demasiados intentos. Espera unos minutos y vuelve a intentarlo."


def register(request):
    if request.user.is_authenticated:
        return redirect("web:dashboard")
    form = forms.RegisterForm(request.POST or None)
    if request.method == "POST" and ratelimit.blocked("register", client_ip(request), REGISTER_PER_IP_PER_HOUR):
        messages.error(request, TOO_MANY)
        return render(request, "public/register.html", {"form": form}, status=429)
    if request.method == "POST" and form.is_valid():
        ratelimit.hit("register", client_ip(request), 3600)
        user = register_customer(
            email=form.cleaned_data["email"], password=form.cleaned_data["password"],
            full_name=form.cleaned_data["full_name"], ip=client_ip(request),
            accept_training=form.cleaned_data["accept_training"],
            accept_marketing=form.cleaned_data["accept_marketing"],
        )
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "¡Bienvenido a Osfin! Tienes 14 días de Premium gratis.")
        return redirect("web:whatsapp")
    return render(request, "public/register.html", {"form": form})


class LoginView(auth_views.LoginView):
    template_name = "public/login.html"
    authentication_form = forms.LoginForm
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        email, ip = request.POST.get("username", "").strip(), client_ip(request)
        if (ratelimit.blocked("login-email", email, LOGIN_FAILS_PER_EMAIL)
                or ratelimit.blocked("login-ip", ip, LOGIN_FAILS_PER_IP)):
            form = self.get_form()
            form.errors.clear()
            form.add_error(None, TOO_MANY)
            return self.render_to_response(self.get_context_data(form=form), status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        ratelimit.hit("login-email", self.request.POST.get("username", "").strip(), LOGIN_WINDOW)
        ratelimit.hit("login-ip", client_ip(self.request), LOGIN_WINDOW)
        return super().form_invalid(form)

    def form_valid(self, form):
        ratelimit.reset("login-email", self.request.POST.get("username", "").strip())
        return super().form_valid(form)


@require_POST
def logout_view(request):
    logout(request)
    return redirect("web:landing")


class PasswordResetView(auth_views.PasswordResetView):
    template_name = "public/password_reset.html"
    email_template_name = "emails/password_reset.txt"
    subject_template_name = "emails/password_reset_subject.txt"
    success_url = reverse_lazy("web:password_reset_done")
    form_class = type("ResetForm", (forms.StyledMixin, auth_views.PasswordResetForm), {})

    def form_valid(self, form):
        # Misma respuesta que un envío normal: no revela si el correo existe ni si se limitó
        ip, email = client_ip(self.request), form.cleaned_data["email"]
        if (ratelimit.blocked("reset-ip", ip, RESET_PER_IP_PER_HOUR)
                or ratelimit.blocked("reset-email", email, RESET_PER_EMAIL_PER_HOUR)):
            return redirect(self.get_success_url())
        ratelimit.hit("reset-ip", ip, 3600)
        ratelimit.hit("reset-email", email, 3600)
        return super().form_valid(form)


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "public/password_reset_confirm.html"
    success_url = reverse_lazy("web:login")
    form_class = type("SetPwdForm", (forms.StyledMixin, auth_views.SetPasswordForm), {})

    def form_valid(self, form):
        messages.success(self.request, "Contraseña actualizada. Ya puedes ingresar.")
        return super().form_valid(form)


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
def _chart_points(series, budget_total=None, width=700, height=200):
    if not series:
        return "", None
    max_v = max([float(v) for _, v in series] + [float(budget_total or 0), 1.0])
    n = max(len(series) - 1, 1)
    pts = " ".join(f"{i * width / n:.1f},{height - float(v) / max_v * (height - 10):.1f}"
                   for i, (_, v) in enumerate(series))
    budget_y = None
    if budget_total:
        budget_y = round(height - float(budget_total) / max_v * (height - 10), 1)
    return pts, budget_y


@customer_required
def dashboard(request):
    ledger = request.ledger
    summary = services.cycle_summary(ledger)
    statuses = services.budget_statuses(ledger)
    total_budget = next((s.budget.amount for s in statuses if s.budget.category_id is None), None)
    series = services.daily_cumulative_expenses(ledger, summary.start, summary.end)
    points, budget_y = _chart_points(series, total_budget)
    pending = Transaction.objects.filter(ledger=ledger, status__in=[Transaction.Status.PENDING,
                                                                     Transaction.Status.DUPLICATE]).count()
    recent = Transaction.objects.filter(ledger=ledger, status=Transaction.Status.CONFIRMED).select_related(
        "category")[:8]
    max_cat = max([c["total"] for c in summary.by_category] + [Decimal("1")])
    return render(request, "app/dashboard.html", {
        "summary": summary, "statuses": statuses[:4], "points": points, "budget_y": budget_y,
        "recent": recent, "pending": pending, "max_cat": max_cat,
        "debts": services.debt_totals(ledger), "quick_form": forms.QuickEntryForm(),
        "has_income": summary.income_total > 0,
        "phone_linked": PhoneIdentity.objects.filter(user=request.user, verified_at__isnull=False).exists(),
    })


@customer_required
@require_POST
def quick_entry(request):
    """Registro rápido desde la web con el mismo motor del bot (sin costo de WhatsApp)."""
    form = forms.QuickEntryForm(request.POST)
    result = None
    if form.is_valid():
        out = pipeline.process_text(request.ledger, request.user, form.cleaned_data["text"],
                                    channel=RawInput.Channel.WEB, source=Transaction.Source.WEB)
        result = out
    response = render(request, "app/partials/quick_result.html", {"out": result, "form": forms.QuickEntryForm()})
    if result and result.status in ("recorded", "needs_confirmation", "duplicate"):
        response["HX-Trigger"] = "movements-changed"
    return response


# ---------------------------------------------------------------------------
# Movimientos
# ---------------------------------------------------------------------------
@customer_required
def movements(request):
    ledger = request.ledger
    qs = Transaction.objects.filter(ledger=ledger).exclude(status=Transaction.Status.DISCARDED).select_related(
        "category", "account")
    f = request.GET
    if f.get("q"):
        qs = qs.filter(Q(description__icontains=f["q"]) | Q(category__name__icontains=f["q"]))
    if f.get("kind") in ("income", "expense"):
        qs = qs.filter(kind=f["kind"])
    if f.get("status") in ("pending", "duplicate", "confirmed"):
        qs = qs.filter(status=f["status"])
    if f.get("category"):
        qs = qs.filter(category_id=f["category"])
    if f.get("source"):
        qs = qs.filter(source=f["source"])
    month = f.get("month")
    if month:
        try:
            y, m = map(int, month.split("-"))
            start = date(y, m, 1)
            end = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
            qs = qs.filter(occurred_at__date__gte=start, occurred_at__date__lt=end)
        except ValueError:
            pass
    page = Paginator(qs, 25).get_page(f.get("page"))
    ctx = {"page": page, "categories": services.categories_for(ledger), "filters": f,
           "sources": Transaction.Source.choices}
    if request.htmx and request.htmx.target == "movements-table":
        return render(request, "app/partials/movements_table.html", ctx)
    return render(request, "app/movements.html", ctx)


@customer_required
def movement_form(request, pk=None):
    ledger = request.ledger
    instance = get_object_or_404(Transaction, pk=pk, ledger=ledger) if pk else None
    old_category = instance.category_id if instance else None
    form = forms.TransactionForm(request.POST or None, instance=instance, ledger=ledger)
    if request.method == "POST" and form.is_valid():
        tx = form.save(commit=False)
        tx.ledger = ledger
        if not pk:
            tx.created_by = request.user
            tx.source = Transaction.Source.WEB
        tx.status = Transaction.Status.CONFIRMED
        tx.save()
        if pk and tx.category_id and tx.category_id != old_category:
            learn_from_correction(tx, tx.category)
        messages.success(request, "Movimiento guardado.")
        return redirect("web:movements")
    return render(request, "app/movement_form.html", {"form": form, "instance": instance})


@customer_required
@require_POST
def movement_action(request, pk, action):
    tx = get_object_or_404(Transaction, pk=pk, ledger=request.ledger)
    if action == "confirm":
        pipeline.confirm(tx)
    elif action == "discard":
        pipeline.discard(tx)
    else:
        raise Http404
    if request.htmx:
        template = "app/partials/quick_done.html" if request.POST.get("ctx") == "quick" else \
            "app/partials/movement_row.html"
        response = render(request, template, {"tx": tx})
        response["HX-Trigger"] = "movements-changed"
        return response
    return redirect("web:movements")


@customer_required
def export_csv(request):
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="osfin-movimientos.csv"'
    resp.write("\ufeff")
    w = csv.writer(resp)
    w.writerow(["fecha", "tipo", "monto", "moneda", "categoria", "descripcion", "cuenta", "metodo", "origen",
                "estado"])
    qs = Transaction.objects.filter(ledger=request.ledger).select_related("category", "account").order_by(
        "occurred_at")
    for t in qs.iterator():
        w.writerow([timezone.localtime(t.occurred_at).strftime("%Y-%m-%d %H:%M"), t.get_kind_display(), t.amount,
                    t.currency, t.category.name if t.category else "", t.description,
                    t.account.name if t.account else "", t.get_payment_method_display(), t.get_source_display(),
                    t.get_status_display()])
    audit.log("data.export_csv", actor=request.user, subject=request.user, request=request)
    return resp


# ---------------------------------------------------------------------------
# Presupuestos, pagos fijos, deudas y cuentas (CRUD sencillo)
# ---------------------------------------------------------------------------
@customer_required
def budgets(request):
    ledger = request.ledger
    form = forms.BudgetForm(request.POST or None, ledger=ledger)
    limit = billing.budget_limit(request.user)
    count = Budget.objects.filter(ledger=ledger).count()
    if request.method == "POST":
        if limit is not None and count >= limit:
            messages.error(request, f"El plan Free permite {limit} presupuestos. Activa Premium para más.")
        elif form.is_valid():
            b = form.save(commit=False)
            b.ledger = ledger
            b.save()
            messages.success(request, "Presupuesto creado.")
            return redirect("web:budgets")
    return render(request, "app/budgets.html", {
        "form": form, "statuses": services.budget_statuses(ledger), "limit": limit, "count": count,
        "cycle": services.current_cycle(ledger),
    })


@customer_required
def budget_edit(request, pk):
    b = get_object_or_404(Budget, pk=pk, ledger=request.ledger)
    form = forms.BudgetForm(request.POST or None, instance=b, ledger=request.ledger)
    if request.method == "POST":
        if "delete" in request.POST:
            b.delete()
            messages.success(request, "Presupuesto eliminado.")
            return redirect("web:budgets")
        if form.is_valid():
            form.save()
            messages.success(request, "Presupuesto actualizado.")
            return redirect("web:budgets")
    return render(request, "app/simple_form.html", {"form": form, "title": "Editar presupuesto",
                                                    "back": reverse("web:budgets"), "can_delete": True})


def _crud(request, model, form_cls, list_template, title, url_name, pk=None, premium_feature=False):
    ledger = request.ledger
    instance = get_object_or_404(model, pk=pk, ledger=ledger) if pk else None
    kwargs = {"ledger": ledger} if form_cls in (forms.RecurringForm,) else {}
    form = form_cls(request.POST or None, instance=instance, **kwargs)
    if request.method == "POST":
        if "delete" in request.POST and instance:
            instance.delete()
            messages.success(request, "Eliminado.")
            return redirect(url_name)
        if premium_feature and not billing.is_premium(request.user) and not instance:
            messages.error(request, "Esta función es parte de Premium.")
            return redirect(url_name)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.ledger = ledger
            obj.save()
            if isinstance(obj, Account) and obj.is_default:
                Account.objects.filter(ledger=ledger).exclude(pk=obj.pk).update(is_default=False)
            messages.success(request, "Guardado.")
            return redirect(url_name)
    if pk:
        return render(request, "app/simple_form.html", {"form": form, "title": f"Editar {title.lower()}",
                                                        "back": reverse(url_name), "can_delete": True})
    return form


@customer_required
def recurring(request, pk=None):
    result = _crud(request, RecurringPayment, forms.RecurringForm, "", "Pago fijo", "web:recurring", pk,
                   premium_feature=True)
    if not isinstance(result, forms.RecurringForm):
        return result
    start, end = services.current_cycle(request.ledger)
    pending = services.pending_fixed_payments(request.ledger, start, end, timezone.localdate())
    return render(request, "app/recurring.html", {
        "form": result, "items": RecurringPayment.objects.filter(ledger=request.ledger).select_related("category"),
        "pending": pending, "premium": billing.is_premium(request.user),
    })


@customer_required
@require_POST
def recurring_paid(request, pk):
    today = timezone.localdate()
    with db_tx.atomic():
        # Bloquea la fila: un doble clic o dos pestañas no registran el pago dos veces
        rp = get_object_or_404(RecurringPayment.objects.select_for_update(), pk=pk, ledger=request.ledger)
        if rp.last_paid_on == today:
            messages.info(request, f"El pago de {rp.name} ya estaba registrado hoy.")
            return redirect("web:recurring")
        services.create_transaction(request.ledger, kind=Transaction.Kind.EXPENSE, amount=rp.amount,
                                    category=rp.category, description=rp.name, source=Transaction.Source.RECURRING,
                                    created_by=request.user)
        rp.last_paid_on = today
        rp.save(update_fields=["last_paid_on"])
    messages.success(request, f"Registré el pago de {rp.name}.")
    return redirect("web:recurring")


@customer_required
def debts(request, pk=None):
    result = _crud(request, Debt, forms.DebtForm, "", "Deuda", "web:debts", pk, premium_feature=True)
    if not isinstance(result, forms.DebtForm):
        return result
    ledger = request.ledger
    return render(request, "app/debts.html", {
        "form": result, "open": services.open_debts(ledger),
        "settled": Debt.objects.filter(ledger=ledger, settled_at__isnull=False)[:10],
        "totals": services.debt_totals(ledger), "premium": billing.is_premium(request.user),
    })


@customer_required
@require_POST
def debt_settle(request, pk):
    with db_tx.atomic():
        # select_for_update: si llegan dos clics a la vez, el segundo espera y ya la ve saldada (404)
        debt = get_object_or_404(Debt.objects.select_for_update(), pk=pk, ledger=request.ledger,
                                 settled_at__isnull=True)
        debt.settled_at = timezone.now()
        debt.save(update_fields=["settled_at"])
        if request.POST.get("register") == "1":
            kind = Transaction.Kind.INCOME if debt.direction == Debt.Direction.THEY_OWE_ME else Transaction.Kind.EXPENSE
            services.create_transaction(request.ledger, kind=kind, amount=debt.amount,
                                        description=f"Deuda saldada: {debt.counterparty}", created_by=request.user)
    messages.success(request, "Deuda marcada como saldada.")
    return redirect("web:debts")


@customer_required
def accounts(request, pk=None):
    result = _crud(request, Account, forms.AccountForm, "", "Cuenta", "web:accounts", pk)
    if not isinstance(result, forms.AccountForm):
        return result
    return render(request, "app/accounts.html", {
        "form": result, "items": Account.objects.filter(ledger=request.ledger, archived=False)})


# ---------------------------------------------------------------------------
# Reportes
# ---------------------------------------------------------------------------
@customer_required
def reports(request):
    today = timezone.localdate()
    try:
        y, m = map(int, (request.GET.get("month") or f"{today:%Y-%m}").split("-"))
        date(y, m, 1)
    except ValueError:
        y, m = today.year, today.month
    report = services.month_report(request.ledger, y, m)
    prev = date(y, m, 1).replace(day=1)
    prev_month = (prev.replace(year=y - 1, month=12) if m == 1 else prev.replace(month=m - 1)).strftime("%Y-%m")
    next_month = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1))
    return render(request, "app/reports.html", {
        "report": report, "month": date(y, m, 1), "prev_month": prev_month,
        "next_month": next_month.strftime("%Y-%m") if next_month <= today else None,
        "premium": billing.is_premium(request.user),
    })


# ---------------------------------------------------------------------------
# Configuración, WhatsApp e integraciones
# ---------------------------------------------------------------------------
@customer_required
def settings_view(request):
    ledger = request.ledger
    income, _ = IncomeSettings.objects.get_or_create(ledger=ledger)
    income_form = forms.IncomeSettingsForm(request.POST if "income" in request.POST else None, instance=income,
                                           prefix="income")
    profile_form = forms.ProfileForm(request.POST if "profile" in request.POST else None, instance=request.user,
                                     prefix="profile")
    if request.method == "POST":
        if "income" in request.POST and income_form.is_valid():
            income_form.save()
            messages.success(request, "Ingreso y ciclo actualizados.")
            return redirect("web:settings")
        if "profile" in request.POST and profile_form.is_valid():
            profile_form.save()
            messages.success(request, "Perfil actualizado.")
            return redirect("web:settings")
    return render(request, "app/settings.html", {"income_form": income_form, "profile_form": profile_form})


@customer_required
def whatsapp(request):
    phone = PhoneIdentity.objects.filter(user=request.user, verified_at__isnull=False).first()
    code = None
    if request.method == "POST":
        if "unlink" in request.POST:
            unlink_phone(request.user, request)
            messages.success(request, "Desvinculaste tu WhatsApp.")
            return redirect("web:whatsapp")
        code = PhoneLinkCode.issue(request.user)
    else:
        code = PhoneLinkCode.objects.filter(user=request.user, used_at__isnull=True,
                                            expires_at__gt=timezone.now()).first()
    wa = settings.WHATSAPP["BOT_NUMBER"]
    link = f"https://wa.me/{wa}?text={code.message}" if (code and wa) else ""
    if request.htmx and request.GET.get("poll"):
        if phone:
            response = HttpResponse()
            response["HX-Refresh"] = "true"
            return response
        return HttpResponse(status=204)
    return render(request, "app/whatsapp.html", {"phone": phone, "code": code, "wa_link": link})


@customer_required
def integrations(request):
    ledger = request.ledger
    domain = settings.INBOUND_EMAIL["DOMAIN"]
    email_address = f"u-{ledger.inbound_token}@{domain}" if domain else ""
    notif_url = settings.SITE_URL + reverse("ingestion:notification", args=[ledger.inbound_token])
    verification = RawInput.objects.filter(ledger=ledger, channel=RawInput.Channel.EMAIL,
                                           sender__icontains="forwarding-noreply").order_by("-created_at").first()
    if request.method == "POST" and "rotate" in request.POST:
        import secrets

        ledger.inbound_token = secrets.token_hex(12)
        ledger.save(update_fields=["inbound_token"])
        audit.log("integrations.token_rotated", actor=request.user, subject=request.user, request=request)
        messages.success(request, "Generamos nuevas direcciones. Actualiza tu reenvío de correo y MacroDroid.")
        return redirect("web:integrations")
    recent = RawInput.objects.filter(ledger=ledger, channel__in=[RawInput.Channel.EMAIL,
                                                                 RawInput.Channel.NOTIFICATION])[:10]
    return render(request, "app/integrations.html", {
        "email_address": email_address, "notif_url": notif_url, "verification": verification,
        "recent": recent, "premium": billing.is_premium(request.user),
    })


# ---------------------------------------------------------------------------
# Plan y pagos
# ---------------------------------------------------------------------------
@customer_required
def plan(request):
    sub = billing.subscription_for(request.user)
    plans = Plan.objects.filter(is_active=True)
    payments = Payment.objects.filter(user=request.user)[:10]
    return render(request, "app/plan.html", {
        "sub": sub, "plans": plans, "payments": payments, "payphone": billing.payphone_enabled(),
        "wa_used": usage.wa_records_this_month(request.user),
        "wa_limit": billing.wa_monthly_limit(request.user),
    })


@customer_required
def checkout(request, code):
    plan_obj = get_object_or_404(Plan, code=code, is_active=True, is_premium=True)
    payment = billing.create_transfer_payment(request.user, plan_obj)
    form = forms.ProofUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        f = form.cleaned_data["file"]
        billing.submit_transfer_proof(payment, f.read(), f.content_type)
        messages.success(request, "Recibimos tu comprobante. Mientras lo validamos tienes 48 horas de Premium.")
        return redirect("web:plan")
    return render(request, "app/checkout.html", {
        "plan": plan_obj, "payment": payment, "form": form, "bank": settings.BANK_TRANSFER,
        "payphone": billing.payphone_enabled(),
    })


@customer_required
@require_POST
def pay_with_payphone(request, code):
    plan_obj = get_object_or_404(Plan, code=code, is_active=True, is_premium=True)
    try:
        _payment, url = billing.start_payphone_payment(request.user, plan_obj)
    except InexactVATPrice:
        messages.error(request, "Este plan tiene un precio que no se puede facturar. Avísanos desde Soporte.")
        return redirect("web:checkout", code=code)
    except PayPhoneError:
        messages.error(request, "No pudimos conectar con PayPhone. Intenta de nuevo o paga por transferencia.")
        return redirect("web:checkout", code=code)
    return redirect(url)


@customer_required
@require_POST
def cancel_renewal(request):
    billing.cancel_auto_renew(request.user, request)
    messages.success(request, "Cancelaste la renovación automática. Tu plan sigue activo hasta su fecha.")
    return redirect("web:plan")


# ---------------------------------------------------------------------------
# Soporte y privacidad
# ---------------------------------------------------------------------------
@customer_required
def support(request):
    form = forms.SupportForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        SupportRequest.objects.create(user=request.user, **form.cleaned_data)
        messages.success(request, "Recibimos tu mensaje. Te responderemos por correo.")
        return redirect("web:support")
    return render(request, "app/support.html", {
        "form": form, "items": SupportRequest.objects.filter(user=request.user)[:10]})


@customer_required
def privacy(request):
    form = forms.DeleteAccountForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if not request.user.check_password(form.cleaned_data["password"]):
            form.add_error("password", "Contraseña incorrecta.")
        else:
            user = request.user
            logout(request)
            delete_account(user, request)
            messages.success(request, "Tu cuenta y tus datos fueron eliminados.")
            return redirect("web:landing")
    return render(request, "app/privacy.html", {"form": form, "consents": request.user.consents.all()[:10]})


@customer_required
def export_json(request):
    """Derecho de acceso y portabilidad (LOPDP): todos los datos del usuario en JSON."""
    ledger = request.ledger
    data = {
        "usuario": {"correo": request.user.email, "nombre": request.user.full_name,
                    "registro": request.user.date_joined.isoformat()},
        "movimientos": [
            {"fecha": t.occurred_at.isoformat(), "tipo": t.kind, "monto": str(t.amount),
             "categoria": t.category.name if t.category else None, "descripcion": t.description,
             "origen": t.source, "estado": t.status}
            for t in Transaction.objects.filter(ledger=ledger).select_related("category")
        ],
        "presupuestos": [{"categoria": b.category.name if b.category else "Total", "monto": str(b.amount)}
                         for b in Budget.objects.filter(ledger=ledger).select_related("category")],
        "pagos_fijos": [{"nombre": r.name, "monto": str(r.amount), "dia": r.day_of_month}
                        for r in RecurringPayment.objects.filter(ledger=ledger)],
        "deudas": [{"persona": d.counterparty, "tipo": d.direction, "monto": str(d.amount),
                    "saldada": bool(d.settled_at)} for d in Debt.objects.filter(ledger=ledger)],
        "consentimientos": [{"tipo": c.kind, "version": c.version, "otorgado": c.granted,
                             "fecha": c.created_at.isoformat()} for c in request.user.consents.all()],
    }
    audit.log("data.export_json", actor=request.user, subject=request.user, request=request)
    resp = JsonResponse(data, json_dumps_params={"ensure_ascii": False, "indent": 2})
    resp["Content-Disposition"] = 'attachment; filename="osfin-mis-datos.json"'
    return resp


# ---------------------------------------------------------------------------
# PWA
# ---------------------------------------------------------------------------
def manifest(request):
    from django.templatetags.static import static

    data = {
        "name": "Osfin — Finanzas personales", "short_name": "Osfin", "start_url": "/app/", "display": "standalone",
        "background_color": "#0B0C10", "theme_color": "#0B0C10", "lang": "es",
        "icons": [{"src": static("img/icon-192.png"), "sizes": "192x192", "type": "image/png"},
                  {"src": static("img/icon-512.png"), "sizes": "512x512", "type": "image/png"}],
    }
    return HttpResponse(json.dumps(data), content_type="application/manifest+json")


def service_worker(request):
    from django.template.loader import render_to_string

    resp = HttpResponse(render_to_string("sw.js"), content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/"
    return resp


def health(request):
    from django.db import connection

    with connection.cursor() as cur:
        cur.execute("SELECT 1")
    return JsonResponse({"ok": True})


def fmt_money(v):
    return fmt(v)
