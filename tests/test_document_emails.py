"""The mails an invoice and a quote are attached to: the client's language, no due date, no internal notes."""

import os
from datetime import date
from decimal import Decimal

import pytest

from app import db, mail
from app.models import Invoice, Quote
from app.utils import email as email_utils


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)
    for generator in ("InvoicePDFGenerator", "QuotePDFGenerator"):
        monkeypatch.setattr(f"app.utils.pdf_generator.{generator}.generate_pdf", lambda self: b"%PDF-1.4")


def _keep(name, html):
    if os.environ.get("KEEP_MAILS"):
        with open(os.path.join(os.environ["KEEP_MAILS"], name), "w", encoding="utf-8") as f:
            f.write(html)


@pytest.mark.parametrize("language, title", [("en", "Invoice"), ("lt", "Sąskaita faktūra")])
def test_invoice_mail(app, test_client, admin_user, project, language, title):
    test_client.preferred_language = language
    invoice = Invoice(
        invoice_number="INV-7",
        project_id=project.id,
        client_name=test_client.name,
        client_id=test_client.id,
        issue_date=date(2027, 1, 4),
        due_date=date(2027, 2, 23),
        created_by=admin_user.id,
    )
    invoice.total_amount = Decimal("1208")
    db.session.add(invoice)
    db.session.commit()

    from app.utils.i18n_helpers import client_locale

    with client_locale(invoice.client):
        _pdf, html, text, _subject = email_utils._build_invoice_email_payload(invoice, custom_message="One\nTwo")

    _keep(f"mail-invoice-{language}.html", html)
    assert f"<h1>{title}</h1>" in html and "INV-7" in html and "One\nTwo" in html
    for body in (html, text):
        assert "2027-02-23" not in body and "23.02.2027" not in body
        assert "TimeTracker" not in body
        assert "208" in body


@pytest.mark.parametrize("language, title", [("en", "Quote"), ("lt", "Pasiūlymas")])
def test_quote_mail(app, test_client, admin_user, language, title):
    test_client.preferred_language = language
    quote = Quote(
        quote_number="QUO-7",
        client_id=test_client.id,
        title="Wi-Fi",
        created_by=admin_user.id,
        valid_until=date(2027, 2, 3),
        notes="Margin40percent",
    )
    db.session.add(quote)
    db.session.commit()

    with mail.record_messages() as outbox:
        sent, _message = email_utils.send_quote_email(quote, "client@example.com")

    assert sent and len(outbox) == 1
    _keep(f"mail-quote-{language}.html", outbox[0].html)
    assert f"<h1>{title}</h1>" in outbox[0].html and "Wi-Fi" in outbox[0].html
    assert "Margin40percent" not in outbox[0].html + outbox[0].body
    assert "TimeTracker" not in outbox[0].html
