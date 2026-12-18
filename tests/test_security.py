"""Aislamiento entre usuarios con Row Level Security de PostgreSQL."""
from decimal import Decimal

from osfin.core.rls import as_user
from osfin.ledger.models import Transaction
from osfin.ledger.services import create_transaction, ledger_for


def test_rls_hides_other_users_rows(user, other_user):
    mine = ledger_for(user)
    theirs = ledger_for(other_user)
    create_transaction(mine, kind="expense", amount=Decimal("10"), created_by=user)
    create_transaction(theirs, kind="expense", amount=Decimal("99"), created_by=other_user)
    with as_user(user.pk):
        amounts = list(Transaction.objects.values_list("amount", flat=True))
    assert amounts == [Decimal("10.00")]
    # En modo sistema (workers) se ven todos
    assert Transaction.objects.count() == 2


def test_rls_blocks_writes_into_other_ledger(user, other_user):
    import pytest
    from django.db import DatabaseError, transaction

    theirs = ledger_for(other_user)
    with as_user(user.pk), pytest.raises(DatabaseError), transaction.atomic():
        Transaction.objects.create(ledger=theirs, kind="expense", amount=Decimal("1"))
