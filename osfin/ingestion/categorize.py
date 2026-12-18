"""Categorización sin IA: memoria del libro > comercios conocidos > palabras clave."""
from __future__ import annotations

import re

from django.db.models import F, Q

from osfin.ledger.models import Category, Ledger

from .models import Merchant, MerchantRule
from .parser import norm


def _word_in(needle: str, haystack: str) -> bool:
    needle = needle.strip()
    if not needle:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None


class Categorizer:
    """Se construye una vez por mensaje; carga reglas, comercios y categorías del libro."""

    def __init__(self, ledger: Ledger):
        self.ledger = ledger
        self.rules = list(MerchantRule.objects.filter(ledger=ledger).select_related("category", "merchant"))
        self.merchants = list(Merchant.objects.select_related("default_category"))
        self.categories = list(Category.objects.filter(Q(ledger__isnull=True) | Q(ledger=ledger)))

    def __call__(self, text_norm: str, kind: str):
        # 1. Memoria del libro (correcciones del usuario)
        for rule in sorted(self.rules, key=lambda r: -len(r.pattern)):
            if _word_in(rule.pattern, text_norm) and rule.category.kind == kind:
                MerchantRule.objects.filter(pk=rule.pk).update(hits=F("hits") + 1)
                return rule.merchant, rule.category, 1.0
        # 2. Comercios conocidos
        merchant = self.find_merchant(text_norm)
        if merchant and merchant.default_category and merchant.default_category.kind == kind:
            return merchant, merchant.default_category, 0.95
        # 3. Palabras clave de categorías (las propias del libro primero)
        best, best_len = None, 0
        for cat in sorted(self.categories, key=lambda c: c.ledger_id is None):
            if cat.kind != kind:
                continue
            for kw in (cat.keywords or "").split(","):
                kw = norm(kw)
                if kw and len(kw) > best_len and _word_in(kw, text_norm):
                    best, best_len = cat, len(kw)
            if _word_in(norm(cat.name), text_norm) and len(cat.name) > best_len:
                best, best_len = cat, len(cat.name)
        if best:
            return merchant, best, 0.8
        return merchant, None, 0.0

    def find_merchant(self, text_norm: str) -> Merchant | None:
        best, best_len = None, 0
        for m in self.merchants:
            for alias in [m.key, *(m.aliases or "").split(",")]:
                alias = norm(alias)
                if alias and len(alias) > best_len and (len(alias) > 2 or alias == text_norm) and _word_in(
                        alias, text_norm):
                    best, best_len = m, len(alias)
        return best

    def category_by_name(self, name: str, kind: str) -> Category | None:
        n = norm(name or "")
        if not n:
            return None
        for cat in self.categories:
            if cat.kind == kind and (norm(cat.name) == n or cat.slug == n.replace(" ", "-")):
                return cat
        for cat in self.categories:
            if cat.kind == kind and (n in norm(cat.name) or norm(cat.name) in n):
                return cat
        return None


def learn_rule(ledger: Ledger, text: str, category: Category, merchant: Merchant | None = None) -> None:
    """Guarda la corrección del usuario: la próxima vez ese comercio cae en esa categoría."""
    pattern = norm(merchant.key if merchant else text)[:80]
    if not pattern or len(pattern) < 3:
        return
    MerchantRule.objects.update_or_create(
        ledger=ledger, pattern=pattern, defaults={"category": category, "merchant": merchant}
    )
