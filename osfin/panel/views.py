"""Panel interno del equipo: métricas agregadas, cuentas, pagos, planes, equipo y auditoría.

Privacidad por defecto: el equipo ve métricas y estado de cuentas, no las
transacciones de una persona. Para verlas hace falta un acceso temporal
aprobado, que queda en la bitácora. 2FA obligatorio para todos los roles.
"""
from __future__ import annotations

import base64
import io
from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django_otp import login as otp_login
from django_otp.plugins.otp_totp.models import TOTPDevice

from osfin.accounts.models import FinanceAccessGrant, Perm, StaffMember, StaffRole, SupportRequest, User
from osfin.accounts.services import block_user, unblock_user
from osfin.billing import services as billing
from osfin.billing.models import Payment, PaymentProof, Plan, Subscription
from osfin.core import ratelimit, storage
from osfin.ingestion.models import RawInput
from osfin.ledger.models import Transaction
from osfin.ops import audit, usage
from osfin.ops.models import AuditLog, OutboundMessage, UsageEvent


# ---------------------------------------------------------------------------
# Acceso
# ---------------------------------------------------------------------------
def staff_required(perm: str | None = None):
    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated or not user.is_team or not user.is_active:
                return redirect("panel:login")
            member = StaffMember.objects.select_related("role").filter(user=user).first()
            if not member:
                logout(request)
                return redirect("panel:login")
            if not user.is_verified():
                has_device = TOTPDevice.objects.filter(user=user, confirmed=True).exists()
                return redirect("panel:otp_verify" if has_device else "panel:otp_setup")
            if perm and not member.has_perm(perm):
                return HttpResponseForbidden("No tienes permiso para esta sección.")
            request.staff = member
            return view(request, *args, **kwargs)

        return wrapper

    return deco


class StaffLoginForm(forms.Form):
    email = forms.EmailField(label="Correo", widget=forms.EmailInput(attrs={"class": "input"}))
    password = forms.CharField(label="Contraseña", widget=forms.PasswordInput(attrs={"class": "input"}))


class OTPForm(forms.Form):
    token = forms.CharField(label="Código de 6 dígitos", max_length=6, widget=forms.TextInput(
        attrs={"class": "input", "inputmode": "numeric", "autocomplete": "one-time-code"}))


STAFF_LOGIN_WINDOW = 15 * 60
STAFF_FAILS_PER_EMAIL = 5
STAFF_FAILS_PER_IP = 10


def staff_login(request):
    form = StaffLoginForm(request.POST or None)
    ip = audit.client_ip(request)
    email = request.POST.get("email", "").strip()
    if request.method == "POST" and (ratelimit.blocked("staff-email", email, STAFF_FAILS_PER_EMAIL)
                                     or ratelimit.blocked("staff-ip", ip, STAFF_FAILS_PER_IP)):
        messages.error(request, "Demasiados intentos. Espera 15 minutos.")
        return render(request, "panel/login.html", {"form": StaffLoginForm()}, status=429)
    if request.method == "POST" and form.is_valid():
        user = authenticate(request, username=form.cleaned_data["email"].lower(),
                            password=form.cleaned_data["password"])
        if user and user.is_team and user.is_active and StaffMember.objects.filter(user=user).exists():
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            ratelimit.reset("staff-email", email)
            audit.log("staff.login", actor=user, request=request)
            has_device = TOTPDevice.objects.filter(user=user, confirmed=True).exists()
            return redirect("panel:otp_verify" if has_device else "panel:otp_setup")
        audit.log("staff.login_failed", request=request, email=form.cleaned_data["email"][:80])
        ratelimit.hit("staff-email", email, STAFF_LOGIN_WINDOW)
        ratelimit.hit("staff-ip", ip, STAFF_LOGIN_WINDOW)
        messages.error(request, "Credenciales inválidas.")
    return render(request, "panel/login.html", {"form": form})


def _qr_svg(uri: str) -> str:
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage, box_size=8)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode()


def otp_setup(request):
    user = request.user
    if not user.is_authenticated or not user.is_team:
        return redirect("panel:login")
    if TOTPDevice.objects.filter(user=user, confirmed=True).exists():
        return redirect("panel:otp_verify")
    device, _ = TOTPDevice.objects.get_or_create(user=user, confirmed=False, defaults={"name": "Autenticador"})
    form = OTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if device.verify_token(form.cleaned_data["token"]):
            device.confirmed = True
            device.save()
            otp_login(request, device)
            audit.log("staff.2fa_enabled", actor=user, request=request)
            return redirect("panel:dashboard")
        messages.error(request, "Código incorrecto.")
    secret = base64.b32encode(device.bin_key).decode()
    return render(request, "panel/otp_setup.html", {"form": form, "qr": _qr_svg(device.config_url),
                                                    "secret": secret})


