from datetime import timedelta
from decimal import Decimal

from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm
from django.utils import timezone

from osfin.accounts.models import User
from osfin.ledger.models import Account, Budget, Debt, IncomeSettings, RecurringPayment, Transaction
from osfin.ledger.services import categories_for

INPUT = {"class": "input"}


def _style(form):
    for field in form.fields.values():
        w = field.widget
        if isinstance(w, forms.CheckboxInput):
            w.attrs.setdefault("class", "checkbox")
        else:
            w.attrs.setdefault("class", "input")
    return form


class StyledMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self)


class RegisterForm(StyledMixin, forms.Form):
    full_name = forms.CharField(label="Nombre", max_length=150)
    email = forms.EmailField(label="Correo")
    password = forms.CharField(label="Contraseña", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    accept_legal = forms.BooleanField(
        label="Acepto los términos y la política de privacidad, y el procesamiento de mis mensajes con IA",
        required=True,
    )
    accept_training = forms.BooleanField(
        label="Permito usar mis correcciones (sin datos personales) para mejorar Osfin", required=False
    )
    accept_marketing = forms.BooleanField(label="Quiero recibir novedades por correo", required=False)
    website = forms.CharField(required=False, widget=forms.HiddenInput)  # trampa para bots

    def clean_email(self):
        email = self.cleaned_data["email"].lower().strip()
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("Ya existe una cuenta con ese correo.")
        return email

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Solicitud inválida")
        return ""

    def clean(self):
        data = super().clean()
        pwd = data.get("password")
        if pwd:
            password_validation.validate_password(pwd, User(email=data.get("email", ""), full_name=data.get(
                "full_name", "")))
        return data


class LoginForm(StyledMixin, AuthenticationForm):
    username = forms.EmailField(label="Correo")

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_customer:
            raise forms.ValidationError("Usa el acceso del panel interno.", code="staff")
        if user.is_blocked:
            raise forms.ValidationError("Tu cuenta está suspendida. Escríbenos para revisarla.", code="blocked")


class TransactionForm(StyledMixin, forms.ModelForm):
    occurred_at = forms.DateTimeField(
        label="Fecha y hora", widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        input_formats=["%Y-%m-%dT%H:%M"],
    )

    class Meta:
        model = Transaction
        fields = ["kind", "amount", "occurred_at", "category", "account", "description", "payment_method"]
        labels = {"kind": "Tipo", "amount": "Monto (USD)", "category": "Categoría", "account": "Cuenta",
                  "description": "Descripción", "payment_method": "Método de pago"}
        widgets = {"amount": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"})}

    def __init__(self, *args, ledger=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.ledger = ledger
        self.fields["category"].queryset = categories_for(ledger)
        self.fields["category"].required = False
        self.fields["account"].queryset = Account.objects.filter(ledger=ledger, archived=False)
        self.fields["account"].required = False
        self.fields["payment_method"].required = False
        if not self.instance.pk:
            self.initial.setdefault("occurred_at", timezone.localtime().strftime("%Y-%m-%dT%H:%M"))

    def clean(self):
        data = super().clean()
        cat = data.get("category")
        if cat and data.get("kind") and cat.kind != data["kind"]:
            self.add_error("category", "La categoría no corresponde al tipo de movimiento.")
        if data.get("occurred_at") and data["occurred_at"] > timezone.now() + timedelta(minutes=5):
            self.add_error("occurred_at", "La fecha no puede estar en el futuro.")
        return data


class IncomeSettingsForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = IncomeSettings
        fields = ["monthly_income", "pay_day", "savings_goal_pct"]
        labels = {"monthly_income": "Ingreso mensual fijo (USD)", "pay_day": "Día en que cobras",
                  "savings_goal_pct": "Ahorro que quieres apartar (%)"}
        help_texts = {"pay_day": "Tu ciclo empieza ese día. Si cobras el 1, es el mes calendario.",
                      "savings_goal_pct": "Se descuenta antes de calcular cuánto puedes gastar al día."}


class BudgetForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Budget
        fields = ["category", "amount", "alert_threshold"]
        labels = {"category": "Categoría (vacío = presupuesto total)", "amount": "Monto por ciclo (USD)",
                  "alert_threshold": "Avisarme al (%)"}

    def __init__(self, *args, ledger=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.ledger = ledger
        self.fields["category"].queryset = categories_for(ledger, "expense")
        self.fields["category"].required = False

    def clean_category(self):
        cat = self.cleaned_data.get("category")
        qs = Budget.objects.filter(ledger=self.ledger, category=cat)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Ya tienes un presupuesto para esa categoría.")
        return cat


class RecurringForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = RecurringPayment
        fields = ["name", "amount", "category", "day_of_month", "remind_days_before", "active"]
        labels = {"name": "Nombre", "amount": "Monto (USD)", "category": "Categoría", "day_of_month": "Día de pago",
                  "remind_days_before": "Recordarme días antes", "active": "Activo"}

    def __init__(self, *args, ledger=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = categories_for(ledger, "expense")
        self.fields["category"].required = False


class DebtForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Debt
        fields = ["direction", "counterparty", "amount", "due_date", "notes", "remind"]
        labels = {"direction": "Tipo", "counterparty": "Persona", "amount": "Monto (USD)", "due_date": "Vence",
                  "notes": "Nota", "remind": "Enviar recordatorios"}
        widgets = {"due_date": forms.DateInput(attrs={"type": "date"})}


class AccountForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = Account
        fields = ["name", "kind", "bank_name", "last4", "is_default"]
        labels = {"name": "Alias", "kind": "Tipo", "bank_name": "Banco", "last4": "Últimos 4 dígitos",
                  "is_default": "Cuenta por defecto"}
        help_texts = {"last4": "Solo los últimos 4 dígitos. Nunca el número completo."}

    def clean_last4(self):
        v = (self.cleaned_data.get("last4") or "").strip()
        if v and (not v.isdigit() or len(v) != 4):
            raise forms.ValidationError("Escribe exactamente 4 dígitos.")
        return v


class ProfileForm(StyledMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name"]
        labels = {"full_name": "Nombre"}


class SupportForm(StyledMixin, forms.Form):
    subject = forms.CharField(label="Asunto", max_length=150)
    message = forms.CharField(label="Mensaje", widget=forms.Textarea(attrs={"rows": 5}))


class ProofUploadForm(StyledMixin, forms.Form):
    file = forms.FileField(label="Comprobante (imagen o PDF)")

    def clean_file(self):
        from django.conf import settings

        f = self.cleaned_data["file"]
        if f.size > settings.MAX_UPLOAD_BYTES:
            raise forms.ValidationError("El archivo es demasiado grande (máximo 8 MB).")
        ctype = getattr(f, "content_type", "")
        if not (ctype.startswith("image/") or ctype == "application/pdf"):
            raise forms.ValidationError("Sube una imagen o un PDF.")
        return f


class QuickEntryForm(forms.Form):
    text = forms.CharField(max_length=300, widget=forms.TextInput(attrs={
        "class": "input", "placeholder": "Ej: 12.50 almuerzo · cobré 300 · ayer 20 gasolina", "autocomplete": "off"}))


class DeleteAccountForm(StyledMixin, forms.Form):
    confirm = forms.CharField(label='Escribe "ELIMINAR" para confirmar')
    password = forms.CharField(label="Tu contraseña", widget=forms.PasswordInput)

    def clean_confirm(self):
        if self.cleaned_data["confirm"].strip().upper() != "ELIMINAR":
            raise forms.ValidationError('Escribe "ELIMINAR".')
        return "ELIMINAR"


ZERO = Decimal("0")
