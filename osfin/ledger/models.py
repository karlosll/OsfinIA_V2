"""Núcleo financiero. Todos los datos pertenecen a un libro (Ledger), no al usuario.

Cada usuario nace con un libro personal. Para finanzas compartidas (hogar) se
agregan miembros al libro sin migrar tablas. El dinero es siempre Decimal
(NUMERIC(12,2)) con moneda explícita.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from osfin.core.models import TimeStampedModel

MONEY = {"max_digits": 12, "decimal_places": 2}


class Ledger(TimeStampedModel):
    class Kind(models.TextChoices):
        PERSONAL = "personal", "Personal"
        HOUSEHOLD = "household", "Hogar"

    name = models.CharField(max_length=80, default="Mis finanzas")
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.PERSONAL)
    currency = models.CharField(max_length=3, default="USD")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owned_ledgers")
    # Token para recibir correos y notificaciones del celular de este libro
    inbound_token = models.CharField(max_length=32, unique=True, null=True, blank=True)

    def __str__(self):
        return self.name


class LedgerMember(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "Dueño"
        MEMBER = "member", "Miembro"  # preparado para "Miembro de hogar"

    ledger = models.ForeignKey(Ledger, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.OWNER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ledger", "user"], name="uniq_ledger_member")]


class Account(TimeStampedModel):
    """Cuenta de dinero. Solo alias y últimos 4 dígitos: nunca números completos."""

    class Kind(models.TextChoices):
        CASH = "cash", "Efectivo"
        BANK = "bank", "Cuenta bancaria"
        CREDIT_CARD = "credit_card", "Tarjeta de crédito"
        DEBIT_CARD = "debit_card", "Tarjeta de débito"
        WALLET = "wallet", "Billetera digital"

    ledger = models.ForeignKey(Ledger, on_delete=models.CASCADE, related_name="accounts")
    name = models.CharField("alias", max_length=60)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.CASH)
    bank_name = models.CharField(max_length=60, blank=True)
    last4 = models.CharField(max_length=4, blank=True)
    is_default = models.BooleanField(default=False)
    archived = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_default", "name"]

    def __str__(self):
        return f"{self.name} ••{self.last4}" if self.last4 else self.name


class Category(models.Model):
    """Categoría. ledger=None significa categoría del sistema, visible para todos."""

    class Kind(models.TextChoices):
        EXPENSE = "expense", "Gasto"
        INCOME = "income", "Ingreso"

    ledger = models.ForeignKey(Ledger, null=True, blank=True, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=60)
    slug = models.SlugField(max_length=60)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.EXPENSE)
    icon = models.CharField(max_length=40, blank=True)
    color = models.CharField(max_length=9, default="#0087F6")
    keywords = models.TextField(blank=True, help_text="Palabras clave separadas por coma para el parser")

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["ledger", "slug", "kind"], name="uniq_category_slug", nulls_distinct=False)]

    def __str__(self):
        return self.name


class Transaction(TimeStampedModel):
    class Kind(models.TextChoices):
        EXPENSE = "expense", "Gasto"
        INCOME = "income", "Ingreso"

    class Source(models.TextChoices):
        WEB = "web", "Web"
        WA_TEXT = "wa_text", "WhatsApp (texto)"
        WA_VOICE = "wa_voice", "WhatsApp (nota de voz)"
        RECEIPT = "receipt", "Foto de comprobante"
        PDF = "pdf", "PDF de comprobante"
        EMAIL = "email", "Correo bancario"
        NOTIFICATION = "notification", "Notificación del celular"
        RECURRING = "recurring", "Pago fijo"

    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmado"
        PENDING = "pending", "Por confirmar"
        DUPLICATE = "duplicate", "Posible duplicado"
        DISCARDED = "discarded", "Descartado"

    class Method(models.TextChoices):
        CASH = "cash", "Efectivo"
        DEBIT = "debit", "Tarjeta de débito"
        CREDIT = "credit", "Tarjeta de crédito"
        TRANSFER = "transfer", "Transferencia"
        WALLET = "wallet", "Billetera digital"
        OTHER = "other", "Otro"

    ledger = models.ForeignKey(Ledger, on_delete=models.CASCADE, related_name="transactions")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.EXPENSE)
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(Decimal("0.01"))])
    currency = models.CharField(max_length=3, default="USD")
    occurred_at = models.DateTimeField(db_index=True)
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL)
    account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.SET_NULL)
    merchant = models.ForeignKey("ingestion.Merchant", null=True, blank=True, on_delete=models.SET_NULL)
    description = models.CharField(max_length=200, blank=True)
    payment_method = models.CharField(max_length=10, choices=Method.choices, blank=True)
    card_last4 = models.CharField(max_length=4, blank=True)
    bank_reference = models.CharField(max_length=60, blank=True, db_index=True)
    source = models.CharField(max_length=14, choices=Source.choices, default=Source.WEB)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CONFIRMED, db_index=True)
    confidence = models.DecimalField(max_digits=4, decimal_places=3, null=True, blank=True)
    raw_input = models.ForeignKey("ingestion.RawInput", null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="transactions")
    duplicate_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-occurred_at", "-id"]
        indexes = [models.Index(fields=["ledger", "occurred_at"]), models.Index(fields=["ledger", "status"])]

    def __str__(self):
        return f"{self.get_kind_display()} {self.amount} {self.description}"

    @property
    def signed_amount(self) -> Decimal:
        return self.amount if self.kind == self.Kind.INCOME else -self.amount


class IncomeSettings(TimeStampedModel):
    """Sueldo y ciclo de pago: base del "¿cuánto puedo gastar hoy?"."""

    ledger = models.OneToOneField(Ledger, on_delete=models.CASCADE, related_name="income_settings")
    monthly_income = models.DecimalField(**MONEY, default=Decimal("0.00"))
    pay_day = models.PositiveSmallIntegerField(
        "día de cobro", default=1, validators=[MinValueValidator(1), MaxValueValidator(31)]
    )
    savings_goal_pct = models.PositiveSmallIntegerField(
        "ahorro objetivo (%)", default=0, validators=[MaxValueValidator(90)]
    )


class Budget(TimeStampedModel):
    """Presupuesto mensual. category=None es el presupuesto total del mes."""

    ledger = models.ForeignKey(Ledger, on_delete=models.CASCADE, related_name="budgets")
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.CASCADE)
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(Decimal("0.01"))])
    alert_threshold = models.PositiveSmallIntegerField(default=80, validators=[MaxValueValidator(100)])
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ledger", "category"], name="uniq_budget_category", nulls_distinct=False)]


class BudgetAlert(models.Model):
    """Evita repetir la misma alerta dentro de un ciclo."""

    budget = models.ForeignKey(Budget, on_delete=models.CASCADE, related_name="alerts")
    cycle_start = models.DateField()
    threshold = models.PositiveSmallIntegerField()
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["budget", "cycle_start", "threshold"], name="uniq_budget_alert")
        ]


class RecurringPayment(TimeStampedModel):
    ledger = models.ForeignKey(Ledger, on_delete=models.CASCADE, related_name="recurring_payments")
    name = models.CharField(max_length=80)
    amount = models.DecimalField(**MONEY)
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL)
    day_of_month = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(31)])
    remind_days_before = models.PositiveSmallIntegerField(default=2)
    active = models.BooleanField(default=True)
    last_reminded_on = models.DateField(null=True, blank=True)
    last_paid_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["day_of_month"]


class Debt(TimeStampedModel):
    """Quién me debe / a quién le debo."""

    class Direction(models.TextChoices):
        THEY_OWE_ME = "owed_to_me", "Me deben"
        I_OWE = "i_owe", "Debo"

    ledger = models.ForeignKey(Ledger, on_delete=models.CASCADE, related_name="debts")
    direction = models.CharField(max_length=12, choices=Direction.choices)
    counterparty = models.CharField("persona", max_length=80)
    amount = models.DecimalField(**MONEY)
    due_date = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=200, blank=True)
    remind = models.BooleanField(default=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    last_reminded_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["settled_at", "due_date"]