def otp_verify(request):
    user = request.user
    if not user.is_authenticated or not user.is_team:
        return redirect("panel:login")
    form = OTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        for device in TOTPDevice.objects.filter(user=user, confirmed=True):
            if device.verify_token(form.cleaned_data["token"]):
                otp_login(request, device)
                return redirect(request.GET.get("next") or "panel:dashboard")
        audit.log("staff.2fa_failed", actor=user, request=request)
        messages.error(request, "Código incorrecto.")
    return render(request, "panel/otp_verify.html", {"form": form})


@require_POST
def staff_logout(request):
    logout(request)
    return redirect("panel:login")


# ---------------------------------------------------------------------------
# Métricas agregadas
# ---------------------------------------------------------------------------
@staff_required(Perm.METRICS_VIEW)
def dashboard(request):
    now = timezone.now()
    month_start = usage.month_start()
    customers = User.objects.filter(kind=User.Kind.CUSTOMER, is_active=True)
    active_ids = set(UsageEvent.objects.filter(kind=UsageEvent.Kind.WA_IN, created_at__gte=now - timedelta(days=30))
                     .values_list("user_id", flat=True))
    active_ids |= set(Transaction.objects.filter(created_at__gte=now - timedelta(days=30))
                      .values_list("created_by_id", flat=True))
    active_ids.discard(None)
    subs = Subscription.objects.select_related("plan")
    premium_active = subs.filter(status__in=[Subscription.Status.ACTIVE, Subscription.Status.PAST_DUE],
                                 plan__is_premium=True)
    mrr = Decimal("0")
    for s in premium_active:
        mrr += s.plan.price / 12 if s.plan.interval == Plan.Interval.YEAR else s.plan.price
    revenue = Payment.objects.filter(status=Payment.Status.APPROVED, paid_at__gte=month_start).aggregate(
        t=Sum("amount"))["t"] or Decimal("0")
    costs = UsageEvent.objects.filter(created_at__gte=month_start).values("kind").annotate(t=Sum("cost_usd"))
    cost_by_kind = {c["kind"]: c["t"] or Decimal("0") for c in costs}
    total_cost = sum(cost_by_kind.values(), Decimal("0"))
    wa_cost = cost_by_kind.get(UsageEvent.Kind.WA_OUT, Decimal("0"))
    ai_cost = total_cost - wa_cost
    n_active = len(active_ids)
    signups = customers.filter(date_joined__gte=now - timedelta(days=30)).count()
    ctx = {
        "total_users": customers.count(), "active_users": n_active, "signups_30": signups,
        "premium": premium_active.count(), "trial": subs.filter(status=Subscription.Status.TRIAL).count(),
        "past_due": subs.filter(status=Subscription.Status.PAST_DUE).count(),
        "mrr": mrr.quantize(Decimal("0.01")), "revenue_month": revenue, "wa_cost": wa_cost, "ai_cost": ai_cost,
        "cost_per_active": (total_cost / n_active).quantize(Decimal("0.0001")) if n_active else Decimal("0"),
        "payments_pending": Payment.objects.filter(status=Payment.Status.IN_REVIEW).count(),
        "support_open": SupportRequest.objects.filter(status=SupportRequest.Status.OPEN).count(),
        "failed_inputs": RawInput.objects.filter(status=RawInput.Status.FAILED,
                                                 created_at__gte=now - timedelta(days=7)).count(),
        "failed_messages": OutboundMessage.objects.filter(status=OutboundMessage.Status.FAILED,
                                                          created_at__gte=now - timedelta(days=7)).count(),
        "records_month": Transaction.objects.filter(created_at__gte=month_start).count(),
        "integrations": {
            "WhatsApp": settings.WHATSAPP["ENABLED"] and bool(settings.WHATSAPP["ACCESS_TOKEN"]),
            "Groq": bool(settings.AI["GROQ_API_KEY"]),
            "Gemini": bool(settings.AI["GEMINI_API_KEY"]),
            "PayPhone": billing.payphone_enabled(),
            "Correo entrante": bool(settings.INBOUND_EMAIL["SECRET"] and settings.INBOUND_EMAIL["DOMAIN"]),
            "Sentry": bool(settings.SENTRY_DSN),
        },
    }
    return render(request, "panel/dashboard.html", ctx)


