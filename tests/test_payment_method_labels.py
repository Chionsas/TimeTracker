"""Payments show their method by name, and editing keeps a method the form offers."""

from datetime import date
from decimal import Decimal

import pytest

from app import db
from app.models import Payment


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


def _payment(invoice, admin_user, method):
    payment = Payment(
        invoice_id=invoice.id,
        amount=Decimal("10.00"),
        payment_date=date.today(),
        method=method,
        status="completed",
        received_by=admin_user.id,
    )
    db.session.add(payment)
    db.session.commit()
    return payment


def test_a_mollie_payment_is_named_and_kept_on_edit(app, admin_authenticated_client, admin_user, invoice):
    payment = _payment(invoice, admin_user, "mollie")

    page = admin_authenticated_client.get(f"/payments/{payment.id}").get_data(as_text=True)
    assert "Mollie" in page

    form = admin_authenticated_client.get(f"/payments/{payment.id}/edit").get_data(as_text=True)
    assert '<option value="mollie" selected>Mollie</option>' in form

    listing = admin_authenticated_client.get("/payments").get_data(as_text=True)
    assert ">Mollie</td>" in listing


def test_methods_show_their_label_not_the_code(app, admin_authenticated_client, admin_user, invoice):
    payment = _payment(invoice, admin_user, "bank_transfer")

    page = admin_authenticated_client.get(f"/payments/{payment.id}").get_data(as_text=True)
    assert "Bank Transfer" in page
    assert "bank_transfer" not in page


def test_an_unknown_method_survives_the_edit_form(app, admin_authenticated_client, admin_user, invoice):
    payment = _payment(invoice, admin_user, "sepa_debit")

    form = admin_authenticated_client.get(f"/payments/{payment.id}/edit").get_data(as_text=True)
    assert '<option value="sepa_debit" selected>Sepa Debit</option>' in form