# ---------------------------------------------------------------------------
# Cuentas de usuarios (sin datos financieros)
# ---------------------------------------------------------------------------
@staff_required(Perm.USERS_VIEW)
def users(request):
    qs = User.objects.filter(kind=User.Kind.CUSTOMER).select_related("subscription__plan").order_by("-date_joined")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(email__icontains=q) | Q(full_name__icontains=q) | Q(phone__phone_e164__endswith=q))
    status = request.GET.get("status")
    if status:
        qs = qs.filter(subscription__status=status)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "panel/users.html", {"page": page, "q": q, "status": status,
                                                "statuses": Subscription.Status.choices})


@staff_required(Perm.USERS_VIEW)
def user_detail(request, pk):
    customer = get_object_or_404(User, pk=pk, kind=User.Kind.CUSTOMER)
    if request.method == "POST":
        action = request.POST.get("action")
        if action in ("block", "unblock") and not request.staff.has_perm(Perm.USERS_BLOCK):
            return HttpResponseForbidden()
        if action == "block":
            block_user(customer, by=request.user, reason=request.POST.get("reason", "Sin motivo"), request=request)
            messages.success(request, "Cuenta bloqueada.")
        elif action == "unblock":
            unblock_user(customer, by=request.user, request=request)
            messages.success(request, "Cuenta reactivada.")
        elif action == "request_access" and request.staff.has_perm(Perm.FINANCE_ACCESS_REQUEST):
            reason = request.POST.get("reason", "").strip()
            if len(reason) < 10:
                messages.error(request, "Explica el motivo (mínimo 10 caracteres).")
            else:
                g = FinanceAccessGrant.objects.create(staff=request.user, subject=customer, reason=reason)
                audit.log("finance_access.requested", actor=request.user, subject=customer, target=g,
                          request=request, reason=reason)
                messages.success(request, "Solicitud enviada a un superadmin.")
        return redirect("panel:user_detail", pk=pk)
    month = usage.month_start()
    ctx = {
        "customer": customer,
        "sub": billing.subscription_for(customer),
        "phone": getattr(customer, "phone", None) if hasattr(customer, "phone") else None,
        "payments": Payment.objects.filter(user=customer)[:10],
        "errors": RawInput.objects.filter(user=customer, status=RawInput.Status.FAILED).only(
            "created_at", "media_type", "channel", "error")[:10],
        "wa_records": usage.wa_records_this_month(customer),
        "cost_month": usage.cost_this_month(customer),
        "records_month": Transaction.objects.filter(created_by=customer, created_at__gte=month).count(),
        "grant": FinanceAccessGrant.objects.filter(staff=request.user, subject=customer).order_by("-created_at")
        .first(),
        "support": SupportRequest.objects.filter(user=customer)[:5],
    }
    return render(request, "panel/user_detail.html", ctx)


@staff_required()
def user_finance(request, pk):
    """Vista de finanzas de un usuario: solo con acceso temporal aprobado; queda auditada."""
    customer = get_object_or_404(User, pk=pk, kind=User.Kind.CUSTOMER)
    grant = FinanceAccessGrant.objects.filter(staff=request.user, subject=customer,
                                              status=FinanceAccessGrant.Status.APPROVED,
                                              expires_at__gt=timezone.now()).first()
    if not grant:
        return HttpResponseForbidden("Necesitas un acceso temporal aprobado.")
    audit.log("finance_access.viewed", actor=request.user, subject=customer, target=grant, request=request)
    txs = Transaction.objects.filter(ledger__owner=customer).select_related("category")[:100]
    return render(request, "panel/user_finance.html", {"customer": customer, "txs": txs, "grant": grant})


@staff_required(Perm.FINANCE_ACCESS_GRANT)
def grants(request):
    if request.method == "POST":
        g = get_object_or_404(FinanceAccessGrant, pk=request.POST.get("grant"),
                              status=FinanceAccessGrant.Status.PENDING)
        if g.staff_id == request.user.pk:
            messages.error(request, "No puedes aprobar tu propia solicitud.")
        elif request.POST.get("action") == "approve":
            hours = min(int(request.POST.get("hours", 2) or 2), 24)
            g.status, g.approved_by = FinanceAccessGrant.Status.APPROVED, request.user
            g.expires_at = timezone.now() + timedelta(hours=hours)
            g.save()
            audit.log("finance_access.approved", actor=request.user, subject=g.subject, target=g, request=request,
                      hours=hours)
        else:
            g.status, g.approved_by = FinanceAccessGrant.Status.DENIED, request.user
            g.save()
            audit.log("finance_access.denied", actor=request.user, subject=g.subject, target=g, request=request)
        return redirect("panel:grants")
    return render(request, "panel/grants.html", {
        "pending": FinanceAccessGrant.objects.filter(status=FinanceAccessGrant.Status.PENDING)
        .select_related("staff", "subject"),
        "recent": FinanceAccessGrant.objects.exclude(status=FinanceAccessGrant.Status.PENDING)
        .select_related("staff", "subject", "approved_by").order_by("-created_at")[:30],
    })


# ---------------------------------------------------------------------------
# Pagos
# ---------------------------------------------------------------------------
@staff_required(Perm.PAYMENTS_VIEW)
def payments(request):
    status = request.GET.get("status", Payment.Status.IN_REVIEW)
    qs = Payment.objects.select_related("user", "plan").prefetch_related("proofs")
    if status != "all":
        qs = qs.filter(status=status)
    page = Paginator(qs.order_by("created_at" if status == Payment.Status.IN_REVIEW else "-created_at"), 30) \
        .get_page(request.GET.get("page"))
    return render(request, "panel/payments.html", {"page": page, "status": status,
                                                   "statuses": Payment.Status.choices})


@staff_required(Perm.PAYMENTS_VIEW)
def payment_detail(request, pk):
    payment = get_object_or_404(Payment.objects.select_related("user", "plan"), pk=pk)
    if request.method == "POST":
        if not request.staff.has_perm(Perm.PAYMENTS_REVIEW):
            return HttpResponseForbidden()
        if request.POST.get("action") == "approve":
            billing.approve_payment(payment, by=request.user, note=request.POST.get("note", ""), request=request)
            messages.success(request, "Pago aprobado y suscripción activada.")
        elif request.POST.get("action") == "reject":
            note = request.POST.get("note", "").strip() or "El comprobante no coincide con el pago"
            billing.reject_payment(payment, by=request.user, note=note, request=request)
            messages.success(request, "Pago rechazado. Se avisó al usuario.")
        nxt = Payment.objects.filter(status=Payment.Status.IN_REVIEW).order_by("created_at").first()
        return redirect("panel:payment_detail", pk=nxt.pk) if nxt else redirect("panel:payments")
    return render(request, "panel/payment_detail.html", {"payment": payment, "proofs": payment.proofs.all()})


@staff_required(Perm.PAYMENTS_VIEW)
def proof_file(request, pk):
    proof = get_object_or_404(PaymentProof, pk=pk)
    audit.log("payment.proof_viewed", actor=request.user, subject=proof.payment.user, target=proof, request=request)
    try:
        data = storage.read_encrypted(proof.path)
    except FileNotFoundError as exc:
        raise Http404 from exc
    resp = HttpResponse(data, content_type=proof.mime_type)
    resp["Cache-Control"] = "no-store"
    resp["Content-Disposition"] = "inline"
    return resp


# ---------------------------------------------------------------------------
# Planes, equipo, soporte, auditoría
# ---------------------------------------------------------------------------
class PlanForm(forms.ModelForm):
    features_text = forms.CharField(label="Beneficios (uno por línea)", required=False,
                                    widget=forms.Textarea(attrs={"rows": 5, "class": "input"}))

    class Meta:
        model = Plan
        fields = ["name", "price", "wa_monthly_limit", "is_active", "sort_order"]
        labels = {"name": "Nombre", "price": "Precio con IVA (USD)", "wa_monthly_limit": "Límite WhatsApp/mes",
                  "is_active": "Activo", "sort_order": "Orden"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            f.widget.attrs.setdefault("class", "checkbox" if isinstance(f.widget, forms.CheckboxInput) else "input")
        self.initial["features_text"] = "\n".join(self.instance.features or [])

    def clean_price(self):
        from osfin.core.money import InexactVATPrice, fmt, nearest_vat_prices, split_vat_included

        price = self.cleaned_data["price"]
        if price:
            try:
                split_vat_included(price)
            except InexactVATPrice:
                options = ", ".join(fmt(p) for p in nearest_vat_prices(price))
                raise forms.ValidationError(
                    f"Con IVA incluido, {fmt(price)} no se separa en base + IVA exactos y la factura no cuadraría. "
                    f"Precios cercanos válidos: {options}.") from None
        return price

    def save(self, commit=True):
        self.instance.features = [x.strip() for x in self.cleaned_data["features_text"].splitlines() if x.strip()]
        return super().save(commit)


@staff_required(Perm.PLANS_MANAGE)
def plans(request):
    forms_list = []
    for p in Plan.objects.all():
        f = PlanForm(request.POST if request.POST.get("plan") == str(p.pk) else None, instance=p, prefix=f"p{p.pk}")
        if request.method == "POST" and request.POST.get("plan") == str(p.pk) and f.is_valid():
            before = {"price": str(p.price), "limit": p.wa_monthly_limit}
            f.save()
            audit.log("plan.updated", actor=request.user, target=p, request=request, before=before,
                      after={"price": str(p.price), "limit": p.wa_monthly_limit})
            messages.success(request, f"Plan {p.name} actualizado.")
            return redirect("panel:plans")
        forms_list.append((p, f))
    return render(request, "panel/plans.html", {"forms_list": forms_list})


class StaffForm(forms.Form):
    email = forms.EmailField(label="Correo", widget=forms.EmailInput(attrs={"class": "input"}))
    full_name = forms.CharField(label="Nombre", widget=forms.TextInput(attrs={"class": "input"}))
    role = forms.ModelChoiceField(label="Rol", queryset=StaffRole.objects.all(),
                                  widget=forms.Select(attrs={"class": "input"}))
    on_duty_note = forms.CharField(label="Turno u horario", required=False,
                                   widget=forms.TextInput(attrs={"class": "input"}))

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("Ya existe una cuenta con ese correo.")
        return email


@staff_required(Perm.STAFF_MANAGE)
def staff(request):
    form = StaffForm(request.POST or None)
    if request.method == "POST":
        if request.POST.get("action") == "role":
            member = get_object_or_404(StaffMember, pk=request.POST.get("member"))
            member.role = get_object_or_404(StaffRole, pk=request.POST.get("role"))
            member.on_duty_note = request.POST.get("on_duty_note", "")[:120]
            member.save()
            audit.log("staff.role_changed", actor=request.user, target=member, request=request,
                      role=member.role.slug)
            messages.success(request, "Rol actualizado.")
            return redirect("panel:staff")
        if request.POST.get("action") == "disable":
            member = get_object_or_404(StaffMember, pk=request.POST.get("member"))
            if member.user_id == request.user.pk:
                messages.error(request, "No puedes desactivarte a ti mismo.")
            else:
                member.user.is_active = False
                member.user.save(update_fields=["is_active"])
                audit.log("staff.disabled", actor=request.user, target=member, request=request)
                messages.success(request, "Acceso desactivado.")
            return redirect("panel:staff")
        if form.is_valid():
            from django.contrib.auth.forms import PasswordResetForm

            u = User.objects.create_user(email=form.cleaned_data["email"], password=None,
                                         full_name=form.cleaned_data["full_name"], kind=User.Kind.STAFF)
            u.set_unusable_password()
            u.save()
            StaffMember.objects.create(user=u, role=form.cleaned_data["role"],
                                       on_duty_note=form.cleaned_data["on_duty_note"])
            prf = PasswordResetForm({"email": u.email})
            if prf.is_valid():
                prf.save(request=request, use_https=request.is_secure(),
                         email_template_name="emails/staff_invite.txt",
                         subject_template_name="emails/staff_invite_subject.txt")
            audit.log("staff.created", actor=request.user, target=u, request=request,
                      role=form.cleaned_data["role"].slug)
            messages.success(request, "Miembro creado. Le enviamos un correo para definir su contraseña.")
            return redirect("panel:staff")
    members = StaffMember.objects.select_related("user", "role").order_by("user__email")
    return render(request, "panel/staff.html", {"form": form, "members": members, "roles": StaffRole.objects.all()})


@staff_required(Perm.SUPPORT_REPLY)
def support(request):
    if request.method == "POST":
        sr = get_object_or_404(SupportRequest, pk=request.POST.get("ticket"))
        answer = request.POST.get("answer", "").strip()
        if answer:
            from django.core.mail import send_mail

            sr.answer, sr.status = answer, SupportRequest.Status.ANSWERED
            sr.answered_by, sr.answered_at = request.user, timezone.now()
            sr.save()
            send_mail(f"Re: {sr.subject}", answer, settings.DEFAULT_FROM_EMAIL, [sr.user.email],
                      fail_silently=True)
            audit.log("support.answered", actor=request.user, subject=sr.user, target=sr, request=request)
            messages.success(request, "Respuesta enviada por correo.")
        return redirect("panel:support")
    status = request.GET.get("status", SupportRequest.Status.OPEN)
    items = SupportRequest.objects.select_related("user").filter(status=status).order_by("created_at")[:50]
    return render(request, "panel/support.html", {"items": items, "status": status})


@staff_required(Perm.AUDIT_VIEW)
def audit_log(request):
    qs = AuditLog.objects.select_related("actor", "subject_user")
    if request.GET.get("action"):
        qs = qs.filter(action__startswith=request.GET["action"])
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    actions = AuditLog.objects.values("action").annotate(n=Count("id")).order_by("action")
    return render(request, "panel/audit.html", {"page": page, "actions": actions})
